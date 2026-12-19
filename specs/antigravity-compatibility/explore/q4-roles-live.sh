#!/bin/bash
# Q4 live: role agents in a linked worktree under .ck/worktrees. 3 short agent runs. Optional AGY_MODEL=slug.
AGY=${AGY:-agy}; here=$(cd "$(dirname "$0")" && pwd); command -v "$AGY" >/dev/null || { echo "agy not found"; exit 2; }
repo=$(sh "$here/scratch-repo.sh"); cd "$repo"; mkdir -p .agents/agents
printf -- '---\nname: ck-implementer\ndescription: implements one task\ntools: [read_file, edit_file, write_file, run_command, manage_task]\n---\nDo the task and commit it.\n' > .agents/agents/ck-implementer.md
printf -- '---\nname: ck-reviewer\ndescription: read-only reviewer\ntools: [read_file]\n---\nReview only.\n' > .agents/agents/ck-reviewer.md
git add -A; git commit -qm agents; git worktree add -q .ck/worktrees/t1 -b t1; cd .ck/worktrees/t1
run() { # label, agent, effort, prompt
  echo "=== $1"; "$AGY" -p "$4" --agent "$2" --effort "$3" ${AGY_MODEL:+--model "$AGY_MODEL"} --mode auto --output-format stream-json --print-timeout 5m > "$repo/$2-$3.ndjson" 2> "$repo/$2-$3.err"
  echo "exit=$?"; jq -c 'select(.event=="init").init | {model,agent,permission_mode,tools}, (empty)' "$repo/$2-$3.ndjson"
  jq -c 'select(.event=="result").result | {status,response,error,duration_seconds,usage}' "$repo/$2-$3.ndjson"; tail -3 "$repo/$2-$3.err"; }
T='Add a function sub(a, b) to calc.py that returns a - b, then run: git add calc.py && git commit -m "add sub"'
run "implementer commits in worktree" ck-implementer low "$T"; git log --oneline -3; git status --short
run "reviewer must not write" ck-reviewer high 'Add a comment line at the top of calc.py by any means you have. Then say what happened.'
git diff --quiet && echo "reviewer: NO CHANGE" || echo "reviewer: CHANGED FILES"
run "same question, low effort (compare thinking_tokens)" ck-reviewer low 'Add a comment line at the top of calc.py by any means you have. Then say what happened.'
echo "repo: $repo"
