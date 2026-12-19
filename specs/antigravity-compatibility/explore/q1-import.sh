#!/bin/bash
# Q1: what does `agy plugin import` keep of plugin/ ? Uses a throwaway HOME; no model calls.
AGY=$(command -v "${AGY:-agy}") || { echo "agy not found"; exit 2; }
src=$(cd "$(dirname "$0")/../../../plugin" && pwd); export HOME=$(mktemp -d "${TMPDIR:-/tmp}/agy-home.XXXXXX")
"$AGY" --version; "$AGY" plugin import "$src"; echo "import exit=$?"
"$AGY" plugin list --json
for p in "$HOME"/.gemini/config/plugins/*/; do
  echo "== $p"; "$AGY" plugin validate "$p"; echo "validate exit=$?"
  diff -rq "$src" "$p"; echo "-- hooks"; cat "$p/hooks.json"
  echo "-- leftover Claude names"; grep -rnoE 'CLAUDE_PLUGIN_ROOT|AskUserQuestion|\$ARGUMENTS|Workflow tool' "$p" | awk -F: '{print $1": "$3}' | sort | uniq -c
done
echo "inspect, then delete: $HOME"
