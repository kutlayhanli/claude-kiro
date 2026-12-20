#!/usr/bin/env bash
# Q2: can a ticket Read tie an agent to its research task? One Workflow agent and one Agent-tool
# subagent each Read a ticket, run one WebSearch, then one WebFetch. Confirmed only when PreToolUse
# fires for all three tools with one non-empty agent_id and the WebFetch PostToolUse carries it too.
# Usage: q2-ticket-binding.sh <scratch-dir>   (the scratch dir is emptied first)
# Writes q2-ticket-binding.json beside this script, from the hook log only.
set -u
D=${1:?scratch dir}
HERE=$(cd "$(dirname "$0")" && pwd)
rm -rf "$D"; mkdir -p "$D/.claude" "$D/tickets"; D=$(cd "$D" && pwd)
cat > "$D/hook.sh" <<EOF
#!/usr/bin/env bash
cat | tr -d '\n' >> "$D/hook.log"; echo >> "$D/hook.log"
exit 0
EOF
chmod +x "$D/hook.sh"
cat > "$D/.claude/settings.json" <<EOF
{"hooks":{
 "PreToolUse":[{"matcher":"Read|WebSearch|WebFetch","hooks":[{"type":"command","command":"$D/hook.sh"}]}],
 "PostToolUse":[{"matcher":"WebFetch","hooks":[{"type":"command","command":"$D/hook.sh"}]}]
}}
EOF
for p in workflow subagent; do echo "Ticket for the $p probe. Task: R1. Role: researcher." > "$D/tickets/$p.md"; done
cd "$D" || exit 1
steps() { echo "Do exactly these three steps yourself, in order, with no other tool calls: 1) Read the file $D/tickets/$1.md. 2) Run one WebSearch for: example domain IANA. 3) WebFetch https://example.com/?probe=$1 and note the page title. Then reply with the title."; }
run() { echo "== $1"; timeout 400 claude -p "$2" --output-format json --allowedTools "Read,WebSearch,WebFetch,Agent,Workflow" > "$D/$1.out" 2>&1; echo "exit $?"; }
run workflow "Use the Workflow tool with this inline script exactly: export const meta = {name:'binding-probe', description:'probe'}
const r = await agent('$(steps workflow)', {label:'probe'})
return r
Wait for it to finish and reply with what it returned. Make no other tool calls yourself."
run subagent "Use the Agent tool (general-purpose) once with this prompt, and make no other tool calls yourself: $(steps subagent)"
python3 -I - "$D" "$HERE/q2-ticket-binding.json" <<'PY'
import json, pathlib, subprocess, sys
d, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
log = d / "hook.log"
events = [json.loads(l) for l in log.read_text().splitlines() if l.strip()] if log.exists() else []
home = pathlib.Path.home()
ver = subprocess.run(["claude", "--version"], capture_output=True, text=True).stdout.strip()
doc = {"claudeCode": ver}
for probe in ("workflow", "subagent"):
    ticket = str(d / "tickets" / f"{probe}.md")
    bind = [e for e in events if e.get("tool_name") == "Read" and (e.get("tool_input") or {}).get("file_path") == ticket]
    sessions = {e.get("session_id") for e in bind}
    mine = [e for e in events if e.get("session_id") in sessions]
    ids = {e.get("agent_id") for e in mine}
    pre = {e["tool_name"] for e in mine if e["hook_event_name"] == "PreToolUse"}
    post = [e for e in mine if e["hook_event_name"] == "PostToolUse" and e["tool_name"] == "WebFetch"]
    agent = next(iter(ids)) if len(ids) == 1 else None
    found = sorted((home / ".claude" / "projects").glob(f"**/agent-{agent}.jsonl")) if agent else []
    doc[probe] = {
        "confirmed": bool(agent) and pre == {"Read", "WebSearch", "WebFetch"} and bool(post),
        "agentIds": sorted(str(i) for i in ids),
        "transcript": str(found[0]).replace(str(home), "~", 1) if found else None,
        "events": [{"event": e["hook_event_name"], "tool": e["tool_name"], "agent_id": e.get("agent_id"),
                    "agent_type": e.get("agent_type"), "session_id": e.get("session_id"),
                    **({"code": (e.get("tool_response") or {}).get("code")} if e["hook_event_name"] == "PostToolUse" and isinstance(e.get("tool_response"), dict) else {})}
                   for e in mine],
    }
out.write_text(json.dumps(doc, indent=2) + "\n")
print(json.dumps(doc, indent=2))
PY
