"""Antigravity hook payloads and answers, translated to and from Claude Code's (design.md, Decision Seams).

Every function here is pure: no files, clock, environment or network. The caller gathers the facts (the current text of
an appended file, whether the run is unattended, the tasks that are unverified).

No answer built here ever approves a call: the only decisions are `deny` and `force_ask`, or nothing (`{}`).
"""

from dataclasses import dataclass
from typing import Any, Dict, FrozenSet, Iterable, Mapping, Optional

# --------------------------------------------------------------------------- tool classes

# tool -> (required string arguments, optional arguments by type, harmless metadata). The names come from the captured
# payloads (tests/fixtures/agy/hook_inputs/captured).
_KNOWN: Dict[str, tuple] = {
    "edit_file": (("Path", "Target", "Replacement"), {}, ()),
    "write_file": (("Path", "Content"), {"Append": bool, "Overwrite": bool}, ()),
    "run_command": (("CommandLine",), {"BypassSandbox": bool}, ("toolSummary", "WaitMsBeforeAsync")),
}

# Words of a tool name that say it changes files, and argument names that carry a file change.
_WRITE_WORDS = frozenset({"write", "edit", "replace", "patch", "sed", "notebook", "create", "delete", "move", "rename", "insert",
                          "overwrite", "remove", "append", "apply", "mv", "rm", "editor"})
_CHANGE_ARGS = frozenset({"content", "codecontent", "replacement", "replacements", "newcontent", "newtext", "patch", "diff"})


@dataclass(frozen=True)
class ToolClass:
    kind: str            # "known", "harmless" or "unrecognized"
    reason: str = ""

    @property
    def unrecognized(self) -> bool:
        return self.kind == "unrecognized"


def _bad(reason: str) -> ToolClass:
    return ToolClass("unrecognized", reason)


def classify_tool(name: Any, args: Any) -> ToolClass:
    """Known (a form that translates), harmless, or an unrecognized file-changing call (6.10)."""
    args = args if isinstance(args, Mapping) else None
    if isinstance(name, str) and name in _KNOWN:
        if args is None:
            return _bad(f"{name} has no arguments")
        required, optional, metadata = _KNOWN[name]
        for field in required:
            if not isinstance(args.get(field), str):
                return _bad(f"{name}: {field} is missing or not text")
        for field, kind in optional.items():
            if field in args and not isinstance(args[field], kind):
                return _bad(f"{name}: {field} is not {kind.__name__}")
        for field in args:
            if field not in required and field not in optional and field not in metadata:
                return _bad(f"{name}: unexpected argument {field}")
        return ToolClass("known")
    words = set(str(name or "").lower().replace("-", "_").split("_"))
    if isinstance(name, str) and (name.lower().startswith("browser_") or name.lower().endswith("_knowledge")):
        return ToolClass("harmless")
    if not isinstance(name, str) or not name or words & _WRITE_WORDS:
        return _bad(f"{name!r} changes files and has no translation")
    if args:
        keys = {str(k).lower() for k in args}
        if keys & _CHANGE_ARGS or ("target" in keys and "replacement" in keys):
            return _bad(f"{name}: the arguments are those of a file change")
    return ToolClass("harmless")


# --------------------------------------------------------------------------- Antigravity to Claude Code


def to_claude(payload: Mapping[str, Any], role: Optional[str], file_text: Optional[str]) -> Dict[str, Any]:
    """The Claude Code hook input for an Antigravity payload (6.1, 6.3). An append becomes a full write with the text."""
    call = payload.get("toolCall") or {}
    name = call.get("name")
    args = call.get("args") or {}
    cwd = payload.get("cwd") or ((payload.get("workspacePaths") or [""])[0])
    root, conv = payload.get("rootConversationId"), payload.get("conversationId")
    out: Dict[str, Any] = {"hook_event_name": payload.get("hookEventName"), "session_id": root or conv, "cwd": cwd}
    if not root or conv != root:
        out["agent_id"] = conv or "unknown-subagent"          # no root id: never the main agent, so never asked
    if "agent_id" in out and role:
        out["agent_type"] = role
    if name == "edit_file":
        out["tool_name"] = "Edit"
        out["tool_input"] = {"file_path": args.get("Path"), "old_string": args.get("Target"), "new_string": args.get("Replacement")}
    elif name == "write_file":
        content = args.get("Content", "")
        if args.get("Append"):
            content = (file_text or "") + content
        out["tool_name"] = "Write"
        out["tool_input"] = {"file_path": args.get("Path"), "content": content}
    elif name == "run_command":
        out["tool_name"] = "Bash"
        out["tool_input"] = {"command": args.get("CommandLine")}
    elif name:
        out["tool_name"] = name
        out["tool_input"] = dict(args) if isinstance(args, Mapping) else {}
    return out


# --------------------------------------------------------------------------- Claude Code to Antigravity


def _decided(guard_output: Any) -> Dict[str, Any]:
    if not isinstance(guard_output, Mapping):
        return {}
    inner = guard_output.get("hookSpecificOutput")
    return inner if isinstance(inner, Mapping) else {}


def pre_tool_answer(guard_output: Any, unattended: bool) -> Dict[str, Any]:
    """`{}`, `deny` with a reason, or `force_ask`. Never an approval, and never a question when unattended (6.2-6.5)."""
    inner = _decided(guard_output)
    word = inner.get("permissionDecision")
    reason = inner.get("permissionDecisionReason")
    reason = reason if isinstance(reason, str) else ""
    if word == "deny":
        return {"decision": "deny", "reason": reason}
    if word == "ask":
        if unattended:
            return {"decision": "deny", "reason": reason or "the guard would ask, and an unattended run cannot answer"}
        return {"decision": "force_ask", "reason": reason or "the guard asks you to confirm this call"}
    return {}


def post_tool_answer(hook_output: Any, original: Optional[str]) -> Dict[str, Any]:
    """`{}`, or `overwriteResult` with the original result first and the hook's text after it (6.6, 7.2, 7.3)."""
    text = _decided(hook_output).get("additionalContext")
    if isinstance(hook_output, Mapping) and hook_output.get("decision") == "block":
        reason = hook_output.get("reason")
        if isinstance(reason, str) and reason.strip():
            text = reason
    if not isinstance(text, str) or not text.strip():
        return {}
    return {"overwriteResult": f"{original or ''}\n\n{text}"}


# --------------------------------------------------------------------------- the Stop check


@dataclass(frozen=True)
class StopNotice:
    message: Optional[str]           # what to announce now (None: nothing)
    announced: FrozenSet[str]        # what to remember for the rest of the turn


def stop_notice(unverified: Iterable[str], announced: Iterable[str], invocation_num: int) -> StopNotice:
    """Names the unverified tasks when the set differs from the one last announced in this turn (7.5). A new turn
    (`invocation_num` 0) forgets earlier announcements. It never blocks the end of the turn."""
    now = frozenset(str(t) for t in unverified)
    before = frozenset() if invocation_num == 0 else frozenset(str(t) for t in announced)
    if not now or now == before:
        return StopNotice(None, now)
    names = ", ".join(sorted(now, key=lambda t: (len(t), t)))
    return StopNotice(f"Tasks marked Done whose gate failed or did not finish: {names}. "
                      "Run `ck gate <spec> --task <N>` for each before you rely on them.", now)
