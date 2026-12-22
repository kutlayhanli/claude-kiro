# Feature: Research Track

## Overview

After `/spec:plan` the only road today is `/spec:create` then `/spec:implement`, and both assume the deliverable
is code: a task is Done only when `ck gate` runs its tests green. Some specs deliver knowledge instead (a landscape
study, a vendor comparison, a build-vs-buy call). For those the gate has nothing to run, so the choice is to skip
it or fake it.

This feature adds a third route out of planning:

    plan -> research -> (back to plan | create)

`/spec:research <spec>` turns the plan's `## Research` section into a research task list (`research-tasks.md`),
shows it to me for approval, and runs a research workflow in-session: one researcher per task, started as soon as
its dependencies are answered, a verifier that re-checks every claim against the cited source, and a synthesis step
that writes `RESEARCH.md`. In place of tests, an evidence gate (`ck gate --research`) checks that every claim cites
a source that was actually fetched (proven by a hook-written fetch ledger, not only by the agent's word), that
every claim has a verifier verdict, that anything not confirmed says `unverified`, and that each finding names the
plan decision it informs. Per-task and run-level budget caps are enforced during the run. Research runs appear in
ck progress, ETA, stats and cost reporting like the other workflows.

It worked if a research run delivers findings where every claim cites a source that was actually fetched, every
claim was independently re-checked, anything unconfirmed says `unverified`, and each finding names the plan
decision it feeds.

Decision record: [PLAN.md](PLAN.md) (Status Decided; Decisions D1-D17 are binding). Evidence for the hook
mechanism: [EXPLORE.md](EXPLORE.md) Q1.

Terms used below:
- **Research task:** one question from the plan's `## Research` section, with the decision it informs, its
  dependencies on other research tasks, and its caps.
- **Claim:** one factual statement in a finding.
- **Agent ledger:** the per-finding record a researcher returns: claim -> source id -> URL, verbatim quote, fetch
  status.
- **Hook ledger:** the record of every web fetch made during a research run, written by a tool hook independently
  of any agent.
- **Answered:** a research task whose finding exists and has passed the evidence gate.

## User Stories

### Story 1: Plan a research spec

**As a** developer planning a spec whose deliverable is knowledge **I want** `/spec:plan` to record the research
questions, scope, depth, caps and the decision each question feeds, and to mark the plan `Research planned`
**So that** the research is scoped and budgeted before it runs, and `/spec:create` cannot start on a plan whose
product decisions are still open.

**Without it:** nothing decides the questions, caps, or which decision each question feeds (PLAN.md Scope In,
`/spec:plan` item; D11).

**Acceptance Criteria:**
- 1.1 WHEN we plan a spec and a decision depends on knowledge to be gathered from sources, THE SYSTEM SHALL offer to
  record a `## Research` section in PLAN.md listing, per question: the question, its scope, its depth, its caps
  (searches plus fetches, verifier calls included), and the decision it informs; plus a run spend cap.
- 1.2 WHEN the research scope is decided but product decisions remain open, THE SYSTEM SHALL let the plan take
  Status `Research planned`, using the same `ck principles check` condition that `Decided` requires.
- 1.3 WHEN `ck principles check` runs on a PLAN.md whose Status is `Research planned` and whose `## Principles`
  section holds a bullet, THE SYSTEM SHALL report ok and exit 0, exactly as it does for a plan headed for `Decided`.
- 1.4 WHEN the plan is set to `Research planned`, THE SYSTEM SHALL tell me to run `/spec:research <spec>` next.
- 1.5 WHEN `/spec:plan` resumes on a spec that has a `RESEARCH.md`, THE SYSTEM SHALL read it and cite its findings
  (and its still-unknown list) in the rationale of the decisions those findings inform.
- 1.6 WHEN `/spec:create` is started on a plan whose Status is `Research planned`, THE SYSTEM SHALL treat it as not
  Decided, list the open decisions, and point me to `/spec:research` or `/spec:plan` instead of proceeding as if
  Decided.
- 1.7 WHEN a `## Research` question names no decision it informs, THE SYSTEM SHALL ask me which decision it feeds
  before the plan can become `Research planned`.
- 1.8 WHEN a `## Research` section omits caps for a question or omits the run spend cap, THE SYSTEM SHALL fill in
  the documented default caps and show them to me.
- 1.9 WHEN `/spec:explore` describes when to use it, THE SYSTEM SHALL describe research as the separate route for
  answering questions from sources, and explore as the route for experiments on code and systems (D6).

### Story 2: Start a research run from the plan

**As a** developer with a research plan **I want** one command that writes the research task list from PLAN.md,
shows it to me, and runs it after I approve **So that** a research spec has a real route instead of skipping or
faking the code gate.

**Without it:** there is no route; research specs keep skipping or faking the gate (PLAN.md Scope In,
`/spec:research` item; D1).

**Acceptance Criteria:**
- 2.1 WHEN I run `/spec:research <spec>` and PLAN.md has Status `Research planned` or `Decided` and a `## Research`
  section, THE SYSTEM SHALL write `research-tasks.md` in the spec directory with one research task per question,
  each carrying its question, the decision it informs, its dependencies, its depth and its caps, and the run spend
  cap.
- 2.2 WHEN `research-tasks.md` is written, THE SYSTEM SHALL show me the task list and SHALL NOT start the workflow
  until I approve it.
- 2.3 WHEN I ask for changes to the shown task list, THE SYSTEM SHALL revise `research-tasks.md` and show it again
  before running.
- 2.4 WHEN PLAN.md is missing, or its Status is neither `Research planned` nor `Decided`, THE SYSTEM SHALL refuse to
  write or run research tasks and tell me to finish planning with `/spec:plan`.
- 2.5 WHEN PLAN.md has an allowed Status but no `## Research` section, THE SYSTEM SHALL refuse and tell me to add
  the research questions with `/spec:plan`.
- 2.6 WHEN `research-tasks.md` already exists, THE SYSTEM SHALL ask me whether to keep it (resuming) or regenerate
  it from PLAN.md, and SHALL NOT overwrite it without my answer.
- 2.7 WHEN a resumed run starts, THE SYSTEM SHALL not re-run tasks that are already answered unless I name them for a
  re-run.
- 2.8 WHEN I name a single research task to re-run, THE SYSTEM SHALL re-run and re-gate that task alone, replacing
  only its finding, and SHALL re-run synthesis.
- 2.9 WHEN the Workflow tool is not available in the session, THE SYSTEM SHALL follow the documented no-Workflow
  path for research and record the run with `ck stats begin --kind research`. The main session drives the same
  steps; the researcher and the verifier run as Agent-tool subagents that read their tickets (so 4.3, 4.8 and 6.3
  hold there too), and the main session makes no research fetch itself. 7.4 and 7.6 apply on this path unchanged.
- 2.10 WHEN the run finishes, THE SYSTEM SHALL summarize answered, unverified-heavy, failed and unstarted tasks and
  ask me whether to go back to `/spec:plan` or on to `/spec:create`. An answered task is unverified-heavy when at
  least half of its claims are marked `unverified`.
- 2.11 WHEN I answer "regenerate" to the question of 2.6, THE SYSTEM SHALL first move the earlier research files of the
  spec (the finding files `research/R<n>.md`, the hook ledgers under `research/ledger/`, `RESEARCH.md`,
  `RESEARCH.rejected.md` and the replaced `research-tasks.md`) into `research/archive/<run>/` in the spec directory,
  overwriting nothing there, so the new run starts with no answered task (2.7) and no earlier file is lost.

### Story 3: Run research tasks in dependency order, in parallel

**As a** developer running a research spec **I want** each research task to start as soon as its dependencies are
answered, with independent tasks running in parallel **So that** a multi-question study finishes in the shortest
wall time without me sequencing it by hand.

**Without it:** questions run one at a time by hand, with no dependency order (PLAN.md Scope In, workflow item;
D2).

**Acceptance Criteria:**
- 3.1 WHEN the research workflow starts, THE SYSTEM SHALL start a researcher for every research task whose
  dependencies are all answered, up to the available agent slots, longest remaining dependency chain first, then
  task number.
- 3.2 WHEN a research task becomes answered, THE SYSTEM SHALL start every task that this makes ready without waiting
  for other running tasks to finish.
- 3.3 WHEN a research task fails (its evidence gate fails, or its researcher or verifier errors), THE SYSTEM SHALL
  mark it failed, SHALL NOT start any task that depends on it, and SHALL continue with tasks that do not depend on it.
  A researcher stopped by its cap is not by itself a failure: its finding still goes to the verifier and the evidence
  gate, which decide (5.14, 7.7).
- 3.4 WHEN `research-tasks.md` contains a dependency cycle or a dependency on an unknown task id, THE SYSTEM SHALL
  refuse to start the run and name the offending tasks.
- 3.5 WHEN `ck plan --research <spec>` is run, THE SYSTEM SHALL print JSON with the research tasks' dependencies,
  answered tasks, remaining tasks, ready tasks (in the order of 3.1) and any cycles, read from `research-tasks.md`
  and never from `tasks.md`.
- 3.6 WHEN `ck plan --research` is run on a spec with no `research-tasks.md`, THE SYSTEM SHALL exit nonzero with a
  message naming the missing file.
- 3.7 WHEN a research task is running, THE SYSTEM SHALL create no git worktree, branch, merge or landing step for it;
  a task is done when it is answered.
- 3.8 WHEN the run ends, THE SYSTEM SHALL report which tasks are answered, failed, and never started (and why).

### Story 4: Research and verify every claim

**As a** developer relying on research findings **I want** a researcher that records a ledger for every claim and a
verifier that re-fetches the cited source for every claim, using only the cited URL **So that** a misread line or a
page that failed to load is caught before it goes in as confirmed.

**Without it:** no web-tool-scoped roles, and the verifier could swap in a different source (PLAN.md Scope In,
agents item; D3, D5, D10).

**Acceptance Criteria:**
- 4.1 WHEN a researcher finishes a task, THE SYSTEM SHALL produce a finding file for that task (`research/R<n>.md`
  in the spec directory) containing the finding text, the decision it informs (`Informs: D<n>`), and an agent
  ledger entry for every claim (claim, source id, URL, verbatim quote, fetch status).
- 4.2 WHEN a finding exists, THE SYSTEM SHALL run a verifier over every claim in it (no sampling), and record per
  claim a verdict that is one of: supported, refuted, or unreachable, with the verifier's note.
- 4.3 WHEN the verifier checks a claim, THE SYSTEM SHALL let it re-fetch only the URL cited for that claim, with the
  web fetch tool only and no web search tool, so it cannot substitute a different source.
- 4.4 WHEN the verifier's re-fetch of a cited URL fails, THE SYSTEM SHALL record the verdict unreachable, never
  supported.
- 4.5 WHEN the verifier's verdict for a claim is refuted or unreachable, THE SYSTEM SHALL mark that claim
  `unverified` (or drop it from the finding) and SHALL NOT present it as confirmed anywhere downstream.
- 4.6 WHEN a researcher cannot confirm a claim from a fetched source, THE SYSTEM SHALL have it mark the claim
  `unverified` rather than omit the uncertainty.
- 4.7 WHEN `ck agents` lists roles, THE SYSTEM SHALL include `researcher` (default sonnet, effort medium) and
  `verifier` (default sonnet, effort high), and `ck agents set` SHALL change their model and effort like any other
  role.
- 4.8 WHEN the workflow starts a researcher or verifier, THE SYSTEM SHALL use the model and effort currently
  configured for that role.
- 4.9 WHEN a researcher agent runs, THE SYSTEM SHALL give it web search and web fetch plus read access to the spec,
  and no permission to edit project files other than its own finding.

### Story 5: Evidence gate

**As a** developer **I want** `ck gate --research` to deterministically check the structure of the evidence for each
research task **So that** "Done" for a research task means its claims are sourced, fetched, verified and tied to a
decision, not just that an agent said so.

**Without it:** misread lines and pages that failed to load go in as confirmed; both happened in the cockpit run
(PLAN.md Scope In, evidence gate item; D3, D4).

**Acceptance Criteria:**
- 5.1 WHEN `ck gate --research <spec> [task ...]` runs, THE SYSTEM SHALL check each named research task (all tasks
  with a finding when none are named) and print a result in the existing `ck-gate/1` envelope, with one named check
  per rule below, exiting 0 when every check passes and 1 when any fails.
- 5.2 WHEN a claim not marked `unverified` has no cited source, THE SYSTEM SHALL fail the task's gate and name the
  claim.
- 5.3 WHEN a claim not marked `unverified` cites a source that is absent from the agent ledger or recorded there as
  not fetched, THE SYSTEM SHALL fail the task's gate.
- 5.4 WHEN a claim not marked `unverified` cites a URL with no successful fetch in the hook ledger attributed to
  that task, THE SYSTEM SHALL fail the task's gate, whatever the agent ledger says.
- 5.5 WHEN a claim not marked `unverified` has no verifier verdict, THE SYSTEM SHALL fail the task's gate.
- 5.6 WHEN a claim not marked `unverified` has a verifier verdict of refuted or unreachable, THE SYSTEM SHALL fail
  the task's gate.
- 5.7 WHEN a claim is marked `unverified`, THE SYSTEM SHALL pass it through the source and verdict checks and count
  it in the gate result, so the gate never fails a task only for being honest about uncertainty.
- 5.8 WHEN a finding names no decision it informs, or names a decision id that does not appear in PLAN.md (Decisions
  or `## Research`), THE SYSTEM SHALL fail the task's gate.
- 5.9 WHEN a named task has no finding file, THE SYSTEM SHALL fail that task's gate with a check saying the finding
  is missing.
- 5.10 WHEN the finding file, agent ledger, verdict record or hook ledger is malformed or unreadable, THE SYSTEM SHALL
  fail the task's gate (fail closed) and name the unreadable input.
- 5.11 WHEN `ck gate --research` is run on a spec with no `research-tasks.md`, or with a task id not in it, THE
  SYSTEM SHALL exit with a usage error (exit 2) and a message naming the problem.
- 5.12 WHEN `ck gate --research` runs, THE SYSTEM SHALL NOT run any test command, read `tasks.md`, or read Verify
  lines.
- 5.13 WHEN `ck gate` runs without `--research`, THE SYSTEM SHALL behave exactly as before this feature.
- 5.14 WHEN the workflow decides a research task is answered, THE SYSTEM SHALL require `ck gate --research` to pass
  for that task; the verifier's verdicts are read by the gate, not trusted in place of it.
- 5.15 WHEN a verdict records a source or URL that its claim does not cite, THE SYSTEM SHALL NOT count it as a
  verifier verdict for that claim (4.3), whatever it says: it neither proves the claim nor refutes it, so a claim with
  no other verdict fails under 5.5 and a mismatched refuted verdict does not fail it under 5.6.
- 5.16 WHEN the hook ledger holds a success record with no earlier record, in the same ledger, of the same agent being
  bound to the task and of that same call being allowed, THE SYSTEM SHALL treat the fetch as not attributed to the
  task (5.4, 6.4), so a ledger line the hook did not produce as part of a real call proves nothing.
- 5.17 WHEN a claim not marked `unverified` has a supported verdict but the hook ledger holds no successful fetch of the
  verdict's URL by an agent bound to that task as its verifier only, THE SYSTEM SHALL NOT count the verdict, so the
  claim fails under 5.5; a fetch by the researcher is not enough.
- 5.18 WHEN a claim not marked `unverified` cites a URL whose successful attributed fetches in the hook ledger were all
  made by agents not bound to that task as its researcher only (for example by its verifier), THE SYSTEM SHALL fail
  the task's gate (5.4), so a source the verifier added, or a claim it re-pointed to a source no researcher fetched,
  proves nothing.

### Story 6: Fetch ledger and attribution

**As a** developer **I want** every web fetch during a research run recorded by a hook, with its URL, HTTP status and
the research task it belongs to **So that** "actually fetched" does not rest on the agent's word.

**Without it:** a self-reported ledger can repeat the cockpit run's mistake of two pages that silently failed to load
(PLAN.md D3; Delegated: attributing a hook event to a research task).

**Acceptance Criteria:**
- 6.1 WHEN a research run is active and any agent completes a web fetch, THE SYSTEM SHALL append to that run's hook
  ledger the URL, the HTTP status code, the agent id, the time order, and the research task it is attributed to (or
  that it is unattributed).
- 6.2 WHEN a fetch fails, is blocked, or returns no success status, THE SYSTEM SHALL record it in the hook ledger as
  not fetched (or leave no success record), so it cannot prove any claim.
- 6.3 WHEN a fetch can be attributed to a research task, THE SYSTEM SHALL attribute it at the time of the call, so
  that the per-task cap (Story 7) can be enforced before the fetch runs.
- 6.4 WHEN a fetch cannot be attributed to exactly one research task, THE SYSTEM SHALL record it as unattributed,
  count it against the run cap, and never accept it as proof for any task's claim.
- 6.5 WHEN a verifier's re-fetch is recorded, THE SYSTEM SHALL attribute it to the task whose claims it verifies,
  so verifier calls count against that task's cap.
- 6.6 WHEN no research run is active, THE SYSTEM SHALL neither record nor block web fetches, so other sessions and
  workflows are unaffected.
- 6.7 WHEN the hook cannot write the ledger during an active research run, THE SYSTEM SHALL leave that fetch without
  a ledger record (so it cannot serve as proof) and SHALL report the write failure where the run summary shows it.
- 6.8 WHEN two research runs for different specs are active at once, THE SYSTEM SHALL keep their hook ledgers
  separate.
- 6.9 WHEN a research run is active, THE SYSTEM SHALL deny any agent's file edit or write (the main session included)
  to that run's hook ledger, active-run marker and tickets, so the hook stays the ledger's only writer.

### Story 7: Budget guards

**As a** developer paying for research runs **I want** hard per-task caps on searches and fetches (verifier calls
included) and a run spend cap checked before each task starts **So that** all-claims verification cannot run away
with the budget, and one task cannot eat it all.

**Without it:** soft caps in prompts are not enforced, and all-claims verification makes cost scale with finding
size (PLAN.md D5 cost note, D7).

**Acceptance Criteria:**
- 7.1 WHEN an attributed web search or web fetch would exceed its research task's cap, THE SYSTEM SHALL block that
  call before it runs and tell the agent the task's cap is reached.
- 7.2 WHEN a web search or web fetch would exceed the run's total call cap (attributed plus unattributed calls), THE
  SYSTEM SHALL block it before it runs.
- 7.3 WHEN a research task's calls stay at or under its cap, THE SYSTEM SHALL NOT block them.
- 7.4 WHEN the workflow is about to start a research task, THE SYSTEM SHALL check the run's spend so far with `ck cost
  --run` and SHALL NOT start the task when the spend has reached the run spend cap.
- 7.5 WHEN the spend cap stops new launches, THE SYSTEM SHALL let tasks already running finish (including their
  verification and gate), SHALL run synthesis over what is answered, and SHALL report the run as stopped at the
  spend cap, listing the tasks never started.
- 7.6 WHEN the spend so far cannot be determined before a task starts, THE SYSTEM SHALL NOT start that task and SHALL
  report why (fail closed). Tasks that do not depend on it SHALL still get their own check when they become ready.
- 7.7 WHEN a cap stops a researcher before its finding is complete, THE SYSTEM SHALL keep any claims it could not
  verify marked `unverified`, SHALL still run the verifier and the evidence gate on its finding, and SHALL count the
  task answered only when that gate passes (failed when the gate fails, no finding was written, or an agent errors);
  it SHALL NOT report unverified claims as confirmed to save budget.
- 7.8 WHEN `research-tasks.md` gives a task no explicit cap, THE SYSTEM SHALL apply the documented default caps.

### Story 8: Synthesis into RESEARCH.md

**As a** developer returning to planning **I want** one `RESEARCH.md` that synthesizes all answered findings by
theme, with sources, a still-unknown list and a decision map **So that** `/spec:plan` reads one document, while
per-task files stay re-runnable.

**Without it:** planning has no single document to read, and re-running one task would mean redoing the whole
study (PLAN.md D8).

**Acceptance Criteria:**
- 8.1 WHEN all startable tasks have ended, THE SYSTEM SHALL write `RESEARCH.md` in the spec directory with: findings
  grouped by theme, the sources cited, a still-unknown list, and a decision map from each plan decision to the
  findings that inform it.
- 8.2 WHEN a claim is `unverified` in its finding, THE SYSTEM SHALL keep it marked `unverified` in `RESEARCH.md` and
  list it in the still-unknown list; synthesis SHALL NOT upgrade any claim's status.
- 8.3 WHEN a task failed or never started, THE SYSTEM SHALL list its question in the still-unknown list with the
  reason, and SHALL NOT use content from a failed task's finding as confirmed.
- 8.4 WHEN synthesis states a claim in `RESEARCH.md`, THE SYSTEM SHALL cite the finding and source it came from.
- 8.5 WHEN a single task is re-run and re-gated, THE SYSTEM SHALL regenerate `RESEARCH.md` from the current findings.
- 8.6 WHEN `RESEARCH.md` fails its synthesis checks, THE SYSTEM SHALL rename it to `RESEARCH.rejected.md`, so no failed
  file is left as `RESEARCH.md`, and SHALL report the failed checks and the new name. `/spec:plan` SHALL NOT cite a
  rejected file.

### Story 9: Research runs in ck reporting

**As a** developer **I want** research runs to show in `ck progress`, `ck eta`, `ck stats` and `ck cost` **So that**
their time, progress and spend are visible like other runs.

**Without it:** research runs are silently dropped from stats, ETA and cost (PLAN.md Scope In, ck reporting item;
D9).

**Acceptance Criteria:**
- 9.1 WHEN a research workflow runs, THE SYSTEM SHALL record progress events (phase start, task start, task end,
  run end) that `ck progress` displays for that spec.
- 9.2 WHEN `ck progress begin` or `ck eta` is given `--kind research`, THE SYSTEM SHALL accept it; existing kinds
  SHALL keep working unchanged.
- 9.3 WHEN `ck eta` estimates a research run, THE SYSTEM SHALL use history from research runs only, and SHALL give no
  estimate (rather than an implement or create estimate) when no research history exists.
- 9.4 WHEN run analytics collect a finished workflow run named `spec-research`, THE SYSTEM SHALL keep it with kind
  `research` (record workflow name `spec-research`, as implement runs are stored as `spec-implement`) instead of dropping it, and attribute its agents to researcher, verifier and synthesis roles by their
  labels.
- 9.5 WHEN `ck stats begin --kind research` is run, THE SYSTEM SHALL accept it and start a research record for the
  no-Workflow path.
- 9.6 WHEN `ck stats` is filtered by `--kind research`, THE SYSTEM SHALL list only research runs.
- 9.7 WHEN `ck cost --run <id>` is given a research run's id, THE SYSTEM SHALL report its cost, researcher and
  verifier agents included.
- 9.8 WHEN shared or exported analytics include research runs, THE SYSTEM SHALL apply the same allowlisted fields and
  redaction as for other kinds.
- 9.9 WHEN `ck graph` runs, THE SYSTEM SHALL behave as before this feature (no research nodes).

### Story 10: Fail closed on unknown tracks in tasks.md

**As a** developer **I want** a task in `tasks.md` with `**Track:** research`, or any track other than the known
ones, to be an error **So that** a research task that lands in `tasks.md` by mistake is not run as code.

**Without it:** a research task in tasks.md runs the full test suite and its Verify lines as code (PLAN.md Scope In,
fail-closed item; D1).

**Acceptance Criteria:**
- 10.1 WHEN `tasks.md` contains a task whose Track is a known test track or impl track, THE SYSTEM SHALL parse it as
  before this feature.
- 10.2 WHEN `tasks.md` contains a task whose Track value is `research`, `implementation` or any other unknown value, THE SYSTEM SHALL
  report a parse error naming the task and the track, instead of treating it as impl.
- 10.3 WHEN `ck plan`, `ck gate` or the implement workflow meet such a task, THE SYSTEM SHALL fail with that error and
  start no task, run no gate and change no task status. WHEN the implement workflow meets it mid-run, this SHALL also
  hold for tasks already running: their work stays on their branches, not landed.
- 10.4 WHEN a task in `tasks.md` has no Track line, THE SYSTEM SHALL handle it as before this feature.
- 10.5 WHEN an existing spec in this repository is parsed after the change, THE SYSTEM SHALL parse it without a new
  error (no existing spec uses an unknown track).

### Story 11: Discoverable route

**As a** developer new to the plugin **I want** the research route documented wherever the other routes are **So
that** I can find and use it.

**Without it:** the route is not discoverable (PLAN.md Scope In, docs item).

**Acceptance Criteria:**
- 11.1 WHEN I read the README, the spec-driven output style, the without-workflow guide, the plugin description, or
  the docs site command list, THE SYSTEM SHALL show `/spec:research` and the route `plan -> research -> (back to
  plan | create)` next to the existing routes.
- 11.2 WHEN the plugin is installed or vendored, THE SYSTEM SHALL ship the research skill, the research workflow and
  the researcher and verifier agents, and the vendored copies in this repository SHALL match the plugin source.
- 11.3 WHEN the docs describe running research, THE SYSTEM SHALL state that research runs in-session only (not under
  `ck run`), and document the permission allow rule for web fetch so a long run is not stopped by per-domain
  prompts.
- 11.4 WHEN the output style routes a request to answer questions from sources, THE SYSTEM SHALL suggest
  `/spec:research` after a `Research planned` plan, and `/spec:explore` for experiments on code.

## Non-Functional Requirements

- **NFR-1 Evidence over cost:** in every path (cap hit, spend cap, verifier failure, unattributed fetch, malformed
  input), no claim reaches `RESEARCH.md` or a passing gate as confirmed without a successful attributed fetch in the
  hook ledger and a supported verifier verdict. Checked by gate and workflow tests covering each path.
- **NFR-2 Determinism:** `ck gate --research` and `ck plan --research` give byte-identical JSON for the same inputs
  on repeated runs; the research workflow script uses no wall clock or random source (the workflow test loader's
  throwing globals pass).
- **NFR-3 Hook overhead:** the median time the fetch-ledger hook adds per web fetch or search call, over 20 calls and
  relative to `ck --version` startup, is under 200 ms on the developer machine; with no active research run it exits
  without writing.
- **NFR-4 No regression:** the existing test suite (`uv run pytest -q -n auto -m "not serial"` and `uv run pytest -q
  -m serial`) passes, and `ck gate`, `ck plan`, `ck progress`, `ck eta`, `ck stats` outputs for implement and create
  runs are unchanged.
- **NFR-5 Parallelism:** with N independent ready research tasks and at least N slots, all N researchers are started
  before any of them finishes (checked with the workflow test harness).

## Constraints

- Workflow scripts are self-contained (no imports; the test loader evaluates the body) and may not use `Date` or
  `Math.random`; the research workflow copies the ready-queue logic it needs rather than sharing it (D2).
- The plugin directory is the single source of skills, workflows and agents; the vendored copies under `.claude/`
  must be regenerated with `uv run ck vendor`, and the pinned skill, agent and workflow lists in the plugin tests
  must be updated.
- No new Python dependencies (click only).
- Research runs are in-session only; `ck run` keeps denying web fetch.
- The hook payload carries `agent_id` and `agent_type` but no workflow run id or label (EXPLORE.md Q1); attribution
  must work within that.
- Web fetch returns a model-processed answer, not raw page text (EXPLORE.md Q1): the hook ledger proves fetch and
  status only; quote and support judgments belong to the verifier.
- The gate result reuses the `ck-gate/1` envelope.
- `/spec:create` continues to require Status `Decided`.

## Out of Scope

- Unattended `ck run` research runs (it denies web fetch and sandboxes the network); including `ck run --command
  research`.
- `ck graph` research nodes (question, source, claim); the graph stays code-shaped.
- Merging `/spec:explore` into research, or a "depth: brief" research mode replacing explore (D6).
- OpenCode-specific work beyond what vendoring carries automatically.
- Reusing `/spec:create` + `/spec:implement` with a research mode, or a research track inside the implement
  workflow (D1, D2).
- Sampling claims for verification (all claims are verified, D5).
- Soft caps enforced only by prompts (D7).
- A JSON sidecar in place of per-task finding files (D8).
- Opus as the default verifier model (still settable via `ck agents set`, D10).
- Reusing Status `Decided` to mean research-ready (D11).
- Folding issue #21 (plan review loop) into this feature.
- Automatic `ck init` support for the web fetch allow rule (documented only; PLAN.md Risks).

## Assumptions

- The hook-to-task attribution mechanism is chosen in design (PLAN.md Delegated). These requirements fix only its
  observable behavior: attribution must be available at call time (6.3) for per-task hard caps, and unattributed
  fetches count against the run cap and prove nothing (6.4).
- Web search calls are observable to the same PreToolUse hook as web fetch, so per-task caps can count searches too;
  EXPLORE.md Q1 confirmed this for web fetch only. If searches are not observable, design must say how the
  "searches plus fetches" cap is enforced.
- PreToolUse also fires for Read and WebSearch inside Workflow agents (`workflow-subagent`) and Agent-tool subagents,
  with the same `agent_id` as that agent's WebFetch calls. EXPLORE.md Q1 recorded WebFetch only, so this is probed
  before the hook is built; every per-task guarantee (4.3, 4.9, 5.4, 6.3, 7.1) depends on it. Confirmed by Task 53
  (EXPLORE.md Q2) for Workflow agents and Agent-tool subagents.
- A "successful fetch" is an HTTP 2xx status recorded by the hook; redirects followed by the tool count by their
  final status.
- `ck cost --run` can price a research run's agents mid-run from transcripts, as it does for other workflow runs.
- When the spend cannot be determined, not starting the next task (7.6) is the correct fail-closed reading of the
  evidence-over-cost principle; the user can raise the cap or fix the cost source and resume.
- File formats (research-tasks.md, R<n>.md, RESEARCH.md, ledger JSON), gate check names and default cap values are
  settled in design, per PLAN.md Principles ("may change without asking me").
- A research task depends only on other research tasks in the same `research-tasks.md`.
- Researcher and verifier agents are launched by the workflow in the user's session with web tools permitted; if a
  per-domain permission prompt appears, the documented allow rule resolves it.
