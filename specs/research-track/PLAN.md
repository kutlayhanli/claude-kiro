# Plan: Research Track

**Status:** Discussing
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

## Scope (proposed, not yet confirmed)

**In:**
- `/spec:research <spec>`: writes `research-tasks.md` from PLAN.md, shows it to me, then runs the workflow.
- `spec-research.js` workflow: one researcher per task, started when its dependencies are answered, in parallel;
  a verifier agent per task; a synthesis step that writes `RESEARCH.md`.
- Evidence gate (`ck gate --research`) with deterministic checks of the finding files and verifier verdicts.
- `researcher` and `verifier` agents.
- `/spec:plan` learns a `## Research` section (questions, scope, depth, budget, decision each feeds) and routes
  to `/spec:research`; it reads `RESEARCH.md` when resuming.
- ck reporting: research runs show in `ck progress`, `ck eta`, `ck stats`, `ck cost` instead of being dropped.
- Fail closed on unknown tracks: `**Track:** research` (or any unknown value) in tasks.md is an error, not impl.
- Docs: README, output style, without-workflow guide, plugin description, docs site command list.

**Out (proposed):**
- Unattended `ck run` research runs (it denies WebFetch and sandboxes the network); in-session only for now.
- `ck graph` research nodes (question/source/claim); graph stays code-shaped.
- Merging `/spec:explore` into research.
- OpenCode-specific work beyond what vendoring carries automatically.

## Constraints

- Workflow scripts are self-contained (no imports; the test loader evaluates the body), no `Date`/`Math.random`.
- `tests/test_plugin.py` pins the skill, agent and workflow lists; the dogfood test requires re-vendoring `.claude/`.
- No new Python dependencies (click only).

## Principles

Project defaults (`specs/PRINCIPLES.md`) apply. To be confirmed with me; nothing recorded yet.

## Decisions (open; recommendation first)

### D1: Route shape and task file
**Recommended:** one new command `/spec:research` that writes `research-tasks.md` (a separate file, not tasks.md)
and runs it after I approve the task list.
**Why:** every ck parser, hook and the gate treat tasks.md as code tasks; a separate file keeps research away from
them, and a research spec has no requirements/design to create first.
**Alternatives:** reuse `/spec:create` + `/spec:implement` with a research mode (overloads two complex paths);
two commands (`research-plan`, `research-run`) (more ceremony for a light task list).

### D2: Workflow engine
**Recommended:** new standalone `spec-research.js`: the spec-create skeleton (args, phases, progress, thin ck) plus
the ~100-line ready-queue copied from spec-implement (`readyTasks`, `chainLengths`, wake loop). No worktrees,
landing or merges; "done" is an answered-and-gated task.
**Alternatives:** a research track inside spec-implement.js (3679 lines, ~90% code-specific).

### D3: Proof that a source was fetched
**Recommended:** researchers return a structured ledger per finding (claim -> source id -> URL, verbatim quote,
fetch status); the verifier re-fetches with WebFetch only (no WebSearch, so it cannot swap sources).
**Alternative / follow-up:** a PostToolUse hook that logs every WebFetch URL and status to a run ledger, making
"actually fetched" independent of what the agent reports. Unverified whether hooks see Workflow subagent
calls; a `/spec:explore` question if wanted.

### D4: What the gate checks, and where
**Recommended:** split. Deterministic checks in a new `research_gate.py` behind `ck gate --research`, reusing the
`ck-gate/1` envelope: every claim has a source; every cited source is in the ledger as fetched; every sampled
claim has a verifier verdict; failed fetches and refuted claims fail the task or are marked `unverified`; each
finding names the decision it informs (`Informs: D<n>`). Semantic re-fetch and quote matching live in the
verifier agent, whose verdicts the gate reads.

### D5: Verifier sampling rate (issue open question 1)
**Recommended:** every load-bearing claim (one a decision rests on, marked by the researcher) plus up to 3 others
per task, chosen deterministically; configurable per run.
**Alternatives:** all claims (cost scales with finding size); fixed N per task (may miss load-bearing ones).

### D6: Explore vs "research, depth: brief" (issue open question 2)
**Recommended:** keep `/spec:explore` separate. Explore runs experiments on code and systems; research answers
questions from sources. Share conventions only (`unverified`, the "Informs" column). In the cockpit session you
framed explore as "a brief understanding of the landscape" and research as "the very expansive research itself".

### D7: Budget guards (issue open question 3)
**Recommended:** PLAN.md sets per-task caps (searches + fetches) and a run spend cap. Per-task caps go in each
researcher prompt and the researcher reports its counts; the gate fails a task over its cap. The workflow
checks spend with `ck cost --run` before starting each task and stops launching new ones at the cap.
**Alternative:** hard per-call caps via a PreToolUse hook (depends on the same unverified hook question as D3).

### D8: Output and routing
**Recommended:** one finding file per task (`specs/<f>/research/R<n>.md`) plus a synthesized `RESEARCH.md`
(findings by theme, sources, still-unknown list, decision map). The skill ends by asking: back to
`/spec:plan`, or on to `/spec:create`.

### D9: ck surface
**Recommended:** `ck plan --research` and `ck gate --research` read research-tasks.md; `ck progress`/`ck eta`
accept `--kind research`; analytics allowlists `spec-research` with its own kind and label grammar; `ck stats
begin --kind research` for the no-Workflow path. `ck graph` unchanged (see Out).

### D10: Agent models
**Recommended:** configurable roles in `ck agents` (`researcher`: sonnet / medium, `verifier`: sonnet / high), so
`ck agents set` can tune them like other roles.

## Delegated to Spec
(none yet)

## Risks
- WebFetch returns a model-processed page, not raw text, so verbatim quote matching is fuzzy -> verifier judges
  "quote present / supports claim"; exact-match only where raw text is available. Needs a decision or a probe.
- WebFetch may prompt per domain in a long run -> document the allow rule; consider `ck init` support.
- Research runs silently dropped from stats today (allowlist) -> covered by D9.

## Open Questions
- [ ] D1-D10 above.
- [ ] Should a research PLAN.md use Status `Decided` once the research scope is decided, even though the product
      decisions it feeds stay open?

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
