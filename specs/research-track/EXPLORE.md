# Explore: Research Track

**Updated:** 2026-12-19
**Plan:** specs/research-track/PLAN.md
**Outcome:** Back to planning (finding folded into PLAN.md D3/D7)

## Questions
| # | Question | Informs | Result |
|---|----------|---------|--------|
| Q1 | Do PreToolUse/PostToolUse hooks fire for WebFetch calls made by Agent subagents and Workflow agents, with URL and fetch status, and can PreToolUse block one? | D3, D7 | Confirmed, with one gap (no task/label in the payload) |

## Findings

### Q1: Do hooks see subagent and Workflow-agent WebFetch calls?
**Experiment:** `specs/research-track/explore/q1-hook-sees-subagent-webfetch.sh` - a scratch folder with a
`.claude/settings.json` that logs every PreToolUse/PostToolUse WebFetch event and blocks `example.org` on
PreToolUse (exit 2); three headless `claude -p` runs (main session, Agent subagent, one-agent Workflow).
Claude Code as installed on 2026-12-19, model claude-opus-5-5.
**Ran:** `bash specs/research-track/explore/q1-hook-sees-subagent-webfetch.sh <scratch-dir>`
**Saw:**
```
PreToolUse  WebFetch https://example.com/?probe=main             agent_type=web-fetch
PostToolUse WebFetch https://example.com/?probe=main             agent_type=web-fetch          code 200
PreToolUse  WebFetch https://example.com/?probe=subagent         agent_type=general-purpose
PostToolUse WebFetch https://example.com/?probe=subagent         agent_type=general-purpose    code 200
PreToolUse  WebFetch https://example.org/?probe=subagent-blocked agent_type=general-purpose    (no Post: blocked)
PreToolUse  WebFetch https://example.com/?probe=workflow         agent_type=workflow-subagent
PostToolUse WebFetch https://example.com/?probe=workflow         agent_type=workflow-subagent  code 200
```
The subagent reported `PreToolUse:WebFetch hook error: ... blocked by research cap probe`.
A Workflow agent's PostToolUse payload has: `session_id`, `agent_id`, `agent_type: "workflow-subagent"`,
`model`, `effort`, `tool_input.url`, `tool_input.prompt`, `tool_response.{code, codeText, bytes, url, result,
durationMs}`, `tool_use_id`. It has **no workflow run id and no agent label**.
**Means:**
- D3 holds: a hook ledger can record every fetch from researcher and verifier agents, with HTTP code, so "actually
  fetched" is checked independently of the agent's report. A blocked or failed fetch has no PostToolUse with
  code 200.
- D7 holds: PreToolUse exit 2 blocks a call inside a subagent, so hard caps work.
- Gap: the hook cannot tell which research task an agent belongs to. Run-level caps work as is; per-task caps
  and per-task ledgers need an `agent_id` -> task mapping (or a task tag the hook can read). See PLAN.md
  Delegated to Spec.
- `tool_response.result` is the model-processed answer to the fetch prompt, not raw page text, so the hook ledger
  proves fetch and status, not verbatim quotes. Quote checking stays with the verifier (D4).

## Surprises
- In this build the main session's WebFetch ran inside a `web-fetch` agent, not the main loop. The hook saw it
  anyway.
- The `--permission-mode bypassPermissions` form of the probe was refused by the auto-mode check; the probe
  uses `--allowedTools "WebFetch,Agent,Workflow"` instead.

## Still Unknown
- [ ] Whether `agent_id` can be tied to a Workflow agent label from inside the workflow (for per-task
      attribution), or whether a task tag in the WebFetch prompt is the practical route.
