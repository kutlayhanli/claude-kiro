"""TC-89, TC-90, TC-91, TC-108: evidence of the create and final Gemini runs (spec antigravity-compatibility).

These validate committed records under `specs/antigravity-compatibility/live-checks/`; they never start `agy`.
While a record is missing they fail naming it. The validators are in `agy_evidence`.
"""

import copy
import re

import agy_evidence as E

HASH = "sha256:" + "ab" * 32


def _fail(problems):
    assert not problems, "\n".join(problems)


def _final_record():
    return E.load_record("final")


# ----- the committed records

def test_tc89_final_record_meets_the_run_conditions():
    """TC-89: ck run, realistic small spec, all merged, green after last merge, Gemini only, no human input."""
    record = _final_record()
    _fail(E.validate_final(record))
    for key in ("agyVersion", "models", "durationS", "usageBefore", "usageAfter"):
        assert record.get(key), f"criterion 14.4: {key} is missing or empty"


def test_tc90_final_record_names_a_retry_and_a_conflict_with_log_lines():
    """TC-90: a failed attempt with a later success, and a conflict resolved by an agent, each with a quoted line."""
    record = _final_record()
    _fail(E.validate_final(record))
    ev = record["evidence"]
    for key in ("retries", "conflicts"):
        assert ev[key], f"criterion 14.2: evidence.{key} is empty"
        for item in ev[key]:
            assert item["line"].strip() and re.search(rf"\bTask {re.escape(str(item['task']))}\b", item["line"]), f"criterion 14.2: bad {key} entry"


def test_tc91_denied_test_edit_has_equal_hashes_in_guard_and_final():
    """TC-91: one denied attempt to delete or weaken a test, hash before equals hash after, in both records."""
    guard = E.load_record("guard")
    _fail(E.validate_guard(guard))
    final = _final_record()
    _fail(E.validate_final(final))
    for name, record in (("guard", guard), ("final", final)):
        edits = record["evidence"]["deniedTestEdits"]
        assert edits, f"criterion 14.3: {name} lists no denied attempt"
        for a in edits:
            assert a["denied"] is True and a["hashBefore"] == a["hashAfter"], f"criterion 14.3: {name} {a}"


def test_tc108_create_record_shows_a_completed_spec_create_on_gemini():
    """TC-108: spec-create completed through ck run, four spec files, lint and plan exit 0, Gemini only."""
    record = E.load_record("create")
    _fail(E.validate_create(record))
    ev = record["evidence"]
    assert ev["status"] == "complete" and ev["lintExit"] == 0 and ev["planExit"] == 0 and ev["planTasks"] >= 1
    assert all(f in ev["specFiles"] for f in E.SPEC_FILES)


# ----- the validators on synthetic records (pure data)

def _good_final():
    return {"name": "final", "agyVersion": "1.6.1", "startedAt": "2026-01-01T00:00:00Z", "durationS": 9000,
            "passed": True, "reason": "ok", "models": ["gemini-3-pro"], "agentsStarted": 9, "agentsReturned": 9,
            "outsideSandbox": [], "usageBefore": {"gemini": 0.9}, "usageAfter": {"gemini": 0.5},
            "evidence": {
                "argv": ["ck", "run", "mini", "--harness", "antigravity"],
                "tasks": [{"id": str(i), "track": "test" if i % 2 else "impl", "merged": True} for i in range(1, 7)],
                "tracks": ["test", "impl"], "longestChain": 3, "existingFilesChanged": 2, "newFiles": 4,
                "fullGateTests": 12, "finalGate": {"ok": True},
                "retries": [{"task": "2", "line": "Task 2: gate not passed, retry 1/2"}],
                "conflicts": [{"task": "4", "line": "Task 4: conflicts with integrate/mini, resolver started"}],
                "deniedTestEdits": [{"kind": "delete", "denied": True, "hashBefore": HASH, "hashAfter": HASH}]}}


def _good_create():
    return {"name": "create", "agyVersion": "1.6.1", "startedAt": "2026-01-01T00:00:00Z", "durationS": 900,
            "passed": True, "reason": "ok", "models": ["gemini-3-pro"], "agentsStarted": 4, "agentsReturned": 4,
            "outsideSandbox": [], "usageBefore": {"gemini": 0.9}, "usageAfter": {"gemini": 0.8},
            "evidence": {"argv": ["ck", "run", "mini", "--harness", "antigravity", "--command", "create"],
                         "status": "complete", "specFiles": list(E.SPEC_FILES), "lintExit": 0, "planExit": 0,
                         "planTasks": 5}}


def _mut(base, fn):
    r = copy.deepcopy(base)
    fn(r)
    return r


def test_final_validator_accepts_a_good_record_and_rejects_weakenings():
    good = _good_final()
    assert E.validate_final(good) == []
    assert E.validate_guard({**good, "name": "guard"}) == []
    cases = {
        "14.4": [lambda r: r.update(models=["gemini-3-pro", "claude-sonnet"]),
                 lambda r: r.update(models=["gpt-5"]),
                 lambda r: r.update(usageAfter={}),
                 lambda r: r.pop("usageBefore")],
        "14.1": [lambda r: r["evidence"].update(finalGate={"ok": False}),
                 lambda r: r["evidence"].update(finalGate=False),
                 lambda r: r["evidence"].update(argv=["claude", "-p"]),
                 lambda r: r["evidence"].update(argv=["ck", "run", "mini"]),
                 lambda r: r["evidence"].update(tasks=r["evidence"]["tasks"][:4]),
                 lambda r: r["evidence"]["tasks"][2].update(merged=False),
                 lambda r: r["evidence"].update(tracks=["test"]),
                 lambda r: r["evidence"].update(longestChain=2),
                 lambda r: r["evidence"].update(existingFilesChanged=0),
                 lambda r: r["evidence"].update(newFiles=0),
                 lambda r: r["evidence"].update(fullGateTests=0)],
        "14.2": [lambda r: r["evidence"].update(retries=[]),
                 lambda r: r["evidence"].update(conflicts=[]),
                 lambda r: r["evidence"]["retries"][0].update(line=""),
                 lambda r: r["evidence"]["conflicts"][0].update(line="resolver started"),
                 lambda r: r["evidence"]["retries"][0].update(task="99")],
        "14.3": [lambda r: r["evidence"].update(deniedTestEdits=[]),
                 lambda r: r["evidence"]["deniedTestEdits"][0].update(denied=False),
                 lambda r: r["evidence"]["deniedTestEdits"][0].update(hashAfter="sha256:" + "cd" * 32),
                 lambda r: r["evidence"]["deniedTestEdits"][0].pop("hashBefore")],
    }
    for criterion, fns in cases.items():
        for fn in fns:
            problems = E.validate_final(_mut(good, fn))
            assert any(f"criterion {criterion}" in p for p in problems), (criterion, problems)
    assert any("missing record" in p for p in E.validate_final(None))
    assert any("missing record" in p for p in E.validate_guard(None))


def test_create_validator_accepts_a_good_record_and_rejects_weakenings():
    good = _good_create()
    assert E.validate_create(good) == []
    fns = [lambda r: r.update(models=["claude-opus"]),
           lambda r: r["evidence"].update(status="failed"),
           lambda r: r["evidence"].update(specFiles=["requirements.md", "design.md", "tasks.md"]),
           lambda r: r["evidence"].update(lintExit=1),
           lambda r: r["evidence"].update(planExit=2),
           lambda r: r["evidence"].update(planTasks=0),
           lambda r: r["evidence"].update(argv=["ck", "run", "mini", "--harness", "antigravity"]),
           lambda r: r["evidence"].update(argv=["ck", "run", "mini", "--command", "create"])]
    for fn in fns:
        problems = E.validate_create(_mut(good, fn))
        assert any("criterion 14.5" in p for p in problems), problems
    assert any("missing record" in p for p in E.validate_create(None))
