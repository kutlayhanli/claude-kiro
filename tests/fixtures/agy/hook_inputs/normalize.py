#!/usr/bin/env python3
"""Turn the raw payloads of one capture.sh run into fixtures.

Usage: normalize.py <raw-dir> <out-dir> <agy-version> <project-dir> [<init-ndjson>]
(capture.sh passes hook_inputs/captured/ as <out-dir>; tools.json always goes to tests/fixtures/agy/tools.json.)

Replaces the project path with /work/demo, the home directory with /home/user, the user name with `user` and e-mail
addresses with user@example.com. Each payload gets `agyVersion` and `origin: captured`, and is named
<kind>-<main|sub>.json (kind: edit, write, append, shell, shell-bypass-sandbox, read, manage-task, turn-end; PostToolUse
payloads are named post-<kind>-..., a Stop payload stop-...). Within one run the first payload of each name wins; files
of an earlier run are overwritten. The tool list of the init event, when given, becomes tools.json (same two keys).
"""
import getpass
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS_JSON = HERE.parent / "tools.json"


def kind_of(p):
    event = p.get("hookEventName")
    if event == "PostInvocation":
        return "turn-end"
    if event == "Stop":
        return "stop"
    if event == "PostToolUse":
        inner = kind_of({**p, "hookEventName": "PreToolUse"})
        return "post-" + inner if inner else None
    call = p.get("toolCall") or {}
    name, args = call.get("name"), call.get("args") or {}
    if name == "edit_file":
        return "edit"
    if name == "write_file":
        return "append" if args.get("Append") else "write"
    if name == "run_command":
        return "shell-bypass-sandbox" if args.get("BypassSandbox") is True else "shell"
    if name == "manage_task":
        return "manage-task"
    if name == "read_file":
        return "read"
    return None


def scrub(text, project, home, user):
    text = text.replace(project, "/work/demo")
    text = text.replace(home, "/home/user")
    if len(user) >= 3:
        text = re.sub(r"\b%s\b" % re.escape(user), "user", text)
    return re.sub(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", "user@example.com", text)


def main(argv):
    raw_dir, out_dir, version, project = Path(argv[1]), Path(argv[2]), argv[3], os.path.realpath(argv[4])
    home, user = str(Path.home()), getpass.getuser()
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    names = set()
    for path in sorted(raw_dir.glob("raw-*.json")):
        try:
            payload = json.loads(scrub(path.read_text(), project, home, user))
        except ValueError:
            continue
        kind = kind_of(payload)
        if kind is None:
            continue
        who = "sub" if payload.get("rootConversationId") and payload.get("conversationId") != payload["rootConversationId"] else "main"
        name = "%s-%s.json" % (kind, who)
        if name in names:
            continue
        names.add(name)
        target = out_dir / name
        payload = {"agyVersion": version, "origin": "captured", **payload}
        target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        written.append(target.name)
    if len(argv) > 5 and Path(argv[5]).is_file():
        for line in Path(argv[5]).read_text().splitlines():
            try:
                event = json.loads(scrub(line, project, home, user))
            except ValueError:
                continue
            init = event.get("init") if event.get("event") == "init" else None
            if init and init.get("tools") is not None:
                tools = {"agyVersion": version, "origin": "captured", "tools": init["tools"]}
                TOOLS_JSON.write_text(json.dumps(tools, indent=2, sort_keys=True) + "\n")
                written.append(str(TOOLS_JSON))
                break
    print("wrote: " + ", ".join(written))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
