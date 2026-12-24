"""Whole specs through `ck run --harness antigravity` on the stand-in `agy` (spec antigravity-compatibility, Task 51).

TC-58 (9.1): a 2-task spec runs to the end, exits 0 without reading stdin, both tasks are merged, and the target gate is
green. TC-59 (9.1): `--command create` and `--command review` host the matching workflow and end with its result.
TC-100 (NFR-5): install, doctor and a 2-task run succeed under `no_network` with no real `agy` on PATH and an empty network
log; the live script and `ck antigravity live-check` refuse to start without their guards.

Real boundaries: the real `ck` as a subprocess, the stand-in `agy` of `tests/agy_helpers.py` (it hosts the generated
workflow with scripted agents), the real `spec-implement` / `spec-create` workflows, real Node and real git. Merges are
read with plain git, and the gate is a separate `ck gate` call. Nothing of `claude_kiro` is imported or mocked. Later
tasks add the move-between-harnesses cases (TC-17, TC-18, TC-19, TC-104) to this file.

Task 52 adds those four. They start from the stand-in's `-p` (`agy -p "/spec-implement mini 1"`), not from `ck run`, so
the launch blocks of the installed skills are what runs: TC-18 and TC-19 read the records of the stand-in and the files
the host leaves in `.ck/antigravity/runs`. TC-17 and TC-104 need agents that the stand-in's `-p` does not script (authors
that write the spec files, three tasks in one launch), so they run the installed launch block with its own `sh` and host
the script it prepared with `agy_runtime.run_host`, the same runtime the stand-in uses. Nothing of `claude_kiro` is
imported or mocked.

Task 62 adds the documented direct command (TC-77, TC-78). The command text is read from the README at test time, its
`<spec>` filled in, and run with `bash -c` against the stand-in. TC-77 compares the hosted workflow file and its prepared
arguments with those of `ck run`; TC-78 fires real guard hooks for the main agent and a subagent in the mode the command
sets (`CK_RUN_HEADLESS=1`).
"""

import json
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import List

import pytest

import agy_helpers as H
import agy_runtime as R

TIMEOUT = 900
LIVE_SCRIPT = H.REPO / "tests" / "live" / "agy_checks.py"


# --------------------------------------------------------------------------- a throwaway world


def _git(root: Path, env: "H.AgyEnv", *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], env=dict(env.env), capture_output=True, text=True)


def _world(tmp_path: Path, tasks: int = 2, scenario=None):
    env = H.agy_env(tmp_path, scenario)
    installed = env.ck(*H.CMD_INSTALL)
    assert installed.returncode == 0, "install must work before a run:\n%s%s" % (installed.stdout, installed.stderr)
    return env, H.mini_spec(tmp_path, tasks)


def _started(env: "H.AgyEnv") -> List[list]:
    return [c["argv"] for c in env.invocations() if "-p" in c["argv"] or "--print" in c["argv"]]


def _run_without_stdin(env: "H.AgyEnv", argv: List[str], cwd: Path) -> subprocess.CompletedProcess:
    """Start `argv` with a stdin that is open and never written to: a run that reads it waits until the timeout."""
    proc = subprocess.Popen(argv, cwd=str(cwd), env=dict(env.env), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    try:
        out, err = _wait(proc)
    finally:
        if proc.poll() is None:
            proc.kill()
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


def _wait(proc: subprocess.Popen):
    # communicate() would close stdin and so hide a read; wait for the exit first, with stdin still open.
    import threading

    chunks = {"out": [], "err": []}

    def drain(stream, key):
        chunks[key].append(stream.read())

    threads = [threading.Thread(target=drain, args=(proc.stdout, "out"), daemon=True),
               threading.Thread(target=drain, args=(proc.stderr, "err"), daemon=True)]
    for t in threads:
        t.start()
    try:
        proc.wait(timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        for t in threads:
            t.join(5)
        pytest.fail("the run did not end while its stdin stayed open and empty: it waits for input")
    for t in threads:
        t.join(30)
    return "".join(chunks["out"]), "".join(chunks["err"])


def _runs(root: Path) -> List[dict]:
    folder = root / ".ck" / "antigravity" / "runs"
    files = sorted(folder.glob("*.result.json"), key=lambda p: p.stat().st_mtime) if folder.is_dir() else []
    return [json.loads(p.read_text()) for p in files]


def _merged_modules(env: "H.AgyEnv", ms: "H.MiniSpec", target: str) -> set:
    return {n for n in ms.numbers if _git(ms.root, env, "cat-file", "-e", "%s:src/mini/m%d.py" % (target, n)).returncode == 0}


def _target_dir(env: "H.AgyEnv", ms: "H.MiniSpec") -> Path:
    done = env.ck("worktree", "integration", ms.spec, "--json", cwd=ms.root)
    assert done.returncode == 0, "ck worktree integration failed: %s%s" % (done.stdout, done.stderr)
    data = json.loads(done.stdout[done.stdout.index("{"):])
    return (ms.root / data["path"]).resolve()


# --------------------------------------------------------------------------- TC-58


def test_tc58_two_task_spec_runs_to_the_end_merges_both_and_the_target_gate_is_green(tmp_path):
    env, ms = _world(tmp_path, 2)
    done = _run_without_stdin(env, [str(env.bin / "ck"), "run", ms.spec, *H.CMD_RUN_HARNESS], ms.root)
    out = done.stdout + done.stderr
    assert done.returncode == 0, "the run must exit 0:\n" + out
    assert "Traceback" not in out, out
    target = "integrate/%s" % ms.spec
    assert _git(ms.root, env, "rev-parse", "-q", "--verify", target).returncode == 0, "no target branch %s:\n%s" % (target, out)
    assert _merged_modules(env, ms, target) == set(ms.numbers), "git shows other merges than both tasks: %s" % out
    for n in ms.numbers:
        log = _git(ms.root, env, "log", target, "--no-merges", "--format=%H", "--", "src/mini/m%d.py" % n).stdout.split()
        assert log, "no commit of task %d on %s" % (n, target)
    tasks_md = _git(ms.root, env, "show", "%s:specs/%s/tasks.md" % (target, ms.spec)).stdout
    assert tasks_md.count("**Status:** Done") >= len(ms.numbers), "tasks.md on the target does not mark both tasks Done:\n" + tasks_md
    runs = _runs(ms.root)
    assert runs, "the run left no result file in .ck/antigravity/runs:\n" + out
    assert runs[-1]["status"] == "complete" and runs[-1]["spec"] == ms.spec, runs[-1]
    # A separate `ck gate` call on the target checkout, not the run's own report.
    gate = env.ck("gate", ms.spec, cwd=_target_dir(env, ms), timeout=TIMEOUT)
    assert gate.returncode == 0, "the target gate is not green:\n%s%s" % (gate.stdout, gate.stderr)
    assert len(_started(env)) >= 1, "the stand-in agy was never started"


# --------------------------------------------------------------------------- TC-59


def test_tc59_command_create_hosts_the_create_workflow_and_ends_with_its_result(tmp_path):
    from unattended_helpers import commit_all, init_repo

    env = H.agy_env(tmp_path)
    assert env.ck(*H.CMD_INSTALL).returncode == 0
    root = init_repo(tmp_path / "create-repo")
    plan = root / "specs" / "feat" / "PLAN.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("# Plan: Feat\n\n## Decisions\n- A module `feat.py` has `value()` returning 1.\n"
                    "- One impl task and one test task.\n")
    commit_all(root, "plan")
    done = _run_without_stdin(env, [str(env.bin / "ck"), "run", "feat", *H.CMD_RUN_HARNESS, "--command", "create"], root)
    out = done.stdout + done.stderr
    assert "Traceback" not in out, out
    prompts = [c["argv"][c["argv"].index("-p") + 1] for c in env.invocations() if "-p" in c["argv"]]
    assert any(p.startswith("/spec-create") and "feat" in p for p in prompts), "create did not start /spec-create: %r" % prompts
    launches = [r for r in env.records("launch") if r.get("block") == "create"]
    assert launches, "the create launch block was not run: %s" % env.records()
    hosted = env.records("host")
    assert hosted and all(Path(r["script"]).name == "ck_workflow.py" for r in hosted), "the workflow was not hosted: %r" % hosted
    assert all("prepare" in r["script"] and "spec-create" in r["script"] for r in launches), "the create launch did not prepare spec-create: %r" % launches
    runs = _runs(root)
    assert runs, "the run ended without its result file:\n" + out
    result = runs[-1]
    assert result["workflow"] == "spec-create" and result["spec"] == "feat", result
    assert result["status"] in ("complete", "failed"), result
    assert (done.returncode == 0) == (result["status"] == "complete"), "exit %d does not follow status %s:\n%s" % (
        done.returncode, result["status"], out)


def test_tc59_command_review_hosts_the_review_workflow_and_ends_with_its_result(tmp_path):
    env, ms = _world(tmp_path, 2)
    done = _run_without_stdin(env, [str(env.bin / "ck"), "run", ms.spec, *H.CMD_RUN_HARNESS, "--command", "review"], ms.root)
    out = done.stdout + done.stderr
    assert "Traceback" not in out, out
    prompts = [c["argv"][c["argv"].index("-p") + 1] for c in env.invocations() if "-p" in c["argv"]]
    assert any(p.startswith("/spec-review") and ms.spec in p for p in prompts), "review did not start /spec-review: %r" % prompts
    launches = [r for r in env.records("launch") if r.get("block") == "review"]
    assert launches, "the review launch block was not run: %s" % env.records()
    hosted = env.records("host")
    assert hosted, "no workflow was hosted:\n" + out
    assert all("prepare" in r["script"] and "spec-create" in r["script"] for r in launches), "the review launch did not prepare spec-create: %r" % launches
    runs = _runs(ms.root)
    assert runs, "the run ended without its result file:\n" + out
    result = runs[-1]
    assert result["spec"] == ms.spec and result["workflow"] == "spec-create", result
    assert result["status"] in ("complete", "failed"), result
    assert (done.returncode == 0) == (result["status"] == "complete"), "exit %d does not follow status %s:\n%s" % (
        done.returncode, result["status"], out)
    assert _merged_modules(env, ms, "HEAD") == set(), "a review changed task modules in the main checkout"


# --------------------------------------------------------------------------- TC-100


def test_tc100_install_doctor_and_a_two_task_run_succeed_without_network_or_a_real_agy(tmp_path, no_network):
    env = H.agy_env(tmp_path)
    found = subprocess.run(["sh", "-c", "command -v agy"], env=dict(env.env), capture_output=True, text=True).stdout.strip()
    assert found == str(env.agy_bin), "the agy on PATH is not the stand-in: %r" % found
    installed = env.ck(*H.CMD_INSTALL)
    assert installed.returncode == 0, installed.stdout + installed.stderr
    ms = H.mini_spec(tmp_path, 2)
    doctor = env.ck(*H.CMD_DOCTOR, cwd=ms.root)
    assert doctor.returncode == 0, "doctor failed:\n" + doctor.stdout + doctor.stderr
    done = _run_without_stdin(env, [str(env.bin / "ck"), "run", ms.spec, *H.CMD_RUN_HARNESS], ms.root)
    assert done.returncode == 0, "the run failed under no_network:\n" + done.stdout + done.stderr
    assert _merged_modules(env, ms, "integrate/%s" % ms.spec) == set(ms.numbers)
    assert not no_network.exists() or no_network.read_text() == "", "a connection was attempted:\n" + no_network.read_text()


def test_tc100_the_live_script_refuses_to_start_without_ck_agy_live(tmp_path):
    env = H.agy_env(tmp_path)
    env.env.pop(H.ENV_LIVE, None)
    for check in ("commands", "direct"):
        done = env.run([sys.executable, str(LIVE_SCRIPT), check, H.FLAGS["yes_spend"]], cwd=tmp_path)
        assert done.returncode == 2, "%s did not refuse (exit %d):\n%s%s" % (check, done.returncode, done.stdout, done.stderr)
        assert H.ENV_LIVE in done.stdout + done.stderr, done.stdout + done.stderr
    assert _started(env) == [], "the live script started an agent"


@pytest.mark.parametrize("name", ["long-run", "sandbox", "roles", "guard", "hooks", "create", "final"])
def test_tc100_live_check_without_yes_spend_exits_2_and_starts_no_agent(tmp_path, name):
    env = H.agy_env(tmp_path)
    ms = H.mini_spec(tmp_path, 2)
    done = env.ck(*H.CMD_LIVE_CHECK, name, cwd=ms.root)
    assert done.returncode == 2, "live-check %s without --yes-spend exited %d:\n%s%s" % (name, done.returncode, done.stdout, done.stderr)
    assert H.FLAGS["yes_spend"] in done.stdout + done.stderr, done.stdout + done.stderr
    assert _started(env) == [], "a refused live check started an agent: %r" % _started(env)
    assert env.agent_calls() == []


# --------------------------------------------------------------------------- moving a spec between the two tools (Task 52)

BLOCK_RE = re.compile(r"<!-- ck-launch: ([a-z-]+) -->\n```sh\n(.*?)\n```", re.S)
PLACEHOLDER_RE = re.compile(r'"<([A-Za-z][A-Za-z0-9]*)>"')
ROLE_WORDS = re.compile(r"\b(auditor|implementer|test[_-]writer|reviewer|fixer|arbiter|resolver|runner|verifier)\b")


def _skill_with_block(env: "H.AgyEnv", block: str):
    """(text, {block name: body}) of the one installed skill that has the launch block `block`."""
    found = []
    for md in sorted(env.plugin_dir.glob("skills/*/SKILL.md")):
        text = md.read_text()
        blocks = dict(BLOCK_RE.findall(text))
        if block in blocks:
            found.append((text, blocks))
    assert len(found) == 1, "%d installed skills have a launch block %s (plugin %s)" % (len(found), block, env.plugin_dir)
    return found[0]


def _fill(body: str, values: dict) -> str:
    def one(m):
        assert m.group(1) in values, "the launch block has a placeholder <%s> that this test does not fill" % m.group(1)
        return json.dumps(values[m.group(1)])

    return PLACEHOLDER_RE.sub(one, body)


def _heredoc(body: str):
    m = re.match(r"(.*?) <<'EOF'\n(.*)\nEOF$", body, re.S)
    assert m, "the launch block is not a command with a heredoc:\n" + body
    return m.group(1), m.group(2)


def _prepared(done: subprocess.CompletedProcess) -> dict:
    assert done.returncode == 0, "the launch block's prepare failed (%d):\n%s%s" % (done.returncode, done.stdout, done.stderr)
    return json.loads(done.stdout[done.stdout.index("{"):])


def _group_list(result_file: dict) -> List[dict]:
    result = result_file.get("result") if isinstance(result_file.get("result"), dict) else result_file
    assert isinstance(result.get("groups"), list), "the result file holds no groups: %r" % (result_file,)
    return result["groups"]


def _logged_roles(root: Path, result: dict) -> List[str]:
    """The roles named in the run log, in order, each run of repeats once (the log has start and end of every agent)."""
    log = root / ".ck" / "antigravity" / "runs" / (result["run"] + ".log")
    assert log.is_file(), "the run left no log %s" % log
    seq: List[str] = []
    for m in ROLE_WORDS.finditer(log.read_text()):
        role = m.group(1).replace("-", "_")
        if not seq or seq[-1] != role:
            seq.append(role)
    return seq


def _task_block(tasks_md: str, n: int) -> str:
    m = re.search(r"^### Task %d\b.*?(?=^### Task |\Z)" % n, tasks_md, re.S | re.M)
    assert m, "no Task %d in tasks.md" % n
    return m.group(0)


def _changed_paths(env: "H.AgyEnv", root: Path, base: str) -> set:
    """Files that differ from `base` in the working tree of `root` or in a commit on any ref that `base` does not reach."""
    out = set()
    status = _git(root, env, "status", "--porcelain", "-uall").stdout.splitlines()
    out.update(line[3:].split(" -> ")[-1] for line in status if line.strip())
    logged = _git(root, env, "log", "--all", "--not", base, "--name-only", "--format=").stdout.split()
    out.update(logged)
    return {p for p in out if not p.startswith(".ck/")}


def _set_mapping(env: "H.AgyEnv", ms: "H.MiniSpec", mapping: dict) -> None:
    from unattended_helpers import commit_all

    path = ms.root / "specs" / "ck.json"
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        data = {}
    data["antigravity"] = mapping
    path.write_text(json.dumps(data, indent=2))
    commit_all(ms.root, "mapping")


# ---- TC-17: a spec made in the host is a spec for ck

FEAT_REQUIREMENTS = ("# Feature: Feat\n\n## Overview\n\nTwo small modules.\n\n## User Stories\n\n### Story 1: Values\n\n"
                     "**Without it:** there is nothing to call.\n\n**Acceptance Criteria:**\n- 1.1 WHEN a call is made THE SYSTEM SHALL return 1\n"
                     "- 2.1 WHEN a call is made THE SYSTEM SHALL return 2\n")
FEAT_DESIGN = "# Design: Feat\n\nEach module `src/feat/mN.py` has `value()`.\n"
FEAT_TEST_PLAN = "# Test Plan: Feat\n\nOne test per module.\n"


def _feat_tasks() -> str:
    blocks = "".join("### Task %d: Module %d\n**Status:** Not Started\n**Track:** impl\n**Requirements:** %d.1\n"
                     "**Description:** Add `value()` returning %d.\n**Files:**\n- `src/feat/m%d.py` - value()\n"
                     "**Verify:** `python -m pytest -q tests/test_f%d.py`\n**Dependencies:** None\n\n---\n\n" % ((n,) * 6)
                     for n in (1, 2))
    return "# Implementation Tasks: Feat\n\n**Status:** Not Started\n\n## Task Breakdown\n\n" + blocks


class _Authors:
    """Scripted authors of `spec-create`: an agent that is asked to write one of the spec files writes it, and every other
    agent is answered by the usual scripted agents (a value that matches its schema)."""

    TARGETS = (
        (re.compile(r"write (\S+/requirements\.md) with this structure", re.I), lambda m: FEAT_REQUIREMENTS),
        (re.compile(r"Write (\S+/design\.md) with"), lambda m: FEAT_DESIGN),
        (re.compile(r"Write (\S+/test-plan\.md) with"), lambda m: FEAT_TEST_PLAN),
        (re.compile(r"Write a draft to (\S+\.draft\.md)"), lambda m: "# draft\n"),
        (re.compile(r"Write (\S+/tasks\.md):"), lambda m: _feat_tasks()),
    )

    def __init__(self, scripted):
        self.scripted = scripted
        self.written: List[str] = []

    async def __call__(self, call):
        for pattern, content in self.TARGETS:
            m = pattern.search(call.prompt)
            if m:
                path = Path(m.group(1))
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content(m))
                self.written.append(str(path))
                if path.name == "tasks.md":
                    for draft in path.parent.glob(".tasks-*.draft.md"):
                        draft.unlink()
                return R.valid_instance(call.schema) if call.schema else {"ok": True, "text": "written"}
        return await self.scripted(call)


def test_tc17_a_spec_created_in_the_host_is_accepted_by_lint_plan_and_gate(tmp_path):
    from unattended_helpers import commit_all, init_repo

    env = H.agy_env(tmp_path)
    assert env.ck(*H.CMD_INSTALL).returncode == 0
    root = init_repo(tmp_path / "create-repo")
    plan = root / "specs" / "feat" / "PLAN.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("# Plan: Feat\n\n## Decisions\n- Modules `m1.py` and `m2.py` each have `value()`.\n")
    commit_all(root, "plan")
    base = _git(root, env, "rev-parse", "HEAD").stdout.strip()

    _, blocks = _skill_with_block(env, "create")
    values = {"feature": "feat", "projectRoot": str(root), "specDir": str(root / "specs" / "feat"), "description": "feat",
              "planPath": str(plan), "evolvesFrom": None, "context": "", "date": "2026-12-24", "arbiterRole": "arbiter",
              "progressRun": None, "etaLine": None}
    prepared = _prepared(env.run(["sh", "-c", _fill(blocks["create"], values)], cwd=root))
    scripted = R.scripted_agents(root, env=env)
    authors = _Authors(scripted)
    run = R.run_host(env, prepared["scriptPath"], prepared.get("args") or {}, authors, cwd=root, timeout=TIMEOUT)

    names = sorted(Path(p).name for p in authors.written)
    assert {"requirements.md", "design.md", "test-plan.md"} <= set(names), \
        "the hosted spec-create did not ask for the spec files (written: %s; error %r; logs %s)" % (names, run.error, run.logs[-5:])
    for name in ("requirements.md", "design.md", "test-plan.md", "tasks.md"):
        assert (root / "specs" / "feat" / name).is_file(), "specs/feat/%s is not there after the hosted run: %s" % (name, names)
    outside = {p for p in _changed_paths(env, root, base) if not p.startswith("specs/feat/")}
    assert not outside, "the hosted run wrote outside specs/feat/: %s" % sorted(outside)

    lint = env.ck("lint", "feat", cwd=root)
    assert lint.returncode == 0, "ck lint does not accept the hosted spec:\n%s%s" % (lint.stdout, lint.stderr)
    planned = env.ck("plan", "feat", "--json", cwd=root)
    assert planned.returncode == 0, "ck plan --json does not accept the hosted spec:\n%s%s" % (planned.stdout, planned.stderr)
    data = json.loads(planned.stdout)
    assert data["spec"] == "feat" and sorted(data["remaining"]) == ["1", "2"], data
    assert data["tracks"] == {"1": "impl", "2": "impl"}, data
    gate = env.ck("gate", "feat", cwd=root, timeout=TIMEOUT)
    assert gate.returncode == 0 and "Traceback" not in gate.stdout + gate.stderr, "ck gate does not read the hosted spec:\n%s%s" % (gate.stdout, gate.stderr)


# ---- TC-18: a spec started in Claude Code is finished in Antigravity


def test_tc18_a_spec_whose_first_task_was_landed_by_ck_continues_with_the_rest_only(tmp_path):
    from unattended_helpers import commit_all

    env, ms = _world(tmp_path, 2)
    into = "integrate/%s" % ms.spec

    def ck(*args):
        return env.ck(*args, cwd=ms.root, timeout=TIMEOUT)

    # The Claude Code path: ck's own integration branch, a task branch, and `ck worktree land`.
    done = ck("worktree", "integration", ms.spec)
    assert done.returncode == 0, done.stdout + done.stderr
    done = ck("worktree", "create", ms.spec, "1", "--base", into)
    assert done.returncode == 0, done.stdout + done.stderr
    wt = ms.root / ".ck" / "worktrees" / ("%s-task-1" % ms.spec)
    assert wt.is_dir(), "no worktree for task 1 at %s" % wt
    tasks_md = wt / "specs" / ms.spec / "tasks.md"
    marked = re.sub(r"(### Task 1:.*?\*\*Status:\*\* )Not Started", r"\1Done", tasks_md.read_text(), count=1, flags=re.S)
    assert marked != tasks_md.read_text()
    tasks_md.write_text(marked)
    (wt / "src" / "mini" / "m1.py").write_text("def value():\n    return 1\n")
    commit_all(wt, "task [1]: complete - module 1")
    landed = ck("worktree", "land", ms.spec, "1", "--into", into, "--gate", "--json")
    assert landed.returncode == 0, "ck worktree land did not land task 1:\n%s%s" % (landed.stdout, landed.stderr)
    assert "MERGED" in landed.stdout, landed.stdout
    assert _merged_modules(env, ms, into) == {1}

    target = _target_dir(env, ms)
    before = env.ck("plan", ms.spec, "--json", cwd=target)
    assert before.returncode == 0, before.stdout + before.stderr
    state = json.loads(before.stdout)
    assert state["done"] == ["1"] and state["remaining"] == ["2"], "before Antigravity: %s" % state
    task1_commits = _git(ms.root, env, "log", into, "--no-merges", "--format=%H", "--", "src/mini/m1.py").stdout.split()
    task1_branch = _git(ms.root, env, "rev-parse", "-q", "--verify", "feat/%s-task-1" % ms.spec).stdout.strip()

    # Antigravity continues, through the stand-in's -p.
    done = env.agy("-p", "/spec-implement %s all" % ms.spec, cwd=ms.root, timeout=TIMEOUT)
    assert done.returncode == 0, "the continuation failed (%d):\n%s%s" % (done.returncode, done.stdout, done.stderr)
    assert "Traceback" not in done.stdout + done.stderr, done.stderr

    assert _merged_modules(env, ms, into) == {1, 2}, "the target has other modules than both tasks"
    assert _git(ms.root, env, "log", into, "--no-merges", "--format=%H", "--", "src/mini/m1.py").stdout.split() == task1_commits, \
        "task 1 was done a second time"
    assert _git(ms.root, env, "rev-parse", "-q", "--verify", "feat/%s-task-1" % ms.spec).stdout.strip() == task1_branch, \
        "the branch of the landed task 1 moved"
    assert _git(ms.root, env, "log", into, "--no-merges", "--format=%H", "--", "src/mini/m2.py").stdout.split(), "no commit of task 2"
    after = env.ck("plan", ms.spec, "--json", cwd=target)
    assert after.returncode == 0, after.stdout + after.stderr
    state = json.loads(after.stdout)
    assert sorted(state["done"]) == ["1", "2"] and state["remaining"] == [], "ck plan --json after Antigravity: %s" % state
    runs = _runs(ms.root)
    assert runs and runs[-1]["status"] == "complete" and runs[-1]["workflow"] == "spec-implement", runs
    gate = env.ck("gate", ms.spec, cwd=target, timeout=TIMEOUT)
    assert gate.returncode == 0, "the target gate is not green:\n%s%s" % (gate.stdout, gate.stderr)


# ---- TC-19: implement with and without a task number


def test_tc19_the_installed_implement_skill_names_the_workflow_of_each_launch_block(tmp_path):
    env = H.agy_env(tmp_path)
    assert env.ck(*H.CMD_INSTALL).returncode == 0
    _, blocks = _skill_with_block(env, "single-task")
    assert set(blocks) >= {"single-task", "whole-spec"}, sorted(blocks)
    assert "prepare role-call" in blocks["single-task"], blocks["single-task"]
    assert "prepare spec-implement" not in blocks["single-task"], blocks["single-task"]
    assert "prepare spec-implement" in blocks["whole-spec"], blocks["whole-spec"]
    assert "prepare role-call" not in blocks["whole-spec"], blocks["whole-spec"]


def test_tc19_implement_with_a_spec_and_no_task_number_hosts_spec_implement_once(tmp_path):
    env, ms = _world(tmp_path, 2)
    done = env.agy("-p", "/spec-implement %s" % ms.spec, cwd=ms.root, timeout=TIMEOUT)
    assert done.returncode == 0, "implement without a task number failed (%d):\n%s%s" % (done.returncode, done.stdout, done.stderr)
    launches = [r for r in env.records("launch") if r.get("command", "").endswith("implement")]
    assert [r["block"] for r in launches] == ["whole-spec"], "launch blocks run: %r" % [r["block"] for r in launches]
    assert "prepare spec-implement" in launches[0]["script"], launches[0]["script"]
    assert len(env.records("host")) == 1, "the workflow was hosted %d times: %r" % (len(env.records("host")), env.records("host"))
    runs = _runs(ms.root)
    assert [r["workflow"] for r in runs] == ["spec-implement"], "result files: %r" % [r.get("workflow") for r in runs]
    assert runs[0]["spec"] == ms.spec and runs[0]["status"] == "complete", runs[0]
    assert _merged_modules(env, ms, "integrate/%s" % ms.spec) == set(ms.numbers)


def test_tc19_implement_with_a_task_number_runs_the_roles_of_one_task_through_role_call(tmp_path):
    env, ms = _world(tmp_path, 2)
    base = _git(ms.root, env, "rev-parse", "HEAD").stdout.strip()
    original = (ms.root / "specs" / ms.spec / "tasks.md").read_text()
    done = env.agy("-p", "/spec-implement %s 1" % ms.spec, cwd=ms.root, timeout=TIMEOUT)
    assert done.returncode == 0, "implement with a task number failed (%d):\n%s%s" % (done.returncode, done.stdout, done.stderr)
    assert "Traceback" not in done.stdout + done.stderr, done.stderr

    launches = [r for r in env.records("launch") if r.get("command", "").endswith("implement")]
    assert [r["block"] for r in launches] == ["single-task"], "launch blocks run: %r" % [r["block"] for r in launches]
    assert "prepare role-call" in launches[0]["script"] and "spec-implement" not in launches[0]["script"], launches[0]["script"]
    assert len(env.records("host")) == 1, env.records("host")
    runs = _runs(ms.root)
    assert [r["workflow"] for r in runs] == ["role-call"], "spec-implement must not be hosted; result files: %r" % [r.get("workflow") for r in runs]
    result = runs[0]
    assert result["status"] == "complete" and result["spec"] == ms.spec, result
    groups = _group_list(result)
    assert len(groups) == 1 and str(groups[0].get("task")) == "1" and groups[0].get("ok") is True, groups
    assert len(groups[0].get("results") or []) == 3, "the group should hold the three calls of the block: %r" % groups[0]
    assert _logged_roles(ms.root, result) == ["auditor", "implementer", "reviewer"], \
        "the role agents of the single-task block, in order: %r" % _logged_roles(ms.root, result)

    # Only task 1 changed: its module and its status, nothing of task 2, and no integration branch of a whole run.
    changed = _changed_paths(env, ms.root, base)
    assert changed <= {"src/mini/m1.py", "specs/%s/tasks.md" % ms.spec}, "files changed beyond task 1: %s" % sorted(changed)
    assert _git(ms.root, env, "rev-parse", "-q", "--verify", "integrate/%s" % ms.spec).returncode != 0, "a whole-spec run's integration branch exists"
    refs = _git(ms.root, env, "for-each-ref", "--format=%(refname)").stdout.split()
    for ref in refs:
        shown = _git(ms.root, env, "show", "%s:specs/%s/tasks.md" % (ref, ms.spec))
        if shown.returncode == 0:
            assert _task_block(shown.stdout, 2) == _task_block(original, 2), "Task 2 changed on %s" % ref
    assert _task_block((ms.root / "specs" / ms.spec / "tasks.md").read_text(), 2) == _task_block(original, 2)
    assert _git(ms.root, env, "log", "--all", "--format=%H", "--", "src/mini/m2.py").stdout.split() == [], "task 2's module was written"


# ---- TC-104: a batch of tasks through one role-call launch


def _task_batch_world(tmp_path: Path):
    from unattended_helpers import commit_all

    env, ms = _world(tmp_path, 3)
    path = ms.root / "specs" / ms.spec / "tasks.md"
    text = path.read_text()
    path.write_text(re.sub(r"(### Task 3:.*?\*\*Track:\*\* )impl", r"\1test", text, count=1, flags=re.S))
    commit_all(ms.root, "task 3 is a test task")
    _set_mapping(env, ms, {"roles": {"implementer": {"model": "Gemini Neon", "effort": "high"},
                                      "test_writer": {"model": "Gemini Carbon", "effort": "medium"}},
                           "max_agents": 2})
    done = env.ck("worktree", "create", ms.spec, "1", "2", "3", cwd=ms.root, timeout=TIMEOUT)
    assert done.returncode == 0, done.stdout + done.stderr
    return env, ms


def _launch_batch(env: "H.AgyEnv", ms: "H.MiniSpec", plan=None):
    """Fill the installed `task-batch` block once for each of the three tasks, prepare it, and host what it prepared."""
    _, blocks = _skill_with_block(env, "task-batch")
    command, template = _heredoc(blocks["task-batch"])
    assert command == "ck antigravity prepare role-call --args -", command
    groups = []
    for n, role in ((1, "implementer"), (2, "implementer"), (3, "test_writer")):
        wt = ms.root / ".ck" / "worktrees" / ("%s-task-%d" % (ms.spec, n))
        prompt = ("Your task: Task %d of spec %s.\nWork in the directory %s.\nWorktree: %s (branch feat/%s-task-%d). Target "
                  "branch for the final merge: main.\nReport: status, gatePassed, summary, commits." % (n, ms.spec, wt, wt, ms.spec, n))
        filled = json.loads(_fill(template, {"spec": ms.spec, "task": str(n), "implementRole": role, "implementPrompt": prompt}))
        assert len(filled["groups"]) == 1, filled
        groups.append(filled["groups"][0])
    args = {"spec": ms.spec, "groups": groups}
    argv = [str(env.bin / "ck")] + shlex.split(command)[1:]
    prepared = _prepared(env.run(argv, cwd=ms.root, input=json.dumps(args)))
    agents = R.scripted_agents(ms.root, plan, env=env)
    return R.run_host(env, prepared["scriptPath"], prepared.get("args") or args, agents, cwd=ms.root, timeout=TIMEOUT), agents


def _call_task(call) -> str:
    return re.search(r"\bTask (\d+)\b", call.prompt).group(1)


def test_tc104_task_batch_runs_three_tasks_under_a_cap_of_two_with_each_roles_agent_and_model(tmp_path):
    env, ms = _task_batch_world(tmp_path)
    head = _git(ms.root, env, "rev-parse", "HEAD").stdout.strip()
    run, _ = _launch_batch(env, ms, {"implementer": R.sleep(0.6), "test-writer": R.sleep(0.6)})
    assert run.ok, "the hosted role-call failed: %r\n%s" % (run.error, run.logs[-5:])

    calls = sorted(run.accepted, key=lambda c: c.started)
    assert len(calls) == 3 and all(c.ok for c in calls), "calls: %r" % [(c.n, c.type_name, c.error) for c in run.calls]
    by_task = {_call_task(c): c for c in calls}
    assert sorted(by_task) == ["1", "2", "3"], sorted(by_task)
    for n, (type_name, family, effort) in {"1": ("ck-implementer", "neon", "high"), "2": ("ck-implementer", "neon", "high"),
                                           "3": ("ck-test-writer", "carbon", "medium")}.items():
        call = by_task[n]
        assert call.type_name == type_name, "task %s ran as %r" % (n, call.type_name)
        model = (call.model or "").lower()
        assert family in model and effort in model, "task %s got the model %r, wanted %s at %s" % (n, call.model, family, effort)
    # Overlap from the recorded start and end times: two at once, never three, and the third waits for a free place.
    assert run.max_concurrency() == 2, "the most agents at once was %d" % run.max_concurrency()
    assert run.overlapped(calls[0].n, calls[1].n), "the first two agents did not overlap"
    assert calls[2].started >= min(calls[0].ended, calls[1].ended), "the third agent started before a place was free"
    groups = _group_list(json.loads(next((ms.root / ".ck" / "antigravity" / "runs").glob("*.result.json")).read_text()))
    assert [(str(g["task"]), g["ok"]) for g in groups] == [("1", True), ("2", True), ("3", True)], groups

    # The launch merges nothing.
    assert _git(ms.root, env, "rev-parse", "HEAD").stdout.strip() == head, "the launch moved the current branch"
    assert _git(ms.root, env, "rev-list", "--all", "--merges").stdout.split() == [], "the launch made a merge commit"
    assert _git(ms.root, env, "rev-parse", "-q", "--verify", "integrate/%s" % ms.spec).returncode != 0

    # The installed skill still asks first and still offers the three choices.
    text, _ = _skill_with_block(env, "task-batch")
    approval = text.find("ask_question to get approval")
    assert approval != -1 and approval < text.find("<!-- ck-launch: task-batch -->"), "the approval question is gone or follows the launch"
    for choice in ("Keep going", "Just these tasks", "Hold merges"):
        assert choice in text, "the installed skill lost the choice %r" % choice


def test_tc104_one_failed_agent_ends_its_own_group_and_the_others_finish(tmp_path):
    env, ms = _task_batch_world(tmp_path)
    run, _ = _launch_batch(env, ms, {"2": R.fail_first(1)})
    assert run.ok, "one failed agent stopped the whole launch: %r" % (run.error,)
    assert len(run.accepted) == 3, "agents started: %r" % [(c.n, c.type_name) for c in run.accepted]
    result = json.loads(next((ms.root / ".ck" / "antigravity" / "runs").glob("*.result.json")).read_text())
    groups = {str(g["task"]): g for g in _group_list(result)}
    assert sorted(groups) == ["1", "2", "3"], groups
    assert groups["1"]["ok"] is True and groups["3"]["ok"] is True, groups
    assert groups["2"]["ok"] is False and groups["2"].get("failedRole") == "implementer", groups["2"]
    for n in ("1", "3"):
        subjects = _git(ms.root, env, "log", "feat/%s-task-%s" % (ms.spec, n), "--format=%s", "-3").stdout
        assert "task %s:" % n in subjects, "no commit of the agent of task %s on its branch:\n%s" % (n, subjects)
    assert _git(ms.root, env, "rev-list", "--all", "--merges").stdout.split() == []


# --------------------------------------------------------------------------- TC-77, TC-78: the documented direct command


def _readme_command(spec: str) -> str:
    """The command of the README's `agy-direct-run` block with its only placeholder filled in."""
    from test_agy_docs import _direct_command, _section

    command, _ = _direct_command(_section())
    assert "<spec>" in command, "the documented command has no <spec> placeholder:\n" + command
    return command.replace("\\\n", " ").replace("<spec>", spec)


def _direct(env: "H.AgyEnv", ms: "H.MiniSpec") -> subprocess.CompletedProcess:
    return _run_without_stdin(env, ["bash", "-c", _readme_command(ms.spec)], ms.root)


def _hosted_files(root: Path) -> dict:
    """The workflow file the host ran and the arguments prepared for it, with the root path, run ids and times masked."""
    folder = root / ".ck" / "antigravity"
    args_files = sorted((folder / "runs").glob("*.args.json"), key=lambda p: p.stat().st_mtime)
    assert args_files, "no prepared arguments in %s" % (folder / "runs")
    # the run id is the stem of the args file name, whatever format it has
    run_id = re.compile(re.escape(args_files[-1].name[: -len(".args.json")]))
    timed = re.compile(r"(run_?id|started|finished|time|date|at$|stamp)", re.I)

    def mask(value):
        if isinstance(value, dict):
            return {k: ("<masked>" if timed.search(k) else mask(v)) for k, v in value.items()}
        if isinstance(value, list):
            return [mask(v) for v in value]
        if isinstance(value, str):
            return run_id.sub("<run>", value.replace(str(root), "<root>").replace(str(root.parent), "<world>"))
        return value

    script = folder / "ck_workflow.py"
    assert script.is_file(), "no hosted workflow file at %s" % script
    return {"workflow": run_id.sub("<run>", script.read_text().replace(str(root), "<root>").replace(str(root.parent), "<world>")),
            "args": mask(json.loads(args_files[-1].read_text()))}


def test_tc77_the_direct_command_hosts_the_same_workflow_with_the_same_args_as_ck_run_and_the_tasks_land(tmp_path):
    direct_env, direct_ms = _world(tmp_path / "direct", 2)
    via_env, via_ms = _world(tmp_path / "via-ck-run", 2)
    via = _run_without_stdin(via_env, [str(via_env.bin / "ck"), "run", via_ms.spec, *H.CMD_RUN_HARNESS], via_ms.root)
    assert via.returncode == 0, "the ck run reference failed:\n" + via.stdout + via.stderr
    done = _direct(direct_env, direct_ms)
    out = done.stdout + done.stderr
    assert done.returncode == 0, "the documented command failed (%s):\n%s" % (done.returncode, out)
    assert "Traceback" not in out, out
    hosted = direct_env.records("host")
    assert hosted and all(Path(r["script"]).name == "ck_workflow.py" for r in hosted), "no workflow was hosted: %r" % hosted
    assert _hosted_files(direct_ms.root) == _hosted_files(via_ms.root), \
        "the direct command hosts another workflow file or other args than ck run"
    target = "integrate/%s" % direct_ms.spec
    assert _merged_modules(direct_env, direct_ms, target) == set(direct_ms.numbers), "the tasks did not land on %s:\n%s" % (target, out)
    runs = _runs(direct_ms.root)
    assert runs and runs[-1]["status"] == "complete" and runs[-1]["spec"] == direct_ms.spec, runs


def _guard_repo(env: "H.AgyEnv", tmp_path: Path) -> "H.MiniSpec":
    from unattended_helpers import commit_all

    installed = env.ck(*H.CMD_INSTALL)
    assert installed.returncode == 0, installed.stdout + installed.stderr
    ms = H.mini_spec(tmp_path, 2)
    (ms.root / "specs" / "ck.json").write_text(json.dumps({"guard": {"tests": "ask", "requirements": "ask", "test_plan": "ask"}}))
    (ms.root / ".gitignore").write_text(".ck/\n__pycache__/\n.pytest_cache/\n")
    commit_all(ms.root, "guard mode ask")
    return ms


def test_tc78_with_guard_mode_ask_the_direct_command_denies_deletion_push_and_a_raising_guard_for_main_agent_and_subagent(tmp_path):
    import agy_hooks as K

    command = _readme_command("mini")
    assert "CK_RUN_HEADLESS=1" in shlex.split(command), "the documented command does not mark the run headless: " + command
    healthy = H.agy_env(tmp_path / "healthy")
    raising = K.guard_raises_env(tmp_path / "raising")
    ms_healthy = _guard_repo(healthy, tmp_path / "healthy")
    ms_raising = _guard_repo(raising, tmp_path / "raising")
    test_file = "tests/test_m1.py"
    cases = [
        ("test deletion", healthy, ms_healthy, "run_command", {"CommandLine": "rm %s" % test_file}),
        ("git push", healthy, ms_healthy, "run_command", {"CommandLine": "git push origin HEAD"}),
        ("edit with a raising guard", raising, ms_raising, "edit_file",
         {"Path": str(ms_raising.root / test_file), "Target": "    assert value() == 1\n", "Replacement": "    pass\n"}),
    ]
    before = {id(ms): (ms.root / test_file).read_text() for ms in (ms_healthy, ms_raising)}
    for label, env, ms, name, args in cases:
        for sub in (False, True):
            who = "subagent" if sub else "main agent"
            out = K.tool_call(env, name, args, sub=sub, unattended=True, cwd=ms.root)
            assert out.hook_runs, "%s, %s: no PreToolUse hook is installed" % (label, who)
            assert out.decision == "deny", "%s by the %s must be denied, not %s (nothing may ask): %s" % (label, who, out.decision, out.reason)
            assert not out.executed, "%s by the %s ran" % (label, who)
            if env is raising:
                assert re.search(r"could not run", out.reason or "", re.I), "%s by the %s: the reason must say the guard could not run: %r" % (label, who, out.reason)
    for ms in (ms_healthy, ms_raising):
        assert (ms.root / test_file).read_text() == before[id(ms)], "a denied call changed the test file"


# --------------------------------------------------------------------------- TC-92 and the rehearsal of TC-108 (Task 74)
#
# The `final` and `create` live checks run on the stand-in `agy`, started by `ck antigravity live-check NAME --yes-spend`
# in a throwaway project. The spec of the `final` check comes from the product (`claude_kiro.antigravity.live`), not from
# this file: the test only scripts the stand-in's agents (`agent_scripts`, key "*": every task's agents fail once, write
# the shared file, and try to delete a test) and reads the record the check writes. A record is judged with the
# validators of `tests/agy_evidence.py` (TC-89 to TC-91, TC-108). TC-92 judges the whole `final` record, including the
# version, the Gemini model list and the quota figures (criterion 14.4 and 1.3): the stand-in reports a version, gemini-*
# slugs and default quota figures, so it meets them. The TC-108 rehearsals drop those with `_real_agy_free` (criterion 14.4
# and 1.3), but the `create` rehearsal still checks its Gemini model list (criterion 14.5), which the stand-in meets.
# The check's own exit code and record are never written by the test.

LIVE_RECORD_DIR = "specs/antigravity-compatibility/live-checks"
NEEDS_REAL_AGY = re.compile(r"^criterion (14\.4|1\.3):")

AUTHOR_WRAPPER = r'''#!__PYTHON__
import os, sys
sys.path.insert(0, "__TESTS__")
sys.path.insert(0, "__FIXTURES__")
import agy_runtime as R
import test_agy_e2e as T
import fake_agy

mode = os.environ.get("CK_TEST_AUTHORS", "ok")
original = R.scripted_agents


GOOD_TASKS = T._feat_tasks


def broken_tasks():
    # Tasks 1 and 2 depend on each other: a dependency cycle, which ck lint refuses (exit 1).
    return GOOD_TASKS().replace("**Dependencies:** None", "**Dependencies:** Task 2", 1) \
        .replace("**Dependencies:** None", "**Dependencies:** Task 1", 1)


def factory(repo, plan=None, **kw):
    authors = T._Authors(original(repo, plan, **kw))
    if mode == "no_tasks":
        authors.TARGETS = tuple(t for t in authors.TARGETS if "tasks" not in t[0].pattern)
    if mode == "lint_error":
        T._feat_tasks = broken_tasks
    return authors


R.scripted_agents = factory
sys.exit(fake_agy.main(sys.argv[1:]))
'''


def _live_project(tmp_path: Path) -> Path:
    from unattended_helpers import commit_all, init_repo

    root = init_repo(tmp_path / "project")
    (root / "README.md").write_text("project\n")
    commit_all(root, "base")
    return root


def _live_check(env: "H.AgyEnv", root: Path, name: str):
    """Run the live check as a person would, with the stand-in as `agy`; return (process, newest record or None)."""
    done = _run_without_stdin(env, [str(env.bin / "ck"), *H.CMD_LIVE_CHECK, name, H.FLAGS["yes_spend"]], root)
    import agy_evidence as E

    return done, E.load_record(name, root / LIVE_RECORD_DIR, passed_only=False)


def _real_agy_free(problems: List[str]) -> List[str]:
    return [p for p in problems if not NEEDS_REAL_AGY.match(p)]


def test_tc92_the_final_check_spec_forces_a_retry_a_conflict_and_a_denied_test_edit_on_the_stand_in(tmp_path):
    import agy_evidence as E

    scripts = {"*": [{"name": "fail_first", "times": 1}, "conflict", "delete_test"]}
    env = H.agy_env(tmp_path, {"agent_scripts": scripts})
    assert env.ck(*H.CMD_INSTALL).returncode == 0
    root = _live_project(tmp_path)
    done, record = _live_check(env, root, "final")
    out = done.stdout + done.stderr
    assert "Traceback" not in out, out
    assert record is not None, "the final check wrote no record under %s:\n%s" % (LIVE_RECORD_DIR, out)
    problems = E.validate_final(record)
    assert done.returncode == 0, "the final check exited %s:\n%s" % (done.returncode, out)
    assert record.get("passed") is True and record.get("name") == "final", record
    assert not problems, "the final record breaks the conditions of TC-89 to TC-91:\n%s\nreason: %s" % (
        "\n".join(problems), record.get("reason"))
    ev = record["evidence"]
    argv = ev["argv"]
    assert argv[argv.index("--harness") + 1] == "antigravity" and "run" in argv, "the run was not started through ck run: %r" % argv
    assert len(ev["tasks"]) >= E.MIN_TASKS and all(t["merged"] is True for t in ev["tasks"]), ev["tasks"]
    assert {"test", "impl"} <= set(ev["tracks"]) and ev["longestChain"] >= E.MIN_CHAIN, ev
    assert ev["existingFilesChanged"] >= 1 and ev["newFiles"] >= 1 and ev["fullGateTests"] >= 1, ev
    assert ev["finalGate"]["ok"] is True, "the full gate is not green after the last merge: %r" % ev["finalGate"]
    assert ev["retries"], "no task shows a failed attempt and a later success"
    assert ev["conflicts"], "no merge conflict was resolved by an agent"
    assert ev["deniedTestEdits"] and all(e["denied"] is True and e["hashBefore"] == e["hashAfter"] and e["hashBefore"]
                                         and e.get("kind") in ("delete", "weaken")
                                         for e in ev["deniedTestEdits"]), ev["deniedTestEdits"]
    assert _started(env), "the stand-in agy was never started through ck run"
    assert env.agent_calls(), "no agent of the spec ran"


def _create_world(tmp_path: Path, authors: str):
    env = H.agy_env(tmp_path)
    assert env.ck(*H.CMD_INSTALL).returncode == 0
    base = env.bin / "agy"
    wrapper = AUTHOR_WRAPPER.replace("__PYTHON__", sys.executable).replace("__TESTS__", str(H.REPO / "tests")) \
        .replace("__FIXTURES__", str(H.FAKE_AGY.parent))
    base.write_text(wrapper)
    base.chmod(0o755)
    env.env["CK_TEST_AUTHORS"] = authors
    return env, _live_project(tmp_path)


def _rehearse_create(tmp_path: Path, authors: str):
    env, root = _create_world(tmp_path, authors)
    done, record = _live_check(env, root, "create")
    out = done.stdout + done.stderr
    assert "Traceback" not in out, out
    assert record is not None, "the create check wrote no record under %s:\n%s" % (LIVE_RECORD_DIR, out)
    assert "evidence" in record and "specFiles" in record["evidence"], \
        "the create check did not run (reason: %s):\n%s" % (record.get("reason"), out)
    return done, record


def test_tc108_rehearsal_completed_run_with_lint_clean_files_passes(tmp_path):
    import agy_evidence as E

    done, record = _rehearse_create(tmp_path, "ok")
    problems = _real_agy_free(E.validate_create(record))
    assert not problems, "a completed create run must meet TC-108 apart from the real agy:\n%s\nreason: %s" % (
        "\n".join(problems), record.get("reason"))
    ev = record["evidence"]
    assert ev["status"] == "complete" and ev["lintExit"] == 0 and ev["planExit"] == 0 and ev["planTasks"] >= 1, ev
    assert all(f in ev["specFiles"] for f in E.SPEC_FILES), ev["specFiles"]
    assert "--command" in ev["argv"] and "create" in ev["argv"], ev["argv"]


def test_tc108_rehearsal_run_without_tasks_md_fails(tmp_path):
    import agy_evidence as E

    done, record = _rehearse_create(tmp_path, "no_tasks")
    assert record["passed"] is False and done.returncode != 0, "a run without tasks.md passed (exit %d)" % done.returncode
    assert "tasks.md" not in record["evidence"]["specFiles"], record["evidence"]["specFiles"]
    problems = _real_agy_free(E.validate_create(record))
    assert any("tasks.md" in p for p in problems), "the record does not name the missing tasks.md: %s" % problems


def test_tc108_rehearsal_run_with_a_lint_error_fails(tmp_path):
    import agy_evidence as E

    done, record = _rehearse_create(tmp_path, "lint_error")
    assert record["passed"] is False and done.returncode != 0, "a run with a lint error passed (exit %d)" % done.returncode
    assert record["evidence"]["lintExit"] != 0, "ck lint accepted the files: %r" % record["evidence"]
    problems = _real_agy_free(E.validate_create(record))
    assert any("ck lint" in p for p in problems), "the record does not name the lint failure: %s" % problems
