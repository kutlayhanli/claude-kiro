#!/bin/bash
# Q7: host the unmodified JS toy workflow inside an Antigravity Python workflow.
here=$(cd "$(dirname "$0")" && pwd); runner=$(cd "$here/../../../opencode/src" && pwd)/runner.mjs; repo=$(sh "$here/scratch-repo.sh"); cd "$repo"; cp "$here/q7-host.py" wf.py; mkdir -p .agents
sed "s/q6-wf.py/q7-host.py/; s#Path(__file__).parent#Path('$here')#" "$here/q6-approve.py" > approve.py
jq -n --arg a "python3 '$repo/approve.py'" '{"approve-wf":{PreToolUse:[{matcher:"run_workflow",hooks:[{command:$a}]}]}}' > .agents/hooks.json; git add -A; git commit -qm wf
A=$(jq -nc --arg r "$runner" --arg s "$here/q3-toy.js" --arg a "$here/q3-args.json" '{runner:$r,script:$s,argsFile:$a}')
agy -p "/run-workflow Run the saved script wf.py exactly as it is, passing the arguments $A. Wait for it to finish, then reply with its log lines." --mode auto --output-format json --print-timeout 9m </dev/null 2> err.txt | jq -r '.status,.response,.error'
tail -3 err.txt; cat q7-out.json; rm -rf "$repo"
