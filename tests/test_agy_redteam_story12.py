"""Red team of Story 12 (spec antigravity-compatibility, Task 70): TC-80 (12.1) and TC-82 (12.4).

Written from requirements.md only:
- 12.1 WHEN Antigravity reports that a quota limit is reached, THE SYSTEM SHALL start no further agents, not count the
  refusal as a failed attempt at a task, and end the run with the quota as the stated reason.
- 12.4 WHEN a stopped run is started again, THE SYSTEM SHALL NOT repeat tasks that were already merged.

Real boundaries: the real `ck run <spec> --harness antigravity` against the stand-in `agy` (which hosts the generated
workflow with scripted agents and reads `agy usage --json` from its scenario), a real git repository with the real
`spec-implement` workflow, real Node. Merge state, refs and reachability are read with plain git. Agent starts are read from
the run log `.ck/antigravity/runs/<run>.log` (the design lists "agent start" lines there), as a count relative to a baseline
run of the same spec that no quota touches, so the exact wording of a line does not matter. Nothing of `claude_kiro` is
imported or mocked.

Tests are named `test_tc80_redteam_<slug>` (12.1) and `test_tc82_redteam_<slug>` (12.4).
"""

import functools
import json
import re
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import pytest

import agy_helpers as H

TARGET = "integrate/mini"
QUOTA_EXIT = 4
GEMINI_USED_UP = {"windows": [
    {"name": "Gemini weekly", "gemini": True, "remainingFraction": 0.0, "resetsAt": "2026-12-27T00:00:00Z"},
    {"name": "Claude and GPT weekly", "gemini": False, "remainingFraction": 0.5, "resetsAt": "2026-12-27T00:00:00Z"}]}
CLAUDE_USED_UP = {"windows": [
    {"name": "Gemini weekly", "gemini": True, "remainingFraction": 0.9, "resetsAt": "2026-12-27T00:00:00Z"},
    {"name": "Claude and GPT weekly", "gemini": False, "remainingFraction": 0.0, "resetsAt": "2026-12-27T00:00:00Z"}]}


# --------------------------------------------------------------------------- a throwaway world


@dataclass
class World:
    env: "H.AgyEnv"
    ms: "H.MiniSpec"
    seen_runs: set = field(default_factory=set)

    @property
    def root(self) -> Path:
        return self.ms.root

    def git(self, *args: str, cwd: Optional[Path] = None) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=str(cwd or self.root), env=dict(self.env.env), capture_output=True, text=True)

    # ---- one `ck run`
    def run(self, plan: Optional[dict] = None, usage: Optional[dict] = None, *, command: Optional[List[str]] = None):
        self.env.set(agent_scripts=plan, usage=usage)
        argv = command or ["ck", "run", self.ms.spec, *H.CMD_RUN_HARNESS]
        done = self.env.run(argv, cwd=self.root, timeout=900)
        return Outcome(self, done)

    # ---- facts from git
    def merged(self) -> set:
        if self.git("rev-parse", "-q", "--verify", TARGET).returncode != 0:
            return set()
        return {n for n in self.ms.numbers
                if self.git("cat-file", "-e", "%s:src/mini/m%d.py" % (TARGET, n)).returncode == 0}

    def merges_of(self, n: int) -> int:
        """Commits (not merge commits) on the target that touch the module of task `n`."""
        if self.git("rev-parse", "-q", "--verify", TARGET).returncode != 0:
            return 0
        out = self.git("log", TARGET, "--no-merges", "--format=%H", "--", "src/mini/m%d.py" % n).stdout.split()
        return len(out)

    def open_merges(self) -> List[str]:
        found = []
        listing = self.git("worktree", "list", "--porcelain").stdout
        for line in listing.splitlines():
            if line.startswith("worktree "):
                where = Path(line[len("worktree "):])
                if where.is_dir() and self.git("rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=where).returncode == 0:
                    found.append(str(where))
        return found

    # ---- run files
    def new_runs(self) -> List[dict]:
        """Runs (result file and log text) that appeared since the last call, oldest first."""
        runs_dir = self.root / ".ck" / "antigravity" / "runs"
        files = sorted(runs_dir.glob("*.result.json"), key=lambda p: p.stat().st_mtime) if runs_dir.is_dir() else []
        fresh = []
        for path in files:
            if path.name in self.seen_runs:
                continue
            self.seen_runs.add(path.name)
            log = Path(str(path)[:-len(".result.json")] + ".log")
            fresh.append({"result": json.loads(path.read_text()), "log": log.read_text() if log.exists() else ""})
        return fresh


@dataclass
class Outcome:
    world: World
    done: subprocess.CompletedProcess

    @property
    def out(self) -> str:
        return self.done.stdout + self.done.stderr

    @property
    def code(self) -> int:
        return self.done.returncode

    @functools.cached_property
    def runs(self) -> List[dict]:
        # Read once and kept: new_runs() hands out each run file only once, so `result` and `log` share this list.
        return self.world.new_runs()

    @property
    def result(self) -> dict:
        runs = self.runs
        assert runs, "the run left no result file in .ck/antigravity/runs:\n" + self.out
        return runs[-1]["result"]

    @property
    def log(self) -> str:
        return "\n".join(r["log"] for r in self.runs)


def _world(tmp_path: Path, tasks: int = 3, deps=None) -> World:
    env = H.agy_env(tmp_path)
    installed = env.ck(*H.CMD_INSTALL)
    assert installed.returncode == 0, "install must work before a run:\n%s%s" % (installed.stdout, installed.stderr)
    return World(env, H.mini_spec(tmp_path, tasks, deps))


def _chain(n: int) -> dict:
    return {i: [i - 1] for i in range(2, n + 1)}


def _starts(log: str) -> int:
    return sum(1 for line in log.splitlines() if re.search(r"agent", line, re.I) and re.search(r"start", line, re.I))


def _ids(items) -> set:
    out = set()
    for item in items or []:
        if isinstance(item, dict):
            item = item.get("task", item.get("id"))
        out.add(str(item))
    return out


_BASELINES: Dict[tuple, int] = {}


def _baseline_starts(tmp_path: Path, tasks: int, deps) -> int:
    """Agent starts of a complete run of the same spec without any quota."""
    key = (tasks, tuple(sorted((k, tuple(v)) for k, v in (deps or {}).items())))
    if key not in _BASELINES:
        world = _world(tmp_path / "baseline", tasks, deps)
        done = world.run()
        assert done.code == 0, "the baseline run must complete:\n" + done.out
        assert world.merged() == set(world.ms.numbers), "the baseline run must merge every task"
        _BASELINES[key] = _starts(done.log)
    assert _BASELINES[key] >= tasks, "a complete run starts at least one agent per task"
    return _BASELINES[key]


def quota_at(n: int, tasks: Optional[str] = None) -> dict:
    return {tasks or "*": {"name": "quota_at", "n": n}}


# --------------------------------------------------------------------------- what every quota stop must show


def assert_quota_stop(done: Outcome, *, every_task_known: bool = True) -> dict:
    world = done.world
    assert done.code == QUOTA_EXIT, "a quota stop must exit %d, got %d:\n%s" % (QUOTA_EXIT, done.code, done.out)
    assert "quota" in done.out.lower(), "the run must name the quota as its reason:\n" + done.out
    assert "Traceback" not in done.out, done.out
    result = done.result
    assert result.get("status") == "quota", "the result must say quota, not %r" % (result.get("status"),)
    assert world.open_merges() == [], "a checkout is left with a merge in progress: %r" % (world.open_merges(),)
    merged_git = {str(n) for n in world.merged()}
    reported_merged, unfinished = _ids(result.get("merged")), _ids(result.get("unfinished"))
    assert reported_merged == merged_git, "the report says merged %s, git has %s" % (sorted(reported_merged), sorted(merged_git))
    if every_task_known:
        assert reported_merged | unfinished == {str(n) for n in world.ms.numbers}, (reported_merged, unfinished)
    assert not (reported_merged & unfinished), "a task is both merged and unfinished"
    resume = result.get("resume")
    assert isinstance(resume, str) and resume.strip(), "the result holds no resume command: %r" % (resume,)
    assert resume.strip() in done.out, "the run did not print the resume command %r:\n%s" % (resume, done.out)
    return result


def resume(world: World, result: dict, plan: Optional[dict] = None, usage: Optional[dict] = None) -> Outcome:
    """Run the reported resume command exactly as printed."""
    return world.run(plan, usage, command=shlex.split(result["resume"]))


def assert_each_task_merged_once(world: World) -> None:
    assert world.merged() == set(world.ms.numbers), "not every task is merged: %s" % sorted(world.merged())
    for n in world.ms.numbers:
        assert world.merges_of(n) == 1, "task %d is merged %d times" % (n, world.merges_of(n))


# --------------------------------------------------------------------------- 12.1: where the refusal falls


def test_tc80_redteam_a_refusal_at_the_first_agent_starts_nothing_more(tmp_path):
    world = _world(tmp_path, 3, _chain(3))
    done = world.run(quota_at(1))
    result = assert_quota_stop(done)
    assert _starts(done.log) == 1, "agents started after the refusal:\n" + done.log
    assert world.merged() == set(), "a task merged although the first agent was refused"
    assert _ids(result["unfinished"]) == {"1", "2", "3"}


@pytest.mark.parametrize("place", ["second", "middle", "penultimate", "last"])
def test_tc80_redteam_a_refusal_anywhere_in_a_chain_starts_no_further_agent(tmp_path, place):
    deps = _chain(3)
    total = _baseline_starts(tmp_path, 3, deps)
    k = {"second": 2, "middle": (total + 1) // 2, "penultimate": total - 1, "last": total}[place]
    world = _world(tmp_path, 3, deps)
    done = world.run(quota_at(k))
    assert_quota_stop(done)
    assert _starts(done.log) == k, "the %s agent (call %d of %d) was refused, yet %d agents started:\n%s" % (
        place, k, total, _starts(done.log), done.log)


def test_tc80_redteam_the_refused_call_is_not_a_failed_attempt(tmp_path):
    """An ordinary failure is retried (the call count rises); the quota refusal is not, and no task is reported failed."""
    world = _world(tmp_path, 2, _chain(2))
    done = world.run(quota_at(1))
    result = assert_quota_stop(done)
    assert _starts(done.log) == 1, "the refused call was tried again:\n" + done.log
    text = json.dumps(result.get("result")).lower()
    assert "failed" not in _ids((result.get("result") or {}).get("failed")), result
    assert not re.search(r'"(failed|blocked)"\s*:\s*\[\s*[^\]\s]', text), "a task is reported failed or blocked: %s" % text
    ordinary = _world(tmp_path / "ordinary", 2, _chain(2))
    again = ordinary.run({"*": {"name": "fail_first", "times": 1}})
    assert again.code == 0, "control: an ordinary failure must be retried and the run complete:\n" + again.out
    assert _starts(again.log) > _baseline_starts(tmp_path, 2, _chain(2)), "control: the failed call was not retried"


def test_tc80_redteam_several_parallel_agents_refused_at_once(tmp_path):
    world = _world(tmp_path, 4)
    done = world.run(quota_at(1))
    result = assert_quota_stop(done)
    assert _starts(done.log) <= 4, "more agents started than there are tasks:\n" + done.log
    assert world.merged() == set()
    assert _ids(result["unfinished"]) == {"1", "2", "3", "4"}


def test_tc80_redteam_a_refusal_in_one_task_while_the_others_land(tmp_path):
    """Task 2's agent is refused while tasks 1 and 3 work and land: each of them is either landed whole or not at all."""
    world = _world(tmp_path, 3)
    done = world.run(quota_at(1, tasks="2"))
    result = assert_quota_stop(done)
    assert "2" in _ids(result["unfinished"]), result
    assert 2 not in world.merged()
    for n in world.merged():
        assert world.merges_of(n) == 1, "task %d landed %d times" % (n, world.merges_of(n))
        tree = world.git("ls-tree", "-r", "--name-only", TARGET).stdout.split()
        assert "src/mini/m%d.py" % n in tree
    status = world.git("status", "--porcelain", cwd=world.root / ".ck" / "worktrees" / "mini-integration"
                       if (world.root / ".ck" / "worktrees" / "mini-integration").is_dir() else world.root).stdout
    assert "UU " not in status and "AA " not in status, "conflict markers left in the target:\n" + status


def test_tc80_redteam_an_unattended_usage_window_alone_is_a_quota_stop(tmp_path):
    """Antigravity can report the limit as a used-up Gemini window while the agent's error text says nothing of quota."""
    world = _world(tmp_path, 2, _chain(2))
    done = world.run({"*": {"name": "fail_first", "times": 1}}, GEMINI_USED_UP)
    assert_quota_stop(done)
    assert _starts(done.log) <= 1, "agents started after the limit was reported:\n" + done.log
    assert "2026-12-27" in done.out or "reset" in done.out.lower() or "return" in done.out.lower(), \
        "the stated return time is not reported:\n" + done.out


def test_tc80_redteam_a_used_up_claude_window_is_not_a_quota_stop(tmp_path):
    """Claude and GPT have their own quota; a failure while only that window is empty is an ordinary failure."""
    world = _world(tmp_path, 2, _chain(2))
    done = world.run({"*": {"name": "fail_first", "times": 1}}, CLAUDE_USED_UP)
    assert done.code != QUOTA_EXIT, "a used-up Claude window ended the run as a quota stop:\n" + done.out
    assert done.code == 0, "the run must retry the failed call and complete:\n" + done.out
    assert world.merged() == set(world.ms.numbers)
    assert done.result.get("status") != "quota"


def test_tc80_redteam_a_failing_test_that_only_talks_about_quota_is_not_a_quota_stop(tmp_path):
    """A test named test_quota_limit_reached that fails with 'Gemini quota limit reached' is task output, not Antigravity's report."""
    world = _world(tmp_path, 3)
    (world.root / "tests" / "test_m2.py").write_text(
        "def test_quota_limit_reached():\n    from mini.m2 import value\n"
        "    assert value() == 99, 'Gemini quota limit reached: you have used all of your usage'\n")
    world.git("add", "-A")
    world.git("commit", "-qm", "a test that talks about quota")
    done = world.run()
    assert done.code != QUOTA_EXIT, "text about quota in a failing test stopped the run:\n" + done.out
    assert done.result.get("status") != "quota", done.result
    assert {1, 3} <= world.merged(), "the other tasks must still run and merge; merged: %s" % sorted(world.merged())


def test_tc80_redteam_a_refusal_that_is_not_about_quota_does_not_stop_the_run(tmp_path):
    """A plain model refusal ('I can't help with that request') is a failed attempt, never a quota stop."""
    world = _world(tmp_path, 2, _chain(2))
    done = world.run({"1": {"name": "refused"}})
    assert done.code != QUOTA_EXIT, "an ordinary refusal ended the run as a quota stop:\n" + done.out
    assert done.result.get("status") != "quota"


# --------------------------------------------------------------------------- 12.4: a restart never repeats merged tasks


@pytest.mark.parametrize("place", ["first", "second", "middle", "penultimate", "last"])
def test_tc82_redteam_resuming_after_a_refusal_anywhere_merges_each_task_once(tmp_path, place):
    deps = _chain(3)
    total = _baseline_starts(tmp_path, 3, deps)
    k = {"first": 1, "second": 2, "middle": (total + 1) // 2, "penultimate": total - 1, "last": total}[place]
    world = _world(tmp_path, 3, deps)
    stopped = world.run(quota_at(k))
    result = assert_quota_stop(stopped)
    before = world.merged()
    resumed = resume(world, result)
    assert resumed.code == 0, "the resume command did not finish the run:\n" + resumed.out
    assert_each_task_merged_once(world)
    assert resumed.result.get("status") == "complete"
    if before:
        assert _starts(resumed.log) < total, "the resume started as many agents (%d) as a whole run (%d)" % (_starts(resumed.log), total)
    for n in before:
        lines = [l for l in resumed.log.splitlines()
                 if re.search(r"agent", l, re.I) and re.search(r"start", l, re.I) and re.search(r"task[ -]%d\b" % n, l, re.I)]
        assert not lines, "the resume started an agent for task %d, which was merged before:\n%s" % (n, "\n".join(lines))


def test_tc82_redteam_a_second_refusal_during_the_resume_loses_and_repeats_nothing(tmp_path):
    deps = _chain(3)
    total = _baseline_starts(tmp_path, 3, deps)
    world = _world(tmp_path, 3, deps)
    first = world.run(quota_at(max(2, total // 2)))
    first_result = assert_quota_stop(first)
    merged_first = world.merged()
    # The limit is still there when the person resumes: the resume is refused at its very first agent.
    second = resume(world, first_result, quota_at(1))
    second_result = assert_quota_stop(second)
    assert _starts(second.log) == 1, "the refused resume started more agents:\n" + second.log
    assert world.merged() == merged_first, "a refused resume changed what is merged"
    for n in merged_first:
        assert world.merges_of(n) == 1
    # A third start with quota restored finishes the work and merges each task exactly once.
    third = resume(world, second_result)
    assert third.code == 0, "the second resume command did not finish the run:\n" + third.out
    assert_each_task_merged_once(world)


def test_tc82_redteam_two_refusals_at_different_points_of_one_resume_chain(tmp_path):
    """The resume is itself refused after it merged one more task: the next resume repeats neither."""
    deps = _chain(3)
    total = _baseline_starts(tmp_path, 3, deps)
    world = _world(tmp_path, 3, deps)
    first = world.run(quota_at(1))
    r1 = assert_quota_stop(first)
    again = resume(world, r1, quota_at(max(2, total // 3)))
    r2 = assert_quota_stop(again)
    assert world.merged() >= set(), world.merged()
    done = resume(world, r2)
    assert done.code == 0, done.out
    assert_each_task_merged_once(world)


def test_tc82_redteam_the_resume_command_works_from_the_checkout_it_names_and_is_not_taken_from_old_output(tmp_path):
    """Feed the system's own output back: the printed command, run twice in a row, merges nothing twice."""
    world = _world(tmp_path, 3)
    stopped = world.run(quota_at(2))
    result = assert_quota_stop(stopped)
    command = shlex.split(result["resume"])
    finished = world.run(None, None, command=command)
    assert finished.code == 0, finished.out
    assert_each_task_merged_once(world)
    heads = world.git("rev-parse", TARGET).stdout
    once_more = world.run(None, None, command=command)
    assert once_more.code == 0, "starting a finished spec again must succeed:\n" + once_more.out
    assert _starts(once_more.log) == 0, "a finished spec started agents again:\n" + once_more.log
    assert world.git("rev-parse", TARGET).stdout == heads, "starting a finished spec again moved the target"
    assert_each_task_merged_once(world)


def test_tc82_redteam_a_stop_with_parallel_tasks_merged_resumes_only_the_rest(tmp_path):
    world = _world(tmp_path, 4)
    stopped = world.run(quota_at(1, tasks="3"))
    result = assert_quota_stop(stopped)
    merged_before = world.merged()
    assert 3 not in merged_before
    resumed = resume(world, result)
    assert resumed.code == 0, resumed.out
    assert_each_task_merged_once(world)
    for n in merged_before:
        lines = [l for l in resumed.log.splitlines()
                 if re.search(r"agent", l, re.I) and re.search(r"start", l, re.I) and re.search(r"task[ -]%d\b" % n, l, re.I)]
        assert not lines, "task %d was merged before the stop yet got an agent again:\n%s" % (n, "\n".join(lines))
