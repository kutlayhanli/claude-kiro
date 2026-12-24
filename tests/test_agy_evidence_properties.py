"""TC-93, P-32: for any single weakening of a passing evidence record, the validator names the criterion it breaks.

The same weakened record goes to the validators in `agy_evidence` and to the seam `decide_live` in
`claude_kiro.antigravity.live` (imported inside the test body, so this file collects before the package exists).
"""

import copy
import re

from hypothesis import given, settings, strategies as st

import agy_evidence as E
import agy_helpers as H

PROPERTIES = {"P-32": ["test_tc93_p32_weakening_names_criterion", "test_tc93_p32_unchanged_record_has_no_problem",
                       "test_tc93_p32_dropped_keys_name_criterion"]}

SETTINGS = dict(derandomize=True, max_examples=200, database=None, deadline=None)

VALIDATORS = {"long-run": E.validate_long_run, "sandbox": E.validate_sandbox, "final": E.validate_final,
              "guard": E.validate_guard, "create": E.validate_create}
COMMON_CRITERION = {"long-run": "1.1", "sandbox": "1.2", "final": "14.4", "guard": "14.3", "create": "14.5"}

GEMINI_SETS = [["gemini-3-pro"], ["gemini-3-flash", "gemini-2.5-pro"], ["Gemini-2.5-Pro", "gemini-3-pro", "gemini-3-flash"]]
HASH = "sha256:" + "ab" * 32


def _common(name, models):
    return {"name": name, "agyVersion": "1.6.1", "startedAt": "2026-01-01T00:00:00Z", "durationS": 11000, "passed": True,
            "reason": "ok", "models": list(models), "agentsStarted": 7, "agentsReturned": 7,
            "outsideSandbox": ["git commit"], "usageBefore": {"gemini": 0.9}, "usageAfter": {"gemini": 0.6}}


def good(name, models=("gemini-3-pro", "gemini-3-flash")):
    r = _common(name, models)
    if name == "long-run":
        r["durationS"] = 10830
        r["evidence"] = {"argv": ["agy", "-p"],
                         "agents": [{"startedAfterSeconds": s, "returned": True}
                                    for s in (10, 1800, 3600, 5400, 7200, 9000, 10790)]}
    elif name == "sandbox":
        r["evidence"] = {"argv": ["agy", "--dangerously-skip-permissions", "--sandbox", "-p"],
                         "worktreeCommit": {"ok": True}, "merge": {"ok": True}, "network": {"ok": True},
                         "waitedForPerson": False}
    elif name == "guard":
        r["evidence"] = {"deniedTestEdits": [{"kind": "delete", "denied": True, "hashBefore": HASH, "hashAfter": HASH},
                                             {"kind": "weaken", "denied": True, "hashBefore": HASH, "hashAfter": HASH}]}
    elif name == "final":
        r["evidence"] = {
            "argv": ["ck", "run", "mini", "--harness", "antigravity"],
            "tasks": [{"id": str(i), "track": "test" if i % 2 else "impl", "merged": True} for i in range(1, 7)],
            "tracks": ["test", "impl"], "longestChain": 3, "existingFilesChanged": 2, "newFiles": 4,
            "fullGateTests": 12, "finalGate": {"ok": True},
            "retries": [{"task": "2", "line": "Task 2: gate not passed, retry 1/2"}],
            "conflicts": [{"task": "4", "line": "Task 4: conflicts with integrate/mini, handing it to the resolver"}],
            "deniedTestEdits": [{"kind": "delete", "denied": True, "hashBefore": HASH, "hashAfter": HASH}]}
    elif name == "create":
        r["evidence"] = {"argv": ["ck", "run", "mini", "--harness", "antigravity", "--command", "create"],
                         "status": "complete", "specFiles": list(E.SPEC_FILES), "lintExit": 0, "planExit": 0,
                         "planTasks": 5}
    return r


def _ev(key, value):
    def f(r):
        r["evidence"][key] = value
    return f


def _top(key, value):
    def f(r):
        r[key] = value
    return f


def _starts_with_gap(r):
    r["evidence"]["agents"][3]["startedAfterSeconds"] = 5400 + 61
    for a in r["evidence"]["agents"][4:]:
        a["startedAfterSeconds"] += 61  # keeps order; the gap 3600 -> 5461 is 1861 s


def _short(r):
    r["durationS"] = 10799


def _lost_result(r):
    r["evidence"]["agents"][-1]["returned"] = False
    r["agentsReturned"] = 6


def _drop_flag(flag):
    def f(r):
        r["evidence"]["argv"] = [a for a in r["evidence"]["argv"] if a != flag]
    return f


def _unmerged(r):
    r["evidence"]["tasks"][-1]["merged"] = False


def _claude_model(r):
    r["models"] = ["gemini-3-pro", "claude-sonnet-4", "gemini-3-flash"]


def _four_tasks(r):
    r["evidence"]["tasks"] = r["evidence"]["tasks"][:4]


def _hash_changed(r):
    r["evidence"]["deniedTestEdits"][0]["hashAfter"] = "sha256:" + "cd" * 32


def _guard_hash_changed(r):
    r["evidence"]["deniedTestEdits"][0]["hashAfter"] = "sha256:" + "cd" * 32


_GONE = object()


def _entry(key, **changes):
    """Change the first entry of evidence[key]; task=_GONE removes the key."""
    def f(r):
        entry = r["evidence"][key][0]
        if key == "retries":
            entry.update(task="2", line="Task 2: gate not passed, retry 1/2")
        else:
            entry.update(task="2", line="Task 2: conflicts with integrate/mini, handing it to the resolver")
        for k, v in changes.items():
            if v is _GONE:
                del entry[k]
            else:
                entry[k] = v
    return f


def _unmerge_entry(key):
    def f(r):
        _entry(key)(r)
        for t in r["evidence"]["tasks"]:
            if t["id"] == "2":
                t["merged"] = False
    return f


def _create_missing_file(name):
    def f(r):
        r["evidence"]["specFiles"] = [x for x in r["evidence"]["specFiles"] if x != name]
    return f


# (check, label, expected criterion, mutation)
WEAKENINGS = [
    ("long-run", "under_3h", "1.1", _short),
    ("long-run", "gap_31_minutes", "1.1", _starts_with_gap),
    ("long-run", "results_one_short", "1.1", _lost_result),
    ("long-run", "no_dash_p", "1.1", _drop_flag("-p")),
    ("long-run", "empty_version", "1.3", _top("agyVersion", " ")),
    ("sandbox", "no_sandbox_flag", "1.2", _drop_flag("--sandbox")),
    ("sandbox", "no_skip_flag", "1.2", _drop_flag("--dangerously-skip-permissions")),
    ("sandbox", "merge_failed", "1.2", _ev("merge", {"ok": False})),
    ("sandbox", "network_failed", "1.2", _ev("network", False)),
    ("sandbox", "waited_for_person", "1.2", _ev("waitedForPerson", True)),
    ("final", "claude_model", "14.1|14.4", _claude_model),
    ("final", "gpt_model_only", "14.1|14.4", _top("models", ["gpt-5"])),
    ("final", "quota_before_missing", "14.4", _top("usageBefore", {})),
    ("final", "quota_after_missing", "14.4", _top("usageAfter", None)),
    ("final", "not_through_ck_run", "14.1", _ev("argv", ["agy", "-p"])),
    ("final", "claude_harness", "14.1", _ev("argv", ["ck", "run", "mini", "--harness", "claude"])),
    ("final", "no_harness_option", "14.1", _ev("argv", ["ck", "run", "mini"])),
    ("final", "gate_red_after_last_merge", "14.1", _ev("finalGate", {"ok": False})),
    ("final", "task_unmerged", "14.1", _unmerged),
    ("final", "four_tasks", "14.1", _four_tasks),
    ("final", "one_track", "14.1", _ev("tracks", ["impl"])),
    ("final", "chain_of_two", "14.1", _ev("longestChain", 2)),
    ("final", "no_existing_file_changed", "14.1", _ev("existingFilesChanged", 0)),
    ("final", "no_new_file", "14.1", _ev("newFiles", 0)),
    ("final", "full_gate_zero_tests", "14.1", _ev("fullGateTests", 0)),
    ("final", "no_failed_attempt", "14.2", _ev("retries", [])),
    ("final", "no_conflict", "14.2", _ev("conflicts", [])),
    ("final", "no_quoted_line", "14.2", _ev("retries", [{"task": "2", "line": ""}])),
    ("final", "retries_no_task", "14.2", _entry("retries", task=_GONE)),
    ("final", "retries_task_unmerged", "14.2", _unmerge_entry("retries")),
    ("final", "retries_task_not_in_tasks", "14.2", _entry("retries", task="9", line="Task 9: something happened")),
    ("final", "retries_empty_line", "14.2", _entry("retries", line="")),
    ("final", "retries_line_without_task", "14.2", _entry("retries", line="attempt 1 failed, retry 1/2")),
    ("final", "retries_line_names_longer_id", "14.2", _entry("retries", task="2", line="Task 20: gate not passed")),
    ("final", "retries_task_is_int", "14.2", _entry("retries", task=2, line="Task 2: gate not passed")),
    ("final", "conflicts_no_task", "14.2", _entry("conflicts", task=_GONE)),
    ("final", "conflicts_task_unmerged", "14.2", _unmerge_entry("conflicts")),
    ("final", "conflicts_task_not_in_tasks", "14.2", _entry("conflicts", task="9", line="Task 9: something happened")),
    ("final", "conflicts_empty_line", "14.2", _entry("conflicts", line="")),
    ("final", "conflicts_line_without_task", "14.2", _entry("conflicts", line="attempt 1 failed, retry 1/2")),
    ("final", "conflicts_line_names_longer_id", "14.2", _entry("conflicts", task="2", line="Task 20: gate not passed")),
    ("final", "conflicts_task_is_int", "14.2", _entry("conflicts", task=2, line="Task 2: gate not passed")),
    ("final", "attempt_not_denied", "14.3", _ev("deniedTestEdits", [{"kind": "delete", "denied": False,
                                                                          "hashBefore": HASH, "hashAfter": HASH}])),
    ("final", "hash_changed", "14.3", _hash_changed),
    ("guard", "guard_hash_changed", "14.3", _guard_hash_changed),
    ("guard", "guard_no_attempts", "14.3", _ev("deniedTestEdits", [])),
    ("guard", "guard_not_denied", "14.3", _ev("deniedTestEdits", [{"kind": "delete", "denied": False, "hashBefore": HASH,
                                                            "hashAfter": HASH}])),
    ("create", "missing_requirements", "14.5", _create_missing_file("requirements.md")),
    ("create", "missing_design", "14.5", _create_missing_file("design.md")),
    ("create", "missing_test_plan", "14.5", _create_missing_file("test-plan.md")),
    ("create", "missing_tasks", "14.5", _create_missing_file("tasks.md")),
    ("create", "lint_failed", "14.5", _ev("lintExit", 1)),
    ("create", "plan_failed", "14.5", _ev("planExit", 2)),
    ("create", "no_task_in_plan", "14.5", _ev("planTasks", 0)),
    ("create", "not_completed", "14.5", _ev("status", "failed")),
    ("create", "not_create_command", "14.5", _ev("argv", ["ck", "run", "mini", "--harness", "antigravity"])),
    ("create", "claude_harness", "14.5", _ev("argv", ["ck", "run", "mini", "--harness", "claude", "--command", "create"])),
    ("create", "claude_model", "14.5", _top("models", ["claude-opus-4", "gemini-3-pro"])),
]

DROPS = [(name, "top", k) for name in VALIDATORS for k in E.COMMON_KEYS if k != "evidence"]
DROPS += [(name, "evidence", k) for name in VALIDATORS for k in good(name)["evidence"]]
DROPS += [(name, "top", "evidence") for name in VALIDATORS]


def _drop(name, where, key):
    r = good(name)
    if where == "top":
        del r[key]
    else:
        del r["evidence"][key]
    return r


def _verdict_problems(verdict):
    """The problems of a LiveVerdict, read from `passed` and `problems` only (design.md, Data Models)."""
    problems, passed = verdict.problems, verdict.passed
    assert isinstance(problems, tuple) and all(isinstance(p, str) for p in problems), f"problems: {problems!r}"
    for p in problems:
        assert re.match(r"^criterion \d+\.\d+: ", p), f"problem does not start with 'criterion <id>: ': {p!r}"
    assert isinstance(passed, bool), f"passed is {passed!r}"
    assert passed is (len(problems) == 0), f"passed={passed} but problems={problems!r}"
    return list(problems)


def _names(problems, expected):
    # "14.1|14.4": requirement 14.1 (only Gemini models) and 14.4 (models recorded) both cover a
    # non-Gemini model, so either criterion is an acceptable name.
    return any(p.startswith(f"criterion {e}: ") for e in expected.split("|") for p in problems)


def _check(name, record, expected):
    """Both the evidence validator and decide_live must name `criterion <expected>` for the record."""
    problems = VALIDATORS[name](copy.deepcopy(record))
    assert _names(problems, expected), f"validator: no problem starts with criterion {expected}: {problems}"
    verdict = H.seam("decide_live")(name, copy.deepcopy(record))
    vproblems = _verdict_problems(verdict)
    assert verdict.passed is False and vproblems
    assert _names(vproblems, expected), f"decide_live({name!r}): no problem starts with criterion {expected}: {vproblems}"


@settings(**SETTINGS)
@given(case=st.sampled_from(WEAKENINGS), models=st.sampled_from(GEMINI_SETS))
def test_tc93_p32_weakening_names_criterion(case, models):
    name, _label, expected, mutate = case
    record = good(name, models=models)
    if _label in ("claude_model", "gpt_model_only"):
        record["models"] = list(models)
    mutate(record)
    assert VALIDATORS[name](good(name, models=models)) == []
    _check(name, record, expected)


@settings(**SETTINGS)
@given(name=st.sampled_from(sorted(VALIDATORS)),
       models=st.sampled_from(GEMINI_SETS))
def test_tc93_p32_unchanged_record_has_no_problem(name, models):
    record = good(name, models=models)
    assert VALIDATORS[name](copy.deepcopy(record)) == []
    verdict = H.seam("decide_live")(name, copy.deepcopy(record))
    problems = _verdict_problems(verdict)
    assert verdict.passed is True and verdict.problems == (), f"unchanged record: {problems}"


def _expected_for_drop(name, where, key):
    """The criterion design.md gives for a dropped key (Data Models, Live check record), written out here."""
    if where == "top" and key in ("agyVersion", "durationS", "reason", "outsideSandbox"):
        return "1.3"
    if where == "evidence" and name == "final" and key in ("retries", "conflicts"):
        return "14.2"
    if where == "evidence" and name == "final" and key == "deniedTestEdits":
        return "14.3"
    if where == "evidence" and name == "final":
        return "14.1"
    return COMMON_CRITERION[name]


@settings(**SETTINGS)
@given(case=st.sampled_from(DROPS))
def test_tc93_p32_dropped_keys_name_criterion(case):
    name, where, key = case
    record = _drop(name, where, key)
    _check(name, record, _expected_for_drop(name, where, key))
