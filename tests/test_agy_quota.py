"""TC-80 to TC-82 and TC-109: the quota stop and the resume (spec antigravity-compatibility, Task 68; requirements 12.1-12.4).

The real `ck run mini --harness antigravity` runs the real `spec-implement` workflow through the generated Python host,
Node runner and `ck`, against the stand-in `agy` and scripted agents (`tests/agy_runtime.py`). Merge state, refs and
reachability are read with plain git, never from the command's own report. Nothing of ck, git, the filesystem, Node or the
workflow script is mocked.

The stand-in is wrapped by a small `agy` of this file that (1) writes one line per agent call to `trace.jsonl` in the stand-in's
state directory (start, error, end, with the task and the commit the agent made), (2) can make the agent refuse after it has
committed (`quota_after_commit`), and (3) can make the main agent itself end with the refusal text, before the workflow starts
or after a task started (`main_refusal`). The refusal text is the stand-in's own (`agy_runtime.QUOTA_TEXT`, with a return
time) unless `refusal_text` says otherwise.
"""

import json
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set

import pytest

import agy_helpers as H
import agy_runtime as R

SPEC = "mini"
RESETS = "2026-12-27T00:00:00Z"          # the return time in the stand-in's refusal text
USAGE_RESETS = RESETS                      # the return time of the used-up window `quota_at(..., usage=True)` writes
NO_TIME_TEXT = "You have reached your usage limit for Gemini models."
INTEGRATION = "integrate/" + SPEC
ALL = {1, 2, 3, 4}

WRAPPER = r'''
import json, os, signal, subprocess, sys, time, runpy
from pathlib import Path

TESTS = Path("__TESTS__")
FAKE = "__FAKE__"
STATE = Path(os.environ["FAKE_AGY_STATE"])
TRACE = STATE / "trace.jsonl"


def scenario():
    try:
        return json.loads((STATE / "scenario.json").read_text())
    except Exception:
        return {}


def rec(**kw):
    with open(TRACE, "a") as fh:
        fh.write(json.dumps({"at": time.time(), **kw}) + "\n")


def trace_rows():
    try:
        return [json.loads(x) for x in TRACE.read_text().splitlines() if x.strip()]
    except Exception:
        return []


def traced_main(argv):
    sys.path.insert(0, str(TESTS))
    import agy_runtime as R
    sc = scenario()
    if sc.get("refusal_text"):
        R.QUOTA_TEXT = sc["refusal_text"]
    orig = R.ScriptedAgents.__call__
    state = {"refused": False}

    async def traced(self, call):
        task = R._task_of(call)
        kind = (call.type_name or "").replace("ck-", "")
        rec(ev="start", n=call.n, task=task, type=call.type_name)
        if state["refused"]:
            rec(ev="error", n=call.n, task=task, type=call.type_name, text=R.QUOTA_TEXT)
            raise R.QuotaReached(R.QUOTA_TEXT)
        try:
            out = await orig(self, call)
        except BaseException as exc:
            rec(ev="error", n=call.n, task=task, type=call.type_name, text=str(exc))
            raise
        commit = None
        workspace = R._workspace_of(call)
        if workspace is not None and kind in R.IMPLEMENTERS:
            commit = R._git(workspace, "rev-parse", "HEAD").stdout.strip() or None
        rec(ev="end", n=call.n, task=task, type=call.type_name, commit=commit)
        after = sc.get("quota_after_commit")
        if after and kind in R.IMPLEMENTERS and str(task) == str(after) and commit:
            state["refused"] = True
            rec(ev="error", n=call.n, task=task, type=call.type_name, text=R.QUOTA_TEXT, after_commit=commit)
            raise R.QuotaReached(R.QUOTA_TEXT)
        return out

    R.ScriptedAgents.__call__ = traced
    sys.argv = [FAKE] + list(argv)
    runpy.run_path(FAKE, run_name="__main__")


def main():
    argv = sys.argv[1:]
    refusal = scenario().get("main_refusal")
    if "-p" not in argv or not refusal or os.environ.get("QUOTA_CHILD"):
        traced_main(argv)
        return
    text = refusal["text"]
    if refusal["when"] == "before":
        print(text, file=sys.stderr)
        sys.exit(1)
    skip = len(trace_rows())
    env = dict(os.environ, QUOTA_CHILD="1")
    child = subprocess.Popen([sys.executable, __file__] + argv, env=env, start_new_session=True)
    deadline = time.time() + 600
    while time.time() < deadline:
        if child.poll() is not None:
            sys.exit(child.returncode)
        if any(r.get("ev") == "start" and str(r.get("task")) == str(refusal["task"]) for r in trace_rows()[skip:]):
            time.sleep(1.0)
            os.killpg(child.pid, signal.SIGKILL)
            child.wait()
            print(text, file=sys.stderr)
            sys.exit(1)
        time.sleep(0.1)
    os.killpg(child.pid, signal.SIGKILL)
    sys.exit(3)


main()
'''


# --------------------------------------------------------------------------- plain git


def git(cwd: Path, *args: str, check: bool = True) -> str:
    done = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    if check and done.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(args), done.stderr))
    return done.stdout


def git_ok(cwd: Path, *args: str) -> bool:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True).returncode == 0


def checkouts(root: Path) -> List[Path]:
    paths = [root]
    for line in git(root, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            p = Path(line.split(" ", 1)[1])
            if p not in paths and p.is_dir():
                paths.append(p)
    return paths


def open_merges(root: Path) -> List[Path]:
    return [p for p in checkouts(root) if git_ok(p, "rev-parse", "-q", "--verify", "MERGE_HEAD")]


def subjects(root: Path, ref: str) -> List[str]:
    return git(root, "log", "--no-merges", "--format=%s", ref).splitlines()


def landed(root: Path, ref: str = INTEGRATION) -> Set[int]:
    """The tasks whose commit ("task N: ...") is in `ref`, from plain git."""
    return {int(m.group(1)) for s in subjects(root, ref) for m in [re.match(r"task (\d+):", s)] if m}


def times_landed(root: Path, task: int, ref: str = INTEGRATION) -> int:
    return len([s for s in subjects(root, ref) if s.startswith("task %d:" % task)])


# --------------------------------------------------------------------------- the world


@dataclass
class World:
    env: "H.AgyEnv"
    mini: "H.MiniSpec"

    @property
    def root(self) -> Path:
        return self.mini.root

    @property
    def runs(self) -> Path:
        return self.root / ".ck" / "antigravity" / "runs"

    @property
    def integration_dir(self) -> Path:
        return self.root / ".ck" / "worktrees" / (SPEC + "-integration")

    def run(self, argv: Optional[List[str]] = None) -> subprocess.CompletedProcess:
        if argv is None:
            return self.env.ck("run", SPEC, *H.CMD_RUN_HARNESS, cwd=self.root, timeout=900)
        assert argv and argv[0] == "ck", "the resume command must be a ck command: %r" % (argv,)
        return self.env.run([str(self.env.bin / "ck"), *argv[1:]], cwd=self.root, timeout=900)

    def trace(self) -> List[dict]:
        path = self.env.state / "trace.jsonl"
        if not path.exists():
            return []
        return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]

    def results(self) -> List[Path]:
        return sorted(self.runs.glob("*.result.json"), key=lambda p: p.stat().st_mtime) if self.runs.is_dir() else []

    def result(self) -> dict:
        found = self.results()
        assert found, "no run result file under %s" % self.runs
        return json.loads(found[-1].read_text())

    def tip(self) -> str:
        return git(self.root, "rev-parse", INTEGRATION).strip()


def world(tmp_path: Path, scripts: Optional[dict] = None, *, deps: Optional[dict] = None, **scenario) -> World:
    env = H.agy_env(tmp_path)
    done = env.ck(*H.CMD_INSTALL)
    assert done.returncode == 0, "install must work before the quota stop can be tested:\n%s%s" % (done.stdout, done.stderr)
    script = env.state / "quota_agy.py"
    script.write_text(WRAPPER.replace("__TESTS__", str(Path(__file__).resolve().parent)).replace("__FAKE__", str(H.FAKE_AGY)))
    env.agy_bin.write_text('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, script))
    mini = H.mini_spec(tmp_path, tasks=4, deps=deps)
    env.set(agent_scripts=scripts, **scenario)
    return World(env, mini)


def restore_quota(w: World) -> None:
    """Quota is back: no scripted refusal, no refused main agent, no used-up window."""
    w.env.set(agent_scripts=None, main_refusal=None, quota_after_commit=None, refusal_text=None, usage=None)


def numbers(items) -> Set[int]:
    out = set()
    for x in items or []:
        if isinstance(x, dict):
            x = x.get("task", x.get("number", x.get("id")))
        m = re.search(r"\d+", str(x))
        assert m, "cannot read a task number from %r" % (x,)
        out.add(int(m.group(0)))
    return out


def output(done: subprocess.CompletedProcess) -> str:
    return (done.stdout or "") + (done.stderr or "")


def resume_argv(w: World, done: subprocess.CompletedProcess) -> List[str]:
    """The resume command as the run reported it: the result file's `resume`, which the run's own output must show too."""
    command = None
    found = w.results()
    if found:
        command = w.result().get("resume")
    if not command:
        m = re.search(r"(ck run %s[^\n`'\"]*)" % SPEC, output(done))
        command = m.group(1).strip() if m else None
    assert command, "the run reported no resume command:\n" + output(done)
    assert command.strip() in output(done), "the resume command is in the result file but not in what the run printed:\n%s\n%s" % (command, output(done))
    argv = shlex.split(command)
    assert argv[0] == "ck" and SPEC in argv, "the resume command is not `ck ...` for this spec: %r" % command
    return argv


# --------------------------------------------------------------------------- what a stopped run must show


def assert_stopped_for_quota(w: World, done: subprocess.CompletedProcess, *, stated: Optional[str]) -> dict:
    """12.1 to 12.3 as far as the run's own words go: exit 4, quota as the reason, the return time only when one was stated."""
    out = output(done)
    assert done.returncode == 4, "ck run must exit 4 for a quota stop, got %s:\n%s" % (done.returncode, out)
    assert re.search(r"quota|usage limit", out, re.I), "the run does not give quota as the reason:\n" + out
    if stated:
        assert stated[:10] in out, "the run does not report the return time %s:\n%s" % (stated, out)
    return w.result() if w.results() else {}


def assert_clean_target(w: World) -> None:
    """12.2 with plain git: no checkout has a merge open, the target is at a landed commit and its checkout is clean."""
    assert open_merges(w.root) == [], "a checkout has a merge in progress: %s" % open_merges(w.root)
    assert git_ok(w.root, "rev-parse", "--verify", INTEGRATION), "the target branch is gone"
    tip = w.tip()
    base = git(w.root, "rev-parse", "main").strip()
    assert git_ok(w.root, "merge-base", "--is-ancestor", base, tip), "the target tip does not descend from the base"
    assert git(w.integration_dir, "status", "--porcelain").strip() == "", "the target checkout is not clean"
    assert not git(w.root, "grep", "-n", "-E", "^(<{7}|>{7}) ", tip, check=False).strip(), "the target holds conflict markers"
    assert git(w.integration_dir, "diff", "--name-only", "--diff-filter=U").strip() == ""


def assert_report_matches_git(w: World, report: dict) -> None:
    merged, unfinished = numbers(report.get("merged")), numbers(report.get("unfinished"))
    assert merged | unfinished == ALL and not merged & unfinished, (merged, unfinished)
    assert unfinished, "a quota stop in the middle of the run left no unfinished task"
    assert merged == landed(w.root), "the report says merged %s but git says %s" % (sorted(merged), sorted(landed(w.root)))


def starts_after_first_refusal(rows: List[dict]) -> List[dict]:
    at = next((i for i, r in enumerate(rows) if r["ev"] == "error" and re.search(r"usage limit", r.get("text", ""))), None)
    assert at is not None, "no agent was refused in this run: %r" % rows
    return [r for r in rows[at + 1:] if r["ev"] == "start"]


# --------------------------------------------------------------------------- TC-80


def test_tc80_quota_at_the_third_of_four_independent_tasks_stops_the_run(tmp_path):
    w = world(tmp_path, {"*": {"name": "quota_at", "n": 3}})
    done = w.run()
    rows = w.trace()
    assert [r for r in rows if r["ev"] == "start"], "no agent ran: the run did not reach the workflow:\n" + output(done)
    assert not starts_after_first_refusal(rows), "an agent started after the quota refusal"
    report = assert_stopped_for_quota(w, done, stated=RESETS)
    assert report.get("status") == "quota", report
    assert re.search(r"quota", str(report.get("reason")), re.I), report
    assert report.get("resetsAt") == RESETS, report
    refused = {str(r["task"]) for r in rows if r["ev"] == "error" and "usage limit" in r.get("text", "")}
    assert (report.get("result") or {}).get("failed") in (None, [], {}), "the refusal was counted as a failed task: %r" % (report.get("result"),)
    for task in refused:      # no retry: a refused task has one agent start per refused call, none later
        assert len([r for r in rows if r["ev"] == "start" and str(r["task"]) == task and r["type"] == "ck-implementer"]) <= 1
    assert_clean_target(w)
    assert_report_matches_git(w, report)


# --------------------------------------------------------------------------- TC-81


@pytest.mark.parametrize("case", ["implementer-with-a-commit", "conflict-resolution"])
def test_tc81_refusal_in_the_middle_of_a_task_leaves_a_landed_target_and_keeps_commits(tmp_path, case):
    if case == "implementer-with-a-commit":
        w = world(tmp_path, None, deps={2: [1], 3: [2], 4: [3]}, quota_after_commit="3")
    else:
        w = world(tmp_path, {"*": {"name": "conflict"}, "resolver": {"name": "quota_at", "n": 1}})
    done = w.run()
    rows = w.trace()
    assert [r for r in rows if r["ev"] == "start"], "no agent ran:\n" + output(done)
    assert not starts_after_first_refusal(rows), "an agent started after the quota refusal"
    report = assert_stopped_for_quota(w, done, stated=RESETS)
    assert report.get("status") == "quota", report
    assert_clean_target(w)
    assert_report_matches_git(w, report)
    assert report.get("resetsAt") == RESETS
    resume_argv(w, done)
    # the task commit of the refused implementer, or of the task that met the conflict, is still reachable from a branch
    commits = [r["commit"] for r in rows if r["ev"] == "end" and r.get("commit")]
    assert commits, "no implementer made a commit"
    unlanded = [c for c in commits if not git_ok(w.root, "merge-base", "--is-ancestor", c, w.tip())]
    assert unlanded, "every task commit is already landed: the stop did not interrupt a task"
    for sha in unlanded:
        assert git(w.root, "for-each-ref", "--contains", sha, "refs/heads").strip(), "the commit %s of an unfinished task is not reachable" % sha[:8]
    if case == "implementer-with-a-commit":
        assert 3 in numbers(report.get("unfinished"))
        assert {1, 2} <= landed(w.root), "tasks before the refused one were not kept"


def test_tc81_without_a_stated_time_the_report_invents_none(tmp_path):
    w = world(tmp_path, {"*": {"name": "quota_at", "n": 3}}, refusal_text=NO_TIME_TEXT)
    done = w.run()
    report = assert_stopped_for_quota(w, done, stated=None)
    assert report.get("status") == "quota", report
    assert report.get("resetsAt") in (None, ""), "a return time was invented: %r" % report.get("resetsAt")
    assert not re.search(r"20\d\d-\d\d-\d\d[T ]\d\d:\d\d", resume_text(w, done)), "the report names a return time though none was stated"
    assert_clean_target(w)


def resume_text(w: World, done: subprocess.CompletedProcess) -> str:
    """The lines of the run's output that are about the quota stop."""
    return "\n".join(line for line in output(done).splitlines() if re.search(r"quota|usage limit|return|resum|again|after", line, re.I))


# --------------------------------------------------------------------------- TC-82


def test_tc82_the_reported_resume_command_runs_only_unfinished_tasks_and_merges_each_once(tmp_path):
    w = world(tmp_path, {"*": {"name": "quota_at", "n": 3}})
    first = w.run()
    report = assert_stopped_for_quota(w, first, stated=RESETS)
    merged_before, unfinished = numbers(report.get("merged")), numbers(report.get("unfinished"))
    assert unfinished and merged_before | unfinished == ALL
    argv = resume_argv(w, first)
    restore_quota(w)
    seen = len(w.trace())
    second = w.run(argv)
    assert second.returncode == 0, "the resume command did not finish the run:\n" + output(second)
    started = {numbers([r["task"]]).pop() for r in w.trace()[seen:] if r["ev"] == "start" and r.get("task") is not None}
    assert started, "the resume started no agent"
    assert started <= unfinished, "the resume started agents for merged tasks: %s" % sorted(started - unfinished)
    assert landed(w.root) == ALL
    for task in sorted(ALL):
        assert times_landed(w.root, task) == 1, "task %d is merged %d times" % (task, times_landed(w.root, task))
    assert open_merges(w.root) == []
    final = w.result()
    assert final.get("status") == "complete", final
    assert numbers(final.get("merged")) == ALL


# --------------------------------------------------------------------------- TC-109


def refused_main(when: str, text: str = R.QUOTA_TEXT) -> dict:
    return {"text": text, "when": when, "task": "2"}


def test_tc109_the_main_agent_refused_before_the_workflow_starts(tmp_path):
    w = world(tmp_path, None, main_refusal=refused_main("before"))
    done = w.run()
    assert done.returncode == 4, "ck run must exit 4 when the main agent is refused for quota:\n" + output(done)
    assert_stopped_for_quota(w, done, stated=RESETS)
    assert w.trace() == [], "an agent ran though the main agent was refused before the workflow"
    assert open_merges(w.root) == []
    assert landed(w.root) == set()
    argv = resume_argv(w, done)
    restore_quota(w)
    second = w.run(argv)
    assert second.returncode == 0, "the resume command did not finish the run:\n" + output(second)
    assert landed(w.root) == ALL
    for task in sorted(ALL):
        assert times_landed(w.root, task) == 1, "task %d is merged %d times" % (task, times_landed(w.root, task))


def test_tc109_the_main_agent_refused_after_some_tasks_merged_but_before_a_result_exists(tmp_path):
    w = world(tmp_path, {"2": {"name": "sleep", "seconds": 60}}, deps={2: [1], 3: [2], 4: [3]}, main_refusal=refused_main("after-task-start"))
    done = w.run()
    assert done.returncode == 4, "ck run must exit 4 when the main agent is refused for quota:\n" + output(done)
    assert w.results() == [] or w.result().get("status") != "complete", "the killed run left a complete result"
    assert_stopped_for_quota(w, done, stated=RESETS)
    assert 1 in landed(w.root), "task 1 should have merged before the main agent was refused"
    assert open_merges(w.root) == [], "a checkout has a merge in progress: %s" % open_merges(w.root)
    assert git(w.integration_dir, "status", "--porcelain").strip() == ""
    merged_before = landed(w.root)
    assert merged_before != ALL
    argv = resume_argv(w, done)
    restore_quota(w)
    seen = len(w.trace())
    second = w.run(argv)
    assert second.returncode == 0, "the resume command did not finish the run:\n" + output(second)
    started = {numbers([r["task"]]).pop() for r in w.trace()[seen:] if r["ev"] == "start" and r.get("task") is not None}
    assert started and not started & merged_before, "the resume started agents for merged tasks: %s" % sorted(started & merged_before)
    assert landed(w.root) == ALL
    for task in sorted(ALL):
        assert times_landed(w.root, task) == 1, "task %d is merged %d times" % (task, times_landed(w.root, task))


def test_tc109_the_return_time_comes_from_usage_when_the_refusal_states_none(tmp_path):
    w = world(tmp_path, {"*": {"name": "quota_at", "n": 3, "usage": True}}, refusal_text=NO_TIME_TEXT)
    done = w.run()
    report = assert_stopped_for_quota(w, done, stated=USAGE_RESETS)
    assert report.get("status") == "quota", report
    assert report.get("resetsAt") == USAGE_RESETS, report
    assert_clean_target(w)


def test_tc109_a_refusal_of_the_main_agent_without_time_is_read_from_usage(tmp_path):
    usage = {"windows": [{"name": "Gemini weekly", "gemini": True, "remainingFraction": 0.0, "resetsAt": "2026-12-28T06:00:00Z"}]}
    w = world(tmp_path, None, main_refusal=refused_main("before", NO_TIME_TEXT), usage=usage)
    done = w.run()
    assert done.returncode == 4, "ck run must exit 4 for a quota stop, got %s:\n%s" % (done.returncode, output(done))
    assert "2026-12-28" in output(done), "the return time of the used-up window is not reported:\n" + output(done)
    assert open_merges(w.root) == []
