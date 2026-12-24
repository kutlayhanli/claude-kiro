"""TC-49, TC-50, TC-51, TC-54 and TC-55 (Task 46), TC-21, TC-24, TC-52 and TC-53 (Task 47): the workflow host with real Node.

The host is the generated host script that `ck antigravity prepare` writes. It is run with `run_host` of `tests/agy_runtime.py`
(the way Antigravity runs a script), against real Node, the real `opencode/src/runner.mjs`, the real `ck`, a real git
repository and the stand-in `agy` for `agents` and `models`. Nothing of the product is mocked or imported: this file reaches the
code only through `ck` and the generated script, so it collects before the code exists.

Two recording shims sit on the PATH of the test environment, not in the product: a `node` that appends its arguments to a log
and copies the workflow file it is given before it starts the real Node (TC-49, TC-55), and a `ck` for the runner's own steps
that blocks on one step name (TC-55). Both pass everything else on to the real program.
"""

import asyncio
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest

import agy_helpers as H
import agy_runtime as R

WORKFLOWS = Path(__file__).parent / "fixtures" / "agy" / "workflows"
SOURCE_WORKFLOWS = H.REPO / "plugin" / "workflows"

# --------------------------------------------------------------------------- real boundaries


def prepare(env, spec, workflow, workflow_args):
    """`ck antigravity prepare <workflow> --args -`: the host script path and the host arguments it prints."""
    done = env.ck(*H.CMD_PREPARE, workflow, "--args", "-", "--json", cwd=spec.root, input=json.dumps(workflow_args))
    assert done.returncode == 0, "ck antigravity prepare %s failed: %s %s" % (workflow, done.stdout, done.stderr)
    out = json.loads(done.stdout)
    return Path(out["scriptPath"]), dict(out["args"])


def setup(tmp_path, tasks=2):
    env = H.agy_env(tmp_path)
    installed = env.ck(*H.CMD_INSTALL)
    assert installed.returncode == 0, "ck antigravity install failed: %s %s" % (installed.stdout, installed.stderr)
    spec = H.mini_spec(tmp_path, tasks)
    return env, spec


def plan_args(env, spec):
    """Arguments for `spec-implement` as the launch block builds them: `ck plan --json` plus the checkout."""
    plan = env.ck("plan", spec.spec, "--json", cwd=spec.root)
    base = json.loads(plan.stdout) if plan.returncode == 0 and plan.stdout.strip().startswith("{") else {}
    base.update({"spec": spec.spec, "root": str(spec.root), "into": "main", "targetDir": str(spec.root), "handBuilt": True})
    return base


def host_args_for(host_args, js_path, workflow_args, where, *, cap=None):
    """The host arguments pointed at the JS file `js_path`, with its own arguments, result and log files."""
    where.mkdir(parents=True, exist_ok=True)
    args_file = where / "args.json"
    args_file.write_text(json.dumps(workflow_args))
    out = dict(host_args)
    out.update({"script": str(js_path), "scriptSha256": hashlib.sha256(js_path.read_bytes()).hexdigest(),
                "argsFile": str(args_file), "resultFile": str(where / "result.json"), "logFile": str(where / "run.log")})
    if cap is not None:
        out["maxAgents"] = cap
    return out


def read_result(host_args):
    path = Path(host_args["resultFile"])
    assert path.is_file(), "the host wrote no result file %s" % path
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# --------------------------------------------------------------------------- shims and process helpers


def _script(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)
    return path


class NodeLog:
    """The recording `node`: one line `<pid> <argv>` per start of a script, and a copy of the workflow file it was given."""

    def __init__(self, root):
        self.log = root / "node-starts.log"
        self.snapshots = root / "node-snapshots"

    def starts(self):
        rows = []
        if self.log.exists():
            for line in self.log.read_text().splitlines():
                pid, _, argv = line.partition(" ")
                rows.append((int(pid), argv.split(" ")))
        return rows

    def pids(self):
        return [pid for pid, _ in self.starts()]

    def opened(self):
        """(pid, path of the JS file, the bytes Node was given) for every start."""
        out = []
        for pid, argv in self.starts():
            js = next((a for a in argv[1:] if a.endswith(".js")), None)
            snap = self.snapshots / ("%d.js" % pid)
            out.append((pid, js, snap.read_bytes() if snap.exists() else None))
        return out


def record_node(env, root):
    """Replace the `node` of the environment by a shim that records its starts, then runs the real Node (same pid)."""
    real = (env.bin / "node").resolve()
    assert real.is_file(), "no real Node on this machine"
    (env.bin / "node").unlink()
    node_log = NodeLog(root)
    node_log.snapshots.mkdir(parents=True, exist_ok=True)
    _script(env.bin / "node",
            '#!/bin/sh\n'
            'case "$1" in --version|-v) exec "%(real)s" "$@";; esac\n'
            'echo "$$ $*" >> "%(log)s"\n'
            'if [ -n "$2" ] && [ -f "$2" ]; then cp "$2" "%(snap)s/$$.js"; fi\n'
            'exec "%(real)s" "$@"\n' % {"real": real, "log": node_log.log, "snap": node_log.snapshots})
    return node_log


def group_members(pgid):
    """Pids of live processes (zombies excluded) whose process group is `pgid`."""
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text()
        except OSError:
            continue
        state, _ppid, pgrp = stat.rsplit(")", 1)[1].split()[:3]
        if pgrp == str(pgid) and state != "Z":
            found.append(int(entry.name))
    return found


def alive(pid):
    try:
        stat = Path("/proc/%d/stat" % pid).read_text()
    except OSError:
        return False
    return stat.rsplit(")", 1)[1].split()[0] != "Z"


def wait_until_gone(pids, seconds=10.0):
    """Wait until none of `pids` and none of their process groups is left. Returns what remains."""
    deadline = time.monotonic() + seconds
    left = []
    while True:
        left = sorted({m for pid in pids for m in group_members(pid)} | {pid for pid in pids if alive(pid)})
        if not left or time.monotonic() > deadline:
            return left
        time.sleep(0.1)


def git(root, *args):
    import subprocess
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    assert done.returncode == 0, "git %s failed: %s" % (" ".join(args), done.stderr)
    return done.stdout


def git_state(root):
    return {"head": git(root, "rev-parse", "HEAD"), "refs": git(root, "for-each-ref"),
            "worktrees": git(root, "worktree", "list", "--porcelain"), "status": git(root, "status", "--porcelain")}


# --------------------------------------------------------------------------- TC-49


def test_tc49_installed_and_opened_workflow_files_equal_the_plugin_source(tmp_path):
    env, spec = setup(tmp_path)
    node = record_node(env, tmp_path)
    sources = sorted(SOURCE_WORKFLOWS.glob("*.js"))
    assert sources, "no workflow in plugin/workflows"
    installed_dir = env.plugin_dir / "workflows"
    assert sorted(p.name for p in installed_dir.glob("*.js")) == [p.name for p in sources]
    for source in sources:
        assert (installed_dir / source.name).read_bytes() == source.read_bytes(), "%s differs from the source" % source.name

    host_script, host_args = prepare(env, spec, "spec-implement", plan_args(env, spec))
    run = R.run_host(env, host_script, host_args, R.scripted_agents(spec.root, env=env), cwd=spec.root, timeout=240)
    opened = node.opened()
    assert opened, "Node never started (run error: %r)" % (run.error,)
    for pid, js, content in opened:
        assert js is not None and Path(js).name == "spec-implement.js", "Node opened %r" % (js,)
        assert content == (SOURCE_WORKFLOWS / "spec-implement.js").read_bytes(), "the file Node opened is not the plugin source"
    assert hashlib.sha256(opened[0][2]).hexdigest() == host_args["scriptSha256"]


# --------------------------------------------------------------------------- TC-50


def _expected_order(run):
    seq = []
    for kind, value in run.events:
        if kind == "agent_start":
            seq.append(("agent", run.call(value).prompt))
        elif kind in ("phase", "log"):
            seq.append((kind, value))
    return seq


def _is_subsequence(wanted, seq):
    it = iter(seq)
    return all(any(item == got for got in it) for item in wanted)


def test_tc50_phases_agents_and_logs_arrive_with_their_names_and_order(tmp_path):
    env, spec = setup(tmp_path)
    host_script, base_args = prepare(env, spec, "spec-implement", plan_args(env, spec))
    host_args = host_args_for(base_args, WORKFLOWS / "phases.js", {}, tmp_path / "tc50")
    run = R.run_host(env, host_script, host_args, None, cwd=spec.root, timeout=90)
    assert run.ok, "the hosted run failed: %r" % (run.error,)

    wanted = [("phase", "Plan the work"), ("log", "planning started"),
              ("agent", "first prompt: read the plan"), ("agent", "second prompt: check the plan"),
              ("phase", "Build the work"), ("agent", "third prompt: build it"), ("log", "building finished")]
    seq = _expected_order(run)
    assert _is_subsequence(wanted, seq), "wrong order or text: wanted %r in %r" % (wanted, seq)
    assert run.phases == ["Plan the work", "Build the work"]
    assert [c.prompt for c in run.accepted] == [w[1] for w in wanted if w[0] == "agent"]
    assert [c.type_name for c in run.accepted] == ["ck-implementer", "ck-reviewer", "ck-fixer"]
    log_text = Path(host_args["logFile"]).read_text() if Path(host_args["logFile"]).exists() else ""
    for call, label in zip(run.accepted, ("alpha", "beta", "gamma")):
        assert label in (call.role or "") or label in log_text, "label %r reached neither agent() nor the run log" % label
    for text in ("Plan the work", "planning started", "Build the work", "building finished"):
        assert text in log_text, "%r is missing from the run log" % text
    assert [log_text.index(t) for t in ("Plan the work", "planning started", "Build the work", "building finished")] == sorted(
        log_text.index(t) for t in ("Plan the work", "planning started", "Build the work", "building finished"))
    result = read_result(host_args)
    assert result["status"] == "complete"
    assert set(result["result"]) == {"a", "b", "c"}


# --------------------------------------------------------------------------- TC-51


def _fan_out(env, spec, base_args, tmp_path, name, cap):
    host_script = base_args["_script"]
    host_args = host_args_for(base_args["args"], WORKFLOWS / "fan-out.js", {"items": list(range(10))}, tmp_path / name, cap=cap)

    def agents(call):
        i = int(call.prompt.split()[1])

        async def work():
            await asyncio.sleep(0.4)
            return {"i": i}
        return work()

    run = R.run_host(env, host_script, host_args, agents, cwd=spec.root, timeout=90)
    return run, host_args


def test_tc51_ten_parallel_agents_peak_at_four_by_default_and_at_two_with_a_cap(tmp_path):
    env, spec = setup(tmp_path)
    host_script, args = prepare(env, spec, "spec-implement", plan_args(env, spec))
    base = {"_script": host_script, "args": args}
    assert args.get("maxAgents") == 4, "prepare's default cap is %r" % (args.get("maxAgents"),)

    for name, cap, expected in (("default", None, 4), ("cap2", 2, 2)):
        run, host_args = _fan_out(env, spec, base, tmp_path, name, cap)
        assert run.ok, "%s: the hosted run failed: %r" % (name, run.error)
        accepted = run.accepted
        assert len(accepted) == 10 and all(c.finished and c.ok for c in accepted), "%s: every agent must finish" % name
        assert run.max_concurrency() == expected, "%s: peak %d, wanted %d" % (name, run.max_concurrency(), expected)
        out = read_result(host_args)["result"]["out"]
        assert [r["i"] for r in out] == list(range(10))
        assert all(r["ok"] and r["value"] == {"i": r["i"]} for r in out)


# --------------------------------------------------------------------------- TC-54


def _lean_path(env, tmp_path):
    """A PATH with the shims of `env`, git, sh and a few tools, and no Node."""
    lean = tmp_path / "lean-bin"
    lean.mkdir()
    for tool in ("git", "sh", "env", "cat", "cp", "sleep", "dirname", "uname", "mkdir", "rm"):
        found = shutil.which(tool)
        if found:
            (lean / tool).symlink_to(found)
    return os.pathsep.join([str(env.bin), str(lean)])


def _refused(env, spec, extra_env, needle_args):
    before = git_state(spec.root)
    done = env.ck(*H.CMD_PREPARE, "spec-implement", "--args", "-", "--json", cwd=spec.root,
                  input=json.dumps(plan_args(env, spec)), env=extra_env)
    text = done.stdout + done.stderr
    assert done.returncode != 0, "prepare accepted the setup: %s" % text
    for needle in needle_args:
        assert needle in text, "%r is missing from the refusal: %s" % (needle, text)
    assert git_state(spec.root) == before, "HEAD, refs, worktrees or status changed"
    assert not (spec.root / ".ck" / "antigravity").exists(), "prepare wrote files before it refused"


def test_tc54_no_node_is_refused_and_leaves_git_unchanged(tmp_path):
    env, spec = setup(tmp_path)
    (env.bin / "node").unlink()
    _refused(env, spec, {"PATH": _lean_path(env, tmp_path)}, ("Node", "20"))


def test_tc54_a_node_below_the_minimum_version_is_refused_and_leaves_git_unchanged(tmp_path):
    env, spec = setup(tmp_path)
    (env.bin / "node").unlink()
    _script(env.bin / "node", '#!/bin/sh\ncase "$1" in --version|-v) echo v18.19.1;; *) echo "old node must not run" >&2; exit 3;; esac\n')
    _refused(env, spec, {}, ("Node", "20"))


# --------------------------------------------------------------------------- TC-55


def test_tc55_a_workflow_that_throws_ends_as_failed_with_the_error_and_no_process_is_left(tmp_path):
    env, spec = setup(tmp_path)
    node = record_node(env, tmp_path)
    host_script, base_args = prepare(env, spec, "spec-implement", plan_args(env, spec))
    host_args = host_args_for(base_args, WORKFLOWS / "throws.js", {}, tmp_path / "throws")
    run = R.run_host(env, host_script, host_args, None, cwd=spec.root, timeout=90)
    assert run.error is not None, "the host did not raise"
    result = read_result(host_args)
    assert result["status"] == "failed"
    assert "tc55-boom" in json.dumps(result), "the error is missing from the result: %r" % result
    assert node.pids(), "Node never started"
    assert wait_until_gone(node.pids()) == []


def test_tc55_a_killed_node_process_ends_as_failed_and_no_process_is_left(tmp_path):
    env, spec = setup(tmp_path)
    node = record_node(env, tmp_path)
    host_script, base_args = prepare(env, spec, "spec-implement", plan_args(env, spec))
    host_args = host_args_for(base_args, WORKFLOWS / "waits-for-agent.js", {}, tmp_path / "killed")

    async def agents(call):
        os.kill(node.pids()[0], signal.SIGKILL)       # Node dies while the agent call is open
        await asyncio.sleep(60)

    run = R.run_host(env, host_script, host_args, agents, cwd=spec.root, timeout=60)
    assert run.error is not None, "the host did not raise"
    result = read_result(host_args)
    assert result["status"] == "failed"
    assert result.get("reason"), "a failed result must give a reason: %r" % result
    assert wait_until_gone(node.pids()) == []


def test_tc55_a_host_cancelled_during_a_ck_step_ends_as_failed_and_leaves_no_process(tmp_path):
    env, spec = setup(tmp_path)
    node = record_node(env, tmp_path)
    pids = tmp_path / "slow-step.pids"
    slow = _script(tmp_path / "slow-ck",
                   '#!/bin/sh\ncase "$1" in slow-step) echo $$ >> "%s"; exec sleep 300;; esac\nexec "%s" "$@"\n' % (pids, env.bin / "ck"))
    env.env["CK_BIN"] = str(slow)
    host_script, base_args = prepare(env, spec, "spec-implement", plan_args(env, spec))
    host_args = host_args_for(dict(base_args, ck=str(slow)), WORKFLOWS / "slow-ck-step.js", {}, tmp_path / "cancel")
    run = R.run_host(env, host_script, host_args, None, cwd=spec.root, timeout=6)      # cancelled while the ck step runs
    assert run.error is not None, "the host was cancelled but did not raise"
    assert pids.exists(), "the ck step never started (run error: %r)" % (run.error,)
    result = read_result(host_args)
    assert result["status"] == "failed"
    step = [int(p) for p in pids.read_text().split()]
    assert wait_until_gone(node.pids() + step) == []


# --------------------------------------------------------------------------- whole hosted spec runs (Task 47)
#
# The real `plugin/workflows/spec-implement.js`, hosted by the real generated host, on a real git repository. The agents are
# the scripted agents of `tests/agy_runtime.py`; they work in the task worktrees of the run. Every claim is read from the
# result file and compared with git.

ROLE_TYPES = {"implementer": "ck-implementer", "test_writer": "ck-test-writer", "reviewer": "ck-reviewer",
              "auditor": "ck-auditor", "fixer": "ck-fixer"}
SOURCE_AGENTS = H.REPO / "plugin" / "agents"


def agent_roles(env, *, escalate=()):
    """`roles` of `ck agents --json`, as the launch block passes them (`agents`), with the cross-test check off, so that
    the audit of the impl task is due, and an escalation ladder for the implementer when `escalate` is given."""
    done = env.ck("agents", "--json")
    roles = json.loads(done.stdout)["roles"] if done.returncode == 0 and done.stdout.strip().startswith("{") else {}
    roles = json.loads(json.dumps(roles))
    roles.setdefault("reviewer", {}).update({"enabled": True, "cross_test": False})
    if escalate:
        roles.setdefault("implementer", {})["escalate"] = list(escalate)
    return roles


def track_spec(ms):
    """A repository whose spec `mini` has a test-track Task 1 (new file tests/test_extra2.py), an impl Task 2 that Task 1
    verifies, and an independent impl Task 3."""
    from unattended_helpers import commit_all

    root = ms.root
    tasks = root / "specs" / "mini" / "tasks.md"
    blocks = [
        "### Task 1: Extra tests\n**Status:** Not Started\n**Track:** test\n**Requirements:** 1.1\n"
        "**Description:** Add a test for module 2.\n**Files:**\n- `tests/test_extra2.py` - test\n"
        "**Verify:** `python -m pytest -q tests/test_extra2.py`\n**Verifies:** Task 2\n**Dependencies:** None\n\n---\n\n",
        "### Task 2: Module 2\n**Status:** Not Started\n**Track:** impl\n**Requirements:** 2.1\n"
        "**Description:** Add `value()` returning 2.\n**Files:**\n- `src/mini/m2.py` - value()\n"
        "**Verify:** `python -m pytest -q tests/test_m2.py`\n**Verified by:** Task 1\n**Dependencies:** Task 1\n\n---\n\n",
        "### Task 3: Module 3\n**Status:** Not Started\n**Track:** impl\n**Requirements:** 3.1\n"
        "**Description:** Add `value()` returning 3.\n**Files:**\n- `src/mini/m3.py` - value()\n"
        "**Verify:** `python -m pytest -q tests/test_m3.py`\n**Dependencies:** None\n\n---\n\n"]
    tasks.write_text("# Implementation Tasks: Mini\n\n**Status:** Not Started\n\n## Task Breakdown\n\n" + "".join(blocks))
    (root / "tests" / "test_m1.py").unlink()
    commit_all(root, "track spec")
    return ms


def hosted_spec_run(tmp_path, env, spec, agents, *, extra=None, escalate=(), name="run", timeout=300):
    """Prepare and run the real `spec-implement` over `spec`. Returns (HostRun, host args, result of the workflow)."""
    wf_args = plan_args(env, spec)
    wf_args.update({"agents": agent_roles(env, escalate=escalate), "auditorAgent": "ck-auditor", "arbiterAgent": "ck-arbiter"})
    wf_args.update(extra or {})
    host_script, base_args = prepare(env, spec, "spec-implement", wf_args)
    host_args = host_args_for(base_args, SOURCE_WORKFLOWS / "spec-implement.js", wf_args, tmp_path / name)
    run = R.run_host(env, host_script, host_args, agents, cwd=spec.root, timeout=timeout)
    return run, host_args


def workflow_result(host_args):
    out = read_result(host_args)
    assert out.get("status") == "complete", "the hosted run did not complete: %r" % (out,)
    return out["result"]


def ids(items):
    """Task numbers (as strings) of a list that holds numbers, strings or records with a `task`."""
    found = set()
    for item in items or []:
        if isinstance(item, dict):
            item = item.get("task", item.get("id"))
        found.add(str(item))
    return found


def main_tree(root, into="main"):
    return set(git(root, "ls-tree", "-r", "--name-only", into).split())


def main_subjects(root, into="main"):
    return git(root, "log", "--format=%s", into).splitlines()


def landed(root, n, into="main"):
    """Task `n` is on the target according to git: its module is in the tree and a commit of its agent is in the history."""
    return "src/mini/m%d.py" % n in main_tree(root, into) and any(s.startswith("task %d:" % n) for s in main_subjects(root, into))


def started_types(run):
    return [c.type_name for c in run.accepted]


def body_of(path):
    text = Path(path).read_text()
    m = re.match(r"---\n.*?\n---\n(.*)\Z", text, re.S)
    return (m.group(1) if m else text).strip()


def distinctive_lines(path):
    """Up to eight of the longest prose lines of the body of `path` (the lines least likely to be boilerplate)."""
    lines = [l.strip() for l in body_of(path).splitlines() if len(l.strip()) >= 40 and not l.lstrip().startswith(("#", "```"))]
    return sorted(set(lines), key=len, reverse=True)[:8]


# --------------------------------------------------------------------------- TC-21


def test_tc21_every_role_starts_with_its_installed_agent_whose_body_holds_the_source_instructions(tmp_path):
    env, spec = setup(tmp_path, 3)
    ms = track_spec(spec)
    run, host_args = hosted_spec_run(tmp_path, env, ms, R.scripted_agents(ms.root, env=env))
    assert run.calls, "the hosted run made no agent() call (error: %r)" % (run.error,)
    types = set(started_types(run))
    for role in ("implementer", "test_writer", "reviewer", "auditor"):
        assert ROLE_TYPES[role] in types, "no %s started with %s; the agents that started: %r" % (role, ROLE_TYPES[role], sorted(map(str, types)))
    own = {t for t in types if t and t.startswith("ck-")}
    assert own <= set(ROLE_TYPES.values()) | {"ck-runner", "ck-resolver", "ck-arbiter"}, "an unknown agent type started: %r" % sorted(own)
    for role in ("implementer", "test_writer", "reviewer", "auditor"):
        name = ROLE_TYPES[role]
        installed = env.plugin_dir / "agents" / ("%s.md" % name)
        source = SOURCE_AGENTS / ("%s.md" % role.replace("_", "-"))
        assert installed.is_file(), "no installed %s" % installed
        wanted = distinctive_lines(source)
        assert wanted, "%s has no distinctive line" % source.name
        missing = [w for w in wanted if w not in body_of(installed)]
        assert not missing, "%s does not hold these lines of %s: %r" % (installed.name, source.name, missing[:3])
    result = workflow_result(host_args)
    assert "1" in ids(result["merged"]), "Task 1 did not merge: %r" % (result["merged"],)


def test_tc21_the_fixer_starts_with_its_installed_agent_whose_body_holds_the_source_instructions(tmp_path):
    env, spec = setup(tmp_path, 3)
    # Task 3 lands and turns the target red: a committed test that fails once `src/mini/m3.py` exists.
    from unattended_helpers import commit_all
    (spec.root / "tests" / "test_target_stays_green.py").write_text(
        "import pathlib\n\n\ndef test_no_m3():\n    assert not (pathlib.Path(__file__).parent.parent / 'src' / 'mini' / 'm3.py').exists()\n")
    tasks = spec.root / "specs" / "mini" / "tasks.md"
    tasks.write_text(tasks.read_text().replace("python -m pytest -q tests/test_m3.py",
                                               "python -m pytest -q tests/test_m3.py tests/test_target_stays_green.py", 1)
                     .replace("python -m pytest -q tests/test_m1.py", "python -m pytest -q tests/test_m1.py tests/test_target_stays_green.py", 1))
    commit_all(spec.root, "a test that goes red when module 3 exists")
    run, _ = hosted_spec_run(tmp_path, env, spec, R.scripted_agents(spec.root, env=env))
    assert "ck-fixer" in started_types(run), "no fixer started; the agents that started: %r" % sorted(map(str, set(started_types(run))))
    installed = env.plugin_dir / "agents" / "ck-fixer.md"
    wanted = distinctive_lines(SOURCE_AGENTS / "fixer.md")
    missing = [w for w in wanted if w not in body_of(installed)]
    assert wanted and not missing, "ck-fixer.md does not hold these lines of the source fixer: %r" % missing[:3]


def test_tc21_after_escalation_the_implementer_still_starts_as_ck_implementer(tmp_path):
    env, spec = setup(tmp_path, 2)
    agents = R.scripted_agents(spec.root, {"1": R.fail_first(2)}, env=env)
    run, host_args = hosted_spec_run(tmp_path, env, spec, agents, escalate=("opus",), extra={"maxRetries": 1})
    mine = [e for e in agents.events if e["action"] == "start" and str(e["task"]) == "1" and e["type"] in ROLE_TYPES.values()]
    assert [e["type"] for e in mine][:3] == ["ck-implementer"] * 3, "attempts of Task 1: %r" % [e["type"] for e in mine]
    result = workflow_result(host_args)
    assert [e for e in result["escalated"] if str(e["task"]) == "1"], "Task 1 never escalated: %r" % (result.get("escalated"),)
    assert "1" in ids(result["merged"])
    assert landed(spec.root, 1)


# --------------------------------------------------------------------------- TC-24


def test_tc24_without_the_reviewer_agent_the_review_fails_naming_it_and_nothing_starts_as_another_type(tmp_path):
    env, spec = setup(tmp_path, 2)
    reviewer = env.plugin_dir / "agents" / "ck-reviewer.md"
    assert reviewer.is_file(), "the install has no ck-reviewer.md"
    reviewer.unlink()
    assert "ck-reviewer" not in [a["name"] for a in json.loads(env.agy("agents", "--json").stdout or "[]")]
    run, host_args = hosted_spec_run(tmp_path, env, spec, R.scripted_agents(spec.root, env=env))
    assert run.calls, "the hosted run made no agent() call (error: %r)" % (run.error,)
    assert not [c for c in run.accepted if c.type_name == "ck-reviewer"], "a reviewer started without its agent"
    for call in run.accepted:
        assert not (call.prompt.startswith("Review Task") or call.prompt.startswith("Review ")), \
            "a review started as %r: %s" % (call.type_name, call.prompt[:80])
    implementers = [c for c in run.accepted if c.type_name == "ck-implementer"]
    assert implementers, "no implementer ran, so no review was due: %r" % [c.type_name for c in run.calls]
    reviews = [c for c in run.calls if c.type_name == "ck-reviewer"]
    assert all(c.rejected for c in reviews), "a reviewer call was accepted without its agent"
    # A failure must be reported: by the host (run.error, AgentMissing from resolve_call) or as a failed step of
    # the workflow. The result's `agents` summary always holds the word "reviewer", so it is never searched.
    host_reports = run.error is not None and "reviewer" in str(run.error).lower()
    result_path = Path(host_args["resultFile"])
    out = json.loads(result_path.read_text()) if result_path.is_file() else {}
    result = out.get("result") if isinstance(out, dict) and isinstance(out.get("result"), dict) else {}
    worked = {R._task_of(c) and str(R._task_of(c)) for c in implementers}
    failed = [f for f in result.get("failed") or []
              if isinstance(f, dict) and str(f.get("task", f.get("id"))) in worked]
    merged = ids(result.get("merged"))
    workflow_reports = any("reviewer" in str(f.get("reason", "")).lower() and str(f.get("task", f.get("id"))) not in merged
                           for f in failed)
    assert host_reports or workflow_reports, \
        "no failure naming the reviewer role was reported: error=%r failed=%r merged=%r" % (run.error, result.get("failed"), sorted(merged))


# --------------------------------------------------------------------------- TC-52


class FirstAttemptGoesWrong:
    """Wraps the scripted agents: the first implementer call goes wrong in the way `kind` says, all later calls are normal."""

    def __init__(self, inner, kind):
        self.inner, self.kind, self.done, self.task = inner, kind, False, None

    async def __call__(self, call):
        if call.type_name == "ck-implementer" and not self.done:
            self.done, self.task = True, R._task_of(call)
            if self.kind == "empty":
                return ""                                                  # SUCCESS with an empty result
            if self.kind == "bad_schema":
                return R.wrong_for(call.schema)
            if self.kind == "error":
                raise R.AgentError("scripted error on the first attempt")
            return {"ok": False, "text": "I can't help with that request.", "error": "refused"}   # what R.refused() answers
        return await self.inner(call)


@pytest.mark.parametrize("kind", ["empty", "bad_schema", "error", "refused"])
def test_tc52_a_bad_first_attempt_counts_as_failed_and_the_retry_lands(tmp_path, kind):
    env, spec = setup(tmp_path, 2)
    agents = FirstAttemptGoesWrong(R.scripted_agents(spec.root, env=env), kind)
    run, host_args = hosted_spec_run(tmp_path, env, spec, agents)
    assert agents.done, "no implementer started (error: %r)" % (run.error,)
    first = str(agents.task)
    mine = [c for c in run.accepted if c.type_name == "ck-implementer" and R._task_of(c) == first]
    assert len(mine) >= 2, "the workflow did not retry the task after a %s attempt: %r" % (kind, [c.n for c in mine])
    result = workflow_result(host_args)
    assert first in ids(result["merged"]), "Task %s did not merge: %r" % (first, result["merged"])
    assert first not in ids(result["failed"])
    assert landed(spec.root, int(first)), "git has no commit of the retry of Task %s" % first
    entry = [t for t in result["tasks"] if str(t["task"]) == first]
    assert entry and entry[0]["attempts"] >= 2, entry


# --------------------------------------------------------------------------- TC-53


def test_tc53_merged_failed_and_blocked_tasks_and_the_target_gate_match_git(tmp_path):
    env, spec = setup(tmp_path, 3)
    # Task 2 depends on nothing and always fails; Task 3 depends on Task 2; Task 1 merges.
    tasks = spec.root / "specs" / "mini" / "tasks.md"
    text = tasks.read_text()
    block3 = text[text.index("### Task 3"):]
    tasks.write_text(text.replace(block3, block3.replace("**Dependencies:** None", "**Dependencies:** Task 2 (needs its module)", 1)))
    from unattended_helpers import commit_all
    commit_all(spec.root, "task 3 depends on task 2")
    agents = R.scripted_agents(spec.root, {"2": R.refused()}, env=env)
    run, host_args = hosted_spec_run(tmp_path, env, spec, agents)
    result = workflow_result(host_args)
    assert ids(result["merged"]) == {"1"}, result["merged"]
    assert ids(result["failed"]) == {"2"}, result["failed"]
    assert ids(result["blocked"]) == {"3"}, result["blocked"]
    # git agrees
    assert landed(spec.root, 1)
    assert not landed(spec.root, 2) and "src/mini/m2.py" not in main_tree(spec.root)
    assert not landed(spec.root, 3) and "src/mini/m3.py" not in main_tree(spec.root)
    assert not [e for e in agents.events if str(e["task"]) == "3" and e["action"] == "start" and e["type"] == "ck-implementer"], \
        "the blocked Task 3 was started"
    # `ck worktree report` and the task branches agree on merged / failed / blocked
    report = json.loads(env.ck("worktree", "report", "mini", "--into", "main", "--json", cwd=spec.root).stdout)
    assert ids(report["merged"]) == ids(result["merged"]), report
    assert ids(report["failed"]) == ids(result["failed"]), report
    assert ids(report["blocked"]) == ids(result["blocked"]), report
    assert git(spec.root, "rev-parse", "--abbrev-ref", "HEAD").strip() == "main"
    # the target's own gate: green, as the result says
    green = env.ck("gate", "mini", cwd=spec.root)
    assert green.returncode == 0, "ck gate on the target is red: %s%s" % (green.stdout[-400:], green.stderr[-400:])
    assert result["targetGreen"] is True, "the result says the target is red although git's gate is green"


def test_tc53_a_red_target_is_reported_red_as_git_s_gate_says(tmp_path):
    env, spec = setup(tmp_path, 3)
    from unattended_helpers import commit_all
    (spec.root / "tests" / "test_target_stays_green.py").write_text(
        "import pathlib\n\n\ndef test_no_m3():\n    assert not (pathlib.Path(__file__).parent.parent / 'src' / 'mini' / 'm3.py').exists()\n")
    commit_all(spec.root, "a test that goes red when module 3 exists")
    run, host_args = hosted_spec_run(tmp_path, env, spec, R.scripted_agents(spec.root, env=env))
    result = workflow_result(host_args)
    assert landed(spec.root, 3), "Task 3 did not land, so the target cannot be red: %r" % (result["merged"],)
    red = env.ck("gate", "mini", cwd=spec.root)
    assert red.returncode != 0, "the target's own gate is green, the test needs a red target: %s" % red.stdout[-300:]
    assert result["targetGreen"] is False, "git's gate is red but the result says the target is green"
