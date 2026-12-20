#!/bin/bash
# Q6b: model names, workflow args and the ck guard inside workflow agents.
here=$(cd "$(dirname "$0")" && pwd); repo=$(sh "$here/scratch-repo.sh"); cd "$repo"; cp "$here/q6b-wf.py" wf.py; mkdir -p .agents
sed 's/q6-wf.py/q6b-wf.py/' "$here/q6-approve.py" > "$repo/approve.py"; sed -i "s#Path(__file__).parent#Path('$here')#" "$repo/approve.py"
jq -n --arg a "python3 '$repo/approve.py'" --arg g "python3 '$here/agy-hook.py' pre-tool-guard" '{"approve-wf":{PreToolUse:[{matcher:"run_workflow",hooks:[{command:$a}]}]},"ck-guard":{PreToolUse:[{matcher:"edit_file|write_file|run_command",hooks:[{command:$g}]}]}}' > .agents/hooks.json
git add -A; git commit -qm wf
AGY_HOOK_LOG=$repo/.guard.log agy -p '/run-workflow Run the saved script wf.py exactly as it is, passing the arguments {"spec":"demo","n":3}. Wait for it to finish, then reply with its log lines.' --mode auto --output-format json --print-timeout 9m </dev/null 2> err.txt | jq -c '{status,response,error}'
tail -3 err.txt; cat .hook.log q6-out.json; echo; jq -c '{tool:.in.toolCall.name,sub:(.in.conversationId!=.in.rootConversationId),model:.in.modelName,out:.out.decision}' .guard.log
grep -c test_neg tests/test_calc.py; rm -rf "$repo"
