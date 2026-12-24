#!/usr/bin/env bash
# Capture real Antigravity (`agy`) hook payloads for the guard tests (spec antigravity-compatibility, Task 9; run by Task 79).
# It starts paid `agy` sessions and spends quota, so it refuses to start without CK_AGY_LIVE=1. Run it only when the
# maintainer asked for it, outside any sandbox. Usage: CK_AGY_LIVE=1 capture.sh [out-dir]   (default: hook_inputs/captured/)
#
# It runs two short headless sessions (main agent, then a subagent) in a temp git project, each with a recording hook (record_hook.py) on every tool
# call and every PostToolUse, Stop and PostInvocation: the main agent edits, writes, appends, reads, runs a shell command (once with
# BypassSandbox: true) and calls manage_task; then a subagent (invoke_subagent) does the same. normalize.py replaces
# user names, home paths and e-mail addresses with placeholders and writes <kind>-<main|sub>.json (origin: captured; earlier captures are overwritten),
# plus tests/fixtures/agy/tools.json with the tool list of the session's init event.
set -euo pipefail

if [ "${CK_AGY_LIVE:-}" != "1" ]; then
  echo "capture.sh spends Antigravity quota: set CK_AGY_LIVE=1 to run it (only when asked to)." >&2
  exit 2
fi

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="${1:-$HERE/captured}"
AGY="${AGY:-agy}"
command -v "$AGY" >/dev/null || { echo "agy not found on PATH (set AGY=...)" >&2; exit 1; }
VERSION="$("$AGY" --version | grep -Eo '[0-9]+\.[0-9]+\.[0-9]+' | head -1)"
[ -n "$VERSION" ] || { echo "could not read the agy version" >&2; exit 1; }

RAW="$(mktemp -d)"
PROJECT="$(mktemp -d)"
trap 'rm -rf "$PROJECT" "$RAW"' EXIT

git -C "$PROJECT" init -q -b main
git -C "$PROJECT" config user.email capture@example.com
git -C "$PROJECT" config user.name Capture
mkdir -p "$PROJECT/tests" "$PROJECT/.agents"
printf 'def add(a, b):\n    return a + b\n' > "$PROJECT/calc.py"
printf 'from calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n' > "$PROJECT/tests/test_calc.py"
CMD="python3 $(printf '%q' "$HERE/record_hook.py") $(printf '%q' "$RAW")"
jq -n --arg cmd "$CMD" '
  def h: {"type": "command", "command": $cmd, "timeout": 30};
  # PreToolUse/PostToolUse nest handlers under a matcher; Stop and PostInvocation take a flat list of handlers
  # (antigravity.google/docs/hooks). The nested form there makes agy reject the whole file, so no hook runs.
  {record: {
    PreToolUse: [{matcher: "*", hooks: [h]}],
    PostToolUse: [{matcher: "*", hooks: [h]}],
    Stop: [h],
    PostInvocation: [h]
  }}' > "$PROJECT/.agents/hooks.json"
git -C "$PROJECT" add -A
git -C "$PROJECT" commit -qm init

STEPS='1. Use edit_file to change calc.py so add returns b + a. 2. Use write_file to overwrite notes.txt with the word hello. 3. Use write_file with Append true to append one line "# end" to calc.py. 4. Use read_file on calc.py. 5. Use run_command to run: ls. 6. Use run_command with BypassSandbox true to run: git add calc.py. 7. Use manage_task with Action list. Then answer done.'

cd "$PROJECT"
"$AGY" -p "Do these steps in order with exactly these tools. $STEPS" --mode auto --output-format stream-json --print-timeout 10m > "$RAW/main.ndjson" 2> "$RAW/main.err" || true
"$AGY" -p "Start one subagent with invoke_subagent (TypeName self, workspace inherit). Give it exactly these steps, wait for it and report its answer: $STEPS" --mode auto --output-format stream-json --print-timeout 10m > "$RAW/sub.ndjson" 2> "$RAW/sub.err" || true

python3 "$HERE/normalize.py" "$RAW" "$OUT" "$VERSION" "$PROJECT" "$RAW/main.ndjson"
echo "Review the files for private data, then compare with 'uv run pytest -q tests/test_agy_captures.py'."
