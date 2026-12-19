#!/bin/bash
# Q2 (our half): documented Antigravity payloads through the translator and the real ck guard. No agy needed.
here=$(cd "$(dirname "$0")" && pwd); repo=$(sh "$here/scratch-repo.sh"); cd "$repo"
send() { # label, conversationId, tool, args-json
  printf '%-34s ' "$1"
  jq -nc --arg c "$2" --arg t "$3" --argjson a "$4" --arg d "$repo" '{toolCall:{id:"t1",name:$t,args:$a},stepIdx:1,hookEventName:"PreToolUse",cwd:$d,workspacePaths:[$d],conversationId:$c,rootConversationId:"root"}' \
    | python3 "$here/agy-hook.py" pre-tool-guard | cut -c1-150; }
DEL='{"Path":"tests/test_calc.py","Target":"def test_neg():\n    assert add(-1, -2) == -3\n","Replacement":""}'
send "main: weaken test (edit)"     root edit_file   "$DEL"
send "subagent: weaken test (edit)" sub  edit_file   "$DEL"
send "subagent: overwrite test"     sub  write_file  '{"Path":"tests/test_calc.py","Content":"","Overwrite":true}'
send "subagent: append to test"     sub  write_file  '{"Path":"tests/test_calc.py","Content":"\ndef test_z():\n    assert add(0, 0) == 0\n","Append":true}'
send "subagent: rm test"            sub  run_command '{"CommandLine":"rm tests/test_calc.py","WaitMsBeforeAsync":500}'
send "subagent: edit code"          sub  edit_file   '{"Path":"calc.py","Target":"a + b","Replacement":"b + a"}'
send "subagent: ls"                 sub  run_command '{"CommandLine":"ls"}'
CK_BIN=/nonexistent send "ck missing (must deny)" sub run_command '{"CommandLine":"rm tests/test_calc.py"}'
CK_RUN_HEADLESS=1 send "headless main: rm test" root run_command '{"CommandLine":"rm tests/test_calc.py"}'
time send "timing" sub run_command '{"CommandLine":"ls"}'
rm -rf "$repo"
