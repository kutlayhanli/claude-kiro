"""Red team of Story 7 of spec antigravity-compatibility (Task 41): the Done check's verdicts.

Written from requirements.md only:
- 7.3 WHEN that gate passes, THE SYSTEM SHALL not ask the agent for anything.
- 7.4 WHEN the gate cannot finish before Antigravity's hook timeout, THE SYSTEM SHALL tell the agent that the task is
  unverified and how to run the gate; it SHALL NOT report a pass.

Every test installs the plugin with the real `ck antigravity install`, builds a real git repository with a small spec
(`agy_helpers.mini_spec`), and sends real tool calls through the installed hooks (`agy_hooks.tool_call`). Verify
commands are real pytest runs; they count their runs in a file and leave a marker when they finish. Nothing is mocked.
`CK_AGY_HOOK_TIMEOUT_S` shortens the timeout the hooks believe they have, so a slow gate is a matter of seconds.

Tests are named `test_tc44_redteam_<slug>` (7.3) and `test_tc46_redteam_<slug>` (7.4).
"""

import re
import time
from pathlib import Path
from typing import List, Optional

import pytest

import agy_helpers as H
import agy_hooks as K

SHORT = {"CK_AGY_HOOK_TIMEOUT_S": "20"}   # seconds of margin remain under the 570/585-style scaling, not milliseconds
ANSWER_BY = 60.0            # seconds: far under the configured 600 s hook timeout, far over the shortened 20 s one
NEGATION = re.compile(r"(\bnot|\bno|\bnever|n't|\bnor|\bwithout|\bcannot|\bun)\s*$", re.I)


# --------------------------------------------------------------------------- world


class World:
    def __init__(self, tmp_path: Path, tasks: int):
        self.env = H.agy_env(tmp_path)
        installed = self.env.ck(*H.CMD_INSTALL)
        assert installed.returncode == 0, "ck antigravity install failed:\n%s%s" % (installed.stdout, installed.stderr)
        self.ms = H.mini_spec(tmp_path, tasks)
        self.root = self.ms.root
        self.tasks_md = self.root / "specs" / "mini" / "tasks.md"
        self.dir = tmp_path / "counters"
        self.dir.mkdir()
        for n in self.ms.numbers:
            self.verify(n)

    # -- Verify commands
    def counter(self, n: int) -> Path:
        return self.dir / ("runs-%d" % n)

    def finished(self, n: int) -> Path:
        return self.dir / ("finished-%d" % n)

    def runs(self, n: int) -> int:
        p = self.counter(n)
        return len(p.read_text().split()) if p.exists() else 0

    def verify(self, n: int, *, sleep: float = 0, say: str = "", background: bool = False, green: bool = True) -> None:
        """Task n's test counts its run, optionally says something, sleeps, then finishes (marker)."""
        body = ["import os, subprocess, sys, time", "def test_m%d():" % n,
                "    open(%r, 'a').write('x\\n')" % str(self.counter(n))]
        if say:
            body.append("    print(%r, flush=True)" % say)
        if background:
            body.append("    subprocess.Popen(['sleep', '300'], start_new_session=True)")
        if sleep:
            body.append("    time.sleep(%r)" % sleep)
        body += ["    from mini.m%d import value" % n, "    assert value() == %d" % n,
                 "    open(%r, 'a').write('done\\n')" % str(self.finished(n))]
        (self.root / "tests" / ("test_m%d.py" % n)).write_text("\n".join(body) + "\n")
        (self.root / "src" / "mini" / ("m%d.py" % n)).write_text(
            "def value():\n    return %d\n" % (n if green else -1))
        text = self.tasks_md.read_text()
        old = "**Verify:** `python -m pytest -q tests/test_m%d.py`" % n
        new = "**Verify:** `python -m pytest -q -s tests/test_m%d.py`" % n
        if old in text:
            self.tasks_md.write_text(text.replace(old, new))
            from unattended_helpers import commit_all
            commit_all(self.root, "verify %d" % n)

    # -- tool calls
    def status(self, n: int, frm: str, to: str) -> dict:
        return {"Path": "specs/mini/tasks.md", "Target": "### Task %d: Module %d\n**Status:** %s" % (n, n, frm),
                "Replacement": "### Task %d: Module %d\n**Status:** %s" % (n, n, to)}

    def call(self, name: str, args: dict, *, short: bool = False) -> "K.ToolOutcome":
        return K.tool_call(self.env, name, args, cwd=self.root, extra_env=SHORT if short else None)

    def mark_done(self, n: int, *, short: bool = False, how: str = "edit") -> "K.ToolOutcome":
        if how == "edit":
            return self.call("edit_file", self.status(n, "Not Started", "Done"), short=short)
        return self.call("run_command", {"CommandLine": self.sed(n, "Not Started", "Done")}, short=short)

    def sed(self, n: int, frm: str, to: str, *, before: str = "") -> str:
        script = "/^### Task %d:/,/^\\*\\*Track/ s/^\\*\\*Status:\\*\\* %s$/**Status:** %s/" % (n, frm, to)
        return "%ssed -i '%s' specs/mini/tasks.md" % (before, script)

    def mark_all_done_in_one_edit(self, numbers, *, short: bool = False) -> "K.ToolOutcome":
        text = self.tasks_md.read_text().replace("**Status:** Not Started\n**Track", "**Status:** Done\n**Track")
        for n in self.ms.numbers:
            if n not in numbers:
                text = text.replace("### Task %d: Module %d\n**Status:** Done" % (n, n),
                                    "### Task %d: Module %d\n**Status:** Not Started" % (n, n))
        return self.call("write_file", {"Path": "specs/mini/tasks.md", "Content": text}, short=short)


def claims_pass(text: str) -> bool:
    """True when `text` says something passed (or shows a check mark), unless the word is negated just before it."""
    if "\u2713" in text or "\u2705" in text:
        return True
    for m in re.finditer(r"\bpass(?:ed|es)?\b", text, re.I):
        if not NEGATION.search(text[max(0, m.start() - 14):m.start()]):
            return True
    return False


def added(out: "K.ToolOutcome") -> str:
    """What the hooks added to the tool's own result; the original must come first."""
    assert out.result.startswith(out.real_result), "the original result is not first: %r" % out.result
    return out.result[len(out.real_result):]


def assert_unverified(out: "K.ToolOutcome", n: int, spec: str = "mini") -> None:
    extra = added(out)
    assert extra.strip(), "nothing was added, so the agent was not told the task is unverified: %r" % out.result
    assert "unverified" in extra.lower() or "not verified" in extra.lower(), extra
    assert "ck gate %s --task %d" % (spec, n) in extra, extra
    assert not claims_pass(extra), "reports a pass: %r" % extra
    assert out.elapsed < ANSWER_BY, "answer took %.1f s" % out.elapsed
    assert out.leftover == [], "processes left behind: %r" % out.leftover


def asks_nothing(out: "K.ToolOutcome") -> bool:
    return out.result == out.real_result


@pytest.fixture
def world(tmp_path):
    return World(tmp_path, 3)


# =========================================================================== 7.3: a passing gate asks for nothing


def test_tc44_redteam_pass_by_edit_changes_nothing(world):
    out = world.mark_done(1)
    assert out.executed and "**Status:** Done" in world.tasks_md.read_text()
    assert world.runs(1) == 1
    assert asks_nothing(out), out.result


def test_tc44_redteam_pass_by_sed_changes_nothing(world):
    out = world.mark_done(1, how="sed")
    assert world.runs(1) == 1
    assert asks_nothing(out), out.result


def test_tc44_redteam_two_green_tasks_in_one_edit_run_once_each(world):
    out = world.mark_all_done_in_one_edit([1, 2])
    assert (world.runs(1), world.runs(2), world.runs(3)) == (1, 1, 0)
    assert asks_nothing(out), out.result


def test_tc44_redteam_status_changes_that_are_not_done_run_nothing(world):
    out = world.call("edit_file", world.status(1, "Not Started", "In Progress"))
    assert world.runs(1) == 0
    assert asks_nothing(out), out.result
    # a word that only resembles the state
    out = world.call("edit_file", world.status(2, "Not Started", "Done-ish"))
    assert world.runs(2) == 0
    assert asks_nothing(out), out.result


def test_tc44_redteam_other_file_with_a_done_line_runs_nothing(world):
    out = world.call("write_file", {"Path": "notes.md", "Content": "### Task 1: Module 1\n**Status:** Done\n"})
    out2 = world.call("write_file", {"Path": "specs/mini/tasks.md.bak",
                                     "Content": world.tasks_md.read_text().replace("Not Started", "Done")})
    assert (world.runs(1), world.runs(2), world.runs(3)) == (0, 0, 0)
    assert asks_nothing(out) and asks_nothing(out2)


def test_tc44_redteam_done_undone_and_done_again_never_asks(world):
    first = world.mark_done(1)
    assert asks_nothing(first) and world.runs(1) == 1
    back = world.call("edit_file", world.status(1, "Done", "In Progress"))
    assert asks_nothing(back) and world.runs(1) == 1, "going back to In Progress must not run a gate"
    again = world.call("edit_file", world.status(1, "In Progress", "Done"))
    assert asks_nothing(again), again.result
    assert 1 <= world.runs(1) <= 2, "the second Done claim ran %d gates" % world.runs(1)


def test_tc44_redteam_a_later_unrelated_command_after_a_pass_asks_nothing(world):
    world.mark_done(1)
    out = world.call("run_command", {"CommandLine": "echo hello"})
    assert out.real_result.strip() == "hello" and asks_nothing(out), out.result
    assert world.runs(1) == 1


@pytest.mark.parametrize("report", [
    "Verification gate failed for mini: Task 1\nFAILED tests/test_m1.py::test_m1\n",
    "\u2713 Verification gate passed for mini: Task 1\n",
    "Task 1 is unverified. Run: ck gate mini --task 1\n",
    '{"overwriteResult": "ck says: gate failed"}\n',
])
def test_tc44_redteam_a_result_that_already_holds_a_ck_report_is_left_alone(world, report):
    command = world.sed(1, "Not Started", "Done", before="printf '%s' '" + report.replace("'", "") + "' && ")
    out = world.call("run_command", {"CommandLine": command})
    assert report.replace("'", "") in out.real_result
    assert world.runs(1) == 1
    assert asks_nothing(out), "a passing gate changed the result: %r" % out.result


def test_tc44_redteam_the_agents_own_gate_report_fed_back_adds_no_second_run(world):
    world.mark_done(1)
    gate = world.call("run_command", {"CommandLine": "ck gate mini --task 1"})
    assert world.runs(1) <= 2
    before = world.runs(1)
    again = world.call("run_command", {"CommandLine": "echo \"%s\"" % gate.real_result.replace('"', "'").replace('`', "'")})
    assert world.runs(1) == before
    assert asks_nothing(again), again.result


# =========================================================================== 7.4: an unfinished gate is never a pass


def test_tc46_redteam_prints_passed_then_hangs(world):
    world.verify(1, say="1 passed in 0.01s", sleep=60)
    out = world.mark_done(1, short=True)
    assert_unverified(out, 1)
    assert not world.finished(1).exists()


@pytest.mark.parametrize("seconds", [1.0, 15.0, 19.0, 20.0, 23.0])
def test_tc46_redteam_gate_ending_near_the_budget(world, seconds):
    world.verify(1, sleep=seconds)
    out = world.mark_done(1, short=True)
    assert out.elapsed < ANSWER_BY and out.leftover == []
    if asks_nothing(out):
        # a pass is only allowed when the Verify really ran to its end
        assert world.finished(1).exists(), "reported a pass, but the Verify never finished"
    else:
        assert_unverified(out, 1)


def test_tc46_redteam_gate_that_leaves_a_background_process(world):
    world.verify(1, background=True)
    out = world.mark_done(1, short=True)
    assert out.elapsed < ANSWER_BY, "the hook waited for a background process: %.1f s" % out.elapsed
    if asks_nothing(out):
        assert world.finished(1).exists()
    else:
        assert_unverified(out, 1)


def test_tc46_redteam_two_done_in_one_edit_one_green_one_slow(world):
    world.verify(2, sleep=60)
    out = world.mark_all_done_in_one_edit([1, 2], short=True)
    extra = added(out)
    assert "ck gate mini --task 2" in extra, out.result
    assert "unverified" in extra.lower() or "not verified" in extra.lower(), extra
    assert not claims_pass(extra), extra
    assert not world.finished(2).exists()
    assert out.elapsed < ANSWER_BY and out.leftover == []
    assert world.runs(3) == 0, "a task that was not marked Done was gated"


def test_tc46_redteam_slow_task_first_green_task_second(world):
    world.verify(1, sleep=60)
    out = world.mark_all_done_in_one_edit([1, 2], short=True)
    extra = added(out)
    assert "ck gate mini --task 1" in extra, out.result
    assert not claims_pass(extra), extra
    assert out.elapsed < ANSWER_BY and out.leftover == []


def test_tc46_redteam_done_undone_and_done_again_stays_unverified(world):
    world.verify(1, sleep=60)
    first = world.mark_done(1, short=True)
    assert_unverified(first, 1)
    back = world.call("edit_file", world.status(1, "Done", "In Progress"), short=True)
    assert not claims_pass(added(back)), back.result
    again = world.call("edit_file", world.status(1, "In Progress", "Done"), short=True)
    assert_unverified(again, 1)
    assert not world.finished(1).exists()


def test_tc46_redteam_later_shell_command_after_an_unfinished_gate(world):
    world.verify(1, sleep=60)
    first = world.mark_done(1, short=True)
    assert_unverified(first, 1)
    runs = world.runs(1)
    later = world.call("run_command", {"CommandLine": "echo later"}, short=True)
    assert later.real_result.strip() == "later"
    assert not claims_pass(added(later)), later.result
    assert world.runs(1) == runs, "an unrelated command started the Verify again"
    assert later.leftover == []
    # the next edit of another task still gets its own verdict
    other = world.mark_done(2, short=True)
    assert asks_nothing(other), other.result


def test_tc46_redteam_a_ck_report_already_in_the_result_does_not_stand_in_for_the_verdict(world):
    world.verify(1, sleep=60)
    command = world.sed(1, "Not Started", "Done", before="echo '\u2713 Verification gate passed for mini: Task 1' && ")
    out = world.call("run_command", {"CommandLine": command}, short=True)
    assert "Verification gate passed" in out.real_result
    assert_unverified(out, 1)


def test_tc46_redteam_unfinished_gate_by_shell_command(world):
    world.verify(1, say="1 passed", sleep=60)
    out = world.mark_done(1, short=True, how="sed")
    assert "**Status:** Done" in world.tasks_md.read_text()
    assert_unverified(out, 1)


def test_tc46_redteam_no_gate_process_survives_an_unfinished_gate(world):
    world.verify(1, sleep=60, background=True)
    out = world.mark_done(1, short=True)
    assert_unverified(out, 1)
    time.sleep(0.5)
    assert out.leftover == []


def test_tc46_redteam_done_check_that_cannot_finish_still_lets_the_session_continue(world):
    world.verify(1, sleep=60)
    out = world.mark_done(1, short=True)
    assert out.decision == "allow" and out.executed
    nxt = world.call("run_command", {"CommandLine": "echo still-working"}, short=True)
    assert nxt.decision == "allow" and nxt.real_result.strip() == "still-working"
