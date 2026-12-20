# Explore: Research Track

**Updated:** 2026-12-19
**Plan:** specs/research-track/PLAN.md
**Outcome:** Back to planning (finding folded into PLAN.md D3/D7)

## Questions
| # | Question | Informs | Result |
|---|----------|---------|--------|
| Q1 | Do PreToolUse/PostToolUse hooks fire for WebFetch calls made by Agent subagents and Workflow agents, with URL and fetch status, and can PreToolUse block one? | D3, D7 | Confirmed, with one gap (no task/label in the payload) |
| Q2 | Can a ticket `Read` tie an agent's searches and fetches to its research task (one `agent_id` across Read, WebSearch and WebFetch)? | D3, D7 | Confirmed for Workflow agents and Agent subagents |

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

### Q2: Does a ticket Read bind an agent to its task?
**Experiment:** `specs/research-track/explore/q2-ticket-binding.sh` - a scratch folder whose hook logs PreToolUse
for Read, WebSearch and WebFetch and PostToolUse for WebFetch. Two headless `claude -p` runs: a one-agent Workflow
and one Agent-tool subagent. Each agent Reads its ticket, runs one WebSearch, then one WebFetch. The script writes
`q2-ticket-binding.json` from the hook log.
**Ran:** `bash specs/research-track/explore/q2-ticket-binding.sh <scratch-dir>` (Claude Code 2.1.353, 2026-12-19)
**Saw:** in both probes the order was Read, WebSearch, WebFetch on PreToolUse, then WebFetch on PostToolUse with code
200, all four events with the same non-empty `agent_id`. Transcripts were found by that `agent_id`:
- Workflow agent: `<project>/<session>/subagents/workflows/<wf run id>/agent-<agent_id>.jsonl`
- Agent subagent: `<project>/<session>/subagents/agent-<agent_id>.jsonl`
**Means:**
- D3 holds per task: a hook that sees the ticket Read can attribute that agent's later searches and fetches to
  its task and role.
- D7 holds per task: PreToolUse fires for WebSearch as well as WebFetch, with the bound `agent_id`, before the call
  runs, so both can count toward a per-task cap.
- The two kinds of agent keep transcripts at different depths, so a lookup by `agent_id` must cover both.
- One run of each kind, with one agent at a time. Concurrent agents and denying a WebSearch were not probed.

## Surprises
- In this build the main session's WebFetch ran inside a `web-fetch` agent, not the main loop. The hook saw it
  anyway.
- The `--permission-mode bypassPermissions` form of the probe was refused by the auto-mode check; the probe
  uses `--allowedTools "WebFetch,Agent,Workflow"` instead.

## Still Unknown
None.
