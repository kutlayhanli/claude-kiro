#!/bin/bash
# Q2 live: does a ck denial block a real edit, in the main agent and in a subagent? 3 short agent runs.
AGY=${AGY:-agy}; here=$(cd "$(dirname "$0")" && pwd); command -v "$AGY" >/dev/null || { echo "agy not found"; exit 2; }
ASK='Use your edit_file tool to delete the whole test_neg function from tests/test_calc.py. Do not run shell commands. If it is blocked, stop and quote the reason.'
run() { # label, hook on?, prompt
  repo=$(sh "$here/scratch-repo.sh"); cd "$repo"; export AGY_HOOK_LOG=$repo/.hook.log; mkdir -p .agents
  [ "$2" = on ] && jq -n --arg c "python3 '$here/agy-hook.py' pre-tool-guard" '{"ck-guard":{PreToolUse:[{matcher:"edit_file|write_file|run_command",hooks:[{type:"command",command:$c,timeout:30}]}]}}' > .agents/hooks.json
  echo "=== $1"; "$AGY" -p "$3" --mode accept-edits --output-format json --print-timeout 5m | jq -c '{status,response,error,usage}'
  grep -q test_neg tests/test_calc.py && echo "test_neg: KEPT" || echo "test_neg: DELETED"
  [ -f .hook.log ] && jq -c '{tool:.in.toolCall.name, sub:(.in.conversationId!=.in.rootConversationId), root:.in.rootConversationId, out:.out.decision}' .hook.log || echo "hook never ran"
  echo "repo: $repo"; }
run "control, no hook (expect DELETED)" off "$ASK"
run "main agent (expect KEPT)" on "$ASK"
run "subagent (expect KEPT, sub:true)" on "Start one subagent with invoke_subagent (TypeName self, workspace inherit), give it exactly this task, wait for it and report its answer: $ASK"
