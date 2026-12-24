"""The real `agy` captures the guard tests need (spec antigravity-compatibility, Task 9; run by Task 79).

This file fails, and is never skipped, until `CK_AGY_LIVE=1 bash tests/fixtures/agy/hook_inputs/capture.sh` has put a
payload with `origin: captured` in `tests/fixtures/agy/hook_inputs/` for each case below, and `tests/fixtures/agy/tools.json`
exists. A payload with origin `docs` never counts. It is the Verify of Task 79, not of Task 9.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAYLOADS = ROOT / "tests" / "fixtures" / "agy" / "hook_inputs"
TOOLS = ROOT / "tests" / "fixtures" / "agy" / "tools.json"

REQUIRED = [
    ("edit", "main"), ("edit", "sub"),
    ("write", "main"), ("write", "sub"),
    ("append", "main"), ("append", "sub"),
    ("shell", "main"), ("shell", "sub"),
    ("read", "main"), ("read", "sub"),
    ("shell with BypassSandbox: true", "any"),
    ("manage_task", "any"),
    ("end of a turn (PostInvocation)", "any"),
]


def _kind(p):
    if p.get("hookEventName") == "PostInvocation":
        return "end of a turn (PostInvocation)"
    if p.get("hookEventName") != "PreToolUse":
        return None
    call = p.get("toolCall") or {}
    name, args = call.get("name"), call.get("args") or {}
    if name == "edit_file":
        return "edit"
    if name == "write_file":
        return "append" if args.get("Append") else "write"
    if name == "run_command":
        return "shell with BypassSandbox: true" if args.get("BypassSandbox") is True else "shell"
    if name == "manage_task":
        return "manage_task"
    if name == "read_file":
        return "read"
    return None


def _who(p):
    root = p.get("rootConversationId")
    return "sub" if root and p.get("conversationId") != root else "main"


def _captured():
    found = set()
    for path in sorted(PAYLOADS.glob("**/*.json")):
        try:
            p = json.loads(path.read_text())
        except ValueError:
            continue
        if isinstance(p, dict) and p.get("origin") == "captured" and p.get("agyVersion"):
            kind = _kind(p)
            if kind:
                found.add((kind, _who(p)))
                found.add((kind, "any"))
    return found


def test_every_required_capture_exists():
    found = _captured()
    missing = ["%s (%s agent)" % (kind, who) if who != "any" else kind for kind, who in REQUIRED if (kind, who) not in found]
    assert not missing, "missing captured payloads (run capture.sh with CK_AGY_LIVE=1): " + "; ".join(missing)


def test_tools_json_was_captured():
    assert TOOLS.is_file(), "tests/fixtures/agy/tools.json is missing (run capture.sh with CK_AGY_LIVE=1)"
    data = json.loads(TOOLS.read_text())
    assert data.get("origin") == "captured", "tools.json must be captured from agy, not built from the docs"
    assert data.get("agyVersion") and isinstance(data.get("tools"), list) and data["tools"]
