#!/usr/bin/env bash
# Q1: do PreToolUse/PostToolUse hooks fire for WebFetch calls made by subagents
# (Agent tool) and by Workflow agents, with the URL and a fetch status? Can a
# PreToolUse hook block one (exit 2), which D7's hard caps need?
# Usage: q1-hook-sees-subagent-webfetch.sh <scratch-dir>
set -u
D=${1:?scratch dir}
rm -rf "$D"; mkdir -p "$D/.claude"
LOG="$D/hook.log"
cat > "$D/hook.sh" <<EOF
#!/usr/bin/env bash
in=\$(cat)
printf '%s\n' "\$in" >> "$LOG"
# Block example.org on PreToolUse to test hard caps.
if printf '%s' "\$in" | grep -q '"hook_event_name":"PreToolUse"' && printf '%s' "\$in" | grep -q 'example.org'; then
  echo "blocked by research cap probe" >&2; exit 2
fi
exit 0
EOF
chmod +x "$D/hook.sh"
cat > "$D/.claude/settings.json" <<EOF
{"hooks":{
 "PreToolUse":[{"matcher":"WebFetch","hooks":[{"type":"command","command":"$D/hook.sh"}]}],
 "PostToolUse":[{"matcher":"WebFetch","hooks":[{"type":"command","command":"$D/hook.sh"}]}]
}}
EOF
cd "$D"
run() { echo "== $1"; timeout 300 claude -p "$2" --allowedTools "WebFetch,Agent,Workflow" 2>&1 | tail -5; }
run main     "Use WebFetch on https://example.com/?probe=main and reply with the page title only."
run subagent "Use the Agent tool (general-purpose) to WebFetch https://example.com/?probe=subagent and then https://example.org/?probe=subagent-blocked, and report the title and whether the second fetch was blocked. Do not fetch yourself."
run workflow "Use the Workflow tool with this inline script exactly: export const meta = {name:'hook-probe', description:'probe'}
const r = await agent('WebFetch https://example.com/?probe=workflow and reply with the page title only.', {label:'probe'})
return r
Reply with what it returned."
echo "== hook log (event, tool, url, agent fields)"
python3 -I - "$LOG" <<'PY'
import json,sys
for l in open(sys.argv[1]):
    d=json.loads(l)
    ti=d.get('tool_input',{}); tr=d.get('tool_response')
    print(d.get('hook_event_name'), d.get('tool_name'), ti.get('url'),
          'agent_id=%s'%d.get('agent_id'), 'agent_type=%s'%d.get('agent_type'),
          'resp=%s'%(str(tr)[:80] if tr is not None else None))
PY
