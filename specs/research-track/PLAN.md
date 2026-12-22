# Plan: Research Track

**Status:** Decided
**Updated:** 2026-12-19
**Evolves:** none; adds a route next to specs created by /spec:create. Related: issue #21 (plan review loop), not merged in.
**Source:** https://github.com/kutlayhanli/claude-kiro/issues/27

## Problem

After `/spec:plan` the only road is `/spec:create` then `/spec:implement`, and both assume the deliverable is
code: a task is Done only when `ck gate` runs its tests green. Some specs deliver knowledge instead (a landscape
study, a vendor comparison, a build-vs-buy call). For those the gate has nothing to run, so the choice today is
to skip it or fake it. `/spec:explore` is a short, time-boxed step that feeds planning, not the place for a
large study.

First user: the `one-window-cockpit` research spec in another project. Its explore step ran three research
agents (30-45 searches each); the orchestrator's spot-checks found one misread docs line reported as fact and
two pages that silently failed to load. Without a verify step both would have gone in as confirmed.

For: the user running a research spec. It worked if a research run delivers findings where every claim cites a
source that was actually fetched, a sample was independently re-checked, anything unconfirmed says
`unverified`, and each finding names the plan decision it feeds.

## Route

    plan -> research -> (back to plan | create)

## Scope

**In:**
- `/spec:research <spec>`: writes `research-tasks.md` from PLAN.md, shows it to me, then runs the workflow.
  *Without it:* there is no route; research specs keep skipping or faking the gate.
- `spec-research.js` workflow: one researcher per task, started when its dependencies are answered, in parallel;
  a verifier per task re-checking every claim; a synthesis step that writes `RESEARCH.md`.
  *Without it:* questions run one at a time by hand, with no dependency order.
- Evidence gate (`ck gate --research`) plus the WebFetch hook ledger and caps (D3, D4, D7).
  *Without it:* misread lines and pages that failed to load go in as confirmed (both happened in the cockpit run).
- `researcher` and `verifier` agents (configurable roles).
  *Without it:* no web-tool-scoped roles, and the verifier could swap in a different source.
- `/spec:plan` learns a `## Research` section (questions, scope, depth, caps, decision each feeds) and Status
  `Research planned`, routes to `/spec:research`, and reads `RESEARCH.md` when resuming.
  *Without it:* nothing decides the questions, caps, or which decision each question feeds.
- ck reporting: research runs show in `ck progress`, `ck eta`, `ck stats`, `ck cost`.
  *Without it:* research runs are silently dropped from stats, ETA and cost.
- Fail closed on unknown tracks: `**Track:** research` (or any unknown value) in tasks.md is an error, not impl.
  *Without it:* a research task in tasks.md runs the full test suite and its Verify lines as code.
- Docs: README, output style, without-workflow guide, plugin description, docs site command list.
  *Without it:* the route is not discoverable.

**Out:**
- Unattended `ck run` research runs (it denies WebFetch and sandboxes the network); in-session only for now.
- `ck graph` research nodes (question/source/claim); graph stays code-shaped.
- Merging `/spec:explore` into research.
- OpenCode-specific work beyond what vendoring carries automatically.

## Constraints

- Workflow scripts are self-contained (no imports; the test loader evaluates the body), no `Date`/`Math.random`.
- `tests/test_plugin.py` pins the skill, agent and workflow lists; the dogfood test requires re-vendoring `.claude/`.
- No new Python dependencies (click only).

## Principles

Project defaults (`specs/PRINCIPLES.md`) apply. Additions:
- **Tie-breaker, evidence over cost:** a claim that cannot be verified is marked `unverified` or its task fails,
  even if that costs more calls or a rerun; never report it as confirmed to save budget. Within that, stay
  inside the spend cap.
- **May change without asking me:** file formats and schemas (research-tasks.md, R<n>.md, RESEARCH.md, ledger
  JSON, gate check names); test selection, setup, wiring, vendoring and registration lists; default cap values
  and verifier effort defaults; docs wording.
- **Stays mine:** the decisions below, scope In/Out, and anything that changes what counts as verified.

## Decisions

### D1: Route shape and task file
**Choice:** one new command `/spec:research` that writes `research-tasks.md` (a separate file, not tasks.md) and
runs it after I approve the task list. Unknown tracks in tasks.md become an error instead of parsing as impl.
**Why:** every ck parser, hook and the gate treat tasks.md as code tasks; a separate file keeps research away from
them, and a research spec has no requirements/design to create first.
**Rejected:** reuse `/spec:create` + `/spec:implement` with a research mode - overloads two complex paths; two
commands (`research-plan`, `research-run`) - more ceremony for a light task list.
**Decided by:** user (2026-12-19)

### D2: Workflow engine
**Choice:** new standalone `spec-research.js`: the spec-create skeleton (args, phases, progress, thin ck) plus the
~100-line ready-queue copied from spec-implement (`readyTasks`, `chainLengths`, wake loop). No worktrees, landing
or merges; "done" is an answered-and-gated task.
**Why:** spec-implement.js is 3679 lines, ~90% code-specific (worktrees, landing, gates, arbiter); scripts cannot
import each other, so the generic part is copied.
**Rejected:** a research track inside spec-implement.js - a second mode through code-specific machinery.
**Decided by:** user (2026-12-19)

### D3: Proof that a source was fetched
**Choice:** both. Researchers return a structured ledger per finding (claim -> source id -> URL, verbatim quote,
fetch status), and a PostToolUse hook logs every WebFetch URL and status to a run ledger, so "actually fetched"
does not rest on the agent's word. The verifier re-fetches with WebFetch only (no WebSearch, so it cannot swap
sources). The gate cross-checks the agent ledger against the hook ledger.
**Why:** the cockpit run had two pages that silently failed to load; a self-reported ledger alone can repeat
that mistake.
**Rejected:** agent ledger only - self-reported; verifier only - nothing deterministic in ck.
**Confirmed:** EXPLORE.md Q1 - hooks fire for WebFetch in Agent subagents and Workflow agents
(`agent_type: workflow-subagent`) with URL and HTTP code; the payload has no task or label (see Delegated).
**Decided by:** user (2026-12-19)

### D4: What the gate checks, and where
**Choice:** split. Deterministic checks in a new `research_gate.py` behind `ck gate --research`, reusing the
`ck-gate/1` envelope: every claim has a source; every cited source is in the agent ledger and the hook ledger as
fetched; every claim has a verifier verdict; failed fetches and refuted claims fail the task or are marked
`unverified`; each finding names the decision it informs (`Informs: D<n>`). Semantic re-fetch and quote matching
live in the verifier agent, whose verdicts the gate reads.
**Why:** structure is testable in ck; judging whether a page supports a claim needs a model.
**Decided by:** user (2026-12-19, with D3)

### D5: Verifier sampling rate (issue open question 1)
**Choice:** all claims are re-checked by the verifier.
**Why:** a research finding is the deliverable; one misread line in the cockpit run would have gone in as fact.
**Rejected:** load-bearing + 3 per task - cheaper but leaves most claims unchecked; fixed N per task - may miss
load-bearing claims.
**Cost note:** verifier cost scales with finding size (30-45 sources per task in the cockpit run); budget (D7)
must count verifier calls too.
**Decided by:** user (2026-12-19)

### D6: Explore vs "research, depth: brief" (issue open question 2)
**Choice:** keep `/spec:explore` separate. Explore runs experiments on code and systems; research answers
questions from sources. Share conventions only (`unverified`, the "Informs" column).
**Why:** experiments on code do not fit a citation gate; matches the framing "explore: a brief understanding of
the landscape; research: the very expansive research itself".
**Rejected:** merge explore into research with a depth setting.
**Decided by:** user (2026-12-19)

### D7: Budget guards (issue open question 3)
**Choice:** PLAN.md sets per-task caps (searches + fetches, verifier calls included) and a run spend cap. The D3
hook counts calls per task and blocks a call over the cap (hard cap). The workflow checks `ck cost --run` before
starting each task and stops launching new ones at the spend cap; tasks already running finish.
**Why:** all-claims verification (D5) makes cost scale with finding size; soft caps in prompts are not enforced.
**Rejected:** soft caps in prompts with gate check - not enforced during the run; spend cap only - one task can
eat the whole budget.
**Confirmed:** EXPLORE.md Q1 - PreToolUse exit 2 blocks a WebFetch inside a subagent.
**Decided by:** user (2026-12-19)

### D8: Output and routing
**Choice:** one finding file per task (`specs/<f>/research/R<n>.md`, with its ledger and verifier verdicts) plus a
synthesized `RESEARCH.md` (findings by theme, sources, still-unknown list, decision map). The skill ends by
asking: back to `/spec:plan`, or on to `/spec:create`.
**Why:** per-task files let one task be re-run and re-gated alone; RESEARCH.md is what planning reads.
**Rejected:** RESEARCH.md only with a JSON sidecar - harder to re-run one task.
**Decided by:** user (2026-12-19)

### D9: ck surface
**Choice:** `ck plan --research` and `ck gate --research` read research-tasks.md; `ck progress`/`ck eta` accept
`--kind research`; analytics allowlists `spec-research` with its own kind and label grammar; `ck stats begin
--kind research` for the no-Workflow path; `ck cost` reports research runs. `ck graph` unchanged.
**Why:** today research runs would be silently dropped by the analytics allowlist (`analytics/runfile.py:9`).
**Rejected:** also unattended `ck run --command research` - needs WebFetch and a sandbox domain policy, changes
the security posture; gate only - runs stay invisible to stats.
**Decided by:** user (2026-12-19)

### D10: Agent models
**Choice:** configurable `ck agents` roles: `researcher` sonnet / medium, `verifier` sonnet / high, tunable with
`ck agents set` like other roles.
**Rejected:** opus verifier by default - higher cost with all-claims checking (still available via `ck agents
set`); fixed frontmatter - not tunable.
**Decided by:** user (2026-12-19)

### D11: Status of a research plan
**Choice:** new PLAN.md Status `Research planned`: research scope decided, product decisions pending.
`/spec:research` requires it (or `Decided`); `/spec:create` still requires `Decided`; `ck principles check`
accepts it.
**Why:** reusing `Decided` would let `/spec:create` run on a plan whose product decisions are still open.
**Rejected:** reuse `Decided` with a `## Research` section.
**Decided by:** user (2026-12-19)

**D12 to D17 were raised by the spec review.** I confirmed these on 2026-12-19, after `/spec:create`. They follow the principles above: requirements beat design,
evidence beats cost, and no trust in an agent's own word that it fetched something.

### D12: When a claim counts as verified (review V3)
**Choice:** only when the hook ledger shows a successful fetch of the cited URL by that task's verifier (5.17).
**Why:** otherwise a researcher could write its own `supported` verdict and pass.
**Rejected:** a verdict entry in the finding file is enough.
**Decided by:** user (2026-12-19)

### D13: A verdict naming a source the claim does not cite (C1.1)
**Choice:** ignored, for or against the claim (5.15). The claim still needs a counted `supported` verdict.
**Rejected:** any refuted verdict carrying the claim's id fails the task.
**Decided by:** user (2026-12-19)

### D14: Unknown track appearing while `/spec:implement` runs (C1.2)
**Choice:** nothing more starts, gates, lands or changes status; running work stays on its branch (10.3).
**Rejected:** let running tasks finish and land; hold them until tasks.md is fixed.
**Decided by:** user (2026-12-19)

### D15: A RESEARCH.md that fails its checks (C1.3)
**Choice:** renamed to `RESEARCH.rejected.md`, so planning cannot cite it by mistake (8.6, NFR-1).
**Rejected:** keep it with a warning; keep it and re-check in `/spec:plan`.
**Decided by:** user (2026-12-19)

### D16: Spend unreadable when a task is about to start (C1.4)
**Choice:** that task (and what depends on it) does not start; other tasks get their own check (7.6).
**Rejected:** stop all further starts; retry a few times, then stop.
**Decided by:** user (2026-12-19)

### D17: `**Track:** implementation` in tasks.md (C2.1)
**Choice:** refused as unknown; the known tracks are `test` and `impl` (10.2).
**Why:** all 4,805 tasks in my existing specs use `impl` or `test`, so nothing breaks.
**Rejected:** accept it as impl.
**Decided by:** user (2026-12-19)

**Decisions (2026-12-22 review).** The post-implementation review (review.md, 2026-12-22) left eight questions; I
decided them on 2026-12-22. They are recorded here by their review ids and stay under the same principles.
- **D1 (drift):** requirements.md names D1-D17 as binding, not D1-D11.
- **R2:** a cited source proves a claim only if an agent bound as that task's researcher fetched its URL; a fetch by the
  verifier alone proves nothing (requirement 5.18; `sources-fetched` checks the researcher role). Rejected: barring
  verifier edits outside the Verification block; leaving it as is.
- **R3:** regenerating `research-tasks.md` first moves earlier findings, ledgers, `RESEARCH.md`,
  `RESEARCH.rejected.md` and the old task list to `research/archive/<run>/`, so the new run starts clean and nothing is
  lost (requirement 2.11). Rejected: discard; reuse findings when the question text is unchanged.
- **D4:** soft budget, no requirement change: the ticket and the researcher prompt tell the researcher to leave a
  verifier reserve (at least one fetch per source it intends to cite, and at least a third of the cap). Rejected: a hard
  researcher sub-cap (would change 7.3).
- **V5:** a run older than the 24 h marker TTL keeps today's behaviour: the hook ignores its calls and the gate fails its
  unrecorded fetches. Rejected: deny the spec's web calls until the run ends; refresh the marker while the run lives.
- **D6:** the gate is the only judge: on a researcher's `capReached` the workflow still runs the verifier and the gate,
  and fails the task only on a gate failure or an agent error (requirements 3.3 and 7.7 changed; TC-17 changed).
  Rejected: persisting a failed status for `ck plan --research`; leaving the mismatch.
- **V3:** P-18 is narrowed to researcher WebSearch/WebFetch and verifier WebFetch of URLs in its cited snapshot.
- **V4:** the test plan's Harness Contract and rows use the built names (`ck progress begin|end --kind research`,
  `research_tasks`, `research_gate.evaluate_task`, `decide_call(call, attribution, counts, caps, cited_urls)`, result
  keys `outcome`/`notStarted`/`ledgerErrors`).
- Claude applied C1.1 under the priority-order principle (requirements outrank design): with nothing answered, the
  workflow still writes `RESEARCH.md` with the still-unknown list and gates it with `--reject` (8.1, 8.3, 8.5, 2.8).

## Delegated to Spec
- **Attributing a hook event to a research task.** The hook payload carries `agent_id` but no workflow label
  (EXPLORE.md Q1). The spec picks the mechanism (e.g. a task tag the researcher puts in every WebFetch prompt,
  or mapping `agent_id` to a task after the fact). Constraint, from the evidence-over-cost tie-breaker: a fetch
  that cannot be attributed counts against the run cap and cannot serve as proof for any task's claim.
- Exact file formats (research-tasks.md, R<n>.md, RESEARCH.md, ledger JSON) and gate check names.
- Default cap values.

## Risks
- WebFetch returns a model-processed answer, not raw text (confirmed, EXPLORE.md Q1), so verbatim quote matching
  is a judgment -> the verifier judges "quote present / supports claim"; the hook ledger proves fetch and status
  only. Accepted.
- WebFetch may prompt per domain in a long run -> document the allow rule; consider `ck init` support.
- Research runs silently dropped from stats today (allowlist) -> covered by D9.

## Open Questions
None.

## Research Notes
### Codebase
- `src/claude_kiro/hooks/_shared/spec_parser.py:317-319` - any Track other than test parses as impl.
- `src/claude_kiro/gate.py:949-1215` - `_run_gate`, test-shaped throughout; `Check`/`GateResult` reusable.
- `src/claude_kiro/cli/run.py:78, 301-304` - `ck run` denies WebFetch and allowlists the network.
- `src/claude_kiro/analytics/runfile.py:9, 198` - workflow allowlist; other workflows are dropped silently.
- `src/claude_kiro/eta/history.py:29-49`, `src/claude_kiro/cli/eta.py:170, 269` - kinds limited to implement/create.
- `src/claude_kiro/plugin.py:31-57`, `src/claude_kiro/paths.py:43-46`, `src/claude_kiro/agents.py:40-120` - registration.
- `plugin/workflows/spec-create.js` (1322 lines) - skeleton template; refuter pipeline with `unverified` bucket (611-746).
- `plugin/workflows/spec-implement.js:699-1407` - pure decisions block (`readyTasks` 792, `chainLengths` 738).
- `tests/test_plugin.py:20-22, 63, 97-112, 152, 180`, `tests/js/load_workflow.mjs` - contracts a new workflow must meet.
- `plugin/skills/plan/SKILL.md:73, 84`, `plugin/skills/explore/SKILL.md:44-52` - where routing is added.
