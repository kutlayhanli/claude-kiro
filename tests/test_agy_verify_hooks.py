"""The Done check and the end-of-turn check through the installed hooks (spec antigravity-compatibility, Task 37).

TC-44 to TC-48 (requirements 7.1 to 7.6). The real `ck antigravity install` puts the plugin into a throwaway HOME; the
hooks it installed are fired the way `agy` fires them (tests/agy_hooks.py), against a throwaway git project whose
tasks have real pytest Verify commands. Each task's test file appends a line to a counter file outside the repository
when it runs, so "ran exactly once" is counted, not guessed. A slow gate is a test that sleeps; `CK_AGY_HOOK_TIMEOUT_S`
shortens the budget the hooks believe they have. Nothing of `claude_kiro` is mocked or imported here.
"""

import json
import os
import re
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set

import pytest

import agy_helpers as H
import agy_hooks as K
from unattended_helpers import commit_all, git

POST_INVOCATION = "PostInvocation"
SPEC = "mini"
TASKS_MD = "specs/mini/tasks.md"
SHORT_TIMEOUT_S = 25          # the hook budget the slow-gate tests give the hooks
SLEEP_S = 120                 # how long a slow gate's test runs: far past the budget


# --------------------------------------------------------------------------- the sample project


class Project:
    """An installed plugin and a git project with tasks 1 to 3, each with a counter-writing test."""

    def __init__(self, env: H.AgyEnv, repo: Path, counters: Path):
        self.env = env
        self.repo = repo
        self.counters = counters

    def count(self, n: int) -> int:
        """How many times task n's test ran (lines in its counter file)."""
        path = self.counters / ("m%d" % n)
        return len(path.read_text().splitlines()) if path.exists() else 0

    def all_counts(self) -> Dict[int, int]:
        return {n: self.count(n) for n in (1, 2, 3)}


def _module_test(counters: Path, n: int, sleep: bool) -> str:
    return ("import time\n\n\ndef test_m%d():\n    with open(%r, 'a') as f:\n        f.write('x\\n')\n%s"
            "    from mini.m%d import value\n    assert value() == %d\n"
            % (n, str(counters / ("m%d" % n)), "    time.sleep(%d)\n" % SLEEP_S if sleep else "", n, n))


def project(tmp_path: Path, *, red: Iterable[int] = (), slow: Iterable[int] = ()) -> Project:
    """Install the plugin, then build the project. Tasks in `red` return the wrong value; tasks in `slow` sleep first."""
    env = H.agy_env(tmp_path)
    done = env.ck(*H.CMD_INSTALL)
    assert done.returncode == 0, "ck antigravity install must install the plugin:\n" + done.stdout + done.stderr
    m = H.mini_spec(tmp_path, 3)
    repo = m.root
    counters = tmp_path / "counters"
    counters.mkdir()
    (repo / ".gitignore").write_text(".ck/\n__pycache__/\n.pytest_cache/\n")
    for n in (1, 2, 3):
        (repo / "tests" / ("test_m%d.py" % n)).write_text(_module_test(counters, n, n in set(slow)))
        (repo / "src" / "mini" / ("m%d.py" % n)).write_text("def value():\n    return %d\n" % (99 if n in set(red) else n))
    commit_all(repo, "implement the modules")
    return Project(env, repo, counters)


def done_edit(n: int) -> dict:
    return {"Path": TASKS_MD, "Target": "### Task %d: Module %d\n**Status:** Not Started" % (n, n),
            "Replacement": "### Task %d: Module %d\n**Status:** Done" % (n, n)}


def done_sed(n: int) -> dict:
    return {"CommandLine": "sed -i '/^### Task %d:/,/^---/ s/\\*\\*Status:\\*\\* Not Started/**Status:** Done/' %s" % (n, TASKS_MD)}


def mark_done(p: Project, n: int, how: str = "edit", *, cwd: Optional[Path] = None, sub: bool = False,
              extra_env: Optional[dict] = None) -> K.ToolOutcome:
    """Mark task n Done through the tool call `agy` would make, hooks included."""
    work = cwd or p.repo
    name, args = ("edit_file", done_edit(n)) if how == "edit" else ("run_command", done_sed(n))
    out = K.tool_call(p.env, name, args, cwd=work, sub=sub, extra_env=extra_env)
    assert out.executed, "the Done mark itself must run: %r" % out.result
    assert re.search(r"### Task %d:[^\n]*\n\*\*Status:\*\* Done" % n, (work / TASKS_MD).read_text()), "the task is not marked Done"
    return out


def mark_done_unseen(work: Path, n: int) -> None:
    """Mark task n Done the way no hook sees: a plain file write by the test."""
    path = work / TASKS_MD
    path.write_text(path.read_text().replace("### Task %d: Module %d\n**Status:** Not Started" % (n, n),
                                             "### Task %d: Module %d\n**Status:** Done" % (n, n)))


def stop_check(p: Project, invocation: int, *, cwd: Optional[Path] = None, extra_env: Optional[dict] = None):
    """Fire `PostInvocation` of the main agent. Returns (hook runs, combined answer)."""
    work = cwd or p.repo
    payload = {"hookEventName": POST_INVOCATION, "cwd": str(work), "workspacePaths": [str(work)],
               "rootConversationId": K.ROOT_CONVERSATION, "conversationId": K.ROOT_CONVERSATION,
               "invocationNum": invocation}
    runs = K.run_hooks(p.env, POST_INVOCATION, payload, extra_env=extra_env)
    assert runs, "the installed hooks.json has no %s hook" % POST_INVOCATION
    return runs, K._combine(runs)


def texts(value) -> List[str]:
    """Every string inside an answer."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [t for v in value.values() for t in texts(v)]
    if isinstance(value, list):
        return [t for v in value for t in texts(v)]
    return []


def named(text: str) -> Set[int]:
    """Task numbers a message names: `Task 1`, `Task 1, 2`, `--task 1`."""
    found: Set[int] = set()
    for group in re.findall(r"[Tt]asks?\s+(\d+(?:\s*,\s*\d+)*)", text):
        found.update(int(x) for x in re.findall(r"\d+", group))
    found.update(int(x) for x in re.findall(r"--task\s+(\d+)", text))
    return found


def processes_in(directory: Path) -> List[int]:
    """Live, non-zombie processes whose working directory is `directory` or below it."""
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            cwd = Path(os.readlink(entry / "cwd"))
            state = (entry / "stat").read_text().rsplit(")", 1)[-1].split()[0]
        except (OSError, IndexError):
            continue
        if state != "Z" and (cwd == directory or directory in cwd.parents):
            found.append(int(entry.name))
    return found


# --------------------------------------------------------------------------- TC-44


@pytest.mark.parametrize("how", ["edit", "sed"])
def test_tc44_done_mark_runs_the_verify_once_and_asks_for_nothing(tmp_path, how):
    p = project(tmp_path)
    out = mark_done(p, 1, how)
    assert p.count(1) == 1, "the Verify of the task must run exactly once, ran %d times" % p.count(1)
    assert p.count(2) == 0 and p.count(3) == 0, "only the marked task is gated"
    assert out.result == out.real_result, "a green gate asks the agent for nothing, got: %r" % out.result
    assert all(not r.failed and not r.timed_out for r in out.hook_runs)
    assert out.leftover == []


# --------------------------------------------------------------------------- TC-45


@pytest.mark.parametrize("how", ["edit", "sed"])
def test_tc45_red_gate_follows_the_original_result_with_the_failing_test(tmp_path, how):
    p = project(tmp_path, red=[1])
    out = mark_done(p, 1, how)
    assert p.count(1) == 1
    assert out.result.startswith(out.real_result), "the tool's own result must come first: %r" % out.result
    appended = out.result[len(out.real_result):]
    assert "test_m1" in appended, "the failing test must be named after the original result: %r" % appended
    assert re.search(r"fail", appended, re.I), appended


# --------------------------------------------------------------------------- TC-46


def test_tc46_gate_longer_than_the_budget_is_unverified_with_the_command_and_leaves_nothing_running(tmp_path):
    p = project(tmp_path, slow=[1])
    out = mark_done(p, 1, "edit", extra_env={H.ENV_HOOK_TIMEOUT: str(SHORT_TIMEOUT_S)})
    assert p.count(1) == 1, "the gate must have started"
    assert not any(r.timed_out for r in out.hook_runs), "the hook must answer before its own timeout, not be killed"
    assert out.elapsed < SHORT_TIMEOUT_S, "the answer must come before the timeout (%ds), took %.1fs" % (SHORT_TIMEOUT_S, out.elapsed)
    assert out.result.startswith(out.real_result)
    appended = out.result[len(out.real_result):]
    assert "unverified" in appended.lower(), appended
    assert "ck gate %s --task 1" % SPEC in appended, appended
    assert not re.search(r"gate passed|\u2713|\bPASS\b", appended), "a gate that did not finish must not be reported as a pass: %r" % appended
    assert out.leftover == [], "processes left behind by the hook: %r" % out.leftover
    assert processes_in(p.repo) == [], "the gate left processes running in the project: %r" % processes_in(p.repo)


# --------------------------------------------------------------------------- TC-47


def test_tc47_turn_end_names_the_failed_and_the_never_gated_task_only(tmp_path):
    p = project(tmp_path, red=[1])
    mark_done(p, 3)                                  # gate passed
    mark_done(p, 1)                                  # gate failed
    mark_done_unseen(p.repo, 2)                      # marked Done by a write no hook saw: never gated
    before = p.all_counts()
    assert before == {1: 1, 2: 0, 3: 1}, before

    runs, answer = stop_check(p, 0)
    assert all(not r.failed and not r.timed_out for r in runs), [(r.exit_code, r.stderr) for r in runs]
    said = "\n".join(texts(answer))
    assert named(said) == {1, 2}, "the failed and the never-gated task are named, the passed one is not: %r" % said
    assert answer.get("decision") != "block" and "terminationBehavior" not in answer, "the stop must not be blocked: %r" % answer
    assert p.all_counts() == before, "the end-of-turn check must not run any test"

    _runs, again = stop_check(p, 1)                  # a later response of the same turn, nothing changed
    assert named("\n".join(texts(again))) == set(), "the same tasks are not announced twice in one turn: %r" % again
    assert again.get("decision") != "block" and "terminationBehavior" not in again

    _runs, next_turn = stop_check(p, 0)              # a new turn starts at invocationNum 0
    assert named("\n".join(texts(next_turn))) == {1, 2}, next_turn
    assert p.all_counts() == before


def test_tc47_linked_worktree_names_only_a_gate_that_ran_out_of_time(tmp_path):
    p = project(tmp_path, slow=[1])
    made = p.env.ck("worktree", "create", SPEC, "1", cwd=p.repo)
    assert made.returncode == 0, made.stdout + made.stderr
    wt = p.repo / ".ck" / "worktrees" / ("%s-task-1" % SPEC)
    assert wt.is_dir()

    # the subagent's edit in its task worktree: the gate does not finish within the budget
    out = mark_done(p, 1, "edit", cwd=wt, sub=True, extra_env={H.ENV_HOOK_TIMEOUT: str(SHORT_TIMEOUT_S)})
    assert "unverified" in out.result[len(out.real_result):].lower(), out.result
    # and a Done mark in the same worktree that no hook saw: its gate never ran
    mark_done_unseen(wt, 3)
    assert p.count(1) == 1 and p.count(3) == 0

    runs, answer = stop_check(p, 0, cwd=p.repo)      # the main agent's turn ends in the main checkout
    assert all(not r.failed and not r.timed_out for r in runs)
    said = "\n".join(texts(answer))
    assert named(said) == {1}, "only the task whose gate did not finish is named: %r" % said
    assert "gate did not finish" in said, said
    assert answer.get("decision") != "block" and "terminationBehavior" not in answer
    assert p.count(1) == 1 and p.count(3) == 0, "the end-of-turn check must not run any test"


def test_tc47_linked_worktree_task_that_never_ran_a_gate_is_not_named(tmp_path):
    p = project(tmp_path)
    made = p.env.ck("worktree", "create", SPEC, "1", cwd=p.repo)
    assert made.returncode == 0, made.stdout + made.stderr
    wt = p.repo / ".ck" / "worktrees" / ("%s-task-1" % SPEC)
    mark_done(p, 2, "edit", cwd=wt, sub=True)        # a passing gate makes the worktree known to the session
    mark_done_unseen(wt, 3)                          # Done, gate never ran
    _runs, answer = stop_check(p, 0, cwd=p.repo)
    assert named("\n".join(texts(answer))) == set(), "work in flight in a task worktree is not named: %r" % answer
    assert answer.get("decision") != "block" and "terminationBehavior" not in answer


# --------------------------------------------------------------------------- TC-48


def test_tc48_crashing_checks_change_nothing_and_landing_refuses_the_red_task(tmp_path):
    p = project(tmp_path, red=[1])
    made = p.env.ck("worktree", "create", SPEC, "1", cwd=p.repo)
    assert made.returncode == 0, made.stdout + made.stderr
    wt = p.repo / ".ck" / "worktrees" / ("%s-task-1" % SPEC)
    crash = K.ck_dies(p.env)

    out = mark_done(p, 1, "edit", cwd=wt, sub=True, extra_env=crash)
    assert out.decision == "allow" and out.result == out.real_result, "a crashed Done check must leave the result alone: %r" % out.result
    assert p.count(1) == 0, "the crashed check ran no gate"

    runs, answer = stop_check(p, 0, cwd=p.repo, extra_env=crash)
    assert all(not r.timed_out for r in runs)
    assert answer.get("decision") != "block" and "terminationBehavior" not in answer, answer
    assert named("\n".join(texts(answer))) == set(), "a crashed Stop check names nothing: %r" % answer

    # the session goes on: the work is committed in the task worktree, and landing runs the gate itself
    commit_all(wt, "task 1: marked done")
    before = git(p.repo, "rev-parse", "HEAD").strip()
    landed = p.env.ck("worktree", "land", SPEC, "1", "--gate", "--json", cwd=p.repo)
    assert landed.returncode == 1, "landing must refuse the red task (exit 1):\n" + landed.stdout + landed.stderr
    data = json.loads(landed.stdout)
    states = {t["task"]: t["state"] for t in data["tasks"]}
    assert states.get("1") == "RED", states
    assert git(p.repo, "rev-parse", "HEAD").strip() == before, "the red task must stay off the target branch"
    assert p.count(1) >= 1, "landing ran the task's gate"
