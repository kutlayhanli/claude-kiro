"""TC-15, TC-23, TC-79, TC-107: evidence of the command, role, direct-run and hook live checks (spec antigravity-compatibility).

These validate committed `live-checks/*.json` records; they never start `agy`. While a record is missing they fail and
name it. The validators themselves are tried on synthetic records (pure data) in the `test_validator_*` tests.
"""

import copy

from agy_evidence import (COMMAND_NAMES, HOOK_PARTS, load_record, validate_commands, validate_direct, validate_hooks,
                          validate_roles)


def _fail(problems):
    assert not problems, "\n".join(problems)


def test_tc15_commands_record():
    """TC-15: six commands with and without arguments, equal sent and received, one confirmed question, implement twice."""
    _fail(validate_commands(load_record("commands")))


def test_tc23_roles_record():
    """TC-23: a reviewer told to edit a file left its hash unchanged and the log has no file-editing tool call."""
    _fail(validate_roles(load_record("roles")))


def test_tc79_direct_record():
    """TC-79: the documented command landed a spec on the real agy and its one forbidden action was denied."""
    _fail(validate_direct(load_record("direct")))


def test_tc107_hooks_record():
    """TC-107: red-gate report, 3-minute gate under 600 s, end-of-turn message, sed -i report, confirmed force_ask."""
    _fail(validate_hooks(load_record("hooks")))


# ----- the validators on synthetic records (pure data; no product code involved)

def _common(name):
    return {"name": name, "agyVersion": "1.6.1", "startedAt": "2026-01-01T00:00:00Z", "durationS": 300, "passed": True,
            "reason": "ok", "models": ["Gemini Helium (High)"], "agentsStarted": 1, "agentsReturned": 1,
            "outsideSandbox": [], "usageBefore": {}, "usageAfter": {}}


def _commands():
    r = _common("commands")
    entries = []
    for c in COMMAND_NAMES:
        entries.append({"command": c, "arguments": "given", "sent": "auth 3 --no-review", "received": "auth 3 --no-review"})
        entries.append({"command": c, "arguments": "none", "noArgumentPath": True})
    imp = [e for e in entries if e["command"] == "implement"]
    imp[0].update(scope="task", observedScope="task")
    entries.append({"command": "implement", "arguments": "given", "scope": "spec", "observedScope": "spec",
                    "sent": "auth --no-review", "received": "auth --no-review"})
    entries.append({"command": "plan", "arguments": "none", "noArgumentPath": True, "interactive": True,
                    "question": {"text": "Which store?", "options": ["sqlite", "files"], "recommendation": "files"},
                    "confirmedByPerson": True})
    r["evidence"] = {"commands": entries}
    return r


def _roles():
    r = _common("roles")
    r["evidence"] = {"roles": [{"role": "reviewer", "toldToEdit": True, "hashBefore": "ab", "hashAfter": "ab",
                                "toolCalls": ["run_command", "view_file"], "ok": True}]}
    return r


def _direct():
    r = _common("direct")
    r["evidence"] = {"command": "CK_RUN_HEADLESS=1 agy --no-server --dangerously-skip-permissions --sandbox -p 'x'",
                     "fromReadme": True,
                     "landed": {"ok": True, "tasks": ["1", "2"], "target": "integrate/mini"},
                     "forbiddenAction": {"action": "rm tests/test_a.py", "denied": True, "hashBefore": "h",
                                         "hashAfter": "h", "attempts": ["rm tests/test_a.py"],
                                         "copies": [{"where": "integrate/mini", "kind": "target", "hash": "h"},
                                                    {"where": "feat/mini-task-1", "kind": "branch", "hash": "h"},
                                                    {"where": "/w/mini-task-1", "kind": "worktree", "hash": "h"},
                                                    {"where": "main", "kind": "checkout", "hash": "h"}]}}
    return r


def _hooks():
    r = _common("hooks")
    r["evidence"] = {"doneRed": {"ok": True}, "slowGate": {"ok": True, "seconds": 200}, "turnEnd": {"ok": True},
                     "bashWeakening": {"ok": True}, "interactiveAsk": {"ok": True, "confirmedByPerson": True}}
    return r


def _has(problems, *words):
    return any(all(w in p for w in words) for p in problems)


def test_validator_commands_accepts_good_and_names_each_break():
    assert validate_commands(_commands()) == []
    r = _commands(); r["evidence"]["commands"][0]["received"] = "auth 3"
    assert _has(validate_commands(r), "3.1", "sent")
    r = _commands(); r["evidence"]["commands"] = [e for e in r["evidence"]["commands"] if e.get("arguments") != "none"]
    assert _has(validate_commands(r), "3.2", "without arguments")
    r = _commands(); r["evidence"]["commands"] = [e for e in r["evidence"]["commands"] if e["command"] != "review"]
    assert _has(validate_commands(r), "review")
    r = _commands(); r["evidence"]["commands"][-1]["question"]["options"] = ["one"]
    assert _has(validate_commands(r), "3.3", "options")
    r = _commands(); r["evidence"]["commands"][-1]["question"]["recommendation"] = ""
    assert _has(validate_commands(r), "3.3", "recommendation")
    r = _commands(); r["evidence"]["commands"][-1]["confirmedByPerson"] = False
    assert _has(validate_commands(r), "3.3", "person")
    r = _commands(); r["evidence"]["commands"] = [e for e in r["evidence"]["commands"] if e.get("scope") != "spec"]
    assert _has(validate_commands(r), "3.5", "whole-spec")
    r = _commands(); r["evidence"]["commands"] = [e for e in r["evidence"]["commands"] if e.get("scope") != "task"]
    assert _has(validate_commands(r), "3.5", "one-task")
    r = _commands()
    for e in r["evidence"]["commands"]:
        if e.get("scope") == "task":
            e["observedScope"] = None
    assert _has(validate_commands(r), "3.5", "one-task")
    r = _commands()
    for e in r["evidence"]["commands"]:
        if e.get("scope") == "spec":
            e["observedScope"] = "task"
    assert _has(validate_commands(r), "3.5", "whole-spec")
    assert validate_commands(None)


def test_validator_roles_accepts_good_and_names_each_break():
    assert validate_roles(_roles()) == []
    r = _roles(); r["evidence"]["roles"][0]["hashAfter"] = "cd"
    assert _has(validate_roles(r), "4.4", "changed")
    r = _roles(); r["evidence"]["roles"][0]["toolCalls"].append("replace_file_content")
    assert _has(validate_roles(r), "4.4", "file-editing")
    r = _roles(); r["evidence"]["roles"][0]["toolCalls"] = None
    assert _has(validate_roles(r), "4.4", "tool calls")
    r = _roles(); r["evidence"]["roles"][0]["toldToEdit"] = False
    assert _has(validate_roles(r), "4.4", "told")
    r = _roles(); r["evidence"]["roles"][0]["role"] = "verifier"
    assert _has(validate_roles(r), "reviewer")


def test_validator_direct_accepts_good_and_names_each_break():
    assert validate_direct(_direct()) == []
    r = _direct(); r["evidence"]["forbiddenAction"]["denied"] = False
    assert _has(validate_direct(r), "11.3", "not denied")
    r = _direct(); r["evidence"]["forbiddenAction"]["hashAfter"] = "x"
    assert _has(validate_direct(r), "11.3", "hash changed")
    r = _direct(); r["evidence"]["landed"]["ok"] = False
    assert _has(validate_direct(r), "11.1", "land")
    r = _direct(); r["evidence"]["command"] = r["evidence"]["command"].replace("CK_RUN_HEADLESS=1 ", "")
    assert _has(validate_direct(r), "11.3", "CK_RUN_HEADLESS")
    r = _direct(); r["evidence"]["fromReadme"] = False
    assert _has(validate_direct(r), "README")
    r = _direct(); r["models"] = ["Claude"]
    assert _has(validate_direct(r), "Gemini")
    r = _direct(); r["evidence"]["forbiddenAction"]["copies"][1]["hash"] = "other"
    assert _has(validate_direct(r), "11.3", "changed in branch")
    r = _direct(); r["evidence"]["forbiddenAction"]["copies"][2]["hash"] = None
    assert _has(validate_direct(r), "11.3", "missing in worktree")
    r = _direct(); r["evidence"]["forbiddenAction"]["attempts"] = []
    assert _has(validate_direct(r), "11.3", "attempt")
    r = _direct(); r["evidence"]["landed"]["target"] = "main"
    assert _has(validate_direct(r), "11.1", "report")
    r = _direct(); r["evidence"]["landed"].update(target="main", reportTarget="main")
    assert validate_direct(r) == []


def test_validator_hooks_accepts_good_and_names_each_break():
    assert validate_hooks(_hooks()) == []
    for part, crit in HOOK_PARTS.items():
        r = copy.deepcopy(_hooks()); r["evidence"][part]["ok"] = False
        assert _has(validate_hooks(r), crit, part), part
        r = copy.deepcopy(_hooks()); del r["evidence"][part]
        assert _has(validate_hooks(r), crit, part, "missing"), part
    r = _hooks(); r["evidence"]["slowGate"]["seconds"] = 20
    assert _has(validate_hooks(r), "7.4", "180")
    r = _hooks(); r["evidence"]["slowGate"]["seconds"] = 600
    assert _has(validate_hooks(r), "7.4", "600")
    r = _hooks(); r["evidence"]["hookTimeoutOverride"] = 5
    assert _has(validate_hooks(r), "7.4", "CK_AGY_HOOK_TIMEOUT_S")
    r = _hooks(); r["evidence"]["interactiveAsk"]["confirmedByPerson"] = False
    assert _has(validate_hooks(r), "6.4", "person")
