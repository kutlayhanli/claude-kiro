#!/bin/bash
# Q6: does a saved Python workflow run headless? usage: [APPROVE=1] q6-python-live.sh [extra agy flags]
# APPROVE=1 adds a workspace hook that approves exactly this script.
here=$(cd "$(dirname "$0")" && pwd); repo=$(sh "$here/scratch-repo.sh"); cd "$repo"; cp "$here/q6-wf.py" wf.py; mkdir -p .agents/agents
printf -- '---\nname: ck-implementer\ndescription: implements one task\ntools: [read_file, edit_file, write_file, run_command]\n---\nDo the task.\n' > .agents/agents/ck-implementer.md
[ -n "$APPROVE" ] && jq -n --arg c "python3 '$here/q6-approve.py'" '{"approve-wf":{PreToolUse:[{matcher:"",hooks:[{type:"command",command:$c,timeout:20}]}]}}' > .agents/hooks.json
git add -A; git commit -qm wf; t=$(date +%s)
agy -p '/run-workflow Run the saved script wf.py exactly as it is, without editing it. Wait for it to finish, then reply with its log lines.' --mode auto "$@" --output-format stream-json --print-timeout 9m </dev/null > out.ndjson 2> err.txt
echo "exit=$? after $(( $(date +%s) - t ))s"; jq -c 'select(.event=="result").result|{status,response,error,usage}' out.ndjson; tail -5 err.txt
echo "== tools called"; jq -c 'select(.step_update.state=="DONE" and .step_update.step_type=="tool").step_update|[.tool_name,(.tool_info.parameters|tostring|.[0:300]),(.tool_info.error//"")]' out.ndjson
echo "== hook"; cat .hook.log 2>/dev/null
echo "== q6-out.json"; cat q6-out.json; echo; git diff --stat HEAD -- wf.py; echo "repo: $repo"
