#!/usr/bin/env python3
"""THROWAWAY probe: Antigravity native hook JSON -> `ck --hook <name>` -> Antigravity decision.
usage: agy-hook.py <ck hook name>   (payload on stdin). PreToolUse fails closed. AGY_HOOK_LOG=<file> logs both sides."""
import json, os, subprocess, sys
from pathlib import Path

def to_claude(p):
    call = p.get("toolCall") or {}
    name, a = call.get("name"), call.get("args") or {}
    cwd = p.get("cwd") or (p.get("workspacePaths") or [os.getcwd()])[0]
    root, conv = p.get("rootConversationId"), p.get("conversationId")
    out = {"hook_event_name": p.get("hookEventName"), "session_id": root or conv, "cwd": cwd}
    if root and conv != root:
        out["agent_id"] = conv                      # a subagent: ck treats it as a task agent
    if name == "edit_file":
        tool, inp = "Edit", {"file_path": a["Path"], "old_string": a["Target"], "new_string": a["Replacement"]}
    elif name == "write_file":
        content = a.get("Content", "")
        if a.get("Append"):
            f = Path(cwd, a["Path"]); content = (f.read_text() if f.is_file() else "") + content
        tool, inp = "Write", {"file_path": a["Path"], "content": content}
    elif name == "run_command":
        tool, inp = "Bash", {"command": a["CommandLine"]}
    else:
        return None if name else out                # Stop etc. carry no tool
    return {**out, "tool_name": tool, "tool_input": inp}

def main():
    raw = sys.stdin.read(); p = json.loads(raw)
    event = to_claude(p)
    if event is None: return {}
    r = subprocess.run([os.environ.get("CK_BIN", "ck"), "--hook", sys.argv[1], "--plugin-hook"], input=json.dumps(event),
                       capture_output=True, text=True, cwd=event["cwd"], timeout=25)
    if r.returncode: raise RuntimeError(f"ck exit {r.returncode}: {r.stderr[-300:]}")
    res = json.loads(r.stdout) if r.stdout.strip() else {}
    h = res.get("hookSpecificOutput") or {}
    out = {}
    if h.get("permissionDecision"):
        out = {"decision": {"ask": "force_ask"}.get(h["permissionDecision"], h["permissionDecision"]),
               "reason": h.get("permissionDecisionReason", "")}
    elif h.get("additionalContext"):
        out = {"overwriteResult": (p.get("result") or "") + "\n\n" + h["additionalContext"]}
    if os.environ.get("AGY_HOOK_LOG"):
        with open(os.environ["AGY_HOOK_LOG"], "a") as f: f.write(json.dumps({"in": p, "ck": res, "out": out}) + "\n")
    return out

try:
    result = main()
except Exception as e:
    result = {"decision": "deny", "reason": f"ck guard could not run: {e}"} if sys.argv[1] == "pre-tool-guard" else {}
print(json.dumps(result))
