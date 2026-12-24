"""TC-83, P-31: for any point where quota runs out, no agent starts afterwards, the target is at a landed commit, and one
resume ends with every task merged exactly once (requirements 12.1, 12.2, 12.4).

The boundary is the real generated host script (`ck antigravity prepare` writes it), run with `run_host` of
`tests/agy_runtime.py` against real Node, the real `opencode/src/runner.mjs`, the real `spec-implement.js` and a real git
repository. The scripted agents really edit and commit in the task worktrees; the script `quota_at(n)` makes agent call `n`
and every later one fail with the quota refusal text. Merge state, refs and reachability are read with plain git, never
from the host's own report. The resume is a second hosted run of the same spec, with quota restored.

Project code is reached only through `ck` and the generated host script; nothing of `claude_kiro` is imported, so this
file collects before the code exists.
"""

import json
import re
import subprocess
from pathlib import Path

from hypothesis import HealthCheck, given, settings, strategies as st

import agy_helpers as H
import agy_runtime as R

PROPERTIES = {
    "P-31": ["test_tc83_p31_quota_stop_lands_cleanly_and_one_resume_merges_everything_once"],
}

# TC-83: 15 examples through the host, each one two real hosted runs. No example database, no per-example time limit.
HOST_SETTINGS = dict(derandomize=True, max_examples=15, database=None, deadline=None,
                     suppress_health_check=list(HealthCheck))

TARGET = "main"
MAX_CALLS_PER_TASK = 8


# --------------------------------------------------------------------------- generators


@st.composite
def scenarios(draw):
    """A random task graph of 2 to 5 tasks (each task needs any earlier tasks), the agent cap 1 to 4, and the agent call
    at which quota runs out: 1 to a generous bound of agent calls per task times the tasks, so late stops (after the last
    implementer, during reviews, between a merge and the Done mark, at the last agent) are reached. A stop beyond the
    calls a run makes means quota never runs out, and the run must then simply complete."""
    count = draw(st.integers(2, 5))
    deps = {}
    for n in range(2, count + 1):
        needs = draw(st.lists(st.integers(1, n - 1), unique=True, max_size=n - 1))
        if needs:
            deps[n] = sorted(needs)
    cap = draw(st.integers(1, 4))
    stop_at = draw(st.integers(1, MAX_CALLS_PER_TASK * count))
    return count, deps, cap, stop_at


# --------------------------------------------------------------------------- plain git


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)


def worktrees(repo):
    paths = [repo]
    for line in git(repo, "worktree", "list", "--porcelain").stdout.splitlines():
        if line.startswith("worktree "):
            path = Path(line.split(" ", 1)[1])
            if path != repo:
                paths.append(path)
    return [p for p in paths if p.is_dir()]


def open_merges(repo):
    """Every checkout of the repository that has a merge in progress."""
    return [str(p) for p in worktrees(repo) if git(p, "rev-parse", "-q", "--verify", "MERGE_HEAD").returncode == 0]


def target_subjects(repo):
    return git(repo, "log", TARGET, "--format=%s").stdout.splitlines()


def merged_tasks(repo, numbers):
    """The tasks whose work is in the target: their module is in the target's tree and their commit is in its history."""
    subjects = target_subjects(repo)
    out = set()
    for n in numbers:
        in_tree = git(repo, "cat-file", "-e", "%s:src/mini/m%d.py" % (TARGET, n)).returncode == 0
        in_log = any(re.match(r"task %d: " % n, s) for s in subjects)
        if in_tree and in_log:
            out.add(n)
    return out


def task_of(call):
    m = re.search(r"task-(\d+)", call.workspace or "") or re.search(r"\bTask (\d+)\b", call.prompt)
    return int(m.group(1)) if m else None


def entry_id(item):
    """The task id of one entry of the report's `merged` / `unfinished`: the task number as a string ("3") or an int, or a
    record with the number in its `task` or `id` field. These are the forms the Story 12 red team and TC-53 also read."""
    if isinstance(item, dict):
        for key in ("task", "id"):
            if key in item:
                return entry_id(item[key])
        return None
    if isinstance(item, bool):
        return None
    m = re.fullmatch(r"\s*(\d+)\s*", str(item))
    return int(m.group(1)) if m else None


def numbers_in(items):
    return {n for n in (entry_id(i) for i in items or []) if n is not None}


# --------------------------------------------------------------------------- real boundaries


def prepare_host(env, spec, workflow_args):
    """`ck antigravity prepare spec-implement --args -`: the generated host script and its arguments (a fresh run)."""
    done = env.ck(*H.CMD_PREPARE, "spec-implement", "--args", "-", "--json", cwd=spec.root, input=json.dumps(workflow_args))
    assert done.returncode == 0, "ck antigravity prepare failed: %s %s" % (done.stdout, done.stderr)
    out = json.loads(done.stdout)
    return Path(out["scriptPath"]), dict(out["args"])


def plan_args(env, spec):
    """Arguments for `spec-implement` as the launch block builds them: `ck plan --json` plus the checkout."""
    plan = env.ck("plan", spec.spec, "--json", cwd=spec.root)
    base = json.loads(plan.stdout) if plan.returncode == 0 and plan.stdout.strip().startswith("{") else {}
    base.update({"spec": spec.spec, "root": str(spec.root), "into": TARGET, "targetDir": str(spec.root), "handBuilt": True})
    return base


def set_cap(spec, cap):
    """The agent cap through configuration (`antigravity.max_agents` in specs/ck.json), so `prepare` sets both the host's
    `maxAgents` and the workflow's `agentSlots`. Committed, so the checkout stays clean."""
    from unattended_helpers import commit_all

    (spec.root / "specs" / "ck.json").write_text(json.dumps({"antigravity": {"max_agents": cap}}))
    commit_all(spec.root, "config: agent cap")


def hosted_run(env, spec, plan):
    host_script, host_args = prepare_host(env, spec, plan_args(env, spec))
    agents = R.scripted_agents(spec.root, plan, env=env)
    run = R.run_host(env, host_script, host_args, agents, cwd=spec.root, timeout=240)
    return run, agents, host_args


def read_result(host_args):
    path = Path(host_args["resultFile"])
    return json.loads(path.read_text()) if path.is_file() else None


# --------------------------------------------------------------------------- P-31


def test_tc83_p31_quota_stop_lands_cleanly_and_one_resume_merges_everything_once(tmp_path):
    env = H.agy_env(tmp_path)
    installed = env.ck(*H.CMD_INSTALL)
    assert installed.returncode == 0, "ck antigravity install failed: %s %s" % (installed.stdout, installed.stderr)
    counter = {"n": 0}

    @settings(**HOST_SETTINGS)
    @given(scenarios())
    def check(case):
        count, deps, cap, stop_at = case
        counter["n"] += 1
        where = tmp_path / ("example-%d" % counter["n"])
        where.mkdir()
        spec = H.mini_spec(where, count, deps)
        numbers = spec.numbers
        # a ck-initialised repo ignores its own .ck/ state directory (task worktrees live there)
        exclude = Path(git(spec.root, "rev-parse", "--git-path", "info/exclude").stdout.strip())
        if not exclude.is_absolute():
            exclude = spec.root / exclude
        exclude.parent.mkdir(parents=True, exist_ok=True)
        with exclude.open("a") as handle:
            handle.write(".ck/\n")
        set_cap(spec, cap)
        base = git(spec.root, "rev-parse", TARGET).stdout.strip()
        label = "tasks=%d deps=%s cap=%d quota at agent %d" % (count, deps, cap, stop_at)

        # ---- the run in which quota runs out
        first, first_agents, first_args = hosted_run(env, spec, R.quota_at(stop_at))
        refused = [c for c in first.accepted if c.error and "usage limit" in c.error]
        if not refused and stop_at > len(first.accepted):
            # the stop lies beyond the calls this run makes: quota never ran out, the run completes
            done = read_result(first_args)
            assert first.ok and done is not None and done.get("status") == "complete", \
                "%s: no refusal and the run did not complete: %r %r" % (label, first.error, done and done.get("status"))
            return
        assert refused, "%s: no agent was refused, so quota never ran out (error: %r)" % (label, first.error)
        first_refusal = min(refused, key=lambda c: (c.ended, c.n))

        # 12.1: no agent starts after the refusal (agents already running may still finish)
        late = [c.n for c in first.accepted if c.started >= first_refusal.ended]
        assert not late, "%s: agents %s started after the refusal of agent %d" % (label, late, first_refusal.n)

        # 12.1: the run ends with quota as the reason, and the refusal is no failed attempt at a task
        result = read_result(first_args)
        assert result is not None, "%s: the host wrote no result file" % label
        assert result.get("status") == "quota", "%s: status %r, expected 'quota'" % (label, result.get("status"))
        assert "quota" in str(result.get("reason", "")).lower(), "%s: reason %r" % (label, result.get("reason"))
        failed = (result.get("result") or {}).get("failed") if isinstance(result.get("result"), dict) else None
        assert not failed, "%s: the refusal was counted as a failed attempt: %r" % (label, failed)

        # 12.2: no half-finished merge in any checkout, the target is at a landed commit, task commits are kept
        assert not open_merges(spec.root), "%s: a merge is still open in %s" % (label, open_merges(spec.root))
        assert git(spec.root, "rev-parse", "--verify", "%s^{commit}" % TARGET).returncode == 0, "%s: target has no commit" % label
        merged_first = merged_tasks(spec.root, numbers)
        committed = [e["commit"] for e in first_agents.events if e.get("action") == "commit" and e.get("commit")]
        for sha in committed:
            assert git(spec.root, "cat-file", "-e", sha + "^{commit}").returncode == 0, "%s: task commit %s was lost" % (label, sha)
            held = git(spec.root, "for-each-ref", "--contains", sha).stdout.strip()
            assert held, "%s: task commit %s is dangling: no ref reaches it" % (label, sha)
        # the target checkout is restored, and everything added to the target belongs to a landed task
        status = git(spec.root, "status", "--porcelain").stdout
        assert not status.strip(), "%s: the target checkout is not clean: %r" % (label, status)
        for subject in git(spec.root, "log", "%s..%s" % (base, TARGET), "--format=%s").stdout.splitlines():
            m = re.match(r"task (\d+): ", subject) or (re.search(r"task-(\d+)\b", subject) if subject.startswith("Merge") else None)
            assert m and int(m.group(1)) in merged_first, \
                "%s: commit %r on the target belongs to no landed task (landed: %s)" % (label, subject, sorted(merged_first))
        # the report names what plain git shows
        assert numbers_in(result.get("merged")) == merged_first, \
            "%s: report says merged %r, git shows %s" % (label, result.get("merged"), sorted(merged_first))
        assert numbers_in(result.get("unfinished")) == set(numbers) - merged_first, \
            "%s: report says unfinished %r, git shows %s" % (label, result.get("unfinished"), sorted(set(numbers) - merged_first))
        assert result.get("resume"), "%s: the report has no resume command" % label

        # ---- one resume, quota restored
        second, second_agents, second_args = hosted_run(env, spec, [])
        assert second.ok, "%s: the resume failed: %r" % (label, second.error)
        # 12.4: only unfinished tasks get agents
        again = sorted({task_of(c) for c in second.accepted} & merged_first)
        assert not again, "%s: the resume started agents for already merged tasks %s" % (label, again)
        resumed = read_result(second_args)
        assert resumed is not None and resumed.get("status") == "complete", \
            "%s: the resume ended with %r" % (label, resumed and resumed.get("status"))
        assert not open_merges(spec.root), "%s: a merge is open after the resume" % label

        # 12.4: every task is merged, and each exactly once
        assert merged_tasks(spec.root, numbers) == set(numbers), \
            "%s: after the resume only %s are merged" % (label, sorted(merged_tasks(spec.root, numbers)))
        subjects = target_subjects(spec.root)
        for n in numbers:
            commits = [s for s in subjects if re.match(r"task %d: " % n, s)]
            assert len(commits) == 1, "%s: task %d has %d commits in the target: %r" % (label, n, len(commits), commits)
            merges = [s for s in subjects if s.startswith("Merge") and re.search(r"task-%d\b" % n, s)]
            assert len(merges) <= 1, "%s: task %d was merged %d times: %r" % (label, n, len(merges), merges)

    check()
