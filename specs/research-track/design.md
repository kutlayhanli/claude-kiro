# Design: Research Track

## Overview

The research track is a third route out of `/spec:plan`:

    plan -> research -> (back to plan | create)

It is built from the same layers as the two existing routes: a skill (`plugin/skills/research/SKILL.md`) that talks
to me and calls `ck`, a self-contained Workflow script (`plugin/workflows/spec-research.js`) that runs agents, and
deterministic `ck` code that decides what passes. Research never touches `tasks.md`, worktrees, branches, merges or
the test gate.

How the PLAN.md decisions shape it:

- **D1 (route, separate task file):** one new skill, `/spec:research`, writes `specs/<f>/research-tasks.md` (never
  `tasks.md`) and runs it only after I approve. Its parser is a new module (`research_tasks.py`); the `tasks.md`
  parser gains a fail-closed track check so a research task in `tasks.md` is an error (Story 10).
- **D2 (engine):** `spec-research.js` copies the spec-create skeleton (args, `meta.phases`, `pagent` progress
  wrapper, `thinCk`) and the ready-queue functions of spec-implement (`readyTasks`, `chainLengths`, the
  `call`/`poke`/`signal` wake loop), placed in a `// --- decisions (pure; loaded by tests) ---` block like
  spec-implement's. No worktree, landing or merge code is copied.
- **D3 (proof of fetch):** two independent records. The researcher writes an agent ledger into its finding file; a
  new hook (`research-ledger`) appends every WebSearch/WebFetch call and every WebFetch result to a hook ledger.
  The verifier agent has WebFetch and no WebSearch. The gate cross-checks both ledgers.
- **D4 (gate split):** deterministic checks live in `src/claude_kiro/research_gate.py` behind
  `ck gate --research`, returning the existing `ck-gate/1` envelope (`gate.GateResult`/`gate.Check`). Quote and
  support judgments are the verifier's verdicts, which the gate reads.
- **D5 (all claims):** the verifier is given every claim of a finding; the gate fails a task whose non-`unverified`
  claim has no verdict.
- **D6:** `/spec:explore` stays; only its "when to use" text and the shared `unverified`/`Informs` conventions change.
- **D7 (budget):** per-task call caps and a run call cap are enforced by the PreToolUse side of the `research-ledger`
  hook (deny before the call runs); the workflow asks `ck cost --run <run key>` before each task start and stops
  launching at the spend cap.
- **D8 (output):** one finding file per task, `specs/<f>/research/R<n>.md` (finding, claims, agent ledger,
  verifier verdicts), plus `specs/<f>/RESEARCH.md` from a synthesis agent. The skill ends by asking: back to
  `/spec:plan` or on to `/spec:create`.
- **D9 (ck surface):** `ck plan --research`, `ck gate --research`, `ck progress begin|event|end` and `ck eta`
  accept research; analytics allowlists workflow `spec-research` (kind `research`) with its own label grammar;
  `ck stats begin --kind research`; `ck cost --run` accepts a research run key. `ck graph` is untouched.
- **D10 (agents):** `researcher` (sonnet/medium) and `verifier` (sonnet/high) roles in `ck agents`, with plugin agent
  files `plugin/agents/researcher.md` and `plugin/agents/verifier.md`.
- **D11 (status):** PLAN.md Status `Research planned`. `/spec:research` accepts it or `Decided`; `/spec:create`
  still requires `Decided`; `ck principles check` passes it on the same `## Principles` condition.

**Attributing a hook event to a research task (PLAN.md Delegated).** The hook payload has `agent_id` but no
workflow label (EXPLORE.md Q1). Chosen mechanism: **ticket binding**. When a research run begins, `ck` writes one
ticket file per (task, role) under `.ck/research/<spec>/<run>/tickets/`. Every researcher and verifier prompt tells
the agent to `Read` its ticket as its first step. The `research-ledger` hook also matches `Read`: a PreToolUse
`Read` of a ticket path binds that `agent_id` to (run, task, role) in the hook ledger, before the agent can search
or fetch. From then on every WebSearch/WebFetch from that `agent_id` is attributed at call time (6.3), so the
per-task cap can be enforced before the call runs. An agent that never read a ticket, or read tickets of two
different tasks, is unattributed: its calls count against the run cap and prove nothing (6.4). When several runs are
live in one checkout, the binds of all of them decide: an agent bound to one task of one live run is attributed, and its
calls are recorded and counted in that run only (6.8). An agent bound in no live run, or to two tasks (of one run or of
two runs), is unattributed, and its calls are recorded and counted in every live run (6.4). The rejected
alternative, a task tag inside each WebFetch prompt, cannot cover WebSearch (the tag would pollute the query) and so
cannot enforce the "searches plus fetches" cap.

Binding rests on PreToolUse firing for `Read` and `WebSearch` in `workflow-subagent` agents and Agent-tool subagents,
with the `agent_id` that the same agent's WebFetch carries. EXPLORE.md Q1 recorded WebFetch only; Task 53 probed the
rest in real Claude Code, and EXPLORE.md Q2 (`q2-ticket-binding.json`) records it confirmed for both kinds of agent.
Ticket binding therefore stands as built, searches count in the per-task cap (PLAN.md D3, D7, 1.1), and no fallback
mechanism is used.

**Which checkout a run lives in.** The marker, tickets, hook ledger and spec directory all live in the **session's
checkout**: the nearest ancestor of the working directory that holds a `.git` entry (a directory, or a file in a linked
worktree). `research_ledger.checkout_root(path)` computes it, and it is never `main_root`. `ck progress begin|end`, `ck
plan|gate|cost --research` lookups and the hook all use it; only the progress event file stays where `_project_root()`
puts it today. The hook looks at the checkout roots of `CLAUDE_PROJECT_DIR` and of the payload's `cwd` (one root when
they are equal), so a session inside `.claude/worktrees/<x>` finds its own marker and tickets and a session in another
checkout is unaffected (6.1, 6.6, 6.8).

## Components

### Existing Components to Modify

- `src/claude_kiro/hooks/_shared/spec_parser.py` - add `classify_track()` and `TrackError`; `parse_tasks_text`
  stores the classification: a known test track stays `"test"`, a known impl track or a missing Track line stays
  `"impl"` (10.1, 10.4), and any other value (including `research`) sets `track = "unknown"` and
  `track_error = "<raw value>"` instead of silently becoming impl. Add `validate_tracks(tasks)` which raises
  `TrackError` naming every offending task and its track (10.2). Hooks that call `parse_tasks` keep working (an
  `"unknown"` task owns no test files, so the guard treats it as untrusted).
- `src/claude_kiro/cli/worktree.py` - `plan` gains `--research`: reads `research-tasks.md` through
  `research_tasks.plan_research` and prints `ck-research-plan/1` JSON (3.5, 3.6); without `--research`, `_plan`
  calls `validate_tracks` and exits 2 with the track error before computing anything (10.3). `_spec_dir` gets a
  `required` file argument so research looks for `research-tasks.md` rather than `tasks.md`. `--research --archive`
  moves the earlier research files into `research/archive/<run>/` as `research_tasks.archive_plan` decides, before the
  research skill writes a regenerated `research-tasks.md` (2.11; "Archive on regenerate" below).
- `src/claude_kiro/cli/main.py` (`gate`, lines 1119-1173) - gains `--research` (and `--synthesis`, used only with
  `--research`). With `--research` it resolves the spec by `research-tasks.md`, calls `research_gate.run_research_gate`
  and prints its `ck-gate/1` result; it never imports or calls `gate.run_gate` (5.12). It does not load
  `specs/ck.json` either: no research check uses a project setting, and that file is where the test commands live, so
  a malformed or undecodable one does not change the result. Positional task ids after the
  spec name (`ck gate --research <spec> R1 R2`) and the existing `--task/-t` option are both accepted. Without
  `--research`, `gate` is unchanged (5.13): the track check lives only in `run_gate`, whose failed `track-known` result
  it prints like any other (exit 1).
- `src/claude_kiro/gate.py` - `run_gate` calls `validate_tracks` on the parsed tasks and returns a failed
  `track-known` check (no command run) when it raises, so the done-verify hook path also fails closed (10.3). No
  other change; `Check` and `GateResult` are reused by `research_gate.py`.
- `src/claude_kiro/cli/arbiter.py` (`principles check`) - gains `--research`: on top of `plan_may_be_decided`, runs
  `research_tasks.research_readiness(plan_text)` and reports `{ok, reason, status, problems}` (2.4, 2.5, 1.7). Without
  `--research` the output is unchanged; `plan_may_be_decided` already ignores Status, so a `Research planned` plan
  with a Principles bullet already passes (1.2, 1.3). A docstring line records that.
- `src/claude_kiro/cli/eta.py` - `progress begin --kind` choice adds `research`; for `research` the open ids are the
  research task ids not yet answered (from `research_tasks.plan_research`), and they drive only the progress start
  event and the ETA. The begin step calls `research_ledger.activate(checkout_root(cwd), ...)` with tickets and caps for
  **every** task in `research-tasks.md`, answered ones included: a named re-run of an answered task (2.8) needs a ticket
  to bind, or its calls would be unattributed and its gate would fail. It adds `research: {active, marker, ledger, tickets}` (or `research: {error}`) to
  the JSON (6.6, 6.1, 2.8). `progress end` calls `research_ledger.deactivate(...)` for a research run. `progress event`
  accepts `task-start` and `task-end --outcome answered|failed|skipped` for research runs (9.1). `eta --kind` choice
  adds `research` (9.2).
- `src/claude_kiro/eta/history.py` and `src/claude_kiro/eta/service.py` - a `research` kind: `RESEARCH_PHASES`
  (`"Plan"`, `"Research"`, `"Synthesis"`), `N_RESEARCH` history cap, and `research_history(records)` that keeps
  only `spec-research` records; the service's estimate for kind `research` uses only that history and returns no
  estimate (confidence `none`) when it is empty (9.3). Implement and create estimates are unchanged.
- `src/claude_kiro/progress.py` - `fold` treats `runKind == "research"` task ids like implement task ids (string
  `R<n>`), so `ck progress` shows research tasks (9.1).
- `src/claude_kiro/bench.py` - new `find_research_run(home, ledger_events) -> Optional[ResearchRun]` with
  `ResearchRun(session_id, wf_run_id: Optional[str], agent_ids: Tuple[str, ...])`: from the first `bind` event's
  `sessionId` and `agentId`, finds `projects/*/<session>/subagents/workflows/<wf>/agent-<agentId>.jsonl` (a Workflow
  run), else `projects/*/<session>/subagents/agent-<agentId>.jsonl` (the no-Workflow path, 2.9; `wf_run_id` None).
  `session_spend` gains `agent_ids=None`: when given, it prices exactly those `subagents/agent-<id>.jsonl` files, so
  the main session's own cost is not counted as research spend.
- `src/claude_kiro/cli/bench.py` (`cost`) - when `--run` is a research run key (not `wf_...`) whose hook ledger
  exists, it resolves the run with `find_research_run` and reports `session_spend` for it (the workflow run, or every
  agent the ledger binds on the no-Workflow path), adding `"researchRun": <key>`; with no bound agent yet it reports
  `priced_usd: 0.0` and `"basis": "no-agents-yet"`; when transcripts cannot be read, or a bound agent's transcript is
  missing, it exits 1 with a message, which the workflow treats as "spend unknown" (7.4, 7.6, 9.7). The spend field is
  `priced_usd`; `ck cost` prints no `usd` field. `priced_usd: null` (transcripts exist, no usage in them yet) is also
  "spend unknown" (7.6).
- `src/claude_kiro/cli/stats.py` (`begin_cmd`, line 208) - `--kind` choice adds `research` (9.5).
- `src/claude_kiro/analytics/agentcollect.py` - `begin_run(kind="research")` writes a manifest with kind
  `research` (no `done` snapshot, like create), and the two places that derive `workflow_name` from the kind map
  `research` to `spec-research` (9.4, 9.5).
- `src/claude_kiro/analytics/runfile.py` - `ALLOWLISTED_WORKFLOWS` adds `"spec-research"`; the scriptPath basename
  list (line 198) adds `spec-research.js` (9.4).
- `src/claude_kiro/analytics/collect.py` (`_kind_of`, lines 206-211) - `"spec-research"` -> `"spec-research"`, the
  record's `workflow` field. That is the stored form of kind `research`, as `spec-implement` is for implement (9.4).
- `src/claude_kiro/analytics/roles.py` - `ROLES` adds `"researcher"`, `"verifier"`, `"synthesis"`; `match_label`
  dispatches `spec-research` to a new `_research(label)` grammar (see Public Interfaces); `SPEC_AGENT_TYPES` and
  `_TYPE_ROLE` add `spec:researcher`, `spec:verifier`, `ck-researcher`, `ck-verifier` (9.4).
- `src/claude_kiro/analytics/share.py` - `WORKFLOWS` adds `"spec-research"`; `PHASES` adds `"research"`,
  `"synthesis"`; `CONFIG_ROLES` adds `"researcher"`, `"verifier"`. The same allowlist/redaction path applies (9.8).
- `src/claude_kiro/analytics/show.py` - the `--kind` filter maps `research` to records whose `workflow` is `spec-research` (9.6).
- `src/claude_kiro/agents.py` - `DEFAULTS["researcher"] = {"model": "sonnet", "effort": "medium"}`,
  `DEFAULTS["verifier"] = {"model": "sonnet", "effort": "high"}`, matching `ROLE_KEYS` entries (4.7).
- `src/claude_kiro/plugin.py` - `SKILLS` adds `"research"`; `AGENT_ROLES` adds `"researcher": "researcher"`,
  `"verifier": "verifier"`; `VENDOR_MAP` adds `(RESEARCH_WORKFLOW, "workflows/spec-research.js")` (11.2).
- `src/claude_kiro/paths.py` - `RESEARCH_WORKFLOW = ".claude/workflows/spec-research.js"`,
  `RESEARCH_TASKS = "research-tasks.md"`, `RESEARCH_DIR = "research"`, `RESEARCH_DOC = "RESEARCH.md"`,
  `RESEARCH_STATE_DIR = ".ck/research"`.
- `src/claude_kiro/cli/runner.py` - `HookRegistry` adds `"research-ledger": "claude_kiro.hooks.research_ledger:hook"`;
  `HOOK_SETTINGS` adds `PreToolUse` matcher `WebFetch|WebSearch|Read` and `PostToolUse` matcher `WebFetch` for
  `research-ledger` (vendored/`ck init` projects). A `HOOK_SETTINGS` entry may carry an optional `command`; without one
  the command stays `ck --hook <hook>`. Both `research-ledger` entries carry `RESEARCH_HOOK_COMMAND`, a shell guard that
  starts no process when no marker exists (below), because `Read` is the most frequent tool call (6.6, NFR-3). A new
  helper `ck_hook_name(command) -> Optional[str]` recognises both command forms and replaces the
  `startswith("ck --hook ")` tests in `install_hook_settings`, `configured_hooks` and `cli/main.py`'s hook removal, so
  install, upgrade, the hook status checks and the switch to plugin mode all handle the guarded entry.
- `src/claude_kiro/hooks/pre_tool_guard.py` - for an `Edit|Write|MultiEdit` call during an active research run, asks
  `research_ledger.decide_write(...)` and denies a bound researcher/verifier's write outside its own finding file
  (4.9), and any caller's write to the hook ledger, marker or tickets (6.9). It also denies every Edit/Write/MultiEdit
  from a research agent that is not bound to exactly one task (4.9): an agent whose binds name two tasks (attribution
  reason "bound to more than one task", in one live run or across live runs), and an agent with no bind whose payload
  `agent_type` is a research agent type (`spec:researcher`, `ck-researcher`, `spec:verifier`, `ck-verifier`). The
  payload's `agent_type` is passed to `decide_write` (Decision Seams). Callers that are not research agents (the main
  session, the synthesis agent, other agents with no bind) keep today's decision outside the protected paths.
  Residual: the EXPLORE.md Q1/Q2 probes saw Workflow agents report `agent_type: "workflow-subagent"` (no `agentType`
  was passed there), so a Workflow researcher that never reads its ticket is caught by the type rule only where Claude
  Code reports the `agentType` the workflow passes; its fetches still prove nothing (6.4). Nothing changes when no
  research run is active.
- `plugin/hooks/hooks.json` - adds the two `research-ledger` entries, command
  `"${CLAUDE_PLUGIN_ROOT}/bin/ck-research-hook" --hook research-ledger --plugin-hook` (the fast shim below, with the same
  argument positions as the other entries) (6.6, NFR-3). The `--plugin-hook` ck-project check in `cli/main.py` does not
  stop `research-ledger`: that check looks only at the payload's `cwd`, so from a subdirectory it would skip recording
  and caps during an active run (6.1, 7.1). The live-run marker decides instead, and with no active run the hook still
  does nothing (6.6). `pre-tool-guard` carries the research write guard (4.9, 6.9), so the same cwd-only check would
  turn that guard off from a subdirectory while the ledger hook keeps recording: for `pre-tool-guard` the check also
  passes when a live research marker exists under `checkout_root(cwd)` or `checkout_root(CLAUDE_PROJECT_DIR)`. When it
  passes only because of the marker, the guard runs its research write block (`_research_write_block`) and nothing
  else, so the rest of the guard keeps today's project check. Every other hook keeps the check unchanged.
- `plugin/.claude-plugin/plugin.json` - description lists `/spec:research` (11.1).
- `plugin/skills/plan/SKILL.md` - adds the `## Research` section to the PLAN.md template (questions with scope,
  depth, caps, `Informs`; run spend cap), Status `Discussing | Research planned | Decided`, a Step 4 branch that sets
  `Research planned` only after `ck principles check <f> --json` passes, as for `Decided` (1.2), and every question
  names a decision (1.7); then runs `ck principles check <f> --research --json`, which accepts only the Status just set
  or `Decided`, and puts the Status back if that fails; then tells me to run `/spec:research <f>`, filling documented default caps and showing them, and asking which decision an orphan
  question feeds (1.1, 1.2, 1.4, 1.7, 1.8); Step 1 reads `RESEARCH.md` like `EXPLORE.md` and cites findings and the
  still-unknown list (1.5). The existing anchors pinned by `tests/test_skill_contracts.py` (the `Decided` step and its
  Principles condition) stay as they are.
- `plugin/skills/create/SKILL.md` - Step 1.3 adds `Research planned`: list the open decisions and point me to
  `/spec:research` or `/spec:plan`, not proceed as Decided (1.6).
- `plugin/skills/explore/SKILL.md` - "when to use" says explore is for experiments on code and systems and research
  is the separate route for answering questions from sources (1.9).
- `plugin/output-styles/spec-driven.md`, `plugin/resources/without-workflow-tool.md`, `README.md`,
  `docs/commands.html` - the route, `/spec:research`, in-session only, and the WebFetch/WebSearch allow rule
  (11.1, 11.3, 11.4). The without-workflow guide gets a "/spec:research (no Workflow tool)" section (2.9): the main
  session starts one `spec:researcher` Agent-tool subagent per ready task, then a `spec:verifier`, each with its role's
  model and effort from `ck agents --json` (4.8) and told to Read its ticket (from the `ck progress begin` JSON) first; it runs `ck cost --run <run key> --json` before each start and does
  not start a task at the cap or on unknown spend (7.4, 7.6). It says that a fetch the main session makes itself is
  unattributed and proves nothing, and that where the harness leaves no readable transcripts spend becomes unknown once
  an agent has run, so tasks after the first starts will not start; the skill tells me this before I approve. The
  section opens, before its first command (`ck stats begin`, `ck progress begin`) or agent, by saying that its steps
  start only after I have approved the task list `/spec:research` showed me (2.2). The skill's step 3 still asks for
  the approval; the guide restates the condition and does not ask a second time.
- `tests/test_plugin.py`, `tests/test_gate.py`, `tests/test_guard_postcheck.py`, `tests/js/load_decisions.mjs` - pinned
  lists, the hooks.json/`HOOK_SETTINGS` parity test, the pinned installed-hook lists and the decisions loader learn the
  new skill, agents, workflow, hook entries and decision names (test plan owns the details).
- `.claude/` vendored copies - regenerated with `uv run ck vendor` (11.2).

### New Components

- `plugin/skills/research/SKILL.md` (new) - `/spec:research <spec>`: readiness check, write/keep/regenerate
  `research-tasks.md`, show and get approval, `ck progress begin --kind research`, launch `spec-research.js` (or the
  no-Workflow path), `ck progress end`, summary, and the plan-or-create question (Story 2).
- `plugin/workflows/spec-research.js` (new) - the research workflow (Story 3, 4, 7, 8).
- `plugin/agents/researcher.md` (new) - `tools: Read, Grep, Glob, Write, WebSearch, WebFetch`; model sonnet,
  effort medium (4.7, 4.9).
- `plugin/agents/verifier.md` (new) - `tools: Read, Grep, Glob, Edit, WebFetch` (no WebSearch); model sonnet,
  effort high (4.3, 4.7).
- `plugin/bin/ck-research-hook` (new, executable sh) - the marker guard, then `exec "<its own dir>/ck" "$@"`, so the
  CLI lookup stays in `plugin/bin/ck` (6.6, NFR-3). `RESEARCH_HOOK_COMMAND` in `runner.py` is the same guard inline,
  with `exec ck --hook research-ledger`:

  ```sh
  for d in "${CLAUDE_PROJECT_DIR:-$PWD}" "$PWD"; do while [ "${d#/}" != "$d" ]; do for m in "$d"/.ck/research/active/*.json; do [ -e "$m" ] && exec ck --hook research-ledger; done; d=${d%/*}; done; done; exit 0
  ```

  It uses shell builtins only and walks up from both directories, so it works from a subdirectory. It may start `ck`
  for a marker of an enclosing checkout; that is harmless, since the Python hook decides by `checkout_root`.
- `src/claude_kiro/research_tasks.py` (new) - `research-tasks.md` parser, PLAN.md `## Research` readiness,
  research plan (ready order, cycles, unknown deps), default caps, `decision_ids`.
- `src/claude_kiro/research_ledger.py` (new) - `checkout_root`, ledger file layout, activation/deactivation, tickets, binding and
  attribution, cap decisions, write-scope decision, locked append; stdlib only so the hook imports fast.
- `src/claude_kiro/research_gate.py` (new) - finding file parser, per-task evidence evaluation, synthesis check,
  `run_research_gate` producing a `gate.GateResult`.
- `src/claude_kiro/hooks/research_ledger.py` (new) - the hook entry: reads the payload, calls the
  `research_ledger` seams, appends events, returns a deny decision when a seam says so.

## Public Interfaces

### Slash command

`/spec:research <spec> [R<n> ...]` - with task ids, re-run those tasks only (2.8). Steps:

1. `ck principles check <spec> --research --json`; on `ok: false` stop and relay `reason` (2.4, 2.5, 1.7).
2. If `research-tasks.md` exists, ask (AskUserQuestion) keep (resume) or regenerate; never overwrite without an
   answer (2.6). On "regenerate", run `ck plan --research <spec> --archive --json` first and stop on a nonzero exit;
   it moves the earlier findings, ledgers, `RESEARCH.md`, `RESEARCH.rejected.md` and the old `research-tasks.md` into
   `research/archive/<run>/`, so step 3 writes the new file into a spec with no answered task (2.11, 2.7).
3. Write `research-tasks.md` from PLAN.md `## Research`, applying `DEFAULT_CAPS` for any missing cap (7.8); run
   `ck plan --research <spec>`; on `cycles` or `unknownDeps` fix the file with me first (3.4). Show the list; revise
   and show again until I approve (2.2, 2.3). The list shows each task's cap, the run spend cap **and the run call
   cap** (7.2), each marked when it was defaulted; the run call cap is defaulted whenever PLAN.md set none (PLAN.md's
   `## Research` grammar has no run call cap field), so a cap that can block every call of the run is never silent.
4. `ck agents --json` (roles, `runtime.agentSlots`), `ck progress begin <spec> --kind research --json`; refuse to
   launch when its `research.error` is set.
5. Workflow tool available: run `spec-research.js` with the args below. Not available: follow the
   without-workflow guide's research section (Agent-tool `spec:researcher`/`spec:verifier` subagents that Read their
   tickets) and `ck stats begin --kind research --spec <spec> --json` (2.9).
6. Only after the Workflow returns its result (or the launch failed or was refused, or the no-Workflow path has
   ended): `ck progress end <spec> --outcome <outcome> --json` (always, also after a failure). It deactivates the hook
   ledger, so running it while the Workflow still runs would stop binding, recording and capping mid-run (6.6, 7.1)
   and fail every later task's `sources-fetched`. Launching the Workflow does not end step 5.
7. Print the run summary (answered, unverified-heavy, failed, never started with reasons, stopped-at-spend-cap,
   ledger write errors, and failed `synthesis` checks, saying RESEARCH.md must not be relied on until they pass) and ask: back to `/spec:plan` or on to `/spec:create` (2.10, 3.8, 7.5).

### CLI

```
ck plan --research <spec> [--exclude R1,R2]      # stdout: ck-research-plan/1 JSON; exit 0
                                                 # exit 2: no research-tasks.md (message names the file) (3.6)
                                                 # exit 1: research-tasks.md has cycles/unknown deps/parse problems (JSON still printed)
ck plan --research <spec> --archive [--json]     # 2.11: move research/R<n>.md, research/ledger/*.jsonl, RESEARCH.md,
                                                 # RESEARCH.rejected.md and research-tasks.md into research/archive/<run>/;
                                                 # stdout {"archived": "<dir>"|null, "moved": [<source paths>]}, where
                                                 # "archived" is spec-relative and "moved" lists each moved file's
                                                 # spec-relative source path (where it was, e.g. research/R1.md), not
                                                 # its destination; exit 0
                                                 # (nothing to move: archived null, no directory made); exit 2 while a
                                                 # live research marker exists for the spec, or on a failed move
ck plan <spec>                                   # unchanged, except exit 2 with the track error on an unknown Track (10.3)

ck gate --research <spec> [R<n> ...] [--task R<n>] [--synthesis [--reject]] [--json]
                                                 # stdout: ck-gate/1 (--json) or the text report; exit 0 all pass, 1 any fail
                                                 # exit 2 (usage): no research-tasks.md, or a task id not in it (5.11)
                                                 # no task ids and no --synthesis: every task whose research/R<n>.md
                                                 # exists (5.1); an unstarted task is not checked and does not fail
                                                 # finding-present; with no finding at all, no task check runs
ck gate <spec> ...                               # unchanged (5.13), plus a failed `track-known` check on an unknown Track

ck principles check <spec> [--research] [--json] # --research adds status/section/informs readiness; exit 1 when not ok

ck progress begin <spec> --kind research [--mode workflow|agents] --json
ck progress event <spec> task-start --task R<n> --run <key>
ck progress event <spec> task-end --task R<n> --outcome answered|failed|skipped [--reason TEXT] --run <key>
ck progress event <spec> phase-start|step-end --phase <Plan|Research|Synthesis> --run <key> [--json]
ck progress end <spec> --outcome <completed|stopped-spend-cap|failed> --json   # deactivates the hook ledger
ck eta <spec> --kind research
ck stats begin --kind research --spec <spec> --json
ck stats show --kind research
ck cost --run <research run key> --json          # `priced_usd` of the research run's agents (9.7, 7.4)
```

### Workflow `plugin/workflows/spec-research.js`

```js
export const meta = {
  name: 'spec-research',
  description: 'Run a research spec: one researcher per research task in dependency order, a verifier re-checking every claim, the evidence gate, then synthesis into RESEARCH.md',
  whenToUse: 'Invoked by /spec:research',
  phases: [
    { title: 'Plan', detail: 'ck plan --research: tasks, dependencies, caps' },
    { title: 'Research', detail: 'researcher, verifier and evidence gate per task, as dependencies are answered' },
    { title: 'Synthesis', detail: 'RESEARCH.md from answered findings, checked by ck gate --research --synthesis' },
  ],
}
// args:
// {
//   feature: 'one-window-cockpit', projectRoot: '/abs', specDir: '/abs/specs/one-window-cockpit',
//   planPath: '/abs/specs/one-window-cockpit/PLAN.md', date: 'YYYY-MM-DD',
//   progressRun: '<run key from ck progress begin>',            // required: the hook ledger and spend check key on it
//   etaLine: '...',
//   tickets: { R1: { researcher: '/abs/.ck/research/<spec>/<run>/tickets/R1.researcher.md', verifier: '...' }, ... },
//   rerun: ['R2'] | [],                                         // not empty: only these tasks run, even if answered (2.8)
//   agents: { researcher: {model, effort}, verifier: {model, effort}, orchestrator: {model, effort} },  // ck agents --json roles
//   researcherAgent: 'spec:researcher', verifierAgent: 'spec:verifier', runnerAgent: 'ck-runner' | null,
//   agentSlots: 4 | null,
// }
```

Agent labels (the analytics grammar, 9.4): `plan research`, `spend R<n>`, `research R<n>`, `verify R<n>`,
`gate R<n>`, `synthesis`, `gate synthesis`, `progress <event>`. A researcher attempt after a failed gate is not
retried automatically: a failed task stays failed (3.3) and I re-run it by name.

Result returned to the skill:

```js
{ outcome: 'completed' | 'stopped-spend-cap' | 'refused',
  answered: ['R1'], failed: [{ task: 'R3', reason: 'gate: R3 sources-fetched failed' }],
  notStarted: [{ task: 'R4', reason: 'depends on failed R3' | 'depends on unstarted R5' | 'spend cap reached' | 'spend unknown: <msg>' | 'not named in this re-run' }],
  unverifiedHeavy: ['R2'],   // answered tasks with >= half their claims unverified
  ledgerErrors: ['R2: hook ledger write failed: <msg>'],
  synthesis: { written: true, gateOk: true, failures: [], rejectedTo: null } }   // gateOk false: the failed checks, and the rejected file's name
```

`gateOk` is true only when `gate synthesis` answered exit 0 with `ok: true`. A failed synthesis gate does not change
`outcome` or any task's state; it is reported in the result and by the skill (NFR-1, 8.2, 8.4).

**No answered task.** When the run ends with no answered task, synthesis still runs, as 8.1, 8.3, 8.5 and 2.8 say:
the synthesis agent is called with no finding files and the still-unknown list (every failed and unstarted question with
its reason, from `synthesisInputs`), and writes a `RESEARCH.md` with all four sections: `## Decision map` holds a
`| D<n> | - |` row for each plan decision, `## Findings by theme` and `## Sources` hold no claim, and `## Still unknown`
lists every question. That file replaces any `RESEARCH.md` of an earlier run, so a stale file citing claims of tasks
that are no longer answered is overwritten, not left in place. The workflow then runs `gate synthesis` (`ck gate
--research <f> --synthesis --reject --json`) as for any run, and `synthesis` is built from its answer (`written` from
the agent's answer). If the agent errors and leaves an earlier `RESEARCH.md`, the same gate call checks that file: one
that states a claim of a task that is no longer answered, or leaves a failed or unstarted task out of `## Still
unknown`, fails and is renamed to `RESEARCH.rejected.md` (8.6, NFR-1). Example: R1 was the only answered task and
`/spec:research <f> R1` re-runs it and it fails; synthesis rewrites `RESEARCH.md` with R1 under `## Still unknown` and
no R1 claim, so `/spec:plan` (1.5) reads what is still unknown and nothing stale.

**Verifier prompt contract (`verifyPrompt`, 4.5).** The verify prompt tells the verifier to write its verdicts into the
Verification block **and** to set `"unverified": true` in the Claims block on every claim it judged `refuted` or
`unreachable`, and to change nothing else (no other claim field, no source, no other file). It agrees with
`plugin/agents/verifier.md` on the mark; `verifier.md` also offers removing the claim, the other form 4.5 allows, which
the verify prompt does not use. Neither may tell the verifier to leave refuted or unreachable claims unmarked. Without the
mark one refuted claim fails `verdicts-support` (5.6) and fails the whole task (3.3), dropping its supported claims
from synthesis; with it the claim is counted `unverified` (5.7) and is never confirmed downstream (4.5, 8.2).

**Researcher budget contract (`researchPrompt`, ticket, `researcher.md`; soft, no requirement).** The per-task cap is
shared by the researcher and the verifier (1.1, 6.5, 7.3), so a researcher that spends it all leaves the verifier
nothing to re-fetch with, and its claims can then only pass as `unverified`. The researcher ticket body, the workflow's
research prompt and `plugin/agents/researcher.md` each tell the researcher to leave a verifier reserve: stop searching
and fetching while at least one call per source it intends to cite remains, and never less than a third of the task's
cap (`ceil(cap/3)`); the ticket states that reserve as a number next to `Cap:`. This is a prompt rule only: the hook
enforces the task cap as a whole and never blocks a researcher below it (7.3; PLAN.md D7, review D4).

**A capped researcher (3.3, 7.7, 5.14).** The gate is the only judge of a task. When the researcher returns
`capReached: true` with no agent error, the workflow still runs the verifier over the claims it listed and then the
evidence gate; the task is answered when the gate passes (its unconfirmed claims marked `unverified`, 7.7) and failed
when the gate fails (a missing finding fails `finding-present`). `capReached` is kept in the claim counts and the
summary only as information. This keeps the workflow and `ck plan --research` on one rule: a task the workflow
answers is one whose finding passes the gate, so it is not re-run on resume (2.7), and a task it fails is one whose
gate fails, so it is re-run.

**Synthesis prompt contract (8.1, 8.2, 8.4).** The synthesis prompt asks for the four sections in the `RESEARCH.md`
format below, in its order (Decision map first), the `## Decision map` as a table of decision id to claim citations only (no prose; `-` for a decision
no answered finding informs), and the
`(unverified)` mark directly next to each unverified claim's citation, in `## Findings by theme` and in the Decision
map alike.

The workflow's synthesis gate passes `--reject`: when a synthesis check fails, `ck gate` renames `RESEARCH.md` to
`RESEARCH.rejected.md` (replacing an earlier one), puts `rejectedTo` in the JSON `summary` and still exits 1 (8.6).
Without `--reject` the gate changes no file. When the gate call itself returned no answer (`gateOk` false, `rejectedTo`
null), the skill runs the same command again before its summary, so an unchecked file is not left as `RESEARCH.md`.

A missing or unreadable `RESEARCH.md` with `--synthesis` is a failed check, not a usage error: all three `synthesis-*`
checks fail with a detail naming the file, and the gate prints its JSON and exits 1. Exit 2 stays for the cases listed
in the CLI block above and for flag misuse. With `--reject` and no `RESEARCH.md`, nothing is renamed and `summary` has
no `rejectedTo`; an unreadable file that exists is renamed like any failed file (8.6).

### Hook `research-ledger`

Registered for `PreToolUse` (`WebFetch|WebSearch|Read`) and `PostToolUse` (`WebFetch`). Entry
`claude_kiro.hooks.research_ledger:hook(input_data: dict) -> Optional[dict]`. It returns `None` (allow, no output)
or the same `hookSpecificOutput` deny shape as `pre_tool_guard._decision("deny", reason)`. For a PostToolUse write
failure it returns `{"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "research ledger
write failed: ..."}}` so the agent reports it (6.7).

### Files written

- `specs/<f>/research-tasks.md`, `specs/<f>/research/R<n>.md`, `specs/<f>/RESEARCH.md` (formats in Data Models).
- `specs/<f>/research/ledger/<run key>.jsonl` - the hook ledger, committed with the findings so the gate result
  can be reproduced from the spec directory.
- `specs/<f>/research/archive/<run>/` - earlier research files moved there on regenerate (2.11): `R<n>.md`,
  `ledger/<run key>.jsonl`, `RESEARCH.md`, `RESEARCH.rejected.md`, `research-tasks.md`. The gate and `ck plan
  --research` read only `research/R<n>.md` and `research/ledger/*.jsonl`, never the archive.
- `.ck/research/active/<spec>.json` - the active-run marker (exists only while a run is active).
- `.ck/research/<spec>/<run key>/tickets/R<n>.<role>.md` - binding tickets.

### Decision Seams

All seams are pure: no I/O, no clock, no network, all inputs as arguments. The CLI, hook and workflow call them and
never re-implement the rule.

| Seam | Module (owning component) | Signature | Decides |
|------|------|------|------|
| `classify_track` | `hooks/_shared/spec_parser.py` | `classify_track(raw: Optional[str]) -> Literal["test","impl","unknown"]` | Known test track (`test*`), known impl (`impl`, empty/absent), everything else, `implementation` included, unknown (10.1, 10.2, 10.4) |
| `validate_tracks` | `hooks/_shared/spec_parser.py` | `validate_tracks(tasks: Sequence[SpecTask]) -> None`, raises `TrackError(problems: List[Tuple[str, str]])` | `ck plan`, `ck gate` and the implement workflow may not proceed with an unknown track (10.2, 10.3) |
| `research_readiness` | `research_tasks.py` | `research_readiness(plan_text: Optional[str]) -> Readiness` | Status in {`Research planned`, `Decided`}; `## Research` present with at least one question; every question names an `Informs` decision (1.7, 2.4, 2.5) |
| `parse_research_tasks_text` | `research_tasks.py` | `parse_research_tasks_text(text: str) -> ResearchTasksDoc` | Task ids, fields, defaults applied (7.8), parse problems (fail closed) |
| `archive_plan` | `research_tasks.py` | `archive_plan(entries: Sequence[str], run_keys: Sequence[str], existing: AbstractSet[str]) -> ArchivePlan(dest: Optional[str], moves: Tuple[Tuple[str, str], ...])` | Which spec-relative paths move on regenerate (2.11): `research/R<n>.md`, `research/ledger/*.jsonl`, `RESEARCH.md`, `RESEARCH.rejected.md`, `research-tasks.md`, each to the same name under `research/archive/<run>/` (ledgers under its `ledger/`); `<run>` is the greatest run key in `run_keys` (run keys start with a UTC stamp, so this is the latest run), or `no-run` when none; when `existing` holds that name, `-2`, `-3`, ... is added, so nothing is overwritten. Nothing to move: `dest` None, no moves |
| `plan_research` | `research_tasks.py` | `plan_research(doc: ResearchTasksDoc, answered: Set[str], exclude: Set[str]) -> ResearchPlan` | Ready set and order (longest chain, then number), cycles, unknown deps (3.1, 3.4, 3.5) |
| `attribute_agent` | `research_ledger.py` | `attribute_agent(events: Sequence[LedgerEvent], agent_id: Optional[str]) -> Attribution` | Exactly one bound task -> attributed; none or more than one -> unattributed (6.3, 6.4, 6.5) |
| `decide_bind` | `research_ledger.py` | `decide_bind(marker: ActiveRun, ticket_path: str) -> Optional[Binding]` | Whether a Read path is one of this run's tickets, and which (task, role) it binds |
| `decide_call` | `research_ledger.py` | `decide_call(call: CallAttempt, attribution: Attribution, counts: CallCounts, caps: RunCaps, cited_urls: FrozenSet[str]) -> CallDecision` | Allow/deny before the call: task cap (7.1, 7.3), run cap counting unattributed calls (7.2, 6.4), verifier may not search and may fetch only a URL cited in its task's agent ledger (4.3; the hook cannot know which claim is being checked, so the per-claim half of 4.3 is the gate's, 5.15). For a verifier, `cited_urls` is the snapshot in the `cited` field of that agent's **first** verifier `bind` to the task (taken when its ticket Read was bound), never the live finding file, so a source the verifier adds to `R<n>.md` afterwards, or a second ticket Read after such an edit, does not widen its fetch scope |
| `is_success` | `research_ledger.py` | `is_success(code: object) -> bool` | A fetch proves anything only with an int HTTP code 200-299 (6.2) |
| `proven_urls` | `research_ledger.py` | `proven_urls(events: Sequence[LedgerEvent], task: str, role: Optional[str] = None) -> FrozenSet[str]` | Normalized URLs of successful fetches attributed to `task`: `result` events backed by a hook-recorded `bind` and `call` (rule "fetched" below; 5.4, 5.16, 6.4). With `role="verifier"`, only fetches by agents bound to the task as verifier and never as researcher (5.17); with `role="researcher"`, only fetches by agents bound to it as researcher and never as verifier (5.18) |
| `normalize_url` | `research_ledger.py` | `normalize_url(url: str) -> str` | One comparable URL form (lowercase scheme/host, no fragment, no default port, no trailing `/` on an empty path) for ledger cross-checks |
| `decide_write` | `research_ledger.py` | `decide_write(attribution: Attribution, target: str, run: ActiveRun, agent_type: Optional[str] = None) -> WriteDecision` | Any caller, bound or not: a target under `<spec_dir>/research/ledger/` or the checkout's `.ck/research/` is denied (6.9). A bound researcher may write only `research/R<n>.md` of its task, a bound verifier only edit that file; anything else denied (4.9). A research agent not bound to exactly one task is denied every write (4.9): attribution reason "bound to more than one task", or no bind and `agent_type` in `RESEARCH_AGENT_TYPES` (`spec:researcher`, `ck-researcher`, `spec:verifier`, `ck-verifier`). Other unbound callers are otherwise allowed. `target` is resolved (symlinks, `..`) before the call |
| `marker_is_live` | `research_ledger.py` | `marker_is_live(marker: ActiveRun, now_epoch_s: float) -> bool` | A marker older than `MARKER_TTL_S` (24 h) is ignored, so a crashed run cannot cap later sessions (6.6) |
| `parse_finding` | `research_gate.py` | `parse_finding(text: str) -> Finding` (raises `FindingError`) | Structure of `R<n>.md`; any malformed block fails closed (5.10) |
| `evaluate_task` | `research_gate.py` | `evaluate_task(task: ResearchTask, finding_text: Optional[str], hook_events: Optional[Sequence[LedgerEvent]], hook_error: Optional[str], decision_ids: FrozenSet[str]) -> TaskEvaluation` | Every rule of 5.2-5.10 as one named check each; counts of supported/unverified claims (5.7) |
| `check_synthesis` | `research_gate.py` | `check_synthesis(research_md: str, findings: Mapping[str, Finding], answered: FrozenSet[str], all_tasks: Sequence[str]) -> List[Check]` | No claim upgraded or uncited, in `## Findings by theme` and in `## Decision map` (each unverified claim's citation carries its own adjacent `(unverified)` mark); all four sections present; every unverified claim and every failed/unstarted task in the still-unknown list; no failed-task claim stated as confirmed (8.1, 8.2, 8.3, 8.4, NFR-1) |
| `research_history` | `eta/history.py` | `research_history(records: Sequence[Mapping]) -> List[Mapping]` | Only `spec-research` records feed a research estimate (9.3) |
| `_research` label grammar | `analytics/roles.py` | `match_label(label, "spec-research") -> LabelMatch` | Role of each research agent label (9.4) |
| `_kind_of` | `analytics/collect.py` | `_kind_of(name: str) -> str` | `spec-research` kept with its own kind (9.4) |
| `readyResearch` | `spec-research.js` decisions block | `readyResearch({ order, deps, answered, exclude, failed }) -> string[]` | Wraps the copied `readyTasks`; a task depending on a failed task is never ready (3.1, 3.2, 3.3) |
| `readSpend` | `spec-research.js` decisions block | `readSpend({ exitCode, json }) -> { ok: true, usd } \| { ok: false, error }` | Known spend only for exit 0 and a finite, non-negative number in `json.priced_usd`; a missing or null `priced_usd`, any other type, or only a `usd` field is unknown (7.6) |
| `mayLaunch` | `spec-research.js` decisions block | `mayLaunch({ spend, capUsd }) -> { launch: boolean, reason: string }` | `spend` is `readSpend`'s result; launch only when spend is known and `usd < capUsd` (7.4, 7.6) |
| `taskOutcome` | `spec-research.js` decisions block | `taskOutcome({ researcher, verifier, gate }) -> { status: 'answered'|'failed', reason }` | Answered only when the gate call returned exit 0 with `ok: true` for that task; a researcher or verifier error, a missing verifier, or any gate failure -> failed (3.3, 5.14). `researcher.capReached` alone never fails a task: the gate decides (7.7) |
| `synthesisInputs` | `spec-research.js` decisions block | `synthesisInputs({ tasks, answered, failed, notStarted }) -> { findings: string[], unknown: {task, reason}[] }` | Only answered findings are synthesis sources; failed and unstarted questions go to still-unknown (8.3) |
| `runSummary` | `spec-research.js` decisions block | `runSummary({ tasks, answered, failed, notStarted, claimCounts, stoppedAtCap, ledgerErrors }) -> Summary` | The end report (2.10, 3.8, 7.5) |
| `chainLengths`, `readyTasks` (with their helpers `decisionIds`, `hasKey`) | `spec-research.js` decisions block | copied from `spec-implement.js` with one change: `readyTasks`' tie-break number parser is `n => { const m = /^R?([0-9]+)$/.exec(n); return m ? Number(m[1]) : 0 }` | Ordering, as `ck plan --research`: longest chain, then task number (3.1). Copied verbatim, the parser scores every `R<n>` as 0 and ties fall back to file order |

## Data Models

### PLAN.md `## Research`

The grammar `research_readiness` and `decision_ids` read, the plan skill's template writes, and the research skill
turns into `research-tasks.md` (question `Q<n>` becomes task `R<n>`):

```markdown
## Research

**Spend cap:** $25

### Q1: <short question title>
**Informs:** D3, D7
**Depth:** standard
**Cap:** 80
**Scope:** <what is in and out>
**Question:** <the full question>
**Dependencies:** none
```

- The section runs from `## Research` to the next `## ` heading. Headings inside fenced code blocks are ignored.
- A question is a `### Q<n>: title` heading (n a positive integer, unique) with its fields up to the next `### `. A
  section with no such heading holds no question (2.5). Any other `### ` heading in the section is a problem, so a
  question is never dropped silently.
- `**Informs:**` is required: one or more `D<n>` ids (1.7). A value with no `D<n>` id names no decision.
- `**Spend cap:**`, `**Cap:**` and `**Depth:**` may be missing; the defaults below apply and are shown to me (1.8). A
  missing cap is not a readiness problem.
- `**Question:**` defaults to the title and `**Scope:**` to empty. `**Dependencies:**` is optional: `none` (default) or
  `Q<n>` items, which become `R<n>`.
- Field values follow the same rules as in `research-tasks.md`.

### `research-tasks.md`

```markdown
# Research Tasks: <feature>

**Plan:** specs/<feature>/PLAN.md
**Spend cap:** $25
**Run call cap:** 400

### R1: <short question title>
**Status:** Not Started
**Informs:** D3, D7
**Dependencies:** none
**Depth:** standard
**Cap:** 80
**Scope:** <what is in and out>
**Question:** <the full question>

### R2: ...
**Dependencies:** R1 (needs the vendor list)
```

- `**Spend cap:**` - run spend cap in USD; default `DEFAULT_SPEND_CAP_USD = 25.0`.
- `**Run call cap:**` - total WebSearch+WebFetch calls in the run, attributed plus unattributed (7.2); default the sum
  of the task caps. The default is a value delegated to the design under PLAN.md's "default cap values"; it is not a
  requirement criterion. The research skill writes it into this file and shows it in the approval list marked as
  defaulted (2.2; 1.8 has defaulted caps filled in and shown to me).
- `### R<n>: title` - task id `R<n>` (n a positive integer, unique).
- `**Status:**` - informational only (`Not Started` when written). "Answered" is never read from this field; it is
  derived from the gate (see `plan_research` inputs).
- `**Informs:**` - one or more `D<n>` ids (required).
- `**Dependencies:**` - `none` or `R<n>` items with optional reasons, parsed with the same item rules as
  `spec_parser._ref_items` but keeping the `R` prefix.
- `**Depth:**` - `brief | standard | deep`; default `standard`.
- `**Cap:**` - per-task call cap (researcher searches + fetches + verifier fetches). Default by depth:
  `DEFAULT_CAPS = {"brief": 30, "standard": 80, "deep": 160}`.

### `research/R<n>.md` (finding file)

```markdown
# R1: <title>

**Informs:** D3
**Task:** R1

## Finding
Prose. Every factual sentence cites claim ids, e.g. "Vendor X supports SSO [C1]; pricing is per seat [C2] (unverified)."

## Claims
```json ck-research-claims/1
[{"id": "C1", "text": "Vendor X supports SAML SSO on the Team plan", "sources": ["S1"], "unverified": false}]
```

## Sources
```json ck-research-sources/1
[{"id": "S1", "url": "https://x.example/docs/sso", "quote": "SAML SSO is available on Team and above", "fetch": "fetched"}]
```

## Verification
```json ck-research-verdicts/1
[{"claim": "C1", "source": "S1", "url": "https://x.example/docs/sso", "verdict": "supported", "note": "quote present in fetched page"}]
```
```

Python types (`research_gate.py`):

```python
@dataclass(frozen=True)
class Claim:
    id: str                    # "C<n>", unique within the finding
    text: str                  # the factual statement
    sources: Tuple[str, ...]   # source ids ("S<n>"); empty only when unverified
    unverified: bool           # True = honest uncertainty; passes source/verdict checks (5.7)

@dataclass(frozen=True)
class Source:                  # one agent-ledger entry (D3)
    id: str                    # "S<n>"
    url: str                   # the URL the researcher fetched
    quote: str                 # verbatim quote the researcher relies on
    fetch: Literal["fetched", "failed", "not-fetched"]

@dataclass(frozen=True)
class Verdict:
    claim: str                 # claim id
    source: Optional[str]      # source id checked
    url: Optional[str]         # URL re-fetched
    verdict: Literal["supported", "refuted", "unreachable"]
    note: str                  # verifier's note

@dataclass(frozen=True)
class Finding:
    task: str                  # "R<n>" from **Task:**
    informs: Tuple[str, ...]   # "D<n>" ids from **Informs:**
    claims: Tuple[Claim, ...]
    sources: Tuple[Source, ...]
    verdicts: Tuple[Verdict, ...]   # empty when the Verification block is absent

class FindingError(ValueError):
    block: str                 # "claims" | "sources" | "verdicts" | "header" | "file"

@dataclass(frozen=True)
class TaskEvaluation:
    task: str
    checks: Tuple[Check, ...]  # gate.Check, names below
    claims: int
    supported: int
    unverified: int
    ok: bool
```

Gate check names, one per rule, prefixed by the task id (`"R1 claims-sourced"`): `finding-present` (5.9),
`inputs-readable` (5.10), `claims-sourced` (5.2), `sources-in-agent-ledger` (5.3), `sources-fetched` (5.4),
`claims-have-verdict` (5.5), `verdicts-support` (5.6), `informs-decision` (5.8). When an earlier check
(`finding-present`, `inputs-readable`) fails, the later checks are emitted as failed with detail "not checked:
<reason>" so the check list has a fixed shape. Spec-level checks with `--synthesis`: `synthesis-cites`,
`synthesis-no-upgrade`, `synthesis-unknowns-listed`. The `ck-gate/1` envelope is `GateResult.to_json()` with
`tasks: ["R1", ...]`, `failures: []`, `attribute: false`, `durationS: 0.0` (no timing, so repeated runs are
byte-identical, NFR-2) and `summary` extended with `claims`, `supported`, `unverified`.

Rule details: a claim is "cited" when `sources` is non-empty and every id is in `sources` of the finding;
"in agent ledger" means each cited source has `fetch == "fetched"`.

"Fetched" means the source's normalized URL is in `proven_urls(events, task, role="researcher")` for one ledger file:
only a fetch by an agent bound to this task as its researcher (and never as its verifier) proves a source (5.18), so a
source the verifier added, or a claim re-pointed by the verifier to a URL no researcher fetched, fails `sources-fetched`. A `result` event
counts there only when all of these hold (5.4, 5.16, 6.4): `is_success(code)`; its `task` equals this task; the same
ledger has, at lower `seq`, a `bind` of its `agentId` to this task; and between that `bind` and the `result`, a `call`
with the same `toolUseId`, `agentId`, `task` and normalized URL. `seq` must start at 1 and rise by exactly 1 per line;
a gap, repeat or reorder is a malformed ledger and fails `inputs-readable` (5.10).

"Verdict" means a `Verdict` with this claim id whose `source` is one of the claim's `sources` and whose
`normalize_url(url)` equals that source's normalized URL. A verdict with any other source or URL, or with either
missing, is not a verdict for the claim (4.3, 5.15), so `claims-have-verdict` fails when it is the only one; the detail
names the claim and the mismatched source. A `supported` verdict also counts only when its normalized URL is in
`proven_urls(events, task, role="verifier")` for one ledger file (5.17); otherwise `claims-have-verdict` fails with
"no verifier fetch of <url>". A matching `refuted` or `unreachable` counts without a fetch, since a failed re-fetch has
none. One counted verdict per claim is enough (4.2). "Supports" means every matching verdict of the claim is
`supported` (5.6); a mismatched one is ignored, whatever it says (5.15). `unverified` claims skip `claims-sourced`, `sources-in-agent-ledger`, `sources-fetched`,
`claims-have-verdict` and `verdicts-support` and are counted (5.7). `informs-decision` needs at least one id and
every id in `decision_ids` (the `### D<n>` headings of PLAN.md Decisions plus the `D<n>` tokens of `## Research`).

### `RESEARCH.md`

```markdown
# Research: <feature>

## Decision map
| Decision | Findings |
|----------|----------|
| D3 | [R1.C1], [R1.C2] (unverified), [R2.C4] |
| D5 | - |

## Findings by theme
### <theme>
- Vendor X supports SAML SSO on the Team plan [R1.C1] (source: https://x.example/docs/sso)
- Pricing is per seat (unverified) [R1.C2]

## Sources
| Id | URL | Cited by |

## Still unknown
- R1.C2: pricing per seat (unverified)
- R4: <question> (not started: spend cap reached)
```

As built (`spec-research.js` synthesis prompt): the four sections come in this order, Decision map first, and the file
has no `**Updated:**` or `**Run:**` header lines; the run key and date live in the progress record and the hook ledger
file name. `check_synthesis` is section-based, so no check depends on the order or on a header.

`check_synthesis` rules are line-based, so they are deterministic (NFR-2). The four `## ` sections (`Findings by
theme`, `Sources`, `Still unknown`, `Decision map`) must each be present; a missing one fails `synthesis-cites` naming
it (8.1). Under `## Findings by theme` every non-empty
line is either a `### ` theme heading or a one-line `- ` bullet with at least one `[R<n>.C<m>]` citation; free prose,
wrapped bullet lines and uncited bullets fail, and every citation must resolve to a claim of an answered task
(`synthesis-cites`, 8.4). Under `## Decision map` every non-empty line is the table header, its `|---|` separator, or a
row `| D<n> | <citations> |` whose second cell holds only `[R<n>.C<m>]` citations (each optionally with
`(unverified)` directly before or after it, only spaces between) separated by commas, with at least one citation,
every one resolving to a claim of an answered task; or a row `| D<n> | - |` for a plan decision that no answered
finding informs (8.1 maps each plan decision; its questions are then under `## Still unknown`). Prose, an extra cell,
or an empty or worded cell instead of citations or `-` fails `synthesis-cites` (8.4). The synthesis prompt states both
line formats.
Further: a cited claim that is `unverified` in its finding carries the literal mark `(unverified)` directly next to its
own citation (immediately before or after `[R<n>.C<m>]`, with only spaces between), in `## Findings by theme` and in
`## Decision map` alike. A mark anywhere else does not count: elsewhere on the line, next to another claim's citation,
inside a URL (including a parenthesised or bare URL that contains `(unverified)`), or inside a backtick code span
(`synthesis-no-upgrade`, 8.2, 8.4, NFR-1). The mark is matched case-sensitively, as written. No claim of a failed or
unstarted task is cited outside `## Still unknown` (`synthesis-no-upgrade`, 8.2, 8.3); `## Still unknown` lists every
unverified claim and every failed or unstarted task id (`synthesis-unknowns-listed`, 8.2, 8.3). `## Sources` is
checked for presence and for no citation of a claim of a task that is not answered; it states no claim.

### `research_tasks.py` types

```python
DEFAULT_CAPS: Dict[str, int] = {"brief": 30, "standard": 80, "deep": 160}
DEFAULT_SPEND_CAP_USD: float = 25.0
PLAN_STATUSES_FOR_RESEARCH = ("Research planned", "Decided")

@dataclass(frozen=True)
class ResearchTask:
    id: str                         # "R<n>"
    title: str
    informs: Tuple[str, ...]        # "D<n>"
    dependencies: Tuple[str, ...]   # "R<n>"
    depth: Literal["brief", "standard", "deep"]
    cap: int                        # explicit or DEFAULT_CAPS[depth]
    cap_defaulted: bool             # True when the default was applied (shown to me, 1.8)
    scope: str
    question: str

@dataclass(frozen=True)
class ResearchTasksDoc:
    tasks: Tuple[ResearchTask, ...]           # file order
    spend_cap_usd: float
    spend_cap_defaulted: bool
    run_call_cap: int
    problems: Tuple[str, ...]                 # duplicate ids, bad id, missing Informs, bad cap: fail closed

@dataclass(frozen=True)
class ResearchPlan:
    order: Tuple[str, ...]
    deps: Dict[str, Tuple[str, ...]]
    answered: Tuple[str, ...]
    remaining: Tuple[str, ...]
    ready: Tuple[str, ...]          # longest chain first, then number (3.1); empty when cycles/unknownDeps/problems
    chain: Dict[str, int]
    cycles: Tuple[Tuple[str, ...], ...]
    unknown_deps: Dict[str, Tuple[str, ...]]   # task -> ids not in the file

@dataclass(frozen=True)
class Readiness:
    ok: bool
    status: Optional[str]           # PLAN.md Status value, None when absent
    reason: str                     # "ok" or the first refusal
    problems: Tuple[str, ...]       # e.g. "question 2 names no decision it informs"
```

`ck plan --research` JSON (`ck-research-plan/1`, keys sorted, no timestamps):

```json
{"schema": "ck-research-plan/1", "spec": "<f>", "order": ["R1","R2"], "titles": {"R1": "..."},
 "deps": {"R1": [], "R2": ["R1"]}, "informs": {"R1": ["D3"]}, "caps": {"R1": 80}, "capsDefaulted": ["R2"],
 "spendCapUsd": 25.0, "runCallCap": 160, "answered": ["R1"], "remaining": ["R2"], "ready": ["R2"],
 "chain": {"R2": 1}, "cycles": [], "unknownDeps": {}, "problems": []}
```

"Answered" is computed by `ck plan --research` as `evaluate_task(...).ok` for every task with a finding file.

### Hook ledger (`specs/<f>/research/ledger/<run key>.jsonl`, `ck-research-ledger/1`)

```python
LedgerEvent = TypedDict("LedgerEvent", {
    "schema": str,          # "ck-research-ledger/1"
    "seq": int,             # 1-based, rising by exactly 1 per line: the time order (6.1)
    "event": str,           # "bind" | "call" | "blocked" | "result" | "error"
    "agentId": Optional[str],
    "sessionId": Optional[str],
    "task": Optional[str],  # "R<n>" when attributed, None when unattributed
    "role": Optional[str],  # "researcher" | "verifier" | None
    "tool": Optional[str],  # "WebFetch" | "WebSearch" (call/blocked/result)
    "url": Optional[str],   # requested URL (WebFetch)
    "query": Optional[str], # search query (WebSearch call/blocked)
    "finalUrl": Optional[str],  # tool_response.url after redirects (result)
    "code": Optional[int],  # tool_response.code (result)
    "ok": Optional[bool],   # is_success(code) (result)
    "toolUseId": Optional[str],
    "reason": Optional[str],    # blocked: why; error: what failed
    "ticket": Optional[str],    # bind: ticket path read
    "cited": Optional[List[str]],  # verifier bind: normalized URLs of the finding's Sources at bind time (4.3)
    "at": Optional[str],    # UTC ISO time of the hook call (informational; never in gate/plan output)
}, total=False)
```

- `bind`: written on a PreToolUse `Read` of a ticket. A Read with no agent id (missing, null or empty) writes no
  `bind`: it names no agent, and `attribute_agent` leaves such a caller unattributed (6.4). A second `bind` of the same agent to a different task makes
  `attribute_agent` return unattributed for that agent from then on. A verifier `bind` carries `cited`: the hook parses
  the Sources block of `research/R<n>.md` when it binds the verifier's ticket Read and stores the normalized URLs (an
  absent or unparseable finding gives `[]`, so the verifier can fetch nothing and its verdicts are `unreachable`). The
  hook's verifier fetch scope is the `cited` of that agent's first verifier `bind` to the task; it never re-reads the
  live finding for it (4.3). The snapshot is in the hook ledger, which only the hook writes (6.9).
- `call`: written on an allowed PreToolUse WebFetch/WebSearch; it is what caps count.
- `blocked`: written on a denied call; not counted.
- `result`: written on PostToolUse WebFetch. A blocked or failed fetch has no `result` with `ok: true` (6.2).
- `error`: a write failure noted later (best effort).

### Active-run marker (`.ck/research/active/<spec>.json`, `ck-research-active/1`)

```python
@dataclass(frozen=True)
class ActiveRun:
    spec: str                       # feature name
    run: str                        # progress run key
    spec_dir: str                   # absolute spec directory
    ledger: str                     # absolute path of the hook ledger file
    started_epoch_s: float          # for marker_is_live
    caps: Dict[str, int]            # task id -> per-task cap
    run_call_cap: int
    root: str                       # checkout_root the run lives in (marker, tickets, ledger)
    tickets: Dict[str, Dict[str, str]]   # task -> role -> absolute ticket path
    # No cited-URL field: the verifier fetch scope is the `cited` snapshot in the verifier's first `bind` event of the
    # hook ledger (Hook ledger above), not marker state and not the live R<n>.md.
```

Other hook-side types:

```python
@dataclass(frozen=True)
class Binding:
    run: str
    task: str
    role: Literal["researcher", "verifier"]

@dataclass(frozen=True)
class Attribution:
    task: Optional[str]          # None = unattributed
    role: Optional[str]
    reason: str                  # "bound" | "no ticket read" | "bound to more than one task" | "no agent id"

@dataclass(frozen=True)
class CallAttempt:
    tool: Literal["WebFetch", "WebSearch"]
    url: Optional[str]
    query: Optional[str]

@dataclass(frozen=True)
class CallCounts:
    by_task: Dict[str, int]      # allowed calls attributed to each task
    total: int                   # every allowed call of the run, attributed or not

@dataclass(frozen=True)
class RunCaps:
    by_task: Dict[str, int]
    run_call_cap: int

@dataclass(frozen=True)
class CallDecision:
    allow: bool
    reason: str                  # deny text shown to the agent, e.g. "research task R3 reached its cap of 80 calls"

@dataclass(frozen=True)
class WriteDecision:
    allow: bool
    reason: str
```

Ticket file body (`R<n>.<role>.md`): run key, task id, role, cap, the question and Informs; for a researcher the
verifier reserve (`Verifier reserve: <ceil(cap/3)>` and the rule "stop searching and fetching while at least one call
per source you intend to cite, and never less than the reserve, remains"; Researcher budget contract above); for a
verifier the rule "fetch only URLs listed in the finding's Sources; WebSearch is not available".

## Data Flow

```mermaid
sequenceDiagram
    actor Me
    participant Skill as /spec:research
    participant CK as ck CLI
    participant WF as spec-research.js
    participant R as researcher (R<n>)
    participant V as verifier (R<n>)
    participant Hook as research-ledger hook
    participant Files as specs/<f>/research/

    Me->>Skill: /spec:research <f>
    Skill->>CK: ck principles check <f> --research --json
    Skill->>Files: write research-tasks.md (defaults filled)
    Skill->>CK: ck plan --research <f>
    Skill->>Me: show task list, ask approval
    Me->>Skill: approve
    Skill->>CK: ck progress begin <f> --kind research --json
    CK->>Files: active marker + tickets + empty ledger
    Skill->>WF: Workflow(spec-research.js, args)
    WF->>CK: thinCk plan --research (Plan phase)
    loop each ready task (parallel, up to slots)
        WF->>CK: thinCk cost --run <key> --json (priced_usd -> readSpend)
        alt spend known and under cap (mayLaunch)
            WF->>R: research R<n>
            R->>Hook: Read ticket (PreToolUse) -> bind agent to R<n>
            R->>Hook: WebSearch / WebFetch (PreToolUse)
            Hook-->>R: allow (call recorded) or deny (cap)
            R->>Hook: WebFetch result (PostToolUse) -> result code recorded
            R->>Files: write research/R<n>.md (claims + sources)
            Note over WF,R: capReached does not skip verify or gate (3.3, 7.7)
            WF->>V: verify R<n>
            V->>Hook: Read verifier ticket -> bind; WebFetch cited URLs only
            V->>Files: add Verification verdicts, mark refuted/unreachable unverified
            WF->>CK: thinCk gate --research <f> R<n> --json
            CK-->>WF: ck-gate/1 ok? -> taskOutcome answered | failed
            WF->>WF: readyResearch: start newly ready tasks
        else spend cap reached or spend unknown
            WF->>WF: stop launching; running tasks finish
        end
    end
    WF->>Files: synthesis agent writes RESEARCH.md (answered findings only; with none answered, the still-unknown list only)
    WF->>CK: thinCk gate --research <f> --synthesis --reject --json
    WF-->>Skill: summary
    Skill->>CK: ck progress end <f> --outcome ... (deactivates hook ledger)
    Skill->>Me: summary; back to /spec:plan or on to /spec:create?
```

## Error Handling

- **1.6** `/spec:create` on `Research planned`: create SKILL Step 1.3 lists the open decisions and points to
  `/spec:research` or `/spec:plan`; it does not continue as Decided.
- **1.7** Question without `Informs`: `research_readiness` returns `ok: false` with
  `problems: ["question N names no decision it informs"]`; the plan skill asks me which decision it feeds before
  setting `Research planned`.
- **2.4** No PLAN.md or wrong Status: `ck principles check --research` exits 1 with `reason` "no PLAN.md for spec
  <f>" or "Status is <s>; research needs Research planned or Decided"; the skill stops and tells me to finish with
  `/spec:plan`.
- **2.5** No `## Research`: `reason` "PLAN.md has no ## Research section"; the skill tells me to add questions with
  `/spec:plan`.
- **2.6** Existing `research-tasks.md`: the skill asks keep or regenerate; it writes nothing until I answer.
- **2.11** Regenerate: `ck plan --research <f> --archive --json` moves the earlier files into `research/archive/<run>/`
  (a new suffixed name if that directory exists). While a live marker exists for the spec it exits 2 ("a research run
  is active for <f>; end it before regenerating") and moves nothing; a failed move exits 2 naming the path, and the
  skill stops without writing `research-tasks.md`, so no earlier file is lost or overwritten.
- **3.3** Task fails (gate failure or agent error; a researcher's `capReached` alone is not one): `taskOutcome` returns `failed` with a reason; the workflow records `task-end --outcome failed`,
  adds the task to `failed`, and `readyResearch` never returns a task whose dependency chain includes it; such
  tasks end in `notStarted` with reason `depends on failed R<n>`.
- **3.4** Cycle or unknown dependency: `plan_research` returns them and an empty `ready`; `ck plan --research` exits
  1 with them in JSON; the skill refuses to launch and names the tasks; the workflow, if launched anyway, returns
  `outcome: 'refused'` without starting a researcher.
- **3.6** No `research-tasks.md`: `ck plan --research` exits 2: "No research-tasks.md found for '<spec>' (looked in
  specs/ and .claude/specs/)".
- **4.4** Verifier re-fetch fails: the verifier prompt and agent file require verdict `unreachable`; independently,
  a claim whose only fetches have no `ok: true` result fails `sources-fetched` in the gate unless marked
  `unverified`.
- **4.5** Refuted/unreachable: the verifier sets `"unverified": true` on the claim, as both the workflow's verify prompt
  and `plugin/agents/verifier.md` tell it to (Workflow, "Verifier prompt contract"). 4.5 also allows removing the claim
  from Claims and the prose; `verifier.md` offers that, while the verify prompt asks for the mark and nothing else. The marked claim then passes the gate counted as `unverified` (5.7) and reaches `RESEARCH.md` only with
  its `(unverified)` mark and in `## Still unknown` (8.2). If the verifier does not mark it, the gate fails
  `verdicts-support` (5.6) and the task is failed, so the claim never reaches synthesis as confirmed.
- **5.2** Unsourced claim: `claims-sourced` fails, detail lists the claim ids.
- **5.3** Source absent from agent ledger or not `fetched`: `sources-in-agent-ledger` fails, detail lists
  claim -> source pairs.
- **5.4** No successful attributed hook fetch for the URL: `sources-fetched` fails, detail lists the URLs; an
  unattributed fetch of the same URL does not count.
- **5.18** The URL's only successful fetches are by the task's verifier (or by an agent bound to it as both roles):
  `sources-fetched` fails as in 5.4.
- **5.5** No verdict on a claim not marked `unverified`: `claims-have-verdict` fails, detail lists the claim ids.
- **5.15** Verdict on a source or URL the claim does not cite: not counted; `claims-have-verdict` fails unless another
  verdict matches, detail names the claim and the source it cited.
- **5.16** A `result` with no earlier `bind` and `call` from the same agent: not proof; `sources-fetched` fails with
  detail "no hook-recorded call for <url>". A `seq` gap or repeat fails `inputs-readable` naming the line.
- **5.6** Refuted/unreachable on a non-unverified claim: `verdicts-support` fails, detail lists claim and verdict.
- **5.8** Missing or unknown decision id: `informs-decision` fails, detail names the ids not found in PLAN.md.
- **5.9** Missing finding file: `finding-present` fails with "research/R<n>.md is missing"; the remaining checks of
  that task are emitted as failed "not checked".
- **5.10** Malformed/unreadable input: `parse_finding` raises `FindingError(block=...)`, an unreadable or malformed
  ledger line is a ledger error; `inputs-readable` fails naming the file and block (or ledger line number) and the
  task fails. A missing hook ledger directory counts as an empty ledger, so every non-unverified claim then fails
  `sources-fetched`.
- **5.11** No `research-tasks.md` or unknown task id: `ck gate --research` prints the message and exits 2 before any
  check.
- **6.2** Failed/blocked fetch: no PostToolUse or a non-2xx `code` -> no `result` with `ok: true`; `is_success` is the
  only test.
- **6.4** Unattributed fetch: the agent is bound in no live run, or to more than one task counted over all live runs
  (R1 of two specs is two tasks). The call is recorded with `task: null`, counted in `CallCounts.total` of every live
  run of the project (it cannot be assigned to one, so each run's cap counts it), and the gate only accepts `result`
  events whose `task` equals the claim's task.
- **6.7** Ledger write failure: PreToolUse cannot write a `call` event -> the call is denied with "research ledger
  unavailable: <error>" (the cap cannot be counted, so the call does not run and leaves no record); PostToolUse
  cannot write a `result` -> the fetch has no record (proves nothing) and the hook returns `additionalContext`
  telling the agent; the researcher/verifier returns it in `ledgerErrors`, and the workflow puts it in the run
  summary. The hook also tries to append an `error` event and writes the message to stderr.
  If the `bind` event of a ticket Read cannot be written, that Read is denied with "research ledger unavailable:
  <error>" so the agent retries instead of running unattributed; only a ticket Read with a non-empty agent id is affected.
  Every hook read of a ledger takes a shared lock, so it never sees a half-written line.
- **6.8** Several live runs: `attribute_agent` reads one run's events, so "no ticket read" in one run does not make the
  call unattributed while the agent is bound in another. The hook asks it for every live run first. When exactly one run
  has binds of the agent and they name one task, the `call`, `blocked` and `result` events go to that run's ledger only
  and only its caps apply; the other runs record and count nothing.
- **6.9** Write to the ledger, marker or tickets during an active run: the pre-tool guard denies it for every caller with
  "the research hook ledger is written by the hook only". The guard covers the Edit, Write and MultiEdit tools; a shell
  command is not covered by it, and a partial line added that way still fails the 5.16 and `seq` rules.
- **7.1** Task cap: `decide_call` denies with "research task R<n> reached its cap of <cap> calls"; recorded as
  `blocked`.
- **7.2** Run cap: `decide_call` denies with "research run reached its call cap of <cap>".
- **7.6** Spend unknown: `thinCk cost` exit != 0, or `priced_usd` missing, null or not a finite non-negative number ->
  `readSpend` is not ok -> `mayLaunch` returns `launch: false,
  reason: "spend unknown: <error>"`; that task goes to `notStarted` with that reason and its
  dependents with "depends on unstarted R<n>". Other tasks are checked afresh at their own start, so one unreadable
  answer does not end the run. A reached cap (7.4) still stops every later start.
- **7.7** Cap stops a researcher mid-finding: the researcher prompt requires claims it could not confirm to be
  marked `unverified`; the workflow still runs the verifier and the gate (A capped researcher, above); the task is
  answered only when the gate passes, and a finding missing or failing the gate makes it failed (never answered).
- **8.6** Missing or unreadable `RESEARCH.md` with `--synthesis`: the three `synthesis-*` checks fail naming the file,
  exit 1; with `--reject` a missing file is not renamed and no `rejectedTo` is reported.
- **8.1, 8.5, 8.6** Run ends with no answered task: synthesis still writes `RESEARCH.md` with the still-unknown list and
  the synthesis gate runs with `--reject` (No answered task, above). An earlier file is overwritten by the new one or,
  when the synthesis agent errored, gated and renamed if it fails, so `/spec:plan` never reads claims of tasks that are
  no longer answered.
- **4.9** Research agent not bound to exactly one task writes a file during a live run: `decide_write` denies with
  "research agent not bound to one task may not write" (bound to two tasks, or no bind and a research `agent_type`).
- **6.9, 4.9** Plugin mode, session or agent cwd in a subdirectory: the `--plugin-hook` project check passes
  `pre-tool-guard` on a live research marker, so the write guard still runs.
- **10.2** Unknown Track: `TrackError` message "Task <n> has unknown Track '<value>' (known: test, impl)".
- **10.3** `ck plan` exits 2 with that message and prints no plan; `ck gate` prints `run_gate`'s result, one failed
  `track-known` check, exits 1 and runs no command (the CLI does no check of its own, so it and the done-verify hook
  agree). With `--json`, `ck plan` prints the error as JSON on stdout, `{"error": "<the TrackError message>",
  "trackError": [["<task>", "<track>"], ...]}`, still exit 2 and no plan, so the workflow's direct `ck` path (which
  reads stdout JSON) and the thin-runner path (which returns the printed JSON) both carry it machine-readably; without
  `--json` the plain message is unchanged. In the implement workflow, `runPlan` treats a plan answer with a
  `trackError` key, or whose error holds "has unknown Track" (the phrase pinned in one shared place, the `TrackError`
  message, and asserted by the test that captures the real output), as final: no
  retry and no fallback schedule (today two failed attempts fall back to the args-seeded ready list). At the start plan
  it stops before any worktree; at a refill it sets a stop flag that every start, gate, landing and status step checks, so none begins after it. Agents
  already running cannot be recalled; what they return is recorded as "not landed: unknown track" and stays on its
  branch. A landing command already executing is not killed, and nothing follows it. Both report the
  track error. No task status is written by any of them. Other plan failures keep today's fallback.

## Security, Performance, Migration

**Security.** Research does not change `ck run`: it keeps denying WebFetch and sandboxing the network (PLAN Out).
The researcher has no Bash and no Edit; its Write is restricted to its own finding by `decide_write` in the
pre-tool guard. The verifier has no WebSearch, and `decide_call` denies its WebFetch of any URL not in the `cited`
snapshot its first verifier `bind` recorded, so adding a new source to the finding after binding does not let it fetch
that source, and a `supported` verdict on it fails `claims-have-verdict` for want of a verifier fetch (4.3, 5.17); the
gate ignores a verdict on a source its claim does not cite (5.15). Re-pointing a claim to another source that was
already cited at bind time is not caught by the hook; whether the gate should compare Claims and Sources with the bind
snapshot, or the guard should keep the verifier out of those blocks, was review R2, decided 2026-12-22: a source proves a
claim only when the task's researcher fetched it (5.18), so a claim re-pointed to a URL that only the verifier fetched
fails `sources-fetched`; re-pointing to another URL the researcher did fetch still passes, by that decision. The hook ledger,
marker and tickets are closed to every agent's edit tools during a run (6.9). Ledger and marker files carry URLs and queries only; analytics
records keep the existing allowlisted fields (9.8), so URLs never enter shared stats. The docs add the allow rule
`"WebFetch"` and `"WebSearch"` in `permissions.allow` for long runs, documented, not written by `ck init` (PLAN
Risks, Out of Scope).

**Performance.** NFR-3: in both modes (the plugin shim and the vendored `RESEARCH_HOOK_COMMAND`) the shell guard exits
when no marker exists, so a `Read`, WebFetch or WebSearch outside a research run starts no Python. With a run active, the hook path imports
only `research_ledger` (stdlib); the `--hook` dispatch in `cli/main.py` must keep the research hook's import chain
lazy. Each call reads the run's ledger under an `fcntl.flock` lock to count calls (a few thousand lines at most) and
appends one line. The gate and plan read local files only. NFR-5: the workflow starts every ready task in one pass
of the wake loop before awaiting any (the `call`/`poke`/`signal` pattern).

**Concurrency.** Parallel researchers write the same ledger file; every read-count-append happens under the lock,
so caps hold with concurrent calls. Two runs for different specs have different markers and ledgers (6.8). A second
`progress begin --kind research` for a spec with a live marker refuses (`research.error`), unless the marker is
older than `MARKER_TTL_S`, in which case it replaces it.

**A run older than the marker TTL (review V5, decided 2026-12-22).** A marker older than `MARKER_TTL_S` (24 h) is not
live even if its Workflow is still running: the hook then neither records nor blocks that spec's calls (6.6), and the
pre-tool guard's research block is off. The caps stop applying for the rest of that run, but nothing it fetches can prove
a claim, because the fetches are unrecorded, so its claims fail `sources-fetched` (5.4) unless marked `unverified`. This
is the chosen behaviour: the alternatives (deny web calls for the spec until the run ends, or refresh the marker while
the run is alive) were rejected. A marker 60 s short of the TTL is live, so recording and caps apply. `ck progress
begin --kind research` replaces a marker older than the TTL.

**Migration.** No data migration. Existing `tasks.md` files use only `test` and `impl` tracks (10.5), checked in
this repository by a test over `specs/*/tasks.md`. Vendored projects get the new hook entries from `ck init`/`ck
upgrade` through `HOOK_SETTINGS`; plugin projects get them from `hooks.json`. `uv run ck vendor` regenerates
`.claude/`.

## Requirements Traceability

| Criterion | Design element |
|-----------|----------------|
| 1.1 | `plugin/skills/plan/SKILL.md` `## Research` template (question, scope, depth, cap, Informs, spend cap) |
| 1.2 | plan SKILL Step 4 `Research planned` branch gated on `ck principles check`, then confirmed with `--research`; `plan_may_be_decided` unchanged |
| 1.3 | `principles.plan_may_be_decided` is Status-agnostic; `ck principles check` output unchanged without `--research` |
| 1.4 | plan SKILL Step 4: "Run `/spec:research <f>`" |
| 1.5 | plan SKILL Step 1 reads `RESEARCH.md` and cites findings and still-unknown items |
| 1.6 | create SKILL Step 1.3 `Research planned` handling |
| 1.7 | `research_readiness` problems; plan SKILL asks for the decision |
| 1.8 | `DEFAULT_CAPS`, `DEFAULT_SPEND_CAP_USD`, `cap_defaulted`/`capsDefaulted` shown by plan and research skills |
| 1.9 | `plugin/skills/explore/SKILL.md` "when to use" text |
| 2.1 | research SKILL step 3; `research-tasks.md` format; `parse_research_tasks_text` |
| 2.2 | research SKILL step 3 approval before step 4, the shown list including the run call cap marked when defaulted; without-workflow guide research section opens with the same condition |
| 2.3 | research SKILL step 3 revise-and-show loop |
| 2.4 | `research_readiness` Status rule; `ck principles check --research` exit 1; skill stops |
| 2.5 | `research_readiness` section rule |
| 2.6 | research SKILL step 2 keep/regenerate question |
| 2.7 | "Answered" derived from the gate in `plan_research`; workflow skips answered tasks not in `rerun` |
| 2.8 | `/spec:research <f> R<n>`; workflow `rerun` arg (only the named tasks run); `progress begin` tickets for every task, answered ones too; re-gate that task; synthesis re-run |
| 2.9 | without-workflow guide research section (`spec:researcher`/`spec:verifier` Agent subagents reading tickets); `find_research_run` Agent-transcript lookup; `ck stats begin --kind research` |
| 2.10 | `runSummary`; research SKILL step 7 question |
| 2.11 | research SKILL step 2 runs `ck plan --research --archive` on "regenerate"; `archive_plan`; `research/archive/<run>/` |
| 3.1 | `plan_research` ready order; JS `readyTasks`/`chainLengths`/`readyResearch`; slot-limited launch loop |
| 3.2 | wake loop (`call`/`poke`/`signal`): each task end re-evaluates `readyResearch` at once |
| 3.3 | `taskOutcome` failed on gate failure or agent error only (A capped researcher); `readyResearch` excludes dependents of failed tasks |
| 3.4 | `plan_research` cycles/unknown_deps; `ck plan --research` exit 1; skill/workflow refuse |
| 3.5 | `ck plan --research` `ck-research-plan/1` JSON; reads only `research-tasks.md` |
| 3.6 | `ck plan --research` exit 2 naming the missing file |
| 3.7 | `spec-research.js` has no worktree/land/merge code; done = answered |
| 3.8 | `runSummary` answered/failed/notStarted with reasons |
| 4.1 | `research/R<n>.md` format (Finding, Informs, Claims, Sources); researcher prompt and agent file |
| 4.2 | verifier step over every claim; `Verdict` type with supported/refuted/unreachable and note |
| 4.3 | `plugin/agents/verifier.md` tools without WebSearch; `decide_call` verifier rules (no search, cited URLs only, from the `cited` snapshot of the verifier's first `bind`) |
| 4.4 | verifier instructions; gate `sources-fetched` independent of the verdict |
| 4.5 | verifier marks unverified, told so by both `verifyPrompt` and `verifier.md` (verifier prompt contract); gate `verdicts-support`; `check_synthesis` no-upgrade |
| 4.6 | researcher prompt and agent file: unconfirmed claims marked `unverified` |
| 4.7 | `agents.py` `DEFAULTS`/`ROLE_KEYS` researcher and verifier; `plugin.AGENT_ROLES` |
| 4.8 | skill passes `ck agents --json` roles as `args.agents`; workflow `roleOpts` for researcher/verifier |
| 4.9 | researcher tools (Read, Grep, Glob, Write, WebSearch, WebFetch); `decide_write` in `pre_tool_guard.py`, also denying research agents not bound to exactly one task; the `--plugin-hook` project check passes the guard on a live marker |
| 5.1 | `ck gate --research`; `run_research_gate`; `ck-gate/1` envelope; one named check per rule; exit 0/1; with no task named, only tasks whose finding exists |
| 5.2 | `evaluate_task` `claims-sourced` |
| 5.3 | `evaluate_task` `sources-in-agent-ledger` |
| 5.4 | `evaluate_task` `sources-fetched` against `proven_urls` (hook `bind` + `call` + `result` for this task) |
| 5.5 | `evaluate_task` `claims-have-verdict` |
| 5.6 | `evaluate_task` `verdicts-support` |
| 5.7 | `unverified` claims skip source/verdict checks; `summary.unverified` count |
| 5.8 | `evaluate_task` `informs-decision` with `decision_ids` from PLAN.md |
| 5.9 | `evaluate_task` `finding-present` |
| 5.10 | `parse_finding`/`FindingError`, ledger line errors -> `inputs-readable` |
| 5.11 | `ck gate --research` exit 2 for missing file or unknown task id |
| 5.12 | `--research` branch never calls `gate.run_gate`, never reads `tasks.md` or Verify lines, and does not load `specs/ck.json` |
| 5.13 | `ck gate` without `--research` unchanged (only the track check, 10.3) |
| 5.14 | `taskOutcome` requires the `ck gate --research` result; verifier output alone never answers a task |
| 5.15 | `evaluate_task` verdict rule: source in the claim's `sources`, same normalized URL |
| 5.16 | `proven_urls`; contiguous `seq` in `read_ledger` |
| 5.17 | `evaluate_task` verdict rule with `proven_urls(..., role="verifier")` |
| 5.18 | `evaluate_task` `sources-fetched` with `proven_urls(..., role="researcher")` |
| 6.1 | hook `call`/`result` events with url, code, agentId, seq, task |
| 6.2 | `is_success`; no `result ok:true` for failed/blocked fetches |
| 6.3 | ticket binding at PreToolUse `Read`, before any search/fetch; `attribute_agent` at call time |
| 6.4 | `attribute_agent` exactly-one rule; unattributed counted in run totals; gate ignores unattributed results |
| 6.5 | verifier tickets bind to the verified task; verifier calls count in that task's `by_task` |
| 6.6 | shell guard fast exit (`ck-research-hook`, `RESEARCH_HOOK_COMMAND`); `checkout_root`; `marker_is_live`; hook returns None with no live marker, also for a run older than `MARKER_TTL_S` (review V5) |
| 6.7 | PreToolUse deny on write failure; PostToolUse `additionalContext`; `ledgerErrors` in the summary |
| 6.8 | per-spec marker `.ck/research/active/<spec>.json` and per-run ledger file; an attributed call is recorded and counted only in the run its agent is bound in |
| 6.9 | `decide_write` protected paths in `pre_tool_guard.py`; the guard runs from a subdirectory in plugin mode while a marker is live |
| 7.1 | `decide_call` task cap deny |
| 7.2 | `decide_call` run call cap deny (attributed + unattributed); run call cap default (sum of task caps) shown at approval |
| 7.3 | `decide_call` allows at or under cap (`count < cap` before the call) |
| 7.4 | `thinCk cost --run <key>`; `readSpend`; `mayLaunch`; `ck cost` research run resolution |
| 7.5 | workflow stops launching, awaits running tasks, runs synthesis, `outcome: 'stopped-spend-cap'`, notStarted list |
| 7.6 | `readSpend` accepts only a numeric `priced_usd`; `mayLaunch` refuses on unknown spend with reason |
| 7.7 | researcher prompt; capped researcher still verified and gated; `taskOutcome` answered only on a passing gate, failed when the finding is missing or the gate fails; researcher budget contract (verifier reserve) |
| 7.8 | `DEFAULT_CAPS` applied by `parse_research_tasks_text` |
| 8.1 | synthesis agent writes `RESEARCH.md` with the four sections, also when no task is answered (still-unknown list only); `check_synthesis` requires all four |
| 8.2 | `check_synthesis` `synthesis-no-upgrade` (mark adjacent to the claim's own citation, in Findings by theme and Decision map), `synthesis-unknowns-listed` |
| 8.3 | `synthesisInputs`; `check_synthesis` failed-task rule |
| 8.4 | `check_synthesis` `synthesis-cites` (`[R<n>.C<m>]` citations, in Findings by theme and in the Decision map table, which holds no prose) |
| 8.5 | single-task re-run ends with synthesis over current findings; with no answered task, synthesis still writes `RESEARCH.md` (still-unknown list) and the synthesis gate runs with `--reject` |
| 8.6 | `ck gate --research --synthesis --reject` renames a failed file; skill step 7 re-runs it when the call was lost |
| 9.1 | `progress event` task-start/task-end and phase events for research; `progress.fold` research ids |
| 9.2 | `progress begin`/`eta` `--kind research` |
| 9.3 | `research_history`; no estimate without research history |
| 9.4 | `runfile.ALLOWLISTED_WORKFLOWS`, `collect._kind_of`, `roles._research` grammar and agent types |
| 9.5 | `stats begin --kind research`; `agentcollect.begin_run` |
| 9.6 | `show.py` kind filter `research` -> `spec-research` |
| 9.7 | `ck cost --run <research key>` via `bench.find_research_run` |
| 9.8 | `share.py` fixed sets extended; same allowlist/redaction |
| 9.9 | `ck graph` untouched |
| 10.1 | `classify_track` known tracks unchanged |
| 10.2 | `classify_track` unknown; `validate_tracks`/`TrackError` naming task and track |
| 10.3 | `_plan` and `run_gate` call `validate_tracks`; `ck plan --json` prints `trackError`; implement workflow `runPlan` stops on the track error (from the real `ck plan` output), at start and mid-run |
| 10.4 | `classify_track(None)` -> impl |
| 10.5 | all existing specs use test/impl; migration note |
| 11.1 | README, `spec-driven.md`, without-workflow guide, `plugin.json`, `docs/commands.html` |
| 11.2 | `plugin.SKILLS`, `AGENT_ROLES`, `VENDOR_MAP`; `uv run ck vendor` |
| 11.3 | docs: in-session only; WebFetch/WebSearch allow rule |
| 11.4 | `spec-driven.md` routing: `/spec:research` after `Research planned`, `/spec:explore` for code experiments |
| NFR-1 | gate rules 5.2-5.10 + `check_synthesis` + `taskOutcome`; fail-closed paths in Error Handling |
| NFR-2 | pure seams; sorted JSON keys; `durationS: 0.0`; no `at` in gate/plan output; no `Date`/`Math.random` in the script |
| NFR-3 | `ck-research-hook` shim and vendored `RESEARCH_HOOK_COMMAND`; stdlib-only `research_ledger`; lazy hook import |
| NFR-4 | non-research paths unchanged except the track check |
| NFR-5 | wake loop starts all ready tasks before awaiting any |
