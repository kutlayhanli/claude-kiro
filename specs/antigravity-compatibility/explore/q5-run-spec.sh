#!/bin/bash
# Q5: run the real spec-implement.js on the tiny spec through the agy bridge. usage: q5-run-spec.sh <repo from q5-make-spec.sh>
here=$(cd "$(dirname "$0")" && pwd); plugin=$(cd "$here/../../../plugin" && pwd); R=$1; cd "$R" || exit 2
ck worktree start slugify --json > "$R.start.json" || exit 3
W=$(ck plan slugify --json | jq -r .worktreeDir)
jq -n --slurpfile p <(ck plan slugify --json) --slurpfile a <(ck agents --json) --arg r "$R" --arg w "$W" --arg b "$plugin/resources/spec-implement-brief.md" \
 '$p[0] as $p | $a[0].roles as $g | {spec:"slugify",brief:$b,root:$r,worktreeDir:$w,into:"integrate/slugify",targetDir:($w+"/slugify-integration"),agentSlots:4,finishFirst:true,interactive:false,maxRetries:1,onFailure:"continue",maxConcurrent:null,fullGateEvery:10,mergeBatch:4,agents:$g,arbiterAgent:"spec:arbiter",auditorAgent:"spec:auditor",runnerAgent:"spec:runner",progressRun:null,etaLine:null} + ($p|{wave,titles,tracks,risk,complexity,deps,remaining,verifiedBy})' > "$R.args.json"
agy -p /usage </dev/null
AGY_MAP=1 AGY_MODE=${AGY_MODE:-auto} AGY_CWD=$R AGY_LOG=$R.agents.ndjson AGY_HOOK_LOG=$R.hooks.ndjson timeout 1500 node "$here/q3-bridge.mjs" "$plugin/workflows/spec-implement.js" "$R.args.json" > "$R.result.json"
echo "bridge exit=$?"; agy -p /usage </dev/null
echo "== result"; jq . "$R.result.json" | head -c 3500
echo "== agents"; jq -r '[.t,.label,.slug,.status,(.duration_seconds|tostring|.[0:5]),.usage.total_tokens,.error]|@tsv' "$R.agents.ndjson"
echo "== target"; git log --oneline integrate/slugify | head; (cd "$W/slugify-integration" && python3 -m unittest -q; ck gate slugify | tail -5)
