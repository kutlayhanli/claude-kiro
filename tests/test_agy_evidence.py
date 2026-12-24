"""TC-1, TC-2, TC-5: evidence of the Story 1 live checks and the order of work (spec antigravity-compatibility).

These validate committed files; they never start `agy`. While no record is committed they fail naming the missing record.
"""

import copy

from agy_evidence import (TASKS_MD, load_record, task_dependency_problems, validate_long_run, validate_sandbox)


def _fail(problems):
    assert not problems, "\n".join(problems)


def test_tc1_long_run_record():
    """TC-1: one headless workflow of at least 3 h, an agent in every 30-minute window, as many results as agents."""
    _fail(validate_long_run(load_record("long-run")))


def test_tc2_sandbox_record():
    """TC-2: both flags, linked-worktree commit, merge and network succeeded, no wait for a person."""
    _fail(validate_sandbox(load_record("sandbox")))


def test_tc5_story1_checks_come_first():
    """TC-5: every task naming a requirement of Stories 2-13 depends on both Story 1 check tasks."""
    _fail(task_dependency_problems(TASKS_MD.read_text()))


# ----- the validators themselves, on synthetic records (pure data; no product code involved)

def _common(name):
    return {"name": name, "agyVersion": "1.6.1", "startedAt": "2026-01-01T00:00:00Z", "durationS": 11000, "passed": True,
            "reason": "ok", "models": ["gemini"], "agentsStarted": 7, "agentsReturned": 7, "outsideSandbox": ["git commit"],
            "usageBefore": {}, "usageAfter": {}}


def _long():
    r = _common("long-run")
    r["evidence"] = {"argv": ["agy", "-p"],
                     "agents": [{"startedAfterSeconds": s, "returned": True}
                                for s in (10, 1800, 3600, 5400, 7200, 9000, 10790)]}
    r["durationS"] = 10830
    return r


def _sandbox():
    r = _common("sandbox")
    r["evidence"] = {"argv": ["agy", "--dangerously-skip-permissions", "--sandbox", "-p"],
                     "worktreeCommit": {"ok": True}, "merge": {"ok": True}, "network": {"ok": True},
                     "waitedForPerson": False}
    return r


def test_validators_accept_good_records_and_name_weakenings():
    assert validate_long_run(_long()) == []
    assert validate_sandbox(_sandbox()) == []
    short = _long(); short["durationS"] = 10799
    assert any("1.1" in p for p in validate_long_run(short))
    tail = _long(); tail["durationS"] = 10830
    assert validate_long_run(tail) == []
    straddle = _long(); straddle["evidence"]["agents"] = [
        {"startedAfterSeconds": s, "returned": True} for s in (10, 1800, 3600, 5401, 8999, 10790)]
    straddle["agentsStarted"] = straddle["agentsReturned"] = 6
    assert any("gap of 3598" in p for p in validate_long_run(straddle))
    noargv = _long(); del noargv["evidence"]["argv"]
    assert any("-p" in p for p in validate_long_run(noargv))
    misnamed = _long(); misnamed["name"] = "sandbox"
    assert any("name" in p for p in validate_long_run(misnamed))
    gap = _long(); gap["evidence"]["agents"][3]["startedAfterSeconds"] = 3800
    assert any("gap of" in p for p in validate_long_run(gap))
    lost = _long(); lost["evidence"]["agents"][2]["returned"] = False
    assert any("results" in p for p in validate_long_run(lost))
    noflag = _sandbox(); noflag["evidence"]["argv"].remove("--sandbox")
    assert any("--sandbox" in p for p in validate_sandbox(noflag))
    waited = _sandbox(); waited["evidence"]["waitedForPerson"] = True
    assert any("1.2" in p for p in validate_sandbox(waited))
    both = _sandbox(); both["evidence"]["merge"] = {"ok": True, "agent": {"ok": True}, "workflow": {"ok": True}}
    assert validate_sandbox(both) == []
    one = _sandbox(); one["evidence"]["network"] = {"ok": True, "agent": {"ok": True}, "workflow": {"ok": False}}
    assert any("network" in p for p in validate_sandbox(one))
    assert any("missing record" in p for p in validate_sandbox(None))


def test_tc5_detects_a_missing_dependency():
    text = (
        "### Task 1: Run the sandbox live check\n**Requirements:** 1.2\n**Dependencies:** none\n\n"
        "### Task 2: Run the long-run live check\n**Requirements:** 1.1\n**Dependencies:** none\n\n"
        "### Task 3: Later work\n**Requirements:** 2.1\n**Dependencies:** Task 1, Task 2\n")
    assert task_dependency_problems(text) == []
    broken = text.replace("**Dependencies:** Task 1, Task 2", "**Dependencies:** Task 1")
    assert broken != text
    assert any("Task 3" in p and "Task 2" in p for p in task_dependency_problems(broken))
