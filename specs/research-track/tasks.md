# Implementation Tasks: Research Track

**Status:** In Progress (Tasks 1-53 Done; Tasks 54-75 open)
**Spec:** [requirements.md](requirements.md) · [design.md](design.md) · [test-plan.md](test-plan.md) · [PLAN.md](PLAN.md)

## Test Track Conventions

These apply to every test task below.

- Names and formats follow design.md where it differs from the test plan's Harness Contract (the test plan says the
  tests adopt the design's names; behavior stays as the test plan states). The mappings every task uses:
  - Run activation is `ck progress begin <spec> --kind research --json` (its JSON carries
    `research: {active, marker, ledger, tickets}` or `research: {error}`) and deactivation is
    `ck progress end <spec> --outcome ... --json`. There is no `ck research begin|end|status`; the factory's
    `begin_run` / `end_run` wrap the progress commands and `status(project, run)` derives the test plan's status
    shape (`fetches`, `used`, `unattributed`, `total`, `caps`, `runCap`, `ledgerWriteFailures`) from the hook ledger
    `specs/<f>/research/ledger/<run key>.jsonl` (`ck-research-ledger/1`, events `bind|call|blocked|result|error`)
    and the marker `.ck/research/active/<spec>.json`.
  - Attribution is ticket binding: the factory's `hook(..., task=R1, role=...)` first sends a PreToolUse `Read` of
    that (task, role) ticket path (from `research.tickets` in the begin JSON) for the agent id, then the tool payload.
    "Ambiguous" = the same agent read tickets of two different tasks; "no overlay" = the agent read no ticket. This
    replaces the test plan's `attribution_overlay`.
  - Hook: `ck --hook research-ledger` (entry `claude_kiro.hooks.research_ledger:hook`), matchers PreToolUse
    `WebFetch|WebSearch|Read`, PostToolUse `WebFetch`; plugin shim `plugin/bin/ck-research-hook`, vendored command
    `RESEARCH_HOOK_COMMAND` (the same guard inline). Block = the
    `hookSpecificOutput` deny shape of `pre_tool_guard._decision("deny", reason)` (or exit 2).
  - Python seams: `research_tasks.parse_research_tasks_text`, `research_tasks.plan_research`,
    `research_tasks.research_readiness`, `research_tasks.DEFAULT_CAPS` (`{"brief": 30, "standard": 80, "deep": 160}`),
    `DEFAULT_SPEND_CAP_USD`; `research_gate.parse_finding` / `FindingError(.block)`, `research_gate.evaluate_task`,
    `research_gate.check_synthesis`, `research_gate.run_research_gate`; `research_ledger.decide_call`,
    `attribute_agent`, `decide_bind`, `is_success`, `normalize_url`, `proven_urls`, `decide_write`, `marker_is_live`,
    `checkout_root`;
    `spec_parser.classify_track` / `validate_tracks` / `TrackError`.
  - `ck plan --research <spec>` prints `ck-research-plan/1` (`order`, `deps`, `caps`, `capsDefaulted`, `spendCapUsd`,
    `runCallCap`, `answered`, `remaining`, `ready`, `chain`, `cycles`, `unknownDeps`, `problems`); exit 1 with JSON
    still printed on cycles/unknown deps/problems, exit 2 when `research-tasks.md` is missing. "Answered" is derived
    from the gate (a passing finding), never from the Status field, so the factory's `answer(project, task)` writes a
    gate-passing finding plus its hook-ledger proof.
  - `ck gate --research <spec> [R<n> ...] [--task R<n>] [--synthesis [--reject]] [--json]`: check names `R<n> finding-present`,
    `inputs-readable`, `claims-sourced`, `sources-in-agent-ledger`, `sources-fetched`, `claims-have-verdict`,
    `verdicts-support`, `informs-decision`; synthesis checks `synthesis-cites`, `synthesis-no-upgrade`,
    `synthesis-unknowns-listed`; `durationS` is `0.0`, so repeated output is compared byte for byte.
  - Workflow `plugin/workflows/spec-research.js`: labels `plan research`, `spend R<n>`, `research R<n>`,
    `verify R<n>`, `gate R<n>`, `synthesis`, `gate synthesis`, `progress <event>`; the deps/answered come from the
    `plan research` thin call, not from args; result `{outcome: 'completed'|'stopped-spend-cap'|'refused', answered,
    failed: [{task, reason}], notStarted: [{task, reason}], unverifiedHeavy, ledgerErrors: [str], synthesis:
    {written, gateOk, failures, rejectedTo}}`; spend is read from `priced_usd`, the only spend field `ck cost --json` prints (there
    is no `usd`); decisions block between `// --- decisions (pure; loaded by tests) ---` and
    `// --- end decisions ---` (design.md D2) exposing `readyTasks`, `chainLengths`, `readyResearch`, `readSpend`,
    `mayLaunch`, `taskOutcome`, `synthesisInputs`, `runSummary`.
- Test names carry their TC ID, unpadded: Python `test_tc<N>_<slug>`, property tests `test_tc<N>_p<k>_<slug>` (the TC
  named in the task as the property's host row), JS cases `tc<N>_ ...` in the `test(...)` name. Red-team tests use the
  TC ID of the row they attack: `test_tc<N>_redteam_<slug>` / `tc<N>_redteam ...`. Harness self-tests (Tasks 1, 2)
  are named `test_harness_<slug>` / `harness ...`. Impl tasks select their oracle tests with `-k` on these names.
- Every hand-written static fixture file under `tests/fixtures/` is labelled with
  `uv run ck fixtures mark <path> --handcrafted "<why>"` in the task that creates it.

## Task Breakdown

### Task 1: Build the Python research test harness (research_helpers, research stats run, hook payloads)
**Status:** Done
**Track:** test
**Requirements:** 4.1, 5.1, 6.1, 6.3, 9.4
**Description:** Create the one module that knows the research file formats, so every Python test (and the Node E2E
via its script mode) writes and reads them in one place. Implements the test plan's "Must be added" items 1 and 2,
adapted to design.md (see the conventions above). Contents of `tests/research_helpers.py`:
`research_project(tmp_path, *, spec="demo", tasks=None, plan_decisions=("D1","D2","D3"), research_questions=("Q1",),
research_section=True, status="Research planned", spend_cap=5.0, run_call_cap=None, ck_json=None, tasks_md=None)
-> ResearchProject` (git repo on `main`, committed, with PLAN.md holding Status, a `## Principles` bullet, `### D<n>`
decisions and an optional `## Research` section in design.md's "PLAN.md `## Research`" grammar, one `### Q<n>` block per
`research_questions` entry; `research-tasks.md` in design's format from `RTask` items; optional
`tasks.md` and `specs/ck.json`); `RTask(id, question, informs, deps, depth="standard", cap=None, status)` (`cap=None`
omits `**Cap:**` so defaults apply); `Claim(id, text, sources=("S1",), unverified=False)`,
`Source(id, url, quote, fetch="fetched")`, `Verdict(claim, source, url, verdict, note)`;
`write_finding(project, task, *, informs, claims, sources, verdicts, text) -> Path` writing
`specs/<spec>/research/R<n>.md` with the design's `ck-research-claims/1`, `ck-research-sources/1`,
`ck-research-verdicts/1` blocks; `write_ledger(project, run, events)` writing hook-ledger JSONL lines directly (for
corrupted-ledger and no-hook cases); `corrupt(path, how)` for `truncate|bad-json|wrong-type|empty|binary|unreadable`
(`unreadable` = chmod 000, skipped as root); `ResearchProject.ck(*args, stdin=None)` (subprocess
`python -m claude_kiro.cli`, cwd = repo, env from `stats_helpers.fresh_env`); `begin_run(project) -> RunInfo(run,
ledger, tickets, marker)` and `end_run(project, run)` wrapping `ck progress begin|end --kind research`;
`status(project, run) -> dict` computed from the ledger JSONL and marker; `hook(project, event, tool, url=None, *,
query=None, task=None, tasks=(), role="researcher", agent_id="agent-0001", code=200, response=True) -> Result`
(binds by sending a PreToolUse `Read` of each ticket in `tasks or [task]`, then the Claude Code-shaped payload from
EXPLORE.md Q1 with `agent_type: "workflow-subagent"`, `tool_input.url|query|prompt`, `tool_response.{code, codeText,
bytes, url, result, durationMs}`, `tool_use_id`, through `ck --hook research-ledger`); `hook_inproc(...)` doing the
same through `claude_kiro.cli.runner.execute_hook` for fast property runs; `is_blocked(result)`;
`gate(project, *tasks, synthesis=False) -> (exit_code, dict|None)`; `plan(project) -> (exit_code, dict|None)`;
`answer(project, task, *, claims=1)` = begin run if needed + real hook fetches attributed to `task`, by a researcher and
then by a separate verifier agent id (5.17), + a passing
finding; `write_transcript(home, *, session, agent_id, wf=None, usage)` (a transcript with usage lines in a `FakeClaudeHome`, at
`projects/<p>/<session>/subagents/workflows/<wf>/agent-<id>.jsonl`, or `.../subagents/agent-<id>.jsonl` without `wf`);
`write_research_doc(project, *, findings, ...)` (a well-formed RESEARCH.md in design's format); `hook` and `answer` send
the PreToolUse and PostToolUse of one fetch with the same `tool_use_id`, as Claude Code does, since proof needs the pair
(5.16); `sentinel_ck_json(path)` (verify command and a tasks.md Verify line that each write a sentinel file);
`snapshot_tree(*roots) -> dict` (path -> sha256/mode) for no-write checks. Script mode: `python tests/research_helpers.py
<project|finding|answer|hook|corrupt|transcript|research-doc> --json-args '<json>'` so Node tests can drive the same factory. In
`tests/stats_helpers.py` add `FakeSession.research_run(run_id=None, *, agents=None, ...)` (run file, launch line
`name: "spec:spec-research"`, scriptPath `.../spec-research.js`, transcripts) and `_default_research_agents()`
(labels `research R1`, `verify R1`, `synthesis`, agent types `spec:researcher`/`spec:verifier`). Add the recorded
payload shapes `tests/fixtures/hook_inputs/workflow-agent-posttooluse-webfetch.json` and
`tests/fixtures/hook_inputs/workflow-agent-pretooluse-read.json` (from EXPLORE.md Q1) and label both with
`uv run ck fixtures mark tests/fixtures/hook_inputs/<file> --handcrafted "synthesized from EXPLORE.md Q1 payload shape"`.
Self-tests in `tests/test_research_helpers.py` check only what needs no implementation: the repo and files are
created and committed, `write_finding` output contains the three fenced JSON blocks parseable by `json.loads`,
`corrupt` changes the file as named, payload builders produce the recorded key set, `snapshot_tree` detects a change.
**Files:**
- `tests/research_helpers.py` - new: research file factory, CLI/hook/gate wrappers, script mode
- `tests/stats_helpers.py` - add `FakeSession.research_run`, `_default_research_agents`
- `tests/fixtures/hook_inputs/workflow-agent-posttooluse-webfetch.json` - new recorded-shape payload (marked handcrafted)
- `tests/fixtures/hook_inputs/workflow-agent-pretooluse-read.json` - new recorded-shape payload (marked handcrafted)
- `tests/test_research_helpers.py` - new: harness self-tests
**Verify:** `uv run pytest -q tests/test_research_helpers.py`
**Verifies:** None

**Acceptance:**
- [x] The factory is the only test file that spells the research file formats (research-tasks.md, R<n>.md, ledger JSONL); other test files import it
- [x] Payloads match the EXPLORE.md Q1 field set (`session_id`, `agent_id`, `agent_type`, `cwd`, `tool_name`, `tool_input`, `tool_response`, `tool_use_id`)
- [x] Wrappers call the real `ck` entry point (subprocess or `execute_hook`); nothing in the project is mocked
- [x] Self-tests pass before the implementation exists; helpers that need the feature (`begin_run`, `hook`, `gate`, `plan`) fail with ck's own unknown-option/unknown-hook error, not a harness bug
- [x] Both new fixtures are labelled with `ck fixtures mark`

**Dependencies:** None
**Complexity:** High
**Risk:** normal

---

### Task 2: Build the Node research test harness (stub agents, decisions loader, seeded generators)
**Status:** Done
**Track:** test
**Requirements:** 3.1, 3.3, 7.4, 9.1
**Description:** Implements the test plan's "Must be added" items 3-6, adapted to design.md labels. Create
`tests/js/fake_research.mjs`: `researchStub(overrides) -> {agent, calls, prompts, opts}` answering by label:
`plan research` (a `ck-research-plan/1` object built from a `deps`/`answered` spec the test passes), `spend R<n>`
(thin `CK_CALL` `{exitCode, json}`, where the default `json` is the captured answer in
`tests/fixtures/cost/ck-cost-run.json` and overrides change `priced_usd`), `research R<n>` (`{task, path, claims: [{id}],
capReached}`), `verify R<n>` (`{task, verdicts: [{claim, verdict, note}]}`), `gate R<n>` (thin, `{exitCode, json:
{ok, checks}}`), `synthesis`, `gate synthesis`, `progress <event>`; each overridable per label or per label
pattern, with optional per-label delays on the virtual clock so tests control completion order, and a record of every
call's label, prompt, opts (`model`, `effort`, `agentType`) and start/end virtual time. Export `RESEARCH_LABELS`, the
full label corpus the stub answers, for the role-mapping test (TC-93). Create
`tests/js/load_research_decisions.mjs` loading the block between `// --- decisions (pure; loaded by tests) ---` and
`// --- end decisions ---` of `plugin/workflows/spec-research.js` with names `readyTasks`, `chainLengths`,
`readyResearch`, `readSpend`, `mayLaunch`, `taskOutcome`, `synthesisInputs`, `runSummary` (same mechanics as
`load_decisions.mjs`, its own name list). Create `tests/js/research_gen.mjs`: mulberry32 PRNG seeded 42 and generators
for random DAGs of 1-15 tasks with ids `R1..R15`, graphs with injected cycles (self, 2-cycle, long) and unknown ids
(`R0`, `R{n+1}`, `r1`, `R01`, `Task 1`, `1`), answered/failed subsets, slot counts 1-8, spend sequences around a cap,
and cost-call failure forms. Capture `tests/fixtures/cost/ck-cost-run.json` from the real `ck cost --run <wf id> --json`
run over a `FakeClaudeHome` implement run (captured output, not written by hand; TC-73 checks its key set against the
real command). In `tests/test_workflow_scripts.py` add `"spec_research_real_ck.test.mjs": 300` to
`SLOW_TIMEOUTS`. Self-test `tests/js/research_harness_self.test.mjs` checks the stub answers by label, records opts,
honors delays on the virtual clock, and that generators are deterministic for seed 42 and produce acyclic DAGs when
asked; it must not load `spec-research.js` (so it passes before the workflow exists).
**Files:**
- `tests/js/fake_research.mjs` - new: label-answered stub agent, thin ck answers and the label corpus
- `tests/js/load_research_decisions.mjs` - new: decisions-block loader for spec-research.js
- `tests/js/research_gen.mjs` - new: seeded generators
- `tests/fixtures/cost/ck-cost-run.json` - new: captured `ck cost --run --json` output, the stub's default spend answer
- `tests/test_workflow_scripts.py` - add the slow timeout for `spec_research_real_ck.test.mjs`
- `tests/js/research_harness_self.test.mjs` - new: harness self-test
**Verify:** `node tests/js/research_harness_self.test.mjs` `uv run pytest -q tests/test_workflow_scripts.py -k research_harness_self`
**Verifies:** None

**Acceptance:**
- [x] Stub answers every design label and records model/effort/agentType per call
- [x] The default spend answer is the captured `ck cost --json` object with a numeric `priced_usd` and no `usd` key
- [x] Generators are seeded (mulberry32, 42), no `Math.random`, no new npm dependency
- [x] The loader throws a clear "decision marker missing" / "decision function missing" error while spec-research.js is absent (so dependent tests fail for the right reason)
- [x] Self-test passes before the implementation exists

**Dependencies:** None
**Complexity:** Medium
**Risk:** normal

**Implementation notes:** `researchStub(options)` takes reserved keys `plan`, `spend`, `answers`, `delays`, `clock`; any other key is an exact-label answer. `calls` holds one record per call (`label, prompt, opts, model, effort, agentType, start, end`); `labels` is the label list. `ck-research-plan/1` `chain` counts the task itself (a task with no dependents is 1). The cost fixture was captured with real `ck cost --run wf_cost-1 --json` over the test_cost.py transcripts.

---

### Task 3: Property-test track classification
**Status:** Done
**Track:** test
**Requirements:** 10.1, 10.2
**Description:** Property P-22 (host TC-77). For any Track value, `parse_tasks_text` + `validate_tracks` succeeds iff
the value is known or the line is absent, else raises `TrackError` naming the task and value; `classify_track`
agrees. Known: `test`, `Test`, `TEST`, ` test `, `test-only`, `test (property)`, `impl`, `Impl`, `impl `. Unknown:
`research`, `Research`, `docs`, `implementation`, `imp`, `i mpl`, `impl/test`, `spike`, `` `impl` ``. Leave the empty
value out of the domain (design lists it as known impl).
Pure settings, 200 examples, on the parser seam only: the `ck plan` path for an unknown track is TC-77 in Task 32, so
this property runs as soon as the parser seam lands. Module map
`PROPERTIES = {"P-22": "test_tc77_p22_track_known_iff_listed"}`.
**Files:**
- `tests/test_research_tracks_properties.py` - new: P-22
**Verify:** `uv run pytest -q tests/test_research_tracks_properties.py`
**Properties:** P-22
**Verifies:** Task 4 (classify_track, validate_tracks, TrackError)

**Acceptance:**
- [x] Generators include case, whitespace and near-miss variants listed in the row
- [x] Deterministic settings; calls the parser seam
- [x] Fails before the implementation on the missing `validate_tracks`/`TrackError`

**Dependencies:** Task 1 (factory for tasks.md text)
**Complexity:** Low
**Risk:** normal

---

### Task 4: Fail closed on unknown Track values in the tasks.md parser
**Status:** Done
**Track:** impl
**Requirements:** 10.1, 10.2, 10.4, 10.5
**Description:** In `src/claude_kiro/hooks/_shared/spec_parser.py` add the pure seam `classify_track(raw: Optional[str]) -> Literal["test","impl","unknown"]`. A value that starts with `test` is `"test"`. `impl` (any case, surrounding whitespace ignored), an empty value or no Track line is `"impl"`. Anything else, including `research` and `implementation`, is `"unknown"`. Add `track_error: Optional[str] = None` to `SpecTask`. In `parse_tasks_text` (the Track handling around lines 317-319), stop turning every non-test track into impl: store `track = classify_track(raw)`, and when the result is `"unknown"` set `track_error` to the raw value. Add `class TrackError(ValueError)` with `problems: List[Tuple[str, str]]` (task id, raw track) and the message `Task <n> has unknown Track '<value>' (known: test, impl)`, one line per offending task. Add `validate_tracks(tasks: Sequence[SpecTask]) -> None`, which raises `TrackError` naming every offending task. Do not raise from `parse_tasks_text`: hooks that call `parse_tasks` must keep working, and an `"unknown"` task owns no test files, so the guard treats it as untrusted. Then check that every `specs/*/tasks.md` in this repository still parses with no unknown track (10.5). If the test plan's harness name `UnknownTrackError` is kept, make it an alias of `TrackError`.
Harness Contract: owns `spec_parser.classify_track`, `validate_tracks`, `TrackError` (the test plan's `UnknownTrackError`).
**Files:**
- `src/claude_kiro/hooks/_shared/spec_parser.py` - add `classify_track`, `TrackError`, `validate_tracks` and `SpecTask.track_error`, and stop defaulting unknown tracks to impl
**Verify:** `uv run pytest -q tests/test_research_tracks_properties.py`
**Verified by:** Task 3

**Acceptance:**
- [x] `classify_track("test")`, `classify_track("test-integration")` -> `"test"`; `classify_track("impl")`, `classify_track(None)`, `classify_track("")` -> `"impl"`; `classify_track("research")`, `classify_track("implementation")`, `classify_track("docs")` -> `"unknown"`
- [x] `validate_tracks` raises `TrackError` whose message names each task with an unknown track and its value, and returns None when every track is known
- [x] A task with no Track line parses exactly as before
- [x] Every existing `specs/*/tasks.md` in the repo passes `validate_tracks` (checked through `ck plan` by TC-80 at Task 35)

**Dependencies:** Task 3 (its tests are the oracle)
**Complexity:** Low
**Risk:** normal

---

### Task 5: Property-test the research plan seam (ready order, cycles, monotonic readiness)
**Status:** Done
**Track:** test
**Requirements:** 3.1, 3.2, 3.4, 3.5
**Description:** Properties P-1 (host TC-20), P-4 (host TC-19), P-6 (host TC-20). P-1: for acyclic graphs of 1-15
tasks with ids `R1..R15`, random answered sets and forced chain ties, `plan_research(doc, answered, exclude).ready` is
exactly the unanswered, non-excluded tasks with all deps answered, ordered by longest remaining chain desc then
numeric id (R2 < R10). P-4: graphs with an injected self-loop, 2-cycle or long cycle, or a dep on a near-miss id
(`R0`, `R{n+1}`, `r1`, `R01`, `Task 1`, `1`, a tasks.md task number): every cycle member in `cycles`, every bad edge
in `unknown_deps`, none ready (the workflow refusal half is TC-18). P-6: marking one ready task answered removes only
it from ready and adds every newly unblocked dependent. Pure-seam settings
`@settings(derandomize=True, max_examples=200, database=None, deadline=None)`. P-5 (tasks.md independence through
the real CLI) lives in Task 34. Module map `PROPERTIES = {"P-1": ..., "P-4": ..., "P-6": ...}`.
**Files:**
- `tests/test_research_plan_properties.py` - new: P-1, P-4, P-6
**Verify:** `uv run pytest -q tests/test_research_plan_properties.py`
**Properties:** P-1, P-4, P-6
**Verifies:** Task 6 (parse_research_tasks_text, plan_research)

**Acceptance:**
- [x] Generators cover every surface form and negative in the P-1, P-4, P-6 rows
- [x] Deterministic settings; properties call `plan_research`/`parse_research_tasks_text`
- [x] Fails before the implementation on the missing `claude_kiro.research_tasks` module

**Dependencies:** Task 1 (factory for research-tasks.md text)
**Complexity:** Medium
**Risk:** normal

---

### Task 6: Add research path constants and the research-tasks.md parser, readiness check and planner
**Status:** Done
**Track:** impl
**Requirements:** 1.7, 1.8, 2.1, 2.4, 2.5, 3.1, 3.4, 3.5, 7.8, NFR-2
**Description:** Create `src/claude_kiro/research_tasks.py` using the stdlib only, with the types and constants in design.md "research_tasks.py types": `DEFAULT_CAPS = {"brief": 30, "standard": 80, "deep": 160}`, `DEFAULT_SPEND_CAP_USD = 25.0`, `PLAN_STATUSES_FOR_RESEARCH`, and the dataclasses `ResearchTask`, `ResearchTasksDoc`, `ResearchPlan` and `Readiness`. It holds three pure seams:
(1) `parse_research_tasks_text(text) -> ResearchTasksDoc` parses the format in design.md "research-tasks.md": the header lines `**Spend cap:**` and `**Run call cap:**` (the run call cap defaults to the sum of the task caps), `### R<n>: title` blocks, and the fields Status, Informs, Dependencies, Depth, Cap, Scope and Question. Parse Dependencies with the same item rules as `spec_parser._ref_items` but keep the `R` prefix. Apply the default caps and set `cap_defaulted` and `spend_cap_defaulted` when a default was used. Collect `problems` for duplicate or bad ids, a missing Informs, and a bad cap or depth; problems fail closed.
(2) `research_readiness(plan_text: Optional[str]) -> Readiness`. It reads `## Research` in the grammar of design.md "PLAN.md `## Research`" (`**Spend cap:**`, then `### Q<n>: title` blocks with Informs, Depth, Cap, Scope, Question and optional Dependencies); missing caps or depth are defaults, not problems, and any other `### ` heading in the section is a problem. With no PLAN.md the reason is "no PLAN.md for spec <f>". When the Status is not `Research planned` or `Decided`, the reason is "Status is <s>; research needs Research planned or Decided". When there is no `## Research` section or it holds no question, the reason is "PLAN.md has no ## Research section". A question with no Informs adds the problem "question N names no decision it informs".
(3) `plan_research(doc, answered: Set[str], exclude: Set[str]) -> ResearchPlan` computes order, deps, chain lengths, answered, remaining, cycles, unknown deps, and the ready set ordered by longest remaining chain, then task number. `ready` is empty when there are cycles, unknown deps or problems.
Also add `decision_ids(plan_text) -> FrozenSet[str]`: the `### D<n>` headings under Decisions plus the `D<n>` tokens in `## Research`. The gate uses it.
In `src/claude_kiro/paths.py` add `RESEARCH_WORKFLOW = ".claude/workflows/spec-research.js"`, `RESEARCH_TASKS = "research-tasks.md"`, `RESEARCH_DIR = "research"`, `RESEARCH_DOC = "RESEARCH.md"` and `RESEARCH_STATE_DIR = ".ck/research"`.
Harness Contract: owns the test plan's `research_plan.plan`, `parse_research_tasks` and `DEFAULT_CAPS` (design names `research_tasks.plan_research`, `parse_research_tasks_text`, `DEFAULT_CAPS`, `DEFAULT_SPEND_CAP_USD`).
**Files:**
- `src/claude_kiro/research_tasks.py` - new: parser, defaults, readiness, planner, decision ids
- `src/claude_kiro/paths.py` - research path constants
**Verify:** `uv run pytest -q tests/test_research_plan_properties.py`
**Verified by:** Task 5

**Acceptance:**
- [x] A task with no `**Cap:**` gets `DEFAULT_CAPS[depth]` and `cap_defaulted=True`; a missing spend cap becomes 25.0 with `spend_cap_defaulted=True`; a missing run call cap becomes the sum of the task caps
- [x] `plan_research` orders ready tasks by longest dependency chain, then by task number, and returns cycles and unknown deps with an empty ready set
- [x] `research_readiness` refuses a missing PLAN.md, any other Status, a missing `## Research`, and a question with no Informs, each with the reason text from design.md Error Handling (checked through `ck principles check --research` at Task 15)
- [x] The `## Research` example in design.md passes `research_readiness`; a section whose only content is bullets or a table holds no question and is refused (checked through the plan skill's example by TC-1 at Task 49)
- [x] The same input always gives identical output (no clock, no randomness, sorted where order is not semantic)

**Dependencies:** Task 5 (its tests are the oracle)
**Complexity:** Medium
**Risk:** safety (defines the default per-task, run-call and spend caps that bound research spend)

---

### Task 7: Property-test the hook's cap, run-cap and attribution decisions
**Status:** Done
**Track:** test
**Requirements:** 5.4, 6.3, 6.4, 6.5, 7.1, 7.2, 7.3
**Description:** Table test TC-101 and properties P-18 (host TC-50), P-19 (host TC-58), P-21 (host TC-51). P-18: for sequences of 0-60
attributed calls over 1-4 tasks (caps 0-20, mixed WebSearch/WebFetch, researcher/verifier roles, verifier fetches
only cited URLs) with a non-binding run cap, allowed per task equals min(requests, cap), blocked calls do not consume
cap, and every call up to the cap is allowed (folding `decide_call` over `CallCounts`). P-19: for interleavings of
attributed and unattributed calls with run caps 0-30, total allowed never exceeds the run cap and a call is denied as
soon as allowing it would exceed it. P-21: `attribute_agent` over bind events from 0, 1 or ≥2 distinct tasks
(including a ticket of another active spec) returns that task only for exactly one, else unattributed. Pure settings,
200 examples. P-20 (no-run pass-through through the real hook) lives in Task 24. Module `PROPERTIES` map. TC-101
(`test_tc101_normalize_url_table`) checks `normalize_url` against a hand-written table exported as `URL_PAIRS` (pairs
with the expected equality). Equal: scheme case, host case, `:443` on https, `:80` on http, fragment, `https://h` vs
`https://h/`. Not equal: added query, changed query value (`?page=2` vs `?page=3`), path case, trailing slash on a
non-empty path, http vs https, a non-default port, another path.
**Files:**
- `tests/test_research_hook_properties.py` - new: TC-101, P-18, P-19, P-21
**Verify:** `uv run pytest -q tests/test_research_hook_properties.py`
**Properties:** P-18, P-19, P-21
**Verifies:** Task 8 (decide_call, attribute_agent, CallCounts, normalize_url)

**Acceptance:**
- [x] Generators cover the caps, tools, roles, ticket sets and negatives in the rows
- [x] Deterministic settings; properties call `decide_call`/`attribute_agent`
- [x] TC-101's expected values are written by hand from the design rule, so a query-dropping or path-lowercasing `normalize_url` fails
- [x] Fails before the implementation on the missing `claude_kiro.research_ledger` module

**Dependencies:** Task 1 (ticket binding and bind-event shapes)
**Complexity:** High
**Risk:** safety (oracle for the hard call caps that bound research web-tool and model spend)

---

### Task 8: Implement the research hook ledger core (activation, tickets, binding, attribution, caps, write scope)
**Status:** Done
**Track:** impl
**Requirements:** 4.3, 4.9, 5.4, 5.16, 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 6.9, 7.1, 7.2, 7.3, NFR-1, NFR-3
**Description:** Create `src/claude_kiro/research_ledger.py`. Use the stdlib only and import nothing from `claude_kiro` beyond stdlib-only modules, so the hook path imports fast. Define the types in design.md "Hook ledger" and "Active-run marker": `LedgerEvent` (`ck-research-ledger/1`), `ActiveRun` (`ck-research-active/1`), `Binding`, `Attribution`, `CallAttempt`, `CallCounts`, `RunCaps`, `CallDecision`, `WriteDecision`, and `MARKER_TTL_S = 86400`.
Pure seams (no I/O):
- `normalize_url`: lowercase scheme and host, drop the fragment and the default port, no trailing `/` on an empty path.
- `is_success`: true only for an int code 200-299.
- `attribute_agent`: exactly one bound task -> attributed. No ticket read, binds to two different tasks, or no agent id -> unattributed with the reason.
- `decide_bind`: whether a Read path is one of this run's tickets.
- `decide_call`: deny at the task cap (`count < cap` before the call, so calls at or under the cap pass). Deny at the run call cap, counting attributed plus unattributed calls. The verifier may not WebSearch and may WebFetch only a URL whose normalized form is in its task's cited URLs. Deny texts come from design.md Error Handling 7.1 and 7.2.
- `proven_urls(events, task)`: the normalized URLs of `result` events that count as proof for the task, per design.md Rule details "Fetched": success code, the task itself, an earlier `bind` of that agent to the task, and between them a `call` with the same `toolUseId`, `agentId`, `task` and URL (5.16). An optional `role="verifier"` keeps only fetches by agents bound to the task as verifier and never as researcher (5.17).
- `decide_write(attribution, target, run)`: for every caller, deny a target in the run's ledger directory or under `.ck/research/` of its checkout (6.9). Beyond that, a bound researcher may Write only `research/R<n>.md` of its own task, a bound verifier may only Edit that file, and unbound callers are allowed.
- `marker_is_live`.
- `counts_from_events`: allowed `call` events per task, plus the total.
I/O helpers:
- `checkout_root(path)`: the nearest ancestor holding a `.git` directory or file, else the path itself. No git process. Every path below resolves from it, never from `main_root` (design.md "Which checkout a run lives in").
- `activate(root, spec, run, spec_dir, tasks, run_call_cap) -> ActiveRun`. It writes `.ck/research/active/<spec>.json`, one ticket per (task, role) under `.ck/research/<spec>/<run>/tickets/R<n>.<role>.md` (body: run key, task id, role, cap, question, Informs, plus the verifier fetch-only rule), and an empty `specs/<f>/research/ledger/<run>.jsonl`. It refuses when a live marker for the spec already exists.
- `deactivate(root, spec, run)` removes the marker only when the marker's run matches.
- `live_markers(root)` reads every live marker.
- `read_ledger(path) -> (events, error)`. A malformed or unreadable line, or a `seq` that does not start at 1 and rise by exactly 1, is an error naming the line number. A missing file is an empty ledger.
- `locked_append(path, build_event)`: read, count and append one line under `fcntl.flock`, with `seq` one more than the last line's (1 in an empty file), since `read_ledger` rejects a gap.
- `cited_urls_for(spec_dir, task)`: a lightweight read of the Sources block of `research/R<n>.md`, giving the verifier's fetch scope.
Harness Contract: owns `research_ledger.decide_call`, the test plan's `fetch_ok` (design `is_success`), `normalize_url`, and the attribution mechanism that replaces `attribution_overlay` (ticket binding via `activate`, `decide_bind`, `attribute_agent`).
The I/O helpers' criteria (activation refusal, separate markers, TTL, concurrent append) are verified through the hook at Task 28 and through `ck progress begin` at Task 21.
**Files:**
- `src/claude_kiro/research_ledger.py` - new: pure seams plus marker, ticket and ledger I/O
**Verify:** `uv run pytest -q tests/test_research_hook_properties.py`
**Verified by:** Task 7

**Acceptance:**
- [x] `decide_call` allows a task's calls while count < cap, denies the next one with "research task R<n> reached its cap of <cap> calls", and denies any call once the run total (unattributed included) reaches the run call cap
- [x] `decide_call` denies every verifier WebSearch, and any verifier WebFetch of a URL not cited in its task's Sources
- [x] `attribute_agent` returns unattributed for an agent with no bind, for one bound to two tasks, and for a missing agent id
- [x] `normalize_url` matches every row of TC-101's table
- [x] `proven_urls` ignores a `result` with no earlier bind and matching call (verified through the gate at Tasks 10 and 41)
- [x] `checkout_root` returns the linked worktree, not the main checkout (verified through the hook by TC-100 at Task 28)
- [x] `is_success` is false for None, strings, floats, 3xx, 4xx and 5xx
- [x] `activate` refuses a second live run for the same spec; runs for different specs get separate markers and ledgers; a marker older than 24 h is ignored
- [x] `locked_append` keeps `seq` rising by exactly 1 when several processes append at once

**Dependencies:** Task 53 (confirms that a ticket Read binds an agent's later calls), Task 7 (its tests are the oracle)
**Complexity:** High
**Risk:** safety (hard call caps are the guard that keeps research runs from running up web-tool and model spend)

---

### Task 9: Property-test the evidence gate seam
**Status:** Done
**Track:** test
**Requirements:** 4.3, 4.5, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 5.10, 5.15, 5.16, 5.17, 6.2, 6.4, NFR-1
**Description:** Properties P-11 (host TC-39), P-12 (host TC-49), P-13 (host TC-30), P-14 (host TC-29), P-15 (host
TC-41), P-17 (host TC-24). P-11: for generated findings (0-12 claims, each field independently present/absent/wrong)
and hook event lists, `evaluate_task(...).ok` iff every non-unverified claim has a source, that source
`fetch == "fetched"`, a 2xx `result` event for the same URL attributed to this task and backed by a `bind` and a
`call` (5.16), a verdict on one of its own sources and that source's URL (4.3, 5.15), a proven fetch of that URL by the
task's verifier (5.17; roles: researcher only, verifier only, both agents, one agent bound as both), and every matching
verdict `supported`, while mismatched verdicts of any form change nothing (5.15),
plus valid informs; URL surface forms exact, trailing slash, http vs https, host case, added query, fragment, another
claim's URL, with expected equality from TC-101's hand-written table (the same pairs as `URL_PAIRS` in
`tests/test_research_hook_properties.py`), never from `normalize_url`; ledger records full bind-call-result, no bind, no
call, call of another agent; verdict source/URL the claim's, another claim's source, the right source with another URL,
missing; verdict forms `supported`, `Supported`, `SUPPORTED `, `refuted`, `unreachable`, `partially supported`, `""`, null (only exact
`supported` proves). P-12: adding any fetch that is not (int 2xx and attributed to this task) never turns failing into
passing (codes 100, 199, 200, 204, 299, 300, 301, 304, 399, 404, 500, 0, -1, "200", 200.0, True, None, missing;
attribution this task, other task, same id of another spec's run, None, ambiguous). P-13: marking any subset of a
passing finding's claims unverified (removing source/verdict) keeps it passing and raises the unverified count by the
subset size. P-14: flipping one non-unverified claim's verdict to refuted/unreachable, or pointing its only verdict at another claim's source, turns pass into fail;
mutations
never move fail to pass except by adding the missing proof, or by marking the unproven claims `unverified` or dropping
them (4.5, 5.7). P-15: informs passes only for ids in PLAN.md Decisions or
`## Research`; negatives `D0`, `D{max+1}`, `d1`, `D1.1`, another spec's decision ids, any `Q<n>` id, `Task 1`,
`1.1`, empty, missing line. P-17: `parse_finding(write_finding(model))` equals the model, including unicode, pipes,
backticks, colons, newlines in claim text and URLs with queries. All pure, 200 examples. P-16 and P-24 (real CLI)
live in Task 34. Module-level `PROPERTIES` map naming one test per P-id.
**Files:**
- `tests/test_research_gate_properties.py` - new: P-11, P-12, P-13, P-14, P-15, P-17
**Verify:** `uv run pytest -q tests/test_research_gate_properties.py`
**Properties:** P-11, P-12, P-13, P-14, P-15, P-17
**Verifies:** Task 10 (evaluate_task, parse_finding)

**Acceptance:**
- [x] Generators cover every surface form and negative listed in the rows
- [x] Deterministic Hypothesis settings (pure, 200 examples)
- [x] Properties call `evaluate_task`/`parse_finding`; no expected value is computed with `normalize_url` or `proven_urls`
- [x] Fails before the implementation on the missing `claude_kiro.research_gate` module

**Dependencies:** Task 1 (factory `write_finding`)
**Complexity:** High
**Risk:** normal

---

### Task 10: Implement the evidence gate module
**Status:** Done
**Track:** impl
**Requirements:** 4.3, 4.4, 4.5, 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 5.9, 5.10, 5.12, 5.15, 5.16, 5.17, 8.2, 8.3, 8.4, 8.6, NFR-1, NFR-2
**Description:** Create `src/claude_kiro/research_gate.py`.
- `parse_finding(text) -> Finding` parses the `research/R<n>.md` format in design.md: the header with `**Informs:**` and `**Task:**`, and the fenced JSON blocks `ck-research-claims/1`, `ck-research-sources/1` and `ck-research-verdicts/1`, using the `Claim`, `Source`, `Verdict` and `Finding` dataclasses. A malformed block raises `FindingError(block=...)`.
- `evaluate_task(task, finding_text, hook_events, hook_error, decision_ids) -> TaskEvaluation` emits the named checks in a fixed order: `finding-present`, `inputs-readable`, `claims-sourced`, `sources-in-agent-ledger`, `sources-fetched`, `claims-have-verdict`, `verdicts-support`, `informs-decision`, each prefixed by the task id. When `finding-present` or `inputs-readable` fails, the later checks are emitted as failed with "not checked: <reason>". Apply the rule details from design.md exactly. `unverified` claims skip the source and verdict checks and are counted. `sources-fetched` accepts only URLs in `research_ledger.proven_urls(events, task)`, evaluated per ledger file. `claims-have-verdict` counts only a verdict whose `source` is one of the claim's sources and whose URL is that source's (5.15), and a `supported` one only when that URL is in `proven_urls(events, task, role="verifier")` (5.17); `verdicts-support` looks only at matching verdicts (5.6, 5.15).
- `check_synthesis(research_md, findings, answered, all_tasks) -> List[Check]` emits `synthesis-cites`, `synthesis-no-upgrade` and `synthesis-unknowns-listed` by the line rules in design.md "RESEARCH.md" (every non-empty line under `## Findings by theme` is a `### ` heading or a one-line cited bullet).
- `answered_tasks(root, spec_dir, doc, plan_text) -> Set[str]` is the shared "answered = evaluate_task ok" helper that `ck plan --research` and `ck progress begin --kind research` use.
- `run_research_gate(root, spec_dir, doc, task_ids, synthesis: bool) -> gate.GateResult` reads the findings, the ledger files under `research/ledger/` (each event tagged with its run) and PLAN.md decision ids. It returns the `ck-gate/1` envelope with `tasks`, `failures: []`, `attribute: false`, `durationS: 0.0`, and `summary` extended with `claims`, `supported` and `unverified`.
The module must not import or call `gate.run_gate`, read `tasks.md`, or read Verify lines.
Harness Contract: owns the test plan's `research_gate.evaluate`, `CHECKS`, `load_finding` and `ResearchInputError` (design names `evaluate_task`, the fixed check-name order, `parse_finding`, `FindingError`).
`check_synthesis`, `answered_tasks` and `run_research_gate` are verified through `ck gate --research` at Task 41 and `ck plan --research` at Task 35.
**Files:**
- `src/claude_kiro/research_gate.py` - new: finding parser, per-task evaluation, synthesis check, answered helper, gate runner
**Verify:** `uv run pytest -q tests/test_research_gate_properties.py`
**Verified by:** Task 9

**Acceptance:**
- [x] Each of rules 5.2-5.9 fails exactly its named check, and the detail names the offending claim ids, claim-source pairs, URLs or decision ids
- [x] A non-`unverified` claim whose URL was fetched only by an unattributed agent, or only with a non-2xx code, fails `sources-fetched` whatever the agent ledger says
- [x] A supported verdict that records another claim's source or URL does not satisfy `claims-have-verdict`, nor does one whose URL only the researcher fetched (5.17); a mismatched `refuted` fails nothing; and a 2xx `result` line with no earlier bind and call does not satisfy `sources-fetched`
- [x] A finding whose claims are all `unverified` passes every source and verdict check, and the counts show them
- [x] A malformed claims, sources or verdicts block, an unreadable file, or a bad ledger line fails `inputs-readable` naming the file and block (or the line number), and the later checks show "not checked"
- [x] Repeated runs on the same inputs give byte-identical JSON

**Dependencies:** Task 6 (uses ResearchTask, ResearchTasksDoc, decision_ids), Task 8 (uses proven_urls, normalize_url, read_ledger), Task 9 (its tests are the oracle)
**Complexity:** High
**Risk:** normal

---

### Task 11: Property-test the research workflow decisions (slots, failure, rerun, spend)
**Status:** Done
**Track:** test
**Requirements:** 2.7, 2.8, 3.1, 3.3, 7.4, 7.5, 7.6, NFR-5
**Description:** Seeded table-driven properties over `tests/js/research_gen.mjs` (mulberry32 seed 42, 200 cases plus
each row's enumerated edges), in JS, on the decisions block only (loaded through
`tests/js/load_research_decisions.mjs`), so they run as soon as the block exists. Where a property speaks of a run,
fold a simulated wake loop over `readyResearch`, `taskOutcome`, `readSpend` and `mayLaunch`; the full-workflow halves are TC-14,
TC-16, TC-10, TC-60/TC-61 and TC-62 in Task 42. P-2 (host TC-14): for DAGs and slots 1-8, the first launches are the
first min(k, |ready|) of `readyResearch`'s order. P-3 (host TC-16): for any failed set F, slots 1-4 and random
completion order, no task with a transitive ancestor in F is ever returned ready and every other unanswered task is
by the end of the fold. P-7 (host TC-10): for answered A and rerun X (including unknown ids, which are rejected), the
tasks made ready = all − A when X is empty and exactly X when it is not (2.8), in both cases minus tasks with a failed
or unanswered dependency; no other task is ever ready (fold `readyResearch` with the unnamed tasks in `exclude`). P-8 (host TC-60):
`mayLaunch({spend: {ok: true, usd}, capUsd})` launches iff `usd < capUsd` over 0, c−0.01, c, c+0.01, large and caps
0.5-50; in a folded run, once a spend check returns ≥ cap no later launch is allowed. P-9 (host TC-62): for every spend
answer outside "exit 0 and finite non-negative number `priced_usd`" (exit 1/2/−1; json null, {}, {priced_usd: null},
{priced_usd: null, transcripts: 2}, {priced_usd: "1.2"}, {priced_usd: "$1.20"}, `priced_usd` NaN, −1, Infinity or true,
{usd: 1.2} with no `priced_usd`; thrown), `mayLaunch({spend: readSpend(answer), capUsd})` -> not launched, reason `spend unknown`. P-25 (prompt lists every
claim) lives in Task 43. Export `export const PROPERTIES = { 'P-2': 'tc14_p2 ...', ... }` naming each test.
**Files:**
- `tests/js/spec_research_props.test.mjs` - new: P-2, P-3, P-7, P-8, P-9
**Verify:** `node tests/js/spec_research_props.test.mjs` `uv run pytest -q tests/test_workflow_scripts.py -k spec_research_props`
**Properties:** P-2, P-3, P-7, P-8, P-9
**Verifies:** Task 13 (readyResearch, readSpend, mayLaunch, taskOutcome)

**Acceptance:**
- [x] Generators cover every surface form and negative in the rows
- [x] Deterministic (seed 42, no Math.random, no new dependency)
- [x] Calls the decisions block seams, not the workflow body
- [x] Fails before the implementation on the missing spec-research.js decisions

**Dependencies:** Task 2 (generators, decisions loader)
**Complexity:** High
**Risk:** safety (oracle for the spend-cap launch decision)

---

### Task 12: Red-team Story 8's no-upgrade and failed-task rules in synthesis
**Status:** Done
**Track:** test
**Requirements:** 8.2, 8.3
**Description:** Try to break each SHALL NOT clause of Story 8 with adversarial inputs: unusual surface forms,
near-miss values from the real data, the system's own outputs fed back as inputs, boundary and encoding tricks. Every
way you find to break it becomes a test. Clauses: synthesis SHALL NOT upgrade any claim's status (8.2); content from a
failed task's finding SHALL NOT be used as confirmed (8.3). Checked through `ck gate --research --synthesis` on
crafted RESEARCH.md files (Python) and `synthesisInputs` in the decisions block (JS): an unverified claim cited with
`Unverified`, `UNVERIFIED`, `un-verified`, `(not verified)`, or with `unverified` only inside a URL or on the next
line; a failed task's claim cited as `[R2.C1]`, `[r2.c1]`, `[R2.C01]`, `[ R2.C1 ]`, or quoted without a citation; a
failed task's claim placed under `### Still unknown` as a theme heading inside Findings; a citation to a claim id that
does not exist; RESEARCH.md copied verbatim from a failed task's finding text; a heading `## Still Unknown` with
different case; the synthesis inputs receiving a failed task in `answered` and in `failed` at once. Tests named
`test_tc65_redteam_<slug>`, `test_tc66_redteam_<slug>` (Python) and `tc65_redteam ...` (JS).
**Files:**
- `tests/test_research_redteam_story8.py` - adversarial 8.2, 8.3 cases through `ck gate --research --synthesis`
- `tests/js/spec_research_redteam_story8.test.mjs` - adversarial `synthesisInputs` cases
**Verify:** `uv run pytest -q tests/test_research_redteam_story8.py` `node tests/js/spec_research_redteam_story8.test.mjs`
**Verifies:** Task 13 (JS synthesisInputs cases), Task 41 (Python ck gate --research --synthesis cases)

**Acceptance:**
- [x] Written from requirements only; real `ck gate --research --synthesis` on real files, decisions block for JS
- [x] Each found break is a separate named test
- [x] Fails before the implementation because `--research`/`--synthesis` and the workflow do not exist

**Dependencies:** Task 1 (factory), Task 2 (decisions loader)
**Complexity:** Medium
**Risk:** safety (verifies the decisions block that gates launches on the spend cap)

---

### Task 13: Write the research workflow's pure decisions block
**Status:** Done
**Track:** impl
**Requirements:** 3.1, 3.2, 3.3, 5.14, 7.4, 7.6, 7.7, 8.3, 2.10, 3.8, 7.5, NFR-2, NFR-5
**Description:** Create `plugin/workflows/spec-research.js` with `export const meta` exactly as in design.md (name `spec-research`, phases Plan, Research, Synthesis). Add a decisions block delimited by `// --- decisions (pure; loaded by tests) ---` and `// --- end decisions ---` (design.md D2, the markers `tests/js/load_research_decisions.mjs` looks for), with these functions:
- `chainLengths` and `readyTasks`, copied from `plugin/workflows/spec-implement.js` (around 738 and 792) with the helpers they use, `decisionIds` and `hasKey` (703-704). One change: the tie-break number parser in `readyTasks` (line 807) accepts an `R` prefix (`/^R?([0-9]+)$/`), because the original scores every `R<n>` as 0 and would fall back to file order, unlike `plan_research`.
- `readyResearch({ order, deps, answered, exclude, failed })`: no task whose dependency chain contains a failed task is ever ready.
- `researchCycles(deps) -> { cycles, unknown }`.
- `readSpend({ exitCode, json })`: `{ ok: true, usd }` only for exit 0 and a finite, non-negative number in `json.priced_usd`; anything else, including `priced_usd: null` or only a `usd` field, is `{ ok: false, error }`.
- `mayLaunch({ spend, capUsd })`: launch only when `spend.ok` and `usd < capUsd`; otherwise return a reason "spend cap reached" or "spend unknown: <error>".
- `taskOutcome({ researcher, verifier, gate })`: answered only when the gate call returned exit 0 with `ok: true` for that task; anything else is failed, with a reason drawn from gate, agent-error or cap.
- `synthesisInputs({ tasks, answered, failed, notStarted })`.
- `runSummary({...})`: answered, failed, notStarted with reasons, unverifiedHeavy (answered tasks with at least half their claims unverified), stoppedAtCap, ledgerErrors.
Align the function names with the test plan's harness contract (`spendDecision` may be `readSpend` followed by `mayLaunch`) so the loader finds them. No `Date`, no `Math.random`, no imports.
Harness Contract: owns the workflow `meta` and the pure block's `readyResearch`, `researchCycles` and `spendDecision` (design `readSpend` and `mayLaunch`).
**Files:**
- `plugin/workflows/spec-research.js` - new: meta and the pure decisions block
**Verify:** `node tests/js/spec_research_props.test.mjs` `node tests/js/spec_research_redteam_story8.test.mjs`
**Verified by:** Task 11, Task 12

**Acceptance:**
- [x] `readyResearch` returns the same order as `ck plan --research` `ready` for the same graph (longest chain, then number), and never returns a dependent of a failed task (parity checked by TC-92 at Task 35)
- [x] `mayLaunch` refuses when spend is unknown or at or over the cap, giving the reason
- [x] `taskOutcome` returns answered only on a passing gate result, never on verifier output alone
- [x] Failed and unstarted tasks appear in `synthesisInputs.unknown` and never in `findings`
- [x] The block loads under the throwing `Date`/`Math.random` globals

**Dependencies:** Task 11 (its tests are the oracle), Task 12 (its tests are the oracle)
**Complexity:** Medium
**Risk:** safety (decides whether the run spend cap allows another task to start)

---

### Task 14: Test `ck principles check` on a `Research planned` plan
**Status:** Done
**Track:** test
**Requirements:** 1.2, 1.3
**Description:** Implement TC-3 and TC-4 in `tests/test_principles.py`. TC-3: PLAN.md with `**Status:** Research
planned` and a `## Principles` bullet: `ck principles check demo --json` gives `{"ok": true, "reason": "ok"}`, exit
0, identical to the same plan with Status `Decided`. TC-4: Status `Research planned` with an empty `## Principles`:
exit 1, `ok: false`, same as for Decided. Add a `--research` variant: `ck principles check demo --research --json`
passes on a plan with `## Research` whose questions all name Informs, and fails (exit 1, `problems` naming the
question) when one does not.
**Files:**
- `tests/test_principles.py` - add TC-3, TC-4 (and the `--research` variant under TC-3/TC-4 names)
**Verify:** `uv run pytest -q tests/test_principles.py`
**Verifies:** Task 15 (ck principles check --research)

**Acceptance:**
- [x] Real `ck principles check` subprocess on a real git repo
- [x] The `--research` variant fails before the implementation on the unknown option
- [x] Existing principles tests unchanged

**Dependencies:** Task 1 (research_project factory)
**Complexity:** Low
**Risk:** normal

---

### Task 15: Add `--research` readiness to `ck principles check`
**Status:** Done
**Track:** impl
**Requirements:** 1.2, 1.3, 1.7, 2.4, 2.5
**Description:** In `src/claude_kiro/cli/arbiter.py` (`check`, line 94), add a `--research` flag. With it, on top of the existing `plan_may_be_decided` result, run `research_tasks.research_readiness(plan_text)` and report `{ok, reason, status, problems}` (JSON with `--json`, otherwise text). Exit 1 when not ok. Give a missing PLAN.md the reason "no PLAN.md for spec <f>". Without `--research`, leave the output and exit code byte-identical. Add a docstring line recording that `plan_may_be_decided` ignores Status, so a `Research planned` plan with a `## Principles` bullet passes plain `ck principles check`.
**Files:**
- `src/claude_kiro/cli/arbiter.py` - `principles check --research`
**Verify:** `uv run pytest -q tests/test_principles.py`
**Verified by:** Task 14

**Acceptance:**
- [x] `ck principles check <f> --json` on a `Research planned` plan with a Principles bullet reports ok and exits 0, the same as for a plan headed for Decided
- [x] `ck principles check <f> --research --json` exits 1 with the reasons from design.md Error Handling 1.7, 2.4 and 2.5, and exits 0 for a ready plan
- [x] Output without `--research` is unchanged

**Dependencies:** Task 6 (calls research_readiness), Task 14 (its tests are the oracle)
**Complexity:** Low
**Risk:** normal

---

### Task 16: Test research runs in ck reporting (progress, eta, stats, cost, share, graph, labels)
**Status:** Done
**Track:** test
**Requirements:** 2.9, 7.4, 7.6, 9.2, 9.3, 9.4, 9.5, 9.6, 9.7, 9.8, 9.9
**Description:** Implement TC-12 (CLI part), TC-69, TC-70, TC-71, TC-72, TC-73, TC-74, TC-75, TC-93 and TC-102. TC-12: `ck
stats begin --kind research --spec demo --json` exit 0 and the started record reads back with kind `research`.
TC-69: `ck progress begin demo --kind research --json` exit 0 with a run key; `ck eta demo --kind research --json`
exit 0; `--kind implement` and `--kind create` outputs unchanged against a fixed clock. TC-70: with implement+create
history installed and no research history, `ck eta --kind research` gives no estimate (finish null, confidence
`none`); after collecting research runs only, an estimate appears and stays when implement history is removed.
TC-71: fake Claude home with one finished `research_run` and one foreign run: `ck stats collect --all` stores the
research run (record `workflow: "spec-research"`, listed as kind `research`) with roles researcher, verifier, synthesis; the
foreign run still dropped. TC-72: `ck stats show --kind research --json` lists only the research run; `--kind
spec-implement` unchanged. TC-73: research run transcripts with usage lines for researcher and verifier agents:
`ck cost --run <research run key> --json` includes both in `priced_usd` (via the ledger's first `bind` event -> workflow
run), and its key set equals `tests/fixtures/cost/ck-cost-run.json` plus `researchRun`; the
ledger is written with the factory's `write_ledger` (no hook or run activation), so this case runs as soon as the
cost lookup lands. TC-74: a stored research record with secret-looking strings in labels, prompts, URLs and paths:
share/export keys are the allowlisted set used for create runs and none of the strings appear. TC-75: `ck graph demo
--json` equal with and without research-tasks.md and research/. TC-93: every label in the stub's `RESEARCH_LABELS`
corpus (`tests/js/fake_research.mjs`, read through a node subprocess) maps through
`roles.match_label(label, "spec-research")` to researcher, verifier, synthesis or a thin-ck role, none `other`.
TC-102 (no-Workflow path): a ledger binds two agents whose transcripts sit at
`projects/<p>/<session>/subagents/agent-<id>.jsonl`, beside a main-session transcript with its own usage: `priced_usd`
is the sum of those two agents only; with one of the two transcripts removed the command exits 1.
**Files:**
- `tests/test_research_reporting.py` - new: TC-12 (CLI), TC-69, TC-70, TC-71, TC-72, TC-73, TC-74, TC-75, TC-93, TC-102
**Verify:** `uv run pytest -q tests/test_research_reporting.py`
**Verifies:** Task 19 (TC-12, TC-71, TC-72, TC-74, TC-93), Task 20 (TC-73, TC-102), Task 21 (TC-69, TC-70), Task 35 (TC-75)

**Acceptance:**
- [x] Real `ck progress|eta|stats|cost|graph` subprocesses and a fake Claude home on disk (`FakeClaudeHome`); analytics code not mocked
- [x] Existing implement/create outputs are compared byte for byte under a fixed clock
- [x] Tests fail before the implementation on the rejected `--kind research` choice or the dropped `spec-research` run

**Dependencies:** Task 1 (`FakeSession.research_run`, factory, `write_ledger`), Task 2 (TC-93 reads the stub's label corpus, TC-73 its captured cost answer)
**Complexity:** High
**Risk:** safety (verifies the `ck cost` spend figure that feeds the run spend cap)

---

### Task 17: Property-test redaction of research runs in shared and exported analytics
**Status:** Done
**Track:** test
**Requirements:** 9.8
**Description:** Property P-23 (host TC-74). For research records with arbitrary Hypothesis text (URLs, emails,
paths, spec names) in labels, prompts, results and URLs, written through `FakeSession.research_run` into a fake Claude
home and collected with the real `ck stats collect`, share/export output keys are a subset of the create/implement
allowlist and contain none of the generated texts. CLI settings (25 examples, `fresh_env()` inside the body). Module
map `PROPERTIES = {"P-23": "test_tc74_p23_share_no_leak"}`.
**Files:**
- `tests/test_research_reporting_properties.py` - new: P-23
**Verify:** `uv run pytest -q tests/test_research_reporting_properties.py`
**Properties:** P-23
**Verifies:** Task 19 (analytics allowlists and share redaction)

**Acceptance:**
- [x] Generators cover URLs, emails, paths and unicode in every free-text field
- [x] Deterministic settings; real `ck stats` subprocesses and on-disk fake home
- [x] Fails before the implementation because `spec-research` runs are dropped

**Dependencies:** Task 1 (`FakeSession.research_run`)
**Complexity:** Medium
**Risk:** normal

---

### Task 18: Add the research ETA history and estimator
**Status:** Done
**Track:** impl
**Requirements:** 9.3, NFR-4
**Description:** Foundation task. In `src/claude_kiro/eta/history.py`, add `RESEARCH_PHASES = ("Plan", "Research", "Synthesis")`, an `N_RESEARCH` history cap, and the pure seam `research_history(records) -> List[Mapping]`, which keeps only `spec-research` records. In `src/claude_kiro/eta/service.py`, support kind `research` in `estimate` and `launch_estimate`: use only `research_history`, and return confidence `none` with no estimate when that history is empty, never falling back to implement or create history. Implement and create estimates must not change.
Its criteria are reachable only through `ck eta --kind research`, so they are verified at Task 21 by TC-69 and TC-70 (Task 16); its own Verify is a smoke import.
**Files:**
- `src/claude_kiro/eta/history.py` - `RESEARCH_PHASES`, `N_RESEARCH`, `research_history`
- `src/claude_kiro/eta/service.py` - research kind in `estimate` and `launch_estimate`
**Verify:** `uv run python -c "from claude_kiro.eta.history import RESEARCH_PHASES, N_RESEARCH, research_history; from claude_kiro.eta import service"`
**Verified by:** None

**Acceptance:**
- [x] With only implement and create history, a research estimate has confidence `none` and no ETA
- [x] With research history, the estimate uses research records only
- [x] Implement and create estimates are byte-identical to before

**Dependencies:** None
**Complexity:** Medium
**Risk:** normal

---

### Task 19: Keep research runs in analytics, stats and sharing
**Status:** Done
**Track:** impl
**Requirements:** 9.4, 9.5, 9.6, 9.8, 2.9
**Description:**
- `src/claude_kiro/analytics/runfile.py`: add `"spec-research"` to `ALLOWLISTED_WORKFLOWS` (line 9) and `spec-research.js` to the scriptPath basename list (line 198).
- `analytics/collect.py` `_kind_of` (lines 206-211): `"spec-research"` -> `"spec-research"`, the record's `workflow` value (shown and filtered as kind `research`).
- `analytics/roles.py`: add `"researcher"`, `"verifier"` and `"synthesis"` to `ROLES`. `match_label` dispatches `spec-research` to a new `_research(label)` grammar: `research R<n>` -> researcher, `verify R<n>` -> verifier, `synthesis` -> synthesis, and `plan research`, `spend R<n>`, `gate R<n>`, `gate synthesis` and `progress <event>` -> the orchestrator/runner roles the create grammar uses for thin ck steps. Add `spec:researcher`, `spec:verifier`, `ck-researcher` and `ck-verifier` to `SPEC_AGENT_TYPES` and `_TYPE_ROLE`.
- `analytics/share.py`: `WORKFLOWS` += `"spec-research"`, `PHASES` += `"research"`, `"synthesis"`, `CONFIG_ROLES` += `"researcher"`, `"verifier"`, keeping the same allowlist and redaction path.
- `analytics/show.py`: the `--kind research` filter maps to records whose `workflow` is `spec-research`.
- `analytics/collect.py`: `_workflow_metrics` today writes a `phases` dict only for spec-create and spec-implement. For a `spec-research` record, store per-phase minutes as a title -> minutes dict (Plan, Research, Synthesis), computed the way `_create_metrics` computes `phases`. `eta.history.fit_research_model` reads durations only from `phases`, so without this TC-70 (Task 21) stays red and research ETAs stay at confidence `none`.
- `analytics/agentcollect.py`: `begin_run(kind="research")` writes a manifest with kind `research` and no `done` snapshot, as for create; map `research` to `workflow_name` `spec-research` where it is derived from the kind (lines 334 and 431), which today gives every non-implement kind `spec-create`.
- `cli/stats.py` `begin_cmd` (line 208): add `research` to the `--kind` choice.
Harness Contract: owns `analytics.roles.match_label(label, "spec-research")` and `ck stats begin|show --kind research`.
**Files:**
- `src/claude_kiro/analytics/runfile.py` - allowlist `spec-research`
- `src/claude_kiro/analytics/collect.py` - `_kind_of` research; `_workflow_metrics` phases for spec-research
- `src/claude_kiro/analytics/roles.py` - research roles, label grammar, agent types
- `src/claude_kiro/analytics/share.py` - workflow, phase and role allowlists
- `src/claude_kiro/analytics/show.py` - `--kind research` filter
- `src/claude_kiro/analytics/agentcollect.py` - `begin_run(kind="research")`
- `src/claude_kiro/cli/stats.py` - `stats begin --kind research`
**Verify:** `uv run pytest -q tests/test_research_reporting.py -k "tc12_ or tc71_ or tc72_ or tc74_ or tc93_"` `uv run pytest -q tests/test_research_reporting_properties.py`
**Verified by:** Task 16, Task 17

**Acceptance:**
- [x] A finished `spec-research` run file is collected with `workflow: "spec-research"` and listed by `--kind research` instead of being dropped
- [x] Its `research R1`, `verify R1` and `synthesis` agents get the researcher, verifier and synthesis roles
- [x] `ck stats begin --kind research --spec <f> --json` starts a research record, and `ck stats show --kind research` lists only research runs
- [x] A shared or exported research record carries only allowlisted fields (no URLs or queries)
- [x] A collected `spec-research` record has a `phases` dict (Plan, Research, Synthesis minutes), so `fit_research_model` can fit it
- [x] Implement and create stats output is unchanged

**Dependencies:** Task 16 (its tests are the oracle), Task 17 (its tests are the oracle)
**Complexity:** Medium
**Risk:** normal

---

### Task 20: Price research runs in `ck cost --run`
**Status:** Done
**Track:** impl
**Requirements:** 2.9, 9.7, 7.4, 7.6
**Description:**
- In `src/claude_kiro/bench.py`, add `find_research_run(home, ledger_events) -> Optional[ResearchRun]` (`session_id`, `wf_run_id` or None, `agent_ids`). From the first `bind` event's `sessionId` and `agentId`, it finds `projects/*/<session>/subagents/workflows/<wf>/agent-<agentId>.jsonl`, or else `projects/*/<session>/subagents/agent-<agentId>.jsonl` (Agent-tool subagents of the no-Workflow path, `wf_run_id` None). Give `session_spend` an `agent_ids` argument that prices exactly those agents' `subagents/agent-<id>.jsonl` files.
- In `src/claude_kiro/cli/bench.py` (`cost`), when `--run` is not a `wf_...` id, look for a research hook ledger for that run key (`research/ledger/<key>.jsonl` in any spec directory under `specs/` or `.claude/specs/` of `research_ledger.checkout_root(cwd)`, read with `research_ledger.read_ledger`).
  - When it exists, resolve the run with `find_research_run` and report `session_spend` for it (the workflow run, or every agent the ledger binds when there is no workflow run), adding `"researchRun": <key>`.
  - With no bound agent yet, report `priced_usd: 0.0` and `"basis": "no-agents-yet"`.
  - When the transcripts or the ledger cannot be read, or a bound agent's transcript is missing, exit 1 with a message; the workflow treats that as "spend unknown".
- Existing `wf_...` behavior is unchanged.
Harness Contract: owns `ck cost --run <id>` for a research run key.
**Files:**
- `src/claude_kiro/bench.py` - `find_research_run`
- `src/claude_kiro/cli/bench.py` - research run key resolution in `cost`
**Verify:** `uv run pytest -q tests/test_research_reporting.py -k "tc73_ or tc102_"`
**Verified by:** Task 16

**Acceptance:**
- [x] `ck cost --run <research key> --json` reports the priced spend of the research workflow run, researcher and verifier agents included, with `researchRun`
- [x] Before any agent binds it reports `priced_usd: 0.0` with `basis: "no-agents-yet"`
- [x] Unreadable transcripts -> exit 1 with a message
- [x] On the no-Workflow path it prices the bound Agent subagents only, never the main session's own usage
- [x] `ck cost --run wf_...` output is unchanged

**Dependencies:** Task 8 (reads the hook ledger through read_ledger), Task 16 (its tests are the oracle)
**Complexity:** Medium
**Risk:** safety (its spend figure is the input to the run spend cap that stops launches)

---

### Task 21: Add research runs to `ck progress` and `ck eta`, with hook-ledger activation
**Status:** Done
**Track:** impl
**Requirements:** 9.1, 9.2, 6.6, 6.8, 2.8
**Description:** In `src/claude_kiro/cli/eta.py`:
- Add `research` to the `--kind` choice of `progress begin` (line 269) and `eta` (line 170).
- For `progress begin --kind research`, take the open ids from the research tasks not yet answered (`research_tasks.parse_research_tasks_text`, `research_gate.answered_tasks`, `research_tasks.plan_research`); they drive only the progress start event and the ETA. Call `research_ledger.activate(root, ...)` with `root = research_ledger.checkout_root(cwd)` (the session's checkout, also where `research-tasks.md` is read; the progress event file stays under `_project_root()`), the run key, and the caps, questions, Informs and tickets of **every** task in `research-tasks.md`, answered ones included, plus the run call cap: a named re-run of an answered task (2.8) needs a ticket to bind (design.md, `cli/eta.py`). (As built, this every-task activation landed in the Task 46 commit; see Task 46's implementation notes. Task 60's TC-118 pins it.) Add `research: {active, marker, ledger, tickets}` to the JSON, or `research: {error}` when activation is refused (for example, a live marker already exists).
- `progress end` calls `research_ledger.deactivate(...)` with the same root rule for a research run. Accept the outcomes `completed`, `stopped-spend-cap` and `failed`.
- `progress event` accepts `task-start --task R<n>` and `task-end --task R<n> --outcome answered|failed|skipped [--reason]` for research runs, and the phase titles Plan, Research and Synthesis.
In `src/claude_kiro/progress.py`, have `fold` treat `runKind == "research"` task ids (`R<n>` strings) like implement task ids, so `ck progress` shows research tasks.
Harness Contract: owns run activation and deactivation (the test plan's `ck research begin|end`, folded into `ck progress begin|end --kind research` per design), `ck eta --kind research` and the research `ck progress event` forms. The marker, second-begin and end-then-hook-silent criteria are also exercised by the hook tests at Task 28.
**Files:**
- `src/claude_kiro/cli/eta.py` - research kind for `progress begin`, `progress end`, `progress event` and `eta`; activation and deactivation
- `src/claude_kiro/progress.py` - `fold` handles research task ids
**Verify:** `uv run pytest -q tests/test_research_reporting.py -k "tc69_ or tc70_"`
**Verified by:** Task 16

**Acceptance:**
- [x] `ck progress begin <f> --kind research --json` creates the active marker, the tickets and an empty ledger, and reports them under `research`
- [x] Run from a linked worktree, begin puts the marker, tickets and ledger in that worktree, not in the main checkout (checked by TC-100 at Task 28)
- [x] A second begin for the same spec while the marker is live reports `research.error`
- [x] `ck progress end` removes the marker, after which the hook records nothing
- [x] `ck progress` shows R-task start and end events, and `ck eta <f> --kind research` is accepted
- [x] `progress begin --kind implement|create` and `eta --kind implement|create` behave exactly as before

**Dependencies:** Task 6 (calls parse_research_tasks_text, plan_research), Task 8 (calls activate, deactivate), Task 10 (calls answered_tasks), Task 18 (calls the research estimate), Task 19 (TC-70 collects research runs through the analytics allowlist), Task 16 (its tests are the oracle)
**Complexity:** Medium
**Risk:** safety (activates the run marker and caps; without it the hook enforces no cap)

---

### Task 22: Test the research-ledger hook (recording, attribution, caps, no-run pass-through, write failure, two runs)
**Status:** Done
**Track:** test
**Requirements:** 1.8, 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 7.1, 7.2, 7.3, 7.8
**Description:** Implement TC-48, TC-49, TC-50, TC-51, TC-52, TC-53, TC-54 (hook part), TC-55, TC-57, TC-58, TC-59,
TC-64, TC-99 and TC-100 through `ck --hook research-ledger` subprocesses with recorded-shape payloads, `no_network` on every test.
Where a case says a claim "fails the gate", it calls the gate seam `research_gate.evaluate_task` on the real finding
and the real hook ledger (read with `research_ledger.read_ledger`); the `ck gate --research` CLI over hook ledgers is
TC-39 in Task 37. TC-48: active run, agent bound to R1, PostToolUse WebFetch 200: one `result` record with url, code
200, agent id, seq, task R1; a second call has a higher seq. TC-49: codes 404, 500, 301, missing `tool_response`, and a
blocked PreToolUse with no Post: no `ok: true` result; a claim citing that URL fails `sources-fetched`. TC-50: R1 cap
2, three PreToolUse calls: two allowed, third denied before running with a reason naming R1's cap. TC-51: an agent
with no ticket and an agent bound to R1 and R2: calls recorded unattributed, counted in the run total, and neither
proves an R1 or R2 claim. TC-52: R1 cap 2, one researcher call + one verifier fetch of a cited URL (finding written
first, since the verifier may fetch only cited URLs) allowed, a third verifier fetch denied. TC-53: no run (never
begun, or begun then ended) with Pre/Post WebFetch, WebSearch and Read payloads with and without tickets: exit 0,
empty stdout, `snapshot_tree` of repo, `XDG_DATA_HOME` and `CK_CONFIG_HOME` unchanged. TC-54: ledger file location
unwritable (chmod, skipped as root), attributed PostToolUse 200: the hook exits without crashing, emits
`additionalContext` "research ledger write failed", no success record, a claim citing it fails `sources-fetched`.
TC-55: runs for `alpha` and `beta`: each ledger holds only its own fetch; caps counted separately. TC-57: for a call
sequence, each allow/deny equals `research_ledger.decide_call(...)` for the state read from the ledger just before the
call. TC-58: run call cap 3, task caps 10: 2 attributed + 1 unattributed + 1 attributed -> fourth denied. TC-59: R1 cap
5, five mixed WebSearch/WebFetch calls: none denied. TC-64: R1 with no `**Cap:**` and depth `brief`: cap from
`DEFAULT_CAPS["brief"]` appears in the marker written by `ck progress begin`; call `cap+1` denied, call `cap` allowed
(use `hook_inproc` for the bulk calls and the subprocess for the last two). The `ck plan --research` display of a
defaulted cap is asserted in Task 31. TC-99: take the exact command strings from `plugin/hooks/hooks.json` (run with
`CLAUDE_PLUGIN_ROOT` set, `CK_BIN` pointing at the real ck) and from the settings `install_hook_settings` writes, and run
each through `sh -c` with `CLAUDE_PROJECT_DIR` = the repo and cwd = a subdirectory: each fetch adds one `call` and one
`result`, and an over-cap PreToolUse prints the deny shape. With no marker, and `ck` on PATH and in `CK_BIN` replaced by a
script that writes a sentinel: exit 0, no sentinel, for `Read`, `WebFetch` and `WebSearch` payloads. TC-100: in a
`git worktree add` checkout with its own spec copy, `ck progress begin demo --kind research` run there and a fetch with
`cwd` and `CLAUDE_PROJECT_DIR` in the worktree: marker, tickets and the recorded fetch are under the worktree and the main
checkout has none; a payload whose `cwd` and `CLAUDE_PROJECT_DIR` are the main checkout is neither recorded nor blocked.
**Files:**
- `tests/test_research_hook.py` - new: TC-48, TC-49, TC-50, TC-51, TC-52, TC-53, TC-54, TC-55, TC-57, TC-58, TC-59, TC-64, TC-99, TC-100
**Verify:** `uv run pytest -q tests/test_research_hook.py`
**Verifies:** Task 28 (research-ledger hook entry)

**Acceptance:**
- [x] Every case runs the real hook entry point with Claude Code-shaped JSON on stdin; no network; nothing in the project mocked
- [x] TC-53 proves no write anywhere with tree snapshots
- [x] TC-57 compares hook decisions to the `decide_call` seam
- [x] TC-99 runs the shipped command strings unchanged and checks the ledger contents, so a guard that always exits 0 fails
- [x] Tests fail before the implementation because the `research-ledger` hook is not registered

**Dependencies:** Task 1 (hook payload builder, ticket binding, status, snapshot_tree)
**Complexity:** High
**Risk:** safety (verifies the hook that enforces the per-task and run call caps)

---

### Task 23: Test the research hook's overhead (serial)
**Status:** Done
**Track:** test
**Requirements:** NFR-3, 6.6
**Description:** Implement TC-88 as a `@pytest.mark.serial` test. With an active run, 20 PreToolUse + PostToolUse
calls through the plugin shim `plugin/bin/ck-research-hook` and through the vendored command from `HOOK_SETTINGS`: median
added time per call versus the `ck --version` baseline (`eta_helpers.baseline_startup_s`) is under 200 ms. With no active
run, 20 `Read` payloads through each of the two commands exit 0, `snapshot_tree` shows no write, and the median time per
call is below the `ck --version` baseline itself, so ordinary Reads in a vendored project do not start Python.
**Files:**
- `tests/test_research_hook_perf.py` - new: TC-88 (serial)
**Verify:** `uv run pytest -q -m serial tests/test_research_hook_perf.py`
**Verifies:** Task 28 (shim and hook fast path)

**Acceptance:**
- [x] Measures the real shim/hook process, not an in-process call
- [x] Marked `serial`; uses the median of 20 calls
- [x] Fails before the implementation because the shim and hook do not exist

**Dependencies:** Task 1 (factory, hook payloads)
**Complexity:** Low
**Risk:** safety (verifies the hook that enforces the research call caps)

---

### Task 24: Property-test the hook's no-run pass-through
**Status:** Done
**Track:** test
**Requirements:** 6.6
**Description:** Property P-20 (host TC-53), split out of the hook-seam properties because it runs through the real
hook entry, not a pure seam. For any payload (tools `WebFetch`, `WebSearch`, `Read`, `Bash`, `Edit`; with/without
ticket paths; any code; Pre/Post) with no active run (never begun, or begun then ended), the real hook via
`hook_inproc` returns no output and `snapshot_tree` of the repo, `XDG_DATA_HOME` and `CK_CONFIG_HOME` is unchanged.
Hook-process settings `@settings(derandomize=True, max_examples=25, database=None, deadline=None,
suppress_health_check=[HealthCheck.function_scoped_fixture])`, temp dir inside the body. Module map
`PROPERTIES = {"P-20": "test_tc53_p20_no_run_no_write"}`.
**Files:**
- `tests/test_research_hook_noop_properties.py` - new: P-20
**Verify:** `uv run pytest -q tests/test_research_hook_noop_properties.py`
**Properties:** P-20
**Verifies:** Task 28 (hook entry returns None with no live marker)

**Acceptance:**
- [x] Generators cover the tools, ticket sets, codes and events in the row
- [x] Deterministic settings; calls the real hook entry through `execute_hook`
- [x] Fails before the implementation because the `research-ledger` hook is not registered

**Dependencies:** Task 1 (`hook_inproc`, `snapshot_tree`)
**Complexity:** Low
**Risk:** safety (verifies the hook that enforces the research call caps)

---

### Task 25: Red-team Story 6's unattributed-is-never-proof and no-run pass-through rules
**Status:** Done
**Track:** test
**Requirements:** 5.16, 6.4, 6.6, 6.8
**Description:** Try to break each SHALL NOT clause of Story 6 with adversarial inputs: unusual surface forms,
near-miss values from the real data, the system's own outputs fed back as inputs, boundary and encoding tricks. Every
way you find to break it becomes a test. Clauses: an unattributed fetch SHALL never be accepted as proof (6.4); with
no active run the hook SHALL neither record nor block (6.6); two runs SHALL keep ledgers separate (6.8). Starting
points through the real hook, with proof judged by the gate seam `research_gate.evaluate_task` over the real ledger
(the CLI gate over hook ledgers is covered in Task 37): a Read of a ticket path with `..` segments, a different case, a
symlink, or a ticket of an ended run; an agent id reused across two specs' runs; an agent that reads its own ticket
twice, or its ticket then another task's ticket after fetching; a payload with `agent_id` missing, null or empty; a
stale marker older than `MARKER_TTL_S`; a marker file that is malformed JSON; a hand-written ledger line claiming
`task: R1` with no bind event; a PostToolUse without a matching PreToolUse `call`; a forged `bind` + `result` pair with no
`call`, or a `call` with another agent id; a result with `finalUrl` redirected to the cited URL from another URL. Tests named `test_tc51_redteam_<slug>`, `test_tc53_redteam_<slug>` and
`test_tc55_redteam_<slug>`.
**Files:**
- `tests/test_research_redteam_story6.py` - adversarial 6.4, 6.6, 6.8 cases
**Verify:** `uv run pytest -q tests/test_research_redteam_story6.py`
**Verifies:** Task 28 (hook attribution and no-run pass-through)

**Acceptance:**
- [x] Written from requirements only; real hook processes and the real gate seam, no network
- [x] Each found break is a separate named test
- [x] Fails before the implementation because the hook does not exist

**Dependencies:** Task 1 (hook wrapper, ticket binding, snapshot_tree, write_ledger)
**Complexity:** Medium
**Risk:** safety (verifies the hook that enforces the research call caps)

---

### Task 26: Test registration of research agents, roles, hook, workflow and vendoring
**Status:** Done
**Track:** test
**Requirements:** 4.3, 4.7, 4.9, 6.1, 7.1, 11.2, 11.3
**Description:** Implement TC-26, TC-27 (agent body), TC-31, TC-32, TC-34 (agent body), TC-56, TC-82 and TC-84, and
update `tests/test_plugin.py` per the test plan's "Must be added" item 7. TC-26: `plugin/agents/verifier.md`
`tools` includes `WebFetch` and excludes `WebSearch`, `Write`, `MultiEdit`, `Bash`, `NotebookEdit` (Edit is allowed
by design only for its own finding; see TC-34 and Task 29); `researcher.md` includes `WebSearch`, `WebFetch`, `Read`
and excludes `Edit`, `MultiEdit`, `Bash`, `NotebookEdit`. TC-27: the verifier body says re-fetch only the cited URL,
never search, never substitute a source. TC-31: `ck agents --json` (CliRunner, isolated `CK_CONFIG_HOME`) shows
researcher sonnet/medium, verifier sonnet/high; after `ck agents set researcher.model opus` and `ck agents set researcher.effort high` the next
listing shows it. TC-32: frontmatter model/effort equal `ck agents` defaults
(`test_agent_defaults_match_ck_agents_defaults` with the extended `AGENTS`). TC-34: the researcher body names only
`specs/<f>/research/R<n>.md` as a write target. TC-56: `plugin/hooks/hooks.json` has a PreToolUse group matching
`WebFetch`, `WebSearch` and `Read` and a PostToolUse group matching `WebFetch` running the research hook shim;
`HOOK_SETTINGS` has `research-ledger` with the same matchers (both asserted in `tests/test_research_registration.py`);
its `command` is the marker guard, not a bare `ck --hook research-ledger`; installing twice with `install_hook_settings`
leaves one entry per event, `configured_hooks` reports `research-ledger` for both events, and the switch to plugin mode
removes both. Extend `test_hooks_json_reproduces_the_hooks_ck_init_configured` in `tests/test_plugin.py`: a command may
also start with `"${CLAUDE_PLUGIN_ROOT}/bin/ck-research-hook" --hook ` (only for `research-ledger`), and the comparison
leaves out the optional `command` key of `HOOK_SETTINGS`. Add the `research-ledger` entries to the two other lists that
pin the installed hooks: `test_init_installs_hooks_and_keeps_foreign_ones` in `tests/test_gate.py` (the `PostToolUse`
commands) and `test_tc19_registration` in `tests/test_guard_postcheck.py` (the `base` set). TC-82: `pl.vendor_files()` contains
`.claude/commands/spec/research.md`, `.claude/workflows/spec-research.js` (byte-identical to plugin), generated
`ck-researcher.md` and `ck-verifier.md`; dogfood check passes after `uv run ck vendor`. TC-84: `ck run demo --dry-run
--json` still denies WebFetch. In `tests/test_plugin.py`: `SKILLS += ["research"]`, `AGENTS += {"researcher":
"researcher", "verifier": "verifier"}`, `WORKFLOWS += ["spec-research"]`, workflows dir listing `["spec-create.js",
"spec-implement.js", "spec-research.js"]`, launch-skill assertions extended to `research` (`name:
"spec:spec-research"`, vendor fallback `.claude/workflows/spec-research.js`), guide check covers `spec:researcher` /
`spec:verifier`.
**Files:**
- `tests/test_research_registration.py` - new: TC-26, TC-27, TC-31, TC-34, TC-56, TC-82, TC-84
- `tests/test_plugin.py` - extend pinned lists, hooks.json parity test, launch-skill assertions and guide check (TC-32, TC-56, TC-82)
- `tests/test_gate.py` - pinned installed-hook list gains `research-ledger`
- `tests/test_guard_postcheck.py` - pinned registration set gains `research-ledger`
- `tests/test_upgrade.py` - the `ck upgrade --vendor` test's pinned PostToolUse list gains one `research-ledger` entry
**Verify:** `uv run pytest -q tests/test_research_registration.py tests/test_plugin.py` `uv run pytest -q tests/test_gate.py tests/test_guard_postcheck.py -k "init_installs_hooks or tc19_registration"` `uv run pytest -q tests/test_upgrade.py -k refreshes_managed_files`
**Verifies:** Task 27 (TC-26, TC-27, TC-31, TC-34), Task 28 (TC-56, the hooks.json parity test and the pinned hook lists), Task 52 (TC-32, TC-82, TC-84 and the test_plugin.py lists)

**Acceptance:**
- [x] Reads the real agent files, hooks.json, `HOOK_SETTINGS`, `vendor_files()` and `.claude/` copies; nothing copied into the test
- [x] `ck agents` driven through the real CLI with isolated config
- [x] Fails before the implementation on the missing agents, hook, skill and workflow

**Dependencies:** Task 1 (factory for TC-84's demo spec)
**Complexity:** Medium
**Risk:** safety (verifies the hook registration that enforces the research call caps)

---

### Task 27: Add the researcher and verifier agent roles and agent files
**Status:** Done
**Track:** impl
**Requirements:** 4.1, 4.3, 4.6, 4.7, 4.9
**Description:**
- In `src/claude_kiro/agents.py`, add `DEFAULTS["researcher"] = {"model": "sonnet", "effort": "medium"}` and `DEFAULTS["verifier"] = {"model": "sonnet", "effort": "high"}`, with matching `ROLE_KEYS` entries, so `ck agents` lists them and `ck agents set` changes them like any role.
- Create `plugin/agents/researcher.md` with frontmatter `name`, `description`, `model: sonnet`, `effort: medium` and `tools: Read, Grep, Glob, Write, WebSearch, WebFetch`. The body says:
  - Read your ticket first.
  - Write only `research/R<n>.md` in the design.md finding format (Finding prose citing `[C<n>]`, `**Informs:**`, the claims/sources JSON blocks), with a sources entry for every claim (URL, verbatim quote, fetch status).
  - Mark any claim you could not confirm from a fetched source `unverified`, including when a cap stops you.
  - Report ledger write errors.
- Create `plugin/agents/verifier.md` with `model: sonnet`, `effort: high` and `tools: Read, Grep, Glob, Edit, WebFetch` (no WebSearch). The body says:
  - Read your ticket first.
  - Check every claim (no sampling), re-fetching only the URL cited for it.
  - Record a verdict `supported`, `refuted` or `unreachable` with a note in the `ck-research-verdicts/1` block, with the claim id, the id of the source checked and the URL re-fetched (a verdict without them does not count, 5.15); a failed re-fetch is `unreachable`, never `supported`.
  - Set `"unverified": true` on (or remove) every refuted or unreachable claim.
Harness Contract: owns `plugin/agents/researcher.md`, `plugin/agents/verifier.md` and the `ck agents` roles `researcher`, `verifier`.
**Files:**
- `src/claude_kiro/agents.py` - researcher and verifier role defaults
- `plugin/agents/researcher.md` - new agent file
- `plugin/agents/verifier.md` - new agent file
**Verify:** `uv run pytest -q tests/test_research_registration.py -k "tc26_ or tc27_ or tc31_ or tc34_"`
**Verified by:** Task 26

**Acceptance:**
- [x] `ck agents --json` lists `researcher` (sonnet, medium) and `verifier` (sonnet, high), and `ck agents set researcher.model opus` changes it
- [x] `researcher.md` grants only Read, Grep, Glob, Write, WebSearch and WebFetch; `verifier.md` has WebFetch and no WebSearch
- [x] Both agent bodies state the ticket-first, `unverified` and verdict rules above

**Dependencies:** Task 26 (its tests are the oracle)
**Complexity:** Low
**Risk:** safety (agent tool grants are the permission boundary keeping web-reading agents from searching or editing project files)

---

### Task 28: Add the research-ledger hook entry, its registration and the fast shell shim
**Status:** Done
**Track:** impl
**Requirements:** 4.3, 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 7.1, 7.2, 7.3, NFR-3
**Description:** Create `src/claude_kiro/hooks/research_ledger.py` with `hook(input_data: dict) -> Optional[dict]`. It looks for live markers under `research_ledger.checkout_root` of `CLAUDE_PROJECT_DIR` and of the payload's `cwd` (once when they are the same). When no live marker exists it returns None and writes nothing.
- PreToolUse `Read` of a ticket path (`decide_bind`) appends a `bind` event to that run's ledger. A Read with no agent id (missing, null or empty) writes no `bind`. If the `bind` cannot be written, the ticket Read is denied with "research ledger unavailable: <error>" (other Reads pass).
- PreToolUse WebFetch/WebSearch: call `attribute_agent` over the events of each live run of the project, then choose the runs that record the call. If the agent has binds in exactly one live run and they name one task, the call is attributed: record it and apply the counts and caps in that run only, and write nothing to the other runs (6.8). If it is bound in no live run, or to two tasks (of one run or of two runs), it is unattributed: record it with `task: null` and count it against the total of every live run (6.4). Read the cited URLs lazily for verifiers. Then call `decide_call`. Allow -> append a `call` event with `task` (or null), role, tool, url or query, agentId, sessionId and toolUseId. Deny -> append a `blocked` event and return the `pre_tool_guard._decision("deny", reason)` shape.
- When the `call` event cannot be written, deny with "research ledger unavailable: <error>".
- PostToolUse WebFetch appends a `result` event with `finalUrl`, `code` and `ok = is_success(code)`, to the runs chosen by the same rule. On a write failure, return `{"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "research ledger write failed: ..."}}`, try to append an `error` event, and write the message to stderr.
Registration:
- In `src/claude_kiro/cli/runner.py`, register `"research-ledger": "claude_kiro.hooks.research_ledger:hook"` in `HookRegistry`, and add to `HOOK_SETTINGS` a PreToolUse matcher `WebFetch|WebSearch|Read` and a PostToolUse matcher `WebFetch`. Let a `HOOK_SETTINGS` entry carry an optional `command`, and give both research entries `RESEARCH_HOOK_COMMAND`, the inline shell guard in design.md "New Components". Without it, vendored projects would start Python on every Read.
- Add `ck_hook_name(command) -> Optional[str]` in `runner.py`, recognising `ck --hook <name>` and the guarded form, and use it in `install_hook_settings` (both the `wanted` pruning and the replacement), `configured_hooks`, and the `ours` test in `cli/main.py` (line 315).
- Add `plugin/bin/ck-research-hook`, an executable sh script: the same guard, then `exec "<its own dir>/ck" "$@"`, so the lookup stays in `plugin/bin/ck`.
- Add both entries to `plugin/hooks/hooks.json` with the command `"${CLAUDE_PLUGIN_ROOT}/bin/ck-research-hook" --hook research-ledger --plugin-hook`.
- In `src/claude_kiro/cli/main.py`, make sure `--hook research-ledger` reaches the hook without importing heavy CLI modules (lazy import), so the active-run path stays under 200 ms per call. The `--plugin-hook` ck-project check (`_is_ck_project`) must not stop `research-ledger`: it looks only at the payload's `cwd`, so from a subdirectory, or in a project with no `specs/ck.json`, it would skip recording and caps during an active run. The live-run marker decides instead; every other hook keeps the check.
Harness Contract: owns `ck --hook research-ledger` in `HookRegistry` and `HOOK_SETTINGS`, and the block shape.
**Files:**
- `src/claude_kiro/hooks/research_ledger.py` - new hook entry
- `src/claude_kiro/cli/runner.py` - `HookRegistry` and `HOOK_SETTINGS` entries, optional `command`, `ck_hook_name`
- `src/claude_kiro/cli/main.py` - lazy fast path for `--hook research-ledger`; hook removal recognises the guarded command
- `plugin/bin/ck-research-hook` - new fast-exit shim (executable)
- `plugin/hooks/hooks.json` - PreToolUse `WebFetch|WebSearch|Read` and PostToolUse `WebFetch` entries
**Verify:** `uv run pytest -q tests/test_research_hook.py tests/test_research_hook_noop_properties.py tests/test_research_redteam_story6.py` `uv run pytest -q tests/test_research_registration.py -k tc56_` `uv run pytest -q tests/test_plugin.py -k hooks_json_reproduces` `uv run pytest -q tests/test_gate.py tests/test_guard_postcheck.py -k "init_installs_hooks or tc19_registration"` `uv run pytest -q tests/test_upgrade.py -k refreshes_managed_files` `uv run pytest -q -m serial tests/test_research_hook_perf.py`
**Verified by:** Task 22, Task 23, Task 24, Task 25, Task 26

**Acceptance:**
- [x] With no active run the hook writes nothing and allows every call, and both the shim and the vendored command exit without starting Python
- [x] With an active run, the shipped commands record and deny when run from a subdirectory or a linked worktree
- [x] A researcher that read its ticket has its WebFetch/WebSearch recorded with its task at PreToolUse, and is blocked once the task's cap is reached
- [x] A fetch from an agent that read no ticket (or two tasks' tickets) is recorded with `task: null`, counts toward the run cap, and is blocked at the run cap
- [x] A PostToolUse with a non-2xx or missing code records `ok: false`; a failed ledger write returns `additionalContext` and leaves no success record
- [x] A verifier WebSearch, or a verifier WebFetch of an uncited URL, is blocked
- [x] Two live runs for different specs write separate ledgers: a call by an agent bound in one run is recorded and counted in that run only, and a call by an agent bound in neither, or in both, is recorded with `task: null` and counted in both
- [x] The median time the hook adds per call over 20 calls with an active run, relative to `ck --version` startup, is under 200 ms (NFR-3)

**Dependencies:** Task 53 (confirms the Read and WebSearch hook events it relies on), Task 8 (calls the research_ledger seams and I/O), Task 21 (its tests start and end runs through ck progress begin/end --kind research), Task 22 (its tests are the oracle), Task 23 (its tests are the oracle), Task 24 (its tests are the oracle), Task 25 (its tests are the oracle), Task 26 (its tests are the oracle)
**Complexity:** High
**Risk:** safety (enforces the per-task and run call caps that bound research spend before each call runs)

---

### Task 29: Red-team Story 4's no-confirmed-downstream rule and the researcher/verifier write scope
**Status:** Done
**Track:** test
**Requirements:** 4.5, 4.9, 6.9
**Description:** Implement TC-98 and the Story 4 red-team. Try to break each SHALL NOT clause of Story 4 with adversarial inputs: unusual surface forms,
near-miss values from the real data, the system's own outputs fed back as inputs, boundary and encoding tricks. Every
way you find to break it becomes a test. Clause: a refuted or unreachable claim SHALL NOT be presented as confirmed
anywhere downstream (4.5); also the 4.9 write scope that relies on it. Starting points through `ck gate --research`,
`ck gate --research --synthesis` and the real hook: two verdicts for one claim (one supported, one refuted); a
verdict for a claim id with different case or whitespace (`c1`, `C1 `); a verdict citing a different source or URL
than the claim; `unverified: "false"` (string) or `unverified: 0`; a claim refuted in R1.md but cited as confirmed in
RESEARCH.md; a verifier (bound by ticket) using Edit to change a verdict in another task's finding or to flip
`unverified`, or writing RESEARCH.md; a researcher writing `research/R2.md` or `../PLAN.md` or a symlinked path
(through `pre_tool_guard` with `decide_write`). Tests named `test_tc28_redteam_<slug>`, `test_tc29_redteam_<slug>`
(gate cases) and `test_tc34_redteam_<slug>` (write-scope cases). TC-98 (`test_tc98_<slug>`): during an active run, Edit and Write
to the hook ledger, the marker and a ticket, directly, through `..` and through a symlink, are denied for an unbound
agent, the main session (no `agent_id`), a bound researcher and a bound verifier; an unbound Write to an ordinary file
gets the decision it gets today, and with no active run nothing changes.
**Files:**
- `tests/test_research_redteam_story4.py` - TC-98 and adversarial 4.5, 4.9 cases
**Verify:** `uv run pytest -q tests/test_research_redteam_story4.py`
**Verifies:** Task 30 (TC-98 and the tc34 write-scope cases), Task 41 (tc28 and tc29 gate cases)

**Acceptance:**
- [x] Written from requirements only; real ck gate and real hooks on real files
- [x] Each found break is a separate named test
- [x] Fails before the implementation for missing behavior

**Dependencies:** Task 1 (factory, hook wrapper)
**Complexity:** Medium
**Risk:** safety (verifies the guard that keeps web-reading agents from editing project files)

---

### Task 30: Restrict researcher and verifier writes in the pre-tool guard
**Status:** Done
**Track:** impl
**Requirements:** 4.9, 6.9
**Description:** In `src/claude_kiro/hooks/pre_tool_guard.py`, for an `Edit|Write|MultiEdit` call:
- When `.ck/research/active/` holds no live marker (looked up under the same checkout roots as the hook), return at once with no change in behavior.
- Otherwise read the live markers through `research_ledger.live_markers` and compute the caller's attribution from each run's ledger events (`attribute_agent` with the payload's `agent_id`), then ask `research_ledger.decide_write(attribution, target, run)` with the target resolved (symlinks, `..`).
- Deny with its reason when it denies. No caller, bound or not, may edit the hook ledger, the marker or the tickets (6.9). A bound researcher may Write only its own `research/R<n>.md`, and a bound verifier may only Edit that file. Everything else from unbound callers falls through to the existing guard logic.
Keep the import lazy so the guard's cost with no active run is unchanged.
**Files:**
- `src/claude_kiro/hooks/pre_tool_guard.py` - research write-scope check during an active research run
**Verify:** `uv run pytest -q tests/test_research_redteam_story4.py -k "tc34_redteam or tc98_"`
**Verified by:** Task 29

**Acceptance:**
- [x] During an active run, a bound researcher's Write to `research/R1.md` of its own task is allowed, and a Write to any other path (`research/R2.md`, `PLAN.md`, source files) is denied
- [x] A bound verifier's Edit of its task's finding is allowed, and a Write of a new file is denied
- [x] During an active run, a write to `research/ledger/<run>.jsonl` or under `.ck/research/` is denied for every caller, the main session included
- [x] With no active research run, every existing pre-tool-guard decision is unchanged

**Dependencies:** Task 8 (calls decide_write, attribute_agent, live_markers), Task 28 (its tests bind agents to tickets through the research hook), Task 29 (its tests are the oracle)
**Complexity:** Low
**Risk:** safety (permission enforcement that keeps web-reading agents from editing project files)

---

### Task 31: Test `ck plan --research` (deps, ready order, cycles, unknown deps, tasks.md never read)
**Status:** Done
**Track:** test
**Requirements:** 3.4, 3.5, 3.6, NFR-2
**Description:** Implement TC-19, TC-20, TC-21, TC-22, TC-91 and the `ck plan --research` half of TC-86 through the
real CLI in temp git repos built by `research_helpers`. TC-19: cycle R1->R2->R1 plus R3 -> R9: `cycles` holds R1 and
R2, `unknownDeps == {"R3": ["R9"]}`, `ready` excludes them, JSON printed (exit 1 per design). TC-20: R1 answered
(via `answer()`, since answered is gate-derived), R2 deps R1, R3 deps R2, R4 none: `answered == ["R1"]`,
`remaining == ["R2","R3","R4"]`, `ready == ["R2","R4"]`, `deps` as written. TC-21: a tasks.md with different tasks
and an unknown Track beside research-tasks.md: only research tasks listed, exit 0. TC-22: tasks.md but no
research-tasks.md: exit 2, message names `research-tasks.md`. TC-91: self-dependency R1->R1 reported in `cycles` as
`[R1]`. TC-86 (plan): two runs give byte-identical stdout. Also assert `caps` shows `DEFAULT_CAPS["standard"]` for a
task with no `**Cap:**` and lists it in `capsDefaulted` (1.8/7.8 visibility).
**Files:**
- `tests/test_research_plan_cli.py` - new: TC-19, TC-20, TC-21, TC-22, TC-91, TC-86 (plan)
**Verify:** `uv run pytest -q tests/test_research_plan_cli.py`
**Verifies:** Task 35 (ck plan --research)

**Acceptance:**
- [x] Every test drives the real `ck plan --research` subprocess on real files; no project code is mocked
- [x] Tests fail before the implementation because `--research` is an unknown option, not because of test code
- [x] TC-21 proves tasks.md is never read (an unknown Track there does not error)
- [x] Ready order checks chain-first then numeric id

**Dependencies:** Task 1 (research_helpers factory)
**Complexity:** Medium
**Risk:** normal

---

### Task 32: Test fail-closed unknown tracks in tasks.md through `ck plan` and `ck gate`
**Status:** Done
**Track:** test
**Requirements:** 10.1, 10.2, 10.3, 10.4, 10.5
**Description:** Implement TC-76, TC-77, TC-78, TC-79 and TC-80. TC-76: tasks.md with Tracks `test`, `Test`, `impl`,
`impl ` and one task without a Track line: `ck plan calc --json` exit 0, tracks as before (no-Track = impl). TC-77:
Task 2 `**Track:** research`: `ck plan calc` exits nonzero (2 per design), message names Task 2 and `research`,
tasks.md bytes unchanged. TC-78: same tasks.md plus a sentinel verify: `ck gate calc` and `ck gate calc --task 1`
exit 1 with a `ck-gate/1` result holding one failed `track-known` check naming Task 2 and the track, no sentinel, tasks.md unchanged, no verified stamp
recorded. TC-80: every `specs/*/tasks.md` of this repository copied into a temp repo parses with `ck plan <spec>
--json` with no track error. TC-79, in its own file that loads only `plugin/workflows/spec-implement.js` (through
`runWorkflow` and the existing `fake_project.mjs` stub, with deps args so the fallback schedule is available): when the
start plan answers the unknown-track error, no task agent starts and no status changes; when the start plan is ok and a
refill plan answers the error, no further task agent, gate, landing or status call starts, the tasks that were running are reported as not landed with
their branches, and the result reports the track error and no fallback schedule; a refill that fails for another reason still uses today's fallback.
**Files:**
- `tests/test_research_tracks.py` - new: TC-76, TC-77, TC-78, TC-80
- `tests/js/spec_implement_unknown_track.test.mjs` - new: TC-79
**Verify:** `uv run pytest -q tests/test_research_tracks.py` `node tests/js/spec_implement_unknown_track.test.mjs`
**Verifies:** Task 35 (TC-76, TC-77, TC-80 through ck plan; TC-79 in the implement workflow), Task 41 (TC-78 through ck gate)

**Acceptance:**
- [x] Real `ck plan` / `ck gate` subprocesses on real tasks.md files
- [x] TC-77/TC-78 fail today because an unknown Track parses as impl (exit 0), the right reason
- [x] TC-78 proves no command ran (sentinel) and no status changed
- [x] TC-79 drives the real spec-implement.js and fails today because `runPlan` falls back to the args-seeded ready list

**Dependencies:** Task 1 (`sentinel_ck_json`)
**Complexity:** Medium
**Risk:** normal

---

### Task 33: Test ready-order parity between the workflow and `ck plan --research`
**Status:** Done
**Track:** test
**Requirements:** 3.1, 3.5
**Description:** Implement TC-92 and property P-10 (host TC-92). For Hypothesis-generated DAGs of 1-10 tasks
(`@settings(derandomize=True, max_examples=25, database=None, deadline=None,
suppress_health_check=[HealthCheck.function_scoped_fixture])`, temp dir inside the body), write research-tasks.md
with the factory, run `ck plan --research --json`, and compare its `ready` with the JS decisions block's
`readyResearch` (and `chainLengths`/`readyTasks` ordering) called through a node subprocess that imports
`tests/js/load_research_decisions.mjs`. Module map `PROPERTIES = {"P-10": "test_tc92_p10_ready_parity"}`; TC-92 also
gets a fixed-example test `test_tc92_ready_parity_examples` (chain tie, R2 vs R10).
**Files:**
- `tests/test_research_ready_parity.py` - new: TC-92, P-10
**Verify:** `uv run pytest -q tests/test_research_ready_parity.py`
**Properties:** P-10
**Verifies:** Task 35 (ck plan --research ready order against the decisions block)

**Acceptance:**
- [x] Generators cover chains, ties on chain length and ids R2 vs R10
- [x] Settings deterministic (`derandomize=True`, `database=None`)
- [x] Calls the real CLI and the real decisions block, not a reimplementation
- [x] Fails before the implementation (unknown option / missing decision functions)

**Dependencies:** Task 1 (factory), Task 2 (decisions loader)
**Complexity:** Medium
**Risk:** normal

---

### Task 34: Property-test `ck plan --research` and `ck gate --research` at the CLI (tasks.md independence, fail-closed inputs, determinism)
**Status:** Done
**Track:** test
**Requirements:** 3.5, 5.10, NFR-2
**Description:** The three properties that need the real CLI, split out of the seam property tasks so those run as
soon as their seams land. P-5 (host TC-21): for any tasks.md content (absent, empty, valid, unknown Track, binary
garbage) `ck plan --research` stdout is byte-identical. P-16 (host TC-43): any one-file corruption (truncate at random
byte, invalid UTF-8 byte, JSON type swap, empty, missing keys) of the finding, one of its blocks, or the hook ledger
(written with the factory's `write_ledger`) -> `ck gate --research` exit 1, no traceback, names the input; a ledger
emptied or cut at a line boundary is valid, so there `sources-fetched` fails instead (cuts must remove a proof record), and a finding cut just before
`## Verification` is valid with no verdicts, so there `claims-have-verdict` fails instead. P-24 (host
TC-86): for generated specs, two runs of `ck gate --research --json` and `ck plan --research` are byte-identical.
CLI settings `@settings(derandomize=True, max_examples=25, database=None, deadline=None,
suppress_health_check=[HealthCheck.function_scoped_fixture])`, temp dir and `fresh_env()` inside the body. Module map
`PROPERTIES = {"P-5": "test_tc21_p5_plan_ignores_tasks_md", "P-16": "test_tc43_p16_gate_fails_closed", "P-24":
"test_tc86_p24_deterministic_output"}`.
**Files:**
- `tests/test_research_cli_properties.py` - new: P-5, P-16, P-24
**Verify:** `uv run pytest -q tests/test_research_cli_properties.py`
**Properties:** P-5, P-16, P-24
**Verifies:** Task 35 (P-5), Task 41 (P-16, P-24)

**Acceptance:**
- [x] Generators cover every corruption kind, input and tasks.md form in the rows
- [x] Deterministic settings; every property runs the real `ck` subprocess
- [x] Fails before the implementation because `--research` is an unknown option

**Dependencies:** Task 1 (factory, `corrupt`, `write_ledger`)
**Complexity:** Medium
**Risk:** normal

---

### Task 35: Add `ck plan --research` and the track check in `ck plan`
**Status:** Done
**Track:** impl
**Requirements:** 3.4, 3.5, 3.6, 10.3, 9.9
**Description:** In `src/claude_kiro/cli/worktree.py`:
- Give `_spec_dir(root, spec)` (line 18) a `required` file argument that defaults to `tasks.md`, so research looks up `research-tasks.md` under `specs/` and `.claude/specs/`. With `--research` the root is `research_ledger.checkout_root(cwd)` (design.md "Which checkout a run lives in"); without it, as today.
- Add a `--research` flag to `plan`. With it, read `research-tasks.md` only (never `tasks.md`) and call `research_tasks.parse_research_tasks_text`, `research_gate.answered_tasks` and `research_tasks.plan_research` (with `--exclude`). Print `ck-research-plan/1` JSON with sorted keys and no timestamps, keys as in design.md (`schema`, `spec`, `order`, `titles`, `deps`, `informs`, `caps`, `capsDefaulted`, `spendCapUsd`, `runCallCap`, `answered`, `remaining`, `ready`, `chain`, `cycles`, `unknownDeps`, `problems`).
- Exit 2 with "No research-tasks.md found for '<spec>' (looked in specs/ and .claude/specs/)" when the file is missing. Exit 1, still printing the JSON, when there are cycles, unknown deps or problems.
- `chain` counts from 1, as in design.md (`"chain": {"R2": 1}`) and the workflow's `chainLengths`: in `src/claude_kiro/research_tasks.py`, `chain_of` returns 1 + the longest chain among a task's remaining dependents, so 1 when it has none. It counts from 0 today.
- Without `--research`, `_plan` calls `spec_parser.validate_tracks` right after parsing. On `TrackError` it exits 2 with the message, prints no plan and writes no status.
In `plugin/workflows/spec-implement.js`, make `runPlan` (around 1632) treat a plan answer whose error contains "has unknown Track" as final: no retry and no fallback schedule, at the start plan and at every refill. Today two failed attempts fall back to `readyTasks` over the args-seeded deps, which would still start tasks. Set a stop flag checked before every task start, gate (including the periodic and final ones), landing and status change, so none begins afterwards; report tasks that were running as not landed, with their branches (10.3), and put the track error in the result. Every other plan failure keeps today's fallback. Leave `ck graph` untouched (9.9).
Harness Contract: owns `ck plan <spec> --research [--json]`.
**Files:**
- `src/claude_kiro/cli/worktree.py` - `--research` branch, `_spec_dir(required=...)`, `validate_tracks` in `_plan`
- `src/claude_kiro/research_tasks.py` - `plan_research`'s `chain` counts from 1
- `plugin/workflows/spec-implement.js` - `runPlan` stops on the unknown-track error, at start and mid-run
**Verify:** `uv run pytest -q tests/test_research_plan_cli.py tests/test_research_ready_parity.py` `uv run pytest -q tests/test_research_tracks.py -k "tc76_ or tc77_ or tc80_"` `uv run pytest -q tests/test_research_cli_properties.py -k p5_` `uv run pytest -q tests/test_research_reporting.py -k tc75_` `node tests/js/spec_implement_unknown_track.test.mjs`
**Verified by:** Task 16, Task 31, Task 32, Task 33, Task 34

**Acceptance:**
- [x] `ck plan <spec> --research` prints `ck-research-plan/1` JSON computed from `research-tasks.md` and does not open `tasks.md`
- [x] A missing `research-tasks.md` -> exit 2 with a message naming the file
- [x] A cycle or unknown dependency -> exit 1 with them in the JSON and an empty `ready`
- [x] `ck plan <spec>` on a tasks.md holding a `**Track:** research` task exits 2 with "Task <n> has unknown Track 'research' (known: test, impl)" and writes no task status
- [x] After a plan call reports an unknown track, at the start or mid-run, the implement workflow starts no task, gate, landing or status change, leaves running work on its branches, and reports the error
- [x] `ck plan` output for existing specs is unchanged, and `ck graph` output is unchanged

**Dependencies:** Task 4 (calls validate_tracks), Task 6 (calls parse_research_tasks_text, plan_research), Task 10 (calls answered_tasks), Task 13 (its parity tests compare against the decisions block's readyResearch), Task 28 (its tests' answer() records proof fetches through the research hook), Task 16 (its tests are the oracle), Task 31 (its tests are the oracle), Task 32 (its tests are the oracle), Task 33 (its tests are the oracle), Task 34 (its tests are the oracle)
**Complexity:** Medium
**Risk:** normal

---

### Task 36: Test the evidence gate rules through `ck gate --research`
**Status:** Done
**Track:** test
**Requirements:** 4.3, 4.5, 4.6, 5.1, 5.2, 5.3, 5.5, 5.6, 5.7, 5.8, 5.9, 5.11, 5.15, 5.17, 7.7, 8.2, 8.3, 8.4, 8.6, NFR-2
**Description:** Implement TC-29, TC-30, TC-35, TC-36, TC-37, TC-38, TC-40, TC-41, TC-42, TC-44, TC-63, TC-94, TC-96, TC-104, TC-105 and the gate
half of TC-86 through `ck gate --research --json` on real findings and real hook ledgers (proof fetches made through
the real hook via `research_helpers.hook`). TC-29: C1 refuted and C2 unreachable (neither unverified): exit 1,
`R1 verdicts-support` fails naming C1 and C2. TC-30: C1 unverified with no source/verdict, C2 fully proven: exit 0,
`summary.unverified == 1`, `summary.supported == 1`. TC-35: R1 failing, R2 passing, no task named: both checked,
`schema == "ck-gate/1"`, one check per rule per task, exit 1; `--task R2` (and positional `R2`) exit 0. TC-36: the
CLI's (name, ok) list equals `research_gate.evaluate_task(task, finding_text, hook_events, None, decision_ids).checks`
for the same inputs. TC-37: C1 with empty `sources`: `claims-sourced` fails naming C1. TC-38: C1 cites S9 absent
from Sources; C2 cites S2 with `fetch: "failed"`: `sources-in-agent-ledger` fails naming both. TC-40: C1 without a
verdict: `claims-have-verdict` names C1; the same claim marked unverified does not fail it. TC-41: no `**Informs:**`, or `D9` with PLAN D1-D3: `informs-decision`
fails; a `D<n>` listed only in `## Research` passes; `Q2` (a question id) fails. TC-42: research-tasks.md has R1, R2, only R1 has a finding:
`--task R2` exit 1 with `R2 finding-present` failed. TC-44: no research-tasks.md -> exit 2 naming the file; `--task
R7` -> exit 2 naming R7; `--task 1` is accepted as R1. TC-63: claims lacking verdict or hook proof and not unverified
-> fail; the same claims marked unverified -> pass and counted. TC-86 (gate): two runs byte-identical. TC-94: a
RESEARCH.md from `write_research_doc` (four sections, every bullet cited, an unverified claim marked and listed under
Still unknown, a failed and an unstarted task listed): `ck gate --research --synthesis --json` exit 0 with
`synthesis-cites`, `synthesis-no-upgrade` and `synthesis-unknowns-listed` all ok; then one minimal change per check (an
uncited bullet, and separately a prose line, in Findings by theme; an unverified claim without its mark; an unverified
claim missing from Still unknown): exit 1 with exactly that check failed. TC-96: C1 cites S1, C2 cites S2, both fetched,
and C1's only verdict is `supported` with source S2, or source S1 with S2's URL, or no source: `claims-have-verdict`
fails naming C1; adding a matching supported verdict passes, also with a mismatched `refuted` beside it; a matching
`refuted` beside it fails `verdicts-support`. TC-104: C1's `supported` verdict is on S1 and its URL, and S1 was fetched
only by the researcher, or by the verifier with a 404, or by R2's verifier, or by one agent bound as both roles:
`claims-have-verdict` fails naming C1 (`sources-fetched` passes in the researcher-only case); a 200 by R1's verifier passes.
TC-105: a RESEARCH.md failing one check, with `--synthesis --reject`: exit 1, the file is now `RESEARCH.rejected.md` byte
for byte (an older one is replaced), `summary.rejectedTo` names it; without `--reject` no file changes; a passing file
stays; `--reject` without `--synthesis` exits 2.
**Files:**
- `tests/test_research_gate.py` - new: TC-29, TC-30, TC-35, TC-36, TC-37, TC-38, TC-40, TC-41, TC-42, TC-44, TC-63, TC-86 (gate), TC-94, TC-96, TC-104, TC-105
**Verify:** `uv run pytest -q tests/test_research_gate.py`
**Verifies:** Task 41 (ck gate --research)

**Acceptance:**
- [x] Every case runs the real `ck gate --research` on real files and real hook-ledger records; nothing in the project is mocked
- [x] TC-36 compares the CLI against the seam so the CLI cannot re-implement the rule
- [x] Each failing check's detail names the offending claim/task/input
- [x] Tests fail before the implementation because `--research` is unknown, not from test code

**Dependencies:** Task 1 (factory, hook and gate wrappers)
**Complexity:** High
**Risk:** normal

---

### Task 37: Test gate hook-ledger proof, fail-closed inputs and isolation from the code gate
**Status:** Done
**Track:** test
**Requirements:** 5.4, 5.10, 5.12, 5.13, 5.16, NFR-4
**Description:** Implement TC-39, TC-43, TC-45, TC-46 and TC-97. TC-89 (the whole existing suite stays green) is not a test
file: it is the project's full verify in `specs/ck.json` (`uv run pytest -q -n auto -m "not serial"` and
`uv run pytest -q -m serial`), which runs at every full gate; it is left out of this task's Verify because the suite
holds other tasks' tests that stay red until their impl tasks land. TC-39: agent ledger says S1 fetched; the hook
ledger (written by real hook calls) has, per variant, no record for S1's URL / a 404 / a 200 attributed to R2 / an
unattributed 200 (agent read no ticket): each fails `R1 sources-fetched`; only a 2xx attributed to R1 passes. TC-43:
for each input (finding file; its claims, sources and verdict blocks; the hook ledger) and each corruption
(`truncate`, `bad-json`, `wrong-type`, `empty`, `binary`, `unreadable`): exit 1, never 0, no `Traceback` in
stdout/stderr, and a check detail names the input (`inputs-readable`, block name from `FindingError.block`); the `empty` hook ledger
is valid (each run starts with one), so it fails `sources-fetched` instead. TC-45: a
`specs/ck.json` verify and a tasks.md Verify line that both write a sentinel, plus an unknown Track in tasks.md;
`ck gate --research` (passing and failing findings) leaves no sentinel and prints no track error. TC-46: the conftest
`project` fixture plus research-tasks.md and research/ beside its tasks.md: `ck gate calc --task 1 --json` output
equals (minus `durationS`) the output without the research files. TC-97: start from a ledger real hook calls wrote and
append by hand a 200 `result` for R1 with no `bind`, with a `bind` but no `call`, with a `call` of another agent id, with
a `call` of another tool use id: each fails `R1 sources-fetched`; a `seq` gap or a repeated `seq` fails
`R1 inputs-readable` naming the line; the untouched ledger of a properly fetched source passes.
**Files:**
- `tests/test_research_gate_isolation.py` - new: TC-39, TC-43, TC-45, TC-46, TC-97 (TC-89 is the full suite run)
**Verify:** `uv run pytest -q tests/test_research_gate_isolation.py`
**Verifies:** Task 41 (ck gate --research and the unchanged code gate)

**Acceptance:**
- [x] TC-39 proofs come from real hook processes, not hand-written ledger lines (except the deliberately corrupted or forged ledgers in TC-43 and TC-97)
- [x] TC-43 covers every input x corruption pair and fails closed with no traceback
- [x] TC-45 uses sentinel files to prove no test command ran
- [x] Tests fail before the implementation for missing behavior; no project code mocked

**Dependencies:** Task 1 (factory, `corrupt`, `sentinel_ck_json`, hook wrapper)
**Complexity:** High
**Risk:** normal

---

### Task 38: Test Critical Path A and evidence invariants end to end (Python)
**Status:** Done
**Track:** test
**Requirements:** 4.1, 5.14, 6.1, NFR-1
**Description:** Implement TC-24, TC-85 and TC-90 at the Python CLI level, without the workflow: begin a research run
with `ck progress begin --kind research`, bind and fetch through the real hook as researcher then verifier, write the
finding with `write_finding`, run `ck gate --research`, check `ck plan --research` shows R1 answered and R2 ready,
repeat for R2, end the run, and confirm a later hook call records nothing. TC-24: `parse_finding` of the written file
returns the claims, sources and verdicts written. TC-85: for each path (cap hit, run cap, verifier refuted,
unattributed fetch, malformed ledger) assert from the real files that no task the gate passes has a non-unverified
claim without an attributed 2xx result and a supported verdict.
**Files:**
- `tests/test_research_e2e.py` - new: TC-24, TC-85, TC-90
**Verify:** `uv run pytest -q tests/test_research_e2e.py`
**Verifies:** Task 41 (the CLI path through progress, hook, gate and plan ends there)

**Acceptance:**
- [x] Real ck subprocesses, real hook processes and real files; nothing in the project mocked; no network
- [x] Each TC-85 path is its own test case
- [x] Fails before the implementation on the unknown `--kind research` / `--research` / hook

**Dependencies:** Task 1 (factory)
**Complexity:** Medium
**Risk:** normal

---

### Task 39: Red-team Story 5's no-test-run rule
**Status:** Done
**Track:** test
**Requirements:** 5.12
**Description:** Try to break each SHALL NOT clause of Story 5 with adversarial inputs: unusual surface forms,
near-miss values from the real data, the system's own outputs fed back as inputs, boundary and encoding tricks. Every
way you find to break it becomes a test. Clause: `ck gate --research` SHALL NOT run any test command, read
`tasks.md`, or read Verify lines (5.12). Starting points with sentinel commands: a research-tasks.md that contains
`**Verify:**` lines, `**Track:**` lines or a fenced `uv run pytest` block; a finding whose claim text or quote is a
shell command or a Verify line; a spec dir where `tasks.md` is a directory, unreadable (chmod 000), a symlink to
`/dev/zero`-like content, or binary; `specs/ck.json` with `verify`, `pre`, `post` hooks that write sentinels; a task
id `1` that collides with a tasks.md task number; `--task R1 --task 1`; mixing `--research` with options of the code
gate (`--attribute`, `--full`) which must be rejected or ignored without running anything. Tests named
`test_tc45_redteam_<slug>`.
**Files:**
- `tests/test_research_redteam_story5.py` - adversarial 5.12 cases
**Verify:** `uv run pytest -q tests/test_research_redteam_story5.py`
**Verifies:** Task 41 (ck gate --research never runs the code gate)

**Acceptance:**
- [x] Written from requirements only; real `ck gate --research` with sentinel files
- [x] No sentinel exists after any case; tasks.md access proven absent (unreadable tasks.md causes no error)
- [x] Fails before the implementation because `--research` is unknown

**Dependencies:** Task 1 (factory, `sentinel_ck_json`)
**Complexity:** Medium
**Risk:** normal

---

### Task 40: Red-team Story 7's budget rules
**Status:** Done
**Track:** test
**Requirements:** 7.3, 7.4, 7.6, 7.7
**Description:** Try to break each SHALL NOT clause of Story 7 with adversarial inputs: unusual surface forms,
near-miss values from the real data, the system's own outputs fed back as inputs, boundary and encoding tricks. Every
way you find to break it becomes a test. Clauses: calls at or under the cap SHALL NOT be blocked (7.3); a task SHALL
NOT start once spend reached the cap (7.4); a task SHALL NOT start when spend is unknown (7.6); claims a capped
researcher could not verify SHALL NOT be reported as confirmed (7.7). Starting points: cap exactly 0 and 1; a blocked
call followed by an allowed one (blocked calls must not count); verifier and researcher calls interleaved at the cap
boundary; `**Cap:**` values `80 calls`, `0x50`, `-1`, `1e2`, empty (hook and `ck plan --research`); spend readings
(`priced_usd`) equal to the cap as float (`5.0` vs `5`), `4.999999`, a string, a negative number, a `ck cost` answer
with an extra `usd` that disagrees with `priced_usd` (only `priced_usd` counts) or with `usd` alone (unknown), `basis: "no-agents-yet"`; a capped researcher whose `capReached: true` result
still claims every claim supported; a capped finding with claims marked `unverified: false` but no hook proof. Tests
named `test_tc59_redteam_<slug>`, `test_tc63_redteam_<slug>` (Python) and `tc60_redteam ...`, `tc62_redteam ...` (JS).
**Files:**
- `tests/test_research_redteam_story7.py` - adversarial 7.3, 7.7 cases (hook, plan, gate)
- `tests/js/spec_research_redteam_story7.test.mjs` - adversarial 7.4, 7.6 cases (workflow spend checks)
**Verify:** `uv run pytest -q tests/test_research_redteam_story7.py` `node tests/js/spec_research_redteam_story7.test.mjs`
**Verifies:** Task 41 (Python cases: hook, ck plan --research and ck gate --research together), Task 46 (JS workflow spend cases)

**Acceptance:**
- [x] Written from requirements only; real hook/gate/plan for Python cases, real workflow with stubbed agents for JS
- [x] Each found break is a separate named test
- [x] Fails before the implementation for missing behavior

**Dependencies:** Task 1 (factory, hook wrapper), Task 2 (researchStub)
**Complexity:** Medium
**Risk:** safety (verifies the workflow's run spend cap that stops paid launches)

---

### Task 41: Add `ck gate --research` and the track-known check in `ck gate`
**Status:** Done
**Track:** impl
**Requirements:** 5.1, 5.11, 5.12, 5.13, 5.14, 8.6, 10.3, NFR-2, NFR-4
**Description:** In `src/claude_kiro/cli/main.py` (`gate`, lines 1119-1173), add a `--research` flag, a `--synthesis` flag that is valid only with `--research`, and a `--reject` flag that is valid only with `--synthesis` (else exit 2): when a synthesis check fails it renames `RESEARCH.md` to `RESEARCH.rejected.md` and adds `rejectedTo` to the JSON `summary` (8.6). A missing or unreadable `RESEARCH.md` with `--synthesis` is three failed `synthesis-*` checks and exit 1, not a usage error (`run_research_gate` already returns them); with `--reject` and no `RESEARCH.md`, rename nothing, add no `rejectedTo` and do not raise. With `--research`:
- Resolve the spec by `research-tasks.md` under `research_ledger.checkout_root(cwd)` (design.md "Which checkout a run lives in"). Accept task ids both as positional arguments after the spec and through the existing `--task/-t` option; `R1` and `1` both resolve to `R1`.
- Exit 2 with a usage message when `research-tasks.md` is missing or a task id is not in it.
- Call `research_gate.run_research_gate` and print its `ck-gate/1` result (`--json`) or the text report. Exit 0 when every check passes, 1 when any fails.
- Never import or call `gate.run_gate`, read `tasks.md`, or read Verify lines. Do not load `specs/ck.json` (no `load_config`) on this path: no research check uses a project setting, and `load_config` raises on invalid UTF-8.
Without `--research`, leave the command as it is: `main.py` does no track check of its own. In `src/claude_kiro/gate.py`, have `run_gate` call `validate_tracks`. When it raises, return a `GateResult` with a single failed `track-known` check whose detail is the `TrackError` message, and run no command. The CLI prints that `ck-gate/1` result and exits 1 (not `ck plan`'s exit 2), and the done-verify hook gets the same result.
Harness Contract: owns `ck gate <spec> --research [--task R<n>]... [--json]` (and `--synthesis`).
**Files:**
- `src/claude_kiro/cli/main.py` - `gate --research`, `--synthesis`, `--reject`, positional task ids
- `src/claude_kiro/gate.py` - failed `track-known` check in `run_gate` on `TrackError`
**Verify:** `uv run pytest -q tests/test_research_gate.py tests/test_research_gate_isolation.py tests/test_research_e2e.py tests/test_research_redteam_story5.py tests/test_research_redteam_story7.py tests/test_research_redteam_story8.py` `uv run pytest -q tests/test_research_tracks.py -k tc78_` `uv run pytest -q tests/test_research_cli_properties.py -k "p16_ or p24_"` `uv run pytest -q tests/test_research_redteam_story4.py -k "tc28_redteam or tc29_redteam"`
**Verified by:** Task 12, Task 29, Task 32, Task 34, Task 36, Task 37, Task 38, Task 39, Task 40

**Acceptance:**
- [x] `ck gate <spec> --research --json` prints a `ck-gate/1` object with one named check per rule per task; exit 0 when all pass, 1 when any fails
- [x] `ck gate <spec> --research R9` (unknown id) and a spec with no `research-tasks.md` both exit 2 with a message naming the problem
- [x] `ck gate <spec> --research --synthesis` passes a well-formed RESEARCH.md and fails exactly the check whose rule is broken; with `--reject` a failed file becomes `RESEARCH.rejected.md`, and without it no file changes
- [x] `ck gate <spec> --research --synthesis` with no `RESEARCH.md` prints the failed `synthesis-*` checks naming the file and exits 1, with or without `--reject`
- [x] With a sentinel verify command in `specs/ck.json` and a sentinel Verify line in tasks.md, `ck gate --research` writes no sentinel
- [x] With a `specs/ck.json` that is invalid JSON or invalid UTF-8, `ck gate --research` still passes a valid finding (exit 0)
- [x] `ck gate <spec>` on a tasks.md with an unknown track prints a `ck-gate/1` result with one failed `track-known` check, exits 1 and runs no test command; on ordinary specs its output is unchanged

**Dependencies:** Task 4 (calls validate_tracks), Task 10 (calls run_research_gate), Task 28 (both edit src/claude_kiro/cli/main.py; its tests record proof fetches through the hook), Task 35 (its P-24 and red-team tests also run ck plan --research), Task 12 (its tests are the oracle), Task 29 (its tests are the oracle), Task 32 (its tests are the oracle), Task 34 (its tests are the oracle), Task 36 (its tests are the oracle), Task 37 (its tests are the oracle), Task 38 (its tests are the oracle), Task 39 (its tests are the oracle), Task 40 (its tests are the oracle)
**Implementation notes:** `check_synthesis` (Task 10) was case-insensitive; design.md requires the literal `(unverified)` and exact `## Still unknown`/`## Findings by theme` headings, so research_gate.py was tightened (outside Files). `--synthesis` with no task ids checks only RESEARCH.md.
**Complexity:** Medium
**Risk:** normal

---

### Task 42: Test the research workflow's scheduling, failure propagation, gate requirement and spend cap
**Status:** Done
**Track:** test
**Requirements:** 2.7, 2.8, 2.10, 3.1, 3.2, 3.3, 3.4, 3.8, 5.14, 7.4, 7.5, 7.6, 8.2, 8.4, NFR-1, NFR-2, NFR-5
**Description:** Implement TC-10, TC-13 (workflow part), TC-14, TC-15, TC-16, TC-17, TC-18, TC-47, TC-60, TC-61,
TC-62, TC-87 and TC-95 in `tests/js/spec_research.test.mjs` with `runWorkflow` and `researchStub`. TC-10: plan says R1
answered, R2 deps R1, R3 independent: no `research R1`, R2 and R3 run; with `rerun: ["R1"]` only `research R1`,
`verify R1`, `gate R1` run among task calls and `synthesis` runs after. TC-13: R1 answered, R2 gate-failed, R3 deps
R2, R4 heavy with unverified: `answered` = [R1, R4], `failed` = [{task: R2, reason starting `gate`}], `notStarted`
has R3 with a reason naming R2, `unverifiedHeavy` includes R4. TC-14: four independent tasks, `slots: 4`: all four
`research` starts precede the first end; `slots: 2` with R1<-R3, R2, R4: first two started are R1 then R2. TC-15: R1
fast, R2 slow, R3 deps R1: `research R3` starts before `research R2` ends. TC-16: verifier all supported but `gate R1`
answers exit 1: R1 failed, dependent R2 never gets `research`, independent R3 answered. TC-17: `research R1` throws,
or returns `capReached: true` with no answer: R1 failed, dependents not started, others continue. TC-18: plan answer
with a cycle or unknown dep: no `research`/`verify` call, `outcome == "refused"` naming R1, R2 (and R3/R9). TC-47:
in every run each answered task has an earlier `gate R<n>` thin call answering exit 0 with `ok: true`. TC-60: cap $5,
`spend` answers `{priced_usd: 1.0}` then `{priced_usd: 5.0}`: first task starts, second gets no `research` and is in `notStarted` with
`spend cap reached`. TC-61: R1, R2 running when the cap is reached before R3: R1, R2 finish verify and gate,
`synthesis` runs, `outcome == "stopped-spend-cap"`, R3 in `notStarted`. TC-62: spend answers exit 1, `json: null`,
`{priced_usd: null, transcripts: 2}` (transcripts with no usage yet), `{priced_usd: "1.2"}`, missing `priced_usd`,
`{usd: 1.2}` with no `priced_usd`, thrown error: task not started, reason starts `spend unknown`, its dependent is in
`notStarted` naming it, and a later independent task whose own check answers `{priced_usd: 1.0}` starts. TC-87:
the full workflow completes under `throwingGlobals()`. TC-95: `gate synthesis` answers exit 1 with `synthesis-cites`
failed: `result.synthesis` is `{written: true, gateOk: false, failures: ["synthesis-cites"], rejectedTo:
"RESEARCH.rejected.md"}` (from the answer's `summary.rejectedTo`) and the answered tasks stay answered; with exit 0 and
`ok: true`, `gateOk` is true and `rejectedTo` null; the call passes `--reject` (8.6).
**Files:**
- `tests/js/spec_research.test.mjs` - new: TC-10, TC-13, TC-14, TC-15, TC-16, TC-17, TC-18, TC-47, TC-60, TC-61, TC-62, TC-87, TC-95
**Verify:** `node tests/js/spec_research.test.mjs` `uv run pytest -q tests/test_workflow_scripts.py -k spec_research`
**Verifies:** Task 46 (workflow orchestration)

**Acceptance:**
- [x] Runs the real `plugin/workflows/spec-research.js` through `runWorkflow`; only LLM agents and thin ck answers are stubbed
- [x] Ordering checks use the virtual clock trace, not sleeps
- [x] Fails before the implementation because spec-research.js does not exist

**Dependencies:** Task 2 (researchStub, virtual clock delays)
**Complexity:** High
**Risk:** safety (verifies the workflow that launches paid agents under the run spend cap)

---

### Task 43: Test the research workflow's prompts, agent roles and synthesis inputs
**Status:** Done
**Track:** test
**Requirements:** 3.7, 4.2, 4.3, 4.4, 4.5, 4.8, 4.9, 5.5, 6.7, 8.1, 8.2, 8.3, 8.4
**Description:** Implement TC-23 (workflow part), TC-25, TC-27 (workflow prompt), TC-28, TC-33, TC-34 (workflow
prompt), TC-54 (workflow part), TC-65, TC-66 and property P-25 (host TC-25). TC-23: no prompt or thin-ck argv
of a full run contains `worktree`, `git checkout -b`, `git merge` or `land`. TC-25: `research R1` returns 7 claims:
the `verify R1` prompt lists all 7 claim ids. TC-27: the `verify R1` prompt says re-fetch only the cited URL, no
search, no substitute. TC-28: the prompt says a failed re-fetch is `unreachable`; a `verify R1` answer with a verdict
outside {supported, refuted, unreachable} or missing for a claim is never treated as confirmed, and the `gate R1` call
still decides. TC-33: `args.agents = {researcher: {model: "opus", effort: "low"}, verifier: {model: "haiku", effort:
"max"}}`: every `research` call has opus/low and every `verify` call haiku/max, `agentType` from
`researcherAgent`/`verifierAgent`. TC-34: the `research R1` prompt names `research/R1.md` as its only write target and
its ticket path to Read first. TC-54: a run whose hook reports a ledger write failure surfaces it in `ledgerErrors`.
TC-65: R1 answered, R2 failed, R3 not started: the `synthesis` prompt names `RESEARCH.md` with findings by theme,
sources, still-unknown, decision map; passes R1's finding; lists R2 and R3 with reasons as still-unknown; does not pass
R2's finding as input. TC-66: the synthesis prompt keeps `unverified` marks, lists unverified claims under
still-unknown, never upgrades, cites finding and source, and states the line format the gate checks (one-line cited
bullets, no free prose under Findings by theme). P-25: seeded (mulberry32, 42) for n = 1-30
claims, the `verify R<n>` prompt lists all n ids, and with one verdict removed and the `gate R<n>` answer failing,
`taskOutcome` and the run result mark the task failed. Export `export const PROPERTIES = { 'P-25': 'tc25_p25 ...' }`.
**Files:**
- `tests/js/spec_research_prompts.test.mjs` - new: TC-23, TC-25, TC-27, TC-28, TC-33, TC-34, TC-54, TC-65, TC-66, P-25
**Verify:** `node tests/js/spec_research_prompts.test.mjs` `uv run pytest -q tests/test_workflow_scripts.py -k spec_research_prompts`
**Properties:** P-25
**Verifies:** Task 46 (prompts, agent opts, synthesis inputs)

**Acceptance:**
- [x] Inspects prompts and opts captured from the real workflow scripts; no workflow code mocked
- [x] Fails before the implementation because spec-research.js does not exist

**Dependencies:** Task 2 (researchStub, generators)
**Complexity:** Medium
**Risk:** safety (verifies the workflow that launches paid agents under the run spend cap)

---

### Task 44: Test the research workflow end to end against the real ck (Node)
**Status:** Done
**Track:** test
**Requirements:** 2.8, 3.7, 4.1, 7.4, 7.5, 8.1, 8.5, 9.1, NFR-1
**Description:** Implement TC-11, TC-23 (E2E part), TC-24, TC-67, TC-68, TC-85, TC-90 and TC-103 in the
`real_agents.mjs`/`guard_ladder.test.mjs` pattern: a temp git project made by `python tests/research_helpers.py
project`, thin ck calls executed as real `ck` with `execFile` (argv logged), scripted researcher/verifier agents that
Read their ticket, call the real hook for their fetches, and write findings/verdicts through `research_helpers.py
finding`, and a scripted synthesis agent writing a valid RESEARCH.md (`research_helpers.py research-doc`). Spend comes
from the real `ck cost`: create a `FakeClaudeHome` and pass it as `CLAUDE_CONFIG_DIR` to every real `ck` call; each
scripted agent uses one fixed `session_id` and its own `agent_id` in its hook payloads and, before its first fetch, writes
a transcript with usage lines at `projects/<p>/<session>/subagents/workflows/<wf>/agent-<agent_id>.jsonl`
(`research_helpers.py transcript`). Without it every `spend` call after the first bind would exit 1 and no later task
would start. TC-11: with R1, R2 answered, re-running R2 alone leaves
`research/R1.md` bytes unchanged, replaces R2.md, runs `ck gate --research --task R2` (argv log), rewrites
RESEARCH.md. TC-23: `git worktree list` and `git branch` unchanged after the run. TC-24: R1.md parses with
`research_gate.parse_finding` into text, `informs == ("D1",)`, one source per claim with URL, quote, fetch. TC-67:
RESEARCH.md exists after the run and `result.synthesis.gateOk === true` from the real synthesis gate. TC-68: with `ck progress begin demo --kind research`, the progress file has
phase-start, task-start/task-end per task and run end; `ck eta demo --kind research --json` reports runKind research and the begun run key (task proof is in the progress file). TC-85: in each
path (cap hit, spend cap, verifier refuted, unattributed fetch, malformed ledger) no answered task has a
non-unverified claim lacking an attributed 2xx ledger result and a supported verdict. TC-90: Critical Path A end to
end, ending with `ck progress end` after which the hook no longer records; every `spend R2` call in it exits 0 with a
numeric `priced_usd`. TC-103: R1's transcript usage puts the real `priced_usd` over `spendCapUsd`: R2 is in `notStarted`
with `spend cap reached`, `outcome == "stopped-spend-cap"`, and synthesis still runs.
**Files:**
- `tests/js/spec_research_real_ck.test.mjs` - new: TC-11, TC-23, TC-24, TC-67, TC-68, TC-85, TC-90, TC-103
**Verify:** `node tests/js/spec_research_real_ck.test.mjs` `uv run pytest -q tests/test_workflow_scripts.py -k spec_research_real_ck`
**Verifies:** Task 46 (workflow against the real ck)

**Acceptance:**
- [x] Real `ck` CLI, real hook processes and real files on a temp git repo; only the LLM agents are scripted
- [x] No network; no worktree or branch created
- [x] No `ck cost` answer is stubbed: `mayLaunch` is fed by real `ck cost` output over on-disk transcripts
- [x] Fails before the implementation because the workflow, `--research` flags and hook do not exist

**Dependencies:** Task 1 (factory script mode, transcripts), Task 2 (stub/harness)
**Complexity:** High
**Risk:** safety (verifies the workflow that launches paid agents under the run spend cap)

---

### Task 45: Red-team Story 3's failed-dependency rule
**Status:** Done
**Track:** test
**Requirements:** 3.3
**Description:** Try to break each SHALL NOT clause of Story 3 with adversarial inputs: unusual surface forms,
near-miss values from the real data, the system's own outputs fed back as inputs, boundary and encoding tricks. Every
way you find to break it becomes a test. Clause: a task that depends on a failed task SHALL NOT start (3.3).
Starting points through `runWorkflow` and the decisions block: a dependent listed twice or with a reason text in
deps; a transitive dependent three levels down; a dependent that is also named in `rerun`; a task that fails after
its dependent was already ready in the same wake (completion races on the virtual clock); a failure via `gate R1`
returning exit 0 but `ok: false`, or `ok: true` with exit 1; `verify R1` throwing; `research R1` returning a
different task id or path in its result; failure while the spend cap also stops launches; the plan answer listing
the failed task as answered from a stale finding. Tests named `tc16_redteam ...` and `tc17_redteam ...`.
**Files:**
- `tests/js/spec_research_redteam_story3.test.mjs` - adversarial 3.3 cases
**Verify:** `node tests/js/spec_research_redteam_story3.test.mjs` `uv run pytest -q tests/test_workflow_scripts.py -k spec_research_redteam_story3`
**Verifies:** Task 46 (the cases drive the real workflow, which builds on the decisions block)

**Acceptance:**
- [x] Written from requirements only; drives the real workflow with stubbed agents
- [x] Each found break is a separate named test
- [x] Fails before the implementation because spec-research.js does not exist

**Dependencies:** Task 2 (researchStub, virtual clock)
**Complexity:** Medium
**Risk:** safety (verifies the workflow that launches paid agents under the run spend cap)

---

### Task 46: Write the research workflow orchestration (wake loop, agents, gate, synthesis)
**Status:** Done
**Track:** impl
**Requirements:** 2.7, 2.8, 3.1, 3.2, 3.3, 3.4, 3.7, 3.8, 4.1, 4.2, 4.5, 4.8, 5.14, 6.7, 7.4, 7.5, 7.6, 7.7, 8.1, 8.2, 8.3, 8.4, 8.5, 9.1, NFR-1, NFR-2, NFR-5
**Description:** Below the decisions block in `plugin/workflows/spec-research.js`, write the workflow body using the spec-create skeleton (`plugin/workflows/spec-create.js`: args validation, `pagent` progress wrapper, `thinCk` runner steps) and the spec-implement `call`/`poke`/`signal` wake loop (around 1587). No worktree, branch, merge or landing code.
- Validate the args from design.md (throw without `feature`, `projectRoot`, `specDir` or `progressRun`).
- Plan phase: `thinCk plan --research <f>`. On cycles, unknown deps or problems, return `outcome: 'refused'` without starting a researcher.
- Research phase: in one pass, launch every ready task up to `agentSlots`, skipping answered tasks. When `rerun` is not empty, launch only the tasks it names, answered or not (2.8); any other unanswered task goes to `notStarted` with "not named in this re-run". Before each launch run `thinCk cost --run <progressRun> --json`, then `readSpend` (its `priced_usd`) and `mayLaunch`. Each task runs `progress event task-start`, then the `research R<n>` agent (`researcherAgent`, the role model and effort from `args.agents.researcher`, a prompt telling it to Read `tickets[R<n>].researcher` first and naming the finding path), then `verify R<n>` (`verifierAgent`, `args.agents.verifier`, its ticket, every claim), then `thinCk gate --research <f> R<n> --json`, then `taskOutcome`, then `progress event task-end`.
- A task refused for unknown spend goes to `notStarted` and is not retried; its dependents end there too ("depends on unstarted R<n>"), and every other task gets its own check at its own start (7.6).
- After each task end, re-evaluate `readyResearch` at once. Once the spend cap stops launches, let running tasks finish and record the rest in `notStarted`.
- Synthesis phase: a `synthesis` agent writes `RESEARCH.md` from `synthesisInputs` with the four sections and the `[R<n>.C<m>]` citation and `unverified` rules, telling it the line format the gate checks (one-line cited bullets only under `## Findings by theme`), then `thinCk gate --research <f> --synthesis --reject --json`. A failed synthesis gate gives `gateOk: false` with the failed check names in `failures` and `rejectedTo` from the answer's `summary` (8.6); it changes no task's state. Re-runs (`rerun` non-empty) also end with synthesis.
- Collect ledger write errors reported by agents.
- Return the result object from design.md (`outcome`, `answered`, `failed`, `notStarted`, `unverifiedHeavy`, `ledgerErrors`, `synthesis`), built by `runSummary`.
- Use the agent labels exactly as in design.md: `plan research`, `spend R<n>`, `research R<n>`, `verify R<n>`, `gate R<n>`, `synthesis`, `gate synthesis`, `progress <event>`.
Harness Contract: owns the workflow args, agent labels, the `research R<n>` / `verify R<n>` result schemas and the return value (design names).
**Files:**
- `plugin/workflows/spec-research.js` - args, phases, wake loop, agent prompts, gate and synthesis steps, result
- `src/claude_kiro/cli/eta.py` - (as built) `progress begin --kind research` issues tickets for every task, answered ones too (2.8); Task 21 owns the file
**Verify:** `node tests/js/spec_research.test.mjs` `node tests/js/spec_research_prompts.test.mjs` `node tests/js/spec_research_real_ck.test.mjs` `node tests/js/spec_research_redteam_story3.test.mjs` `node tests/js/spec_research_redteam_story7.test.mjs` `uv run pytest -q tests/test_workflow_scripts.py -k spec_research`
**Verified by:** Task 40, Task 42, Task 43, Task 44, Task 45

**Acceptance:**
- [x] With N independent ready tasks and N slots, all N researchers start before any finishes
- [x] A task whose gate fails is marked failed, its dependents end in `notStarted` with "depends on failed R<n>", and independent tasks continue
- [x] When `ck cost` reports spend at the cap, no further task starts, running tasks finish, synthesis runs and the outcome is `stopped-spend-cap`
- [x] When `ck cost` fails at one start, only that task and its dependents end in `notStarted` ("spend unknown: ..."); later tasks get their own check
- [x] A resumed run does not start answered tasks; `rerun: ['R2']` re-runs and re-gates R2 alone, then re-runs synthesis
- [x] `synthesis.gateOk` is true only when the synthesis gate answered exit 0 with `ok: true`
- [x] Researcher and verifier launches use the model and effort passed in `args.agents`
- [x] The script contains no worktree, merge or landing step and passes the throwing-globals loader

**Dependencies:** Task 13 (edits the same new file and calls its decisions), Task 35 (calls ck plan --research), Task 41 (calls ck gate --research), Task 21 (calls ck progress event for research), Task 20 (calls ck cost --run for a research key), Task 40 (its tests are the oracle), Task 42 (its tests are the oracle), Task 43 (its tests are the oracle), Task 44 (its tests are the oracle), Task 45 (its tests are the oracle)
**Complexity:** High
**Risk:** safety (launches paid agents and enforces the run spend cap before each start)

**Implementation notes:** Beyond the listed file, `ck progress begin --kind research` (`src/claude_kiro/cli/eta.py`) now issues tickets for every task of research-tasks.md, answered ones too, so a re-run of an answered task (2.8, TC-11) has tickets to bind. With no answered task, synthesis and its gate are skipped (nothing to synthesise; `synthesis.written` false).

---

### Task 47: Test the shipped research route text (plan, create, explore, research skills, docs)
**Status:** Done
**Track:** test
**Requirements:** 1.1, 1.2, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.9, 2.10, 8.6 (its test is TC-119, hosted by Task 64), 11.1, 11.3, 11.4
**Description:** Implement TC-1, TC-2, TC-5, TC-6, TC-7, TC-8, TC-9, TC-12 (doc part), TC-13 (skill text), TC-81 and
TC-83 in the `tests/test_skill_contracts.py` style (anchors and order by position, helpers `split_fences`,
`strip_frontmatter`, `para_with`; no copies of the text under test). TC-1: plan skill offers `## Research` with
question, scope, depth, caps (searches plus fetches, verifier calls included), Informs, run spend cap; missing caps
get documented defaults shown to me; the numbers it states equal `research_tasks.DEFAULT_CAPS` and
`DEFAULT_SPEND_CAP_USD`; the `## Research` section of the skill's fenced PLAN.md template, put as it is in a minimal
PLAN.md with Status `Research planned`, gives `research_tasks.research_readiness(...).ok` true with at least one question.
TC-2: Status `Research planned`, plain `ck principles check` required before the status change as for
Decided, the `--research` check after it, `/spec:research <spec>` named next, and the ask for an orphan question's decision precedes the status change.
TC-5: plan resume reads `RESEARCH.md` and cites findings and the still-unknown list in decision rationale. TC-6:
`plugin/skills/create/SKILL.md` treats `Research planned` as not Decided, lists open decisions, points to
`/spec:research` or `/spec:plan`, and its Decided branch does not match it. TC-7: explore skill = experiments on code
and systems, research = answering questions from sources; output style suggests `/spec:research` after a `Research
planned` plan and `/spec:explore` for experiments. TC-8: research skill writes `research-tasks.md` (question,
informs, deps, depth, caps, spend cap), shows it, approval text precedes the Workflow launch, revise-and-show on
change. TC-9: refuses on missing PLAN.md or other Status (pointing to `/spec:plan`), refuses without `## Research`,
asks keep-or-regenerate before any write. TC-12 (doc): the without-workflow guide has a research section naming
`ck stats begin --kind research` and the agent types `spec:researcher` and `spec:verifier`, telling each to Read its ticket
first and saying that a fetch the main session makes is unattributed and proves nothing. TC-13 (text): the skill's summary lists answered, unverified-heavy, failed,
unstarted and asks back-to-plan vs on-to-create. TC-81: README, output style, without-workflow guide, plugin.json
description and `docs/commands.html` each mention `/spec:research` and the route `plan -> research -> (back to plan |
create)` (`->` or `→`). TC-83: README and research skill say in-session only, not under `ck run`, and give the
WebFetch allow rule.
**Files:**
- `tests/test_research_docs.py` - new: TC-1, TC-2, TC-5, TC-6, TC-7, TC-8, TC-9, TC-12 (doc), TC-13 (text), TC-81, TC-83
**Verify:** `uv run pytest -q tests/test_research_docs.py`
**Verifies:** Task 49 (TC-1, TC-2, TC-5, TC-6), Task 50 (TC-7, TC-12, TC-81), Task 51 (TC-8, TC-9, TC-13, TC-83)

**Acceptance:**
- [x] Reads the real shipped files; order assertions use positions in the text
- [x] TC-1 ties stated default numbers to the code constants
- [x] Fails before the implementation because no shipped text mentions `/spec:research`
- [x] Existing `tests/test_skill_contracts.py` anchors are not edited

**Dependencies:** None
**Complexity:** Medium
**Risk:** normal

---

### Task 48: Red-team Story 2's approval and no-overwrite rules
**Status:** Done
**Track:** test
**Requirements:** 2.2, 2.6
**Description:** Try to break each SHALL NOT clause of Story 2 with adversarial inputs: unusual surface forms,
near-miss values from the real data, the system's own outputs fed back as inputs, boundary and encoding tricks. Every
way you find to break it becomes a test. Clauses: the workflow SHALL NOT start until I approve the shown task list
(2.2); `research-tasks.md` SHALL NOT be overwritten without my answer (2.6). Both are checked against the shipped
text of `plugin/skills/research/SKILL.md` and `plugin/resources/without-workflow-tool.md`: every path that reaches a
Workflow launch, a `ck progress begin`, or the no-Workflow research steps (including the re-run path
`/spec:research <spec> R2`, the resume/keep branch, and the no-Workflow branch) is preceded by the approval step; no
step writes `research-tasks.md` before the keep-or-regenerate question (including "regenerate" wording, a fenced
example that writes the file, or a "fix cycles" step that rewrites it); a fenced code block that launches the
workflow does not appear before the approval paragraph. Tests named `test_tc8_redteam_<slug>` and
`test_tc9_redteam_<slug>`.
**Files:**
- `tests/test_research_redteam_story2.py` - adversarial 2.2, 2.6 cases
**Verify:** `uv run pytest -q tests/test_research_redteam_story2.py`
**Verifies:** Task 51 (research skill approval and keep-or-regenerate steps; the guide section it also reads lands first in Task 50, and Task 51 adds that section's approval condition)

**Acceptance:**
- [x] Written from requirements only, before and without reading the implementation
- [x] Reads the real shipped text by position; no copies of the text
- [x] Fails before the implementation because the research skill does not exist

**Dependencies:** None
**Complexity:** Low
**Risk:** normal

---

### Task 49: Route the plan, create and explore skills to research
**Status:** Done
**Track:** impl
**Requirements:** 1.1, 1.2, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 8.6
**Description:**
- `plugin/skills/plan/SKILL.md`:
  - Add a `## Research` section to the PLAN.md template: per question the question, scope, depth, cap (searches plus fetches, verifier calls included) and `Informs: D<n>`, plus a run spend cap. Write it in the grammar of design.md "PLAN.md `## Research`" (`**Spend cap:**`, `### Q<n>: title` blocks) with concrete example values (`**Informs:** D3`, not `D<n>`), so the example itself passes `research_readiness` (TC-1).
  - Make the Status `Discussing | Research planned | Decided`.
  - Add a Step 4 branch that sets `Research planned` only after `ck principles check <f> --json` passes, the same condition as for `Decided` (1.2). Before that, the branch fills in the documented default caps and shows them, and asks which decision a question feeds when Informs is missing (1.7). After setting the Status it runs `ck principles check <f> --research --json` (which refuses any Status but `Research planned` or `Decided`, so it cannot pass earlier); if that fails, it puts the Status back and fixes the section with me. Then it tells me to run `/spec:research <f>`.
  - Have Step 1 read `RESEARCH.md` like `EXPLORE.md` and cite its findings and still-unknown list in the decision rationale.
  - Keep the anchors pinned by `tests/test_skill_contracts.py` (the `Decided` step and its Principles condition, lines near 73 and 84) unchanged.
- `plugin/skills/create/SKILL.md` Step 1.3: a `Research planned` plan is not Decided. List the open decisions and point me to `/spec:research` or `/spec:plan`.
- `plugin/skills/explore/SKILL.md` "when to use" (44-52): explore is for experiments on code and systems; research is the separate route for answering questions from sources.
The explore-skill half of TC-7 is checked at Task 50, together with the output style.
**Files:**
- `plugin/skills/plan/SKILL.md` - `## Research` template, `Research planned` status branch, RESEARCH.md reading
- `plugin/skills/create/SKILL.md` - `Research planned` handling in Step 1.3
- `plugin/skills/explore/SKILL.md` - when-to-use text naming research as the source-answering route
**Verify:** `uv run pytest -q tests/test_research_docs.py -k "tc1_ or tc2_ or tc5_ or tc6_"` `uv run pytest -q tests/test_skill_contracts.py`
**Verified by:** Task 47

**Acceptance:**
- [x] The plan skill's template has a `## Research` section with question, scope, depth, cap, Informs and a run spend cap
- [x] The template's `## Research` example passes `research_tasks.research_readiness` unchanged
- [x] The plan skill sets `Research planned` only after `ck principles check` passes and every question names a decision, confirms it with `ck principles check --research`, and then says to run `/spec:research <f>`
- [x] The plan skill reads `RESEARCH.md` on resume and cites findings and still-unknown items, and never cites `RESEARCH.rejected.md` (8.6)
- [x] The create skill refuses to treat `Research planned` as Decided and lists the open decisions
- [x] The explore skill distinguishes experiments on code from research from sources
- [x] `tests/test_skill_contracts.py` still passes

**Dependencies:** Task 6 (TC-1 compares the stated default caps with research_tasks.DEFAULT_CAPS), Task 47 (its tests are the oracle)
**Complexity:** Low
**Risk:** normal

---

### Task 50: Document the research route in README, output style, without-workflow guide, plugin description and docs site
**Status:** Done
**Track:** impl
**Requirements:** 11.1, 11.3, 11.4, 2.9
**Description:** Show `/spec:research` and the route `plan -> research -> (back to plan | create)` next to the existing routes in each of these:
- `README.md` (around lines 15, 89, 172-176 and 222-228).
- `plugin/output-styles/spec-driven.md` (75-82 and 211-241). Its routing suggests `/spec:research` after a `Research planned` plan and `/spec:explore` for code experiments.
- `plugin/resources/without-workflow-tool.md`. Add a "/spec:research (no Workflow tool)" section, recorded with `ck stats begin --kind research`, in which the main session drives the same steps: after `ck progress begin`, for each ready task run `ck cost --run <run key> --json` and start nothing more at the cap, and not that task when its spend is unknown, then start one `spec:researcher` Agent-tool subagent and, when it returns, a `spec:verifier`, each with its role's `model` and `effort` from `ck agents --json` (4.8) and told to Read its ticket path (from the begin JSON) first; then `ck gate --research`, and synthesis at the end. Name both agent types as `` `spec:researcher` `` and `` `spec:verifier` `` (the guide check in `tests/test_plugin.py` looks for them). Say that fetches the main session makes itself are unattributed and prove nothing, and that where this harness leaves no readable transcripts, spend is unknown once an agent has run, so no task after the first starts will start (7.6).
- `plugin/.claude-plugin/plugin.json` description.
- `docs/commands.html`.
In the README and docs, state that research runs in-session only (not under `ck run`, which denies WebFetch), and document the `"WebFetch"` and `"WebSearch"` entries in `permissions.allow`, so long runs are not stopped by per-domain prompts. This is documented only; `ck init` does not write it.
The README half of TC-83 is checked at Task 51, together with the research skill.
**Files:**
- `README.md` - route, command, in-session note, allow rule
- `plugin/output-styles/spec-driven.md` - route and routing suggestions
- `plugin/resources/without-workflow-tool.md` - research section
- `plugin/.claude-plugin/plugin.json` - description lists `/spec:research`
- `docs/commands.html` - command list entry
**Verify:** `uv run pytest -q tests/test_research_docs.py -k "tc7_ or tc12_ or tc81_"`
**Verified by:** Task 47

**Acceptance:**
- [x] Each of the five files mentions `/spec:research` and the route `plan -> research -> (back to plan | create)`
- [x] The README and docs state in-session only and show the WebFetch/WebSearch allow rule
- [x] The output style suggests `/spec:research` after `Research planned` and `/spec:explore` for code experiments
- [x] The without-workflow guide has a research section using `ck stats begin --kind research`, the `spec:researcher` and `spec:verifier` subagents and their tickets

**Dependencies:** Task 49 (TC-7 also reads the explore-skill text that task edits), Task 47 (its tests are the oracle)
**Complexity:** Low
**Risk:** normal

---

### Task 51: Write the /spec:research skill
**Status:** Done
**Track:** impl
**Requirements:** 1.8, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9, 2.10, 3.4, 3.8, 4.8, 6.7, 7.5
**Description:** Create `plugin/skills/research/SKILL.md` (`/spec:research <spec> [R<n> ...]`) following design.md "Slash command" steps 1-7, using the "we/you/me" framing from the project CLAUDE.md:
1. `ck principles check <spec> --research --json`; stop and relay `reason` on `ok: false`, pointing to `/spec:plan`.
2. When `research-tasks.md` exists, ask keep (resume) or regenerate with AskUserQuestion, and write nothing before the answer.
3. Write `research-tasks.md` from `## Research` in the design.md format (`Q<n>` becomes `R<n>`), filling `DEFAULT_CAPS` and the default spend cap and showing which were defaulted. Run `ck plan --research`; on cycles or unknown deps, fix the file with me first. Show the list and revise until I approve.
4. Run `ck agents --json` and `ck progress begin <spec> --kind research --json`; refuse when `research.error` is set.
5. Launch the Workflow `name: "spec:spec-research"`, falling back to `.claude/workflows/spec-research.js` in vendor mode, with the args from design.md: tickets from the begin JSON, `rerun` from named tasks, agent roles. Without the Workflow tool, follow the without-workflow guide's research section (researcher and verifier as Agent-tool subagents) and run `ck stats begin --kind research --spec <spec> --json`. On that path, tell me before I approve if this harness leaves no readable transcripts, because spend is then unknown after the first starts and no later task will start (7.6).
6. Always run `ck progress end`.
7. When `synthesis.gateOk` is false and `rejectedTo` is null, run `ck gate <spec> --research --synthesis --reject --json` first (8.6). Print the summary (answered, unverified-heavy, failed, never started with reasons, stopped at the spend cap, ledger write errors, failed synthesis checks and the rejected file's name) and ask: back to `/spec:plan` or on to `/spec:create`.
State that research runs in-session only (not under `ck run`), and point to the README's `WebFetch`/`WebSearch` allow rule (TC-83).
Also edit the "/spec:research (no Workflow tool)" section that Task 50 wrote in `plugin/resources/without-workflow-tool.md`: before its first command or agent (`ck stats begin`, `ck progress begin`, `spec:researcher`), say that these steps start only after I have approved the task list `/spec:research` showed me (2.2). It restates the condition from step 3 and does not ask again. Change nothing else in the guide; Task 52 regenerates its vendored copy.
Harness Contract: owns `plugin/skills/research/SKILL.md` launching `name: "spec:spec-research"` with the vendor-mode fallback and the `without-workflow-tool.md` reference.
**Files:**
- `plugin/skills/research/SKILL.md` - new skill
- `plugin/resources/without-workflow-tool.md` - approval condition at the start of the research section
**Verify:** `uv run pytest -q tests/test_research_docs.py -k "tc8_ or tc9_ or tc12_ or tc13_ or tc83_"` `uv run pytest -q tests/test_research_redteam_story2.py`
**Verified by:** Task 47, Task 48

**Acceptance:**
- [x] The skill refuses and points to `/spec:plan` on a failed readiness check
- [x] It asks keep or regenerate before touching an existing `research-tasks.md`
- [x] It shows the task list (with defaulted caps marked) and waits for approval before launching
- [x] The without-workflow guide's research section says, before its first command or agent, that its steps start only after I approved the shown task list
- [x] It launches `spec:spec-research` with the vendor-mode fallback, references `without-workflow-tool.md` and `ck stats begin --kind research`, and always runs `ck progress end`
- [x] It ends with the summary and the plan-or-create question

**Dependencies:** Task 50 (its no-Workflow branch follows the guide's research section, and TC-83 and the red-team read the README and guide text that task writes), Task 47 (its tests are the oracle), Task 48 (its tests are the oracle)
**Complexity:** Medium
**Risk:** normal

---

### Task 52: Register the research skill, agents and workflow, and regenerate the vendored copies
**Status:** Done
**Track:** impl
**Requirements:** 11.2
**Description:** In `src/claude_kiro/plugin.py` (lines 31-64), make these registrations:
- `SKILLS` += `"research"`.
- `AGENT_ROLES` += `"researcher": "researcher"` and `"verifier": "verifier"` (this generates `ck-researcher.md` and `ck-verifier.md`).
- `VENDOR_MAP` += `(RESEARCH_WORKFLOW, "workflows/spec-research.js")`, importing the constant from `paths.py`.
Then run `uv run ck vendor` so `.claude/` (skills, agents, workflows, hook settings) matches the plugin source, and commit the regenerated copies. Make sure the vendored hook settings carry the `research-ledger` entries from `HOOK_SETTINGS`.
Harness Contract: owns the generated `ck-researcher.md` and `ck-verifier.md` and the vendored `.claude/` copies.
**Files:**
- `src/claude_kiro/plugin.py` - `SKILLS`, `AGENT_ROLES`, `VENDOR_MAP`
- `.claude/` vendored copies - regenerated by `uv run ck vendor`
**Verify:** `uv run ck vendor` `uv run pytest -q tests/test_plugin.py tests/test_research_registration.py`
**Verified by:** Task 26

**Acceptance:**
- [x] `vendor_files()` includes the research skill, `spec-research.js`, and the researcher and verifier agents
- [x] The `.claude/` dogfood check in `tests/test_plugin.py` passes (the vendored copies equal the plugin source)
- [x] The installed plugin ships `skills/research`, `workflows/spec-research.js`, `agents/researcher.md` and `agents/verifier.md`

**Dependencies:** Task 6 (imports RESEARCH_WORKFLOW from paths.py), Task 27 (vendors the agent files it creates), Task 28 (vendors the hooks.json and runner hook entries it adds), Task 46 (vendors the finished workflow file), Task 49 (vendors the edited skills), Task 50 (vendors the edited output style and resource), Task 51 (vendors the skill it creates), Task 26 (its tests are the oracle)
**Complexity:** Low
**Risk:** normal

---

### Task 53: Probe ticket binding in real Claude Code (Read, WebSearch and WebFetch hooks share one agent_id)
**Status:** Done
**Track:** impl
**Requirements:** 4.3, 4.9, 5.4, 6.1, 6.3, 7.1
**Description:** A one-time spike that settles the Assumption every per-task guarantee rests on. Copy `specs/research-track/explore/q1-hook-sees-subagent-webfetch.sh` to `q2-ticket-binding.sh` and change it: match `Read|WebSearch|WebFetch` on PreToolUse and `WebFetch` on PostToolUse, allow those tools, and run two headless `claude -p` probes. One runs a one-agent Workflow, the other an Agent-tool subagent (the no-Workflow path, 2.9). Each agent Reads a ticket file in the scratch folder, then runs one WebSearch, then one WebFetch. The script writes `specs/research-track/explore/q2-ticket-binding.json`: per probe the events seen (event, tool, `agent_id`, `agent_type`, `session_id`), the transcript path found for that `agent_id`, and `confirmed`, true only when PreToolUse fired for all three tools with one non-empty `agent_id` and the WebFetch PostToolUse carries the same one. Add the result to `EXPLORE.md` as Q2 and remove the matching Still Unknown item.
It needs the `claude` CLI, network and a little model spend, so it runs in-session, not in a sandboxed `ck run`.
When a probe is not confirmed, leave the task open and bring the result to me: the fallback in design.md (a task tag in the WebFetch prompt, searches capped at run level only) leaves searches out of the per-task cap, which PLAN.md D7 decided. Do not edit the JSON by hand.
**Files:**
- `specs/research-track/explore/q2-ticket-binding.sh` - new probe script
- `specs/research-track/explore/q2-ticket-binding.json` - recorded probe result
- `specs/research-track/EXPLORE.md` - Q2 finding
**Verify:** `uv run python -c "import json; d = json.load(open('specs/research-track/explore/q2-ticket-binding.json')); assert d['workflow']['confirmed'] and d['subagent']['confirmed']"`
**Verified by:** None

**Acceptance:**
- [x] The recorded events show PreToolUse for Read, WebSearch and WebFetch with one `agent_id` in a Workflow agent and in an Agent-tool subagent
- [x] The result file is written by the script from the hook log, and names where each agent's transcript was found
- [x] EXPLORE.md Q2 states the result and what it means for D3 and D7

**Dependencies:** None
**Complexity:** Low
**Risk:** normal

---

### Task 54: Test the synthesis checks over the Decision map and the per-claim unverified mark
**Status:** Done
**Track:** test
**Requirements:** 8.1, 8.2, 8.4, NFR-1
**Description:** Implement TC-108, TC-121 and property P-26 (host TC-121) from the post-implementation review (findings R4, V2), through the real `ck gate demo --research --synthesis [--reject] --json`. First change the factory's RESEARCH.md builder in `tests/research_helpers.py` to design.md's format: the Decision map is a table `| Decision | Findings |`, `|---|---|`, then rows `| D<n> | [R<n>.C<m>], ... |` whose unverified claims carry ` (unverified)` right after their citation. Make the same format change to the hand-built Decision map row in `tests/test_research_redteam_story8.py` (`doc()`: `| D1 | R1.C1, R1.C2 |` becomes `| D1 | [R1.C1], [R1.C2] (unverified) |`, and the `.replace(...)` in `test_tc65_redteam_failed_task_id_only_in_the_wrong_section` follows it), changing no assertion, so the story-8 baseline stays a well-formed file under Task 55's rules. TC-108 (`test_tc108_<slug>`): from a passing file, one change at a time (prose line under `## Decision map`; a row with a third cell; a row whose cell holds words and no citation, or is empty; a row citing a claim of an unanswered task; a row citing unverified R1.C2 without its mark; `## Decision map` removed; `## Sources` removed) exits 1 and fails the check design.md names, and the untouched file passes, as does the same file with an added `| D<n> | - |` row for a decision no answered finding informs. TC-121 (`test_tc121_redteam_<slug>`): with R1.C1 unverified and R1.C2 verified, `- X [R1.C1]; Y (unverified) [R1.C2]`, `- X [R1.C1] (https://h/(unverified))`, `` - X [R1.C1] `(unverified)` `` and the Decision map row `| D1 | [R1.C1], [R1.C2] (unverified) |` each fail `synthesis-no-upgrade` naming R1.C1, while `- X [R1.C1] (unverified); Y [R1.C2]` and `- X (unverified) [R1.C1]` pass. P-26 (`test_tc121_p26_<slug>`, Hypothesis, through the CLI, 25 examples): lines citing 1-3 claims with mixed unverified flags, the mark placed next to the right citation, next to another claim's, elsewhere on the line, inside a URL, in backticks, in other cases, or without parentheses, in bullets and Decision map rows; the expected pass/fail comes from a hand-written rule in the test, never from `check_synthesis`. Put P-26 in a `PROPERTIES` map in the file, as the other property files do.
**Files:**
- `tests/test_research_synthesis_checks.py` - new: TC-108, TC-121, P-26
- `tests/research_helpers.py` - RESEARCH.md builder writes the Decision map as a citation table with per-claim marks
- `tests/test_research_redteam_story8.py` - `doc()` Decision map row in the same format (fixture only, no assertion change)
**Verify:** `uv run pytest -q tests/test_research_synthesis_checks.py`
**Verifies:** Task 55 (check_synthesis over the Decision map, sections and per-claim marks)

**Acceptance:**
- [x] Written from requirements 8.1, 8.2, 8.4 and design.md's RESEARCH.md rules; real `ck gate --synthesis` on real files
- [x] The P-26 oracle is written by hand in the test
- [x] Fails before Task 55 for the right reason: today prose in the Decision map, a missing section, and a mark in a URL or on another claim all pass

**Dependencies:** Task 1 (factory)
**Complexity:** Medium
**Risk:** normal

---

### Task 55: Check the Decision map, the four sections and the per-claim unverified mark in check_synthesis
**Status:** Done
**Track:** impl
**Requirements:** 8.1, 8.2, 8.4, NFR-1
**Description:** In `src/claude_kiro/research_gate.py` `check_synthesis`, apply design.md's RESEARCH.md rules (findings R4, V2):
- All four `## ` sections must be present; a missing one fails `synthesis-cites` naming it (8.1).
- Under `## Decision map` every non-empty line is the header, the `|---|` separator, or a row `| D<n> | <citations> |` whose second cell holds only `[R<n>.C<m>]` citations (each optionally with `(unverified)` directly before or after it) separated by commas, at least one, each resolving to a claim of an answered task, or a row `| D<n> | - |` for a decision no answered finding informs (8.1); anything else fails `synthesis-cites` (8.4).
- For every cited claim that is `unverified` in its finding, in `## Findings by theme` and in `## Decision map`, require the literal `(unverified)` directly before or after that claim's own citation with only spaces between, outside URLs and backtick code spans; otherwise `synthesis-no-upgrade` fails naming the claim (8.2, NFR-1). The substring anywhere else on the line no longer counts.
Keep the rules line-based and deterministic (NFR-2). The existing Findings-by-theme and Still-unknown rules are unchanged.
**Files:**
- `src/claude_kiro/research_gate.py` - `check_synthesis` Decision map, section-presence and per-claim mark rules
**Verify:** `uv run pytest -q tests/test_research_synthesis_checks.py tests/test_research_gate.py tests/test_research_redteam_story4.py tests/test_research_redteam_story8.py tests/test_research_e2e.py`
**Verified by:** Task 54

**Acceptance:**
- [x] Prose, an extra cell, or an empty or worded cell instead of citations or `-` in `## Decision map` fails `synthesis-cites`, and a `| D<n> | - |` row passes; a missing section fails it naming the section
- [x] An unverified claim cited in the Decision map or a bullet without its own adjacent mark fails `synthesis-no-upgrade`; a mark in a URL, in a code span or next to another claim does not count
- [x] Existing passing RESEARCH.md fixtures still pass after the factory change in Task 54

**Dependencies:** Task 54 (its tests are the oracle), Task 41 (edits the check_synthesis it wrote)
**Complexity:** Medium
**Risk:** normal

---

### Task 56: Test the verifier's fetch scope at the hook (no search, cited URLs from the bind snapshot)
**Status:** Done
**Track:** test
**Requirements:** 4.3, 5.17, 6.9
**Description:** Implement TC-112, TC-113 and property P-27 (host TC-113) from the review (findings D1, V3), through the real `ck --hook research-ledger` and `ck gate --research`. TC-113 (`test_tc113_<slug>`): with R1 cap 50 and run cap 500, so no cap binds, a verifier bound to R1 whose finding cites URL A: its WebSearch, its WebFetch of URL B cited only by R2, and its WebFetch of A with an added query are denied with the deny shape and a reason naming the verifier rule (not a cap), each recorded `blocked`; its WebFetch of A is allowed and recorded `call`. TC-112 (`test_tc112_<slug>`): after the verifier's ticket Read, the first `bind` event carries `cited` = [normalized A]; the finding is then edited to add S2 with URL B and C1 re-pointed to S2, the verifier Reads its ticket again and fetches B: denied and recorded `blocked`, A still allowed; `ck gate --research R1` with a `supported` verdict on S2 fails `claims-have-verdict` with "no verifier fetch of" B. P-27 (`test_tc113_p27_<slug>`, Hypothesis on `research_ledger.decide_call`, 200 examples): every verifier WebSearch is denied, and a verifier WebFetch is allowed only when its URL equals a snapshot URL by TC-101's fixed table (copied into the test, not `normalize_url`); generator over another task's cited URL, added query, trailing slash on a non-empty path, http vs https, another path, path case, and the TC-101-equal forms. Put P-27 in a `PROPERTIES` map.
**Files:**
- `tests/test_research_verifier_scope.py` - new: TC-112, TC-113, P-27
**Verify:** `uv run pytest -q tests/test_research_verifier_scope.py`
**Verifies:** Task 57 (bind-time cited snapshot and verifier fetch scope)

**Acceptance:**
- [x] Caps are set far above the call count, so a deny can only come from the verifier rule
- [x] Real hook processes and real gate on real files; P-27's URL equality comes from TC-101's table
- [x] TC-112 fails before Task 57 because the hook reads the live finding for the verifier's scope today

**Dependencies:** Task 1 (factory, hook wrapper)
**Complexity:** Medium
**Risk:** safety (verifies the hook rule that keeps the verifier from searching or swapping sources)

---

### Task 57: Snapshot the cited URLs at the verifier's bind and scope its fetches to the snapshot
**Status:** Done
**Track:** impl
**Requirements:** 4.3, 5.17, 6.9
**Description:** Finding D1. In `src/claude_kiro/hooks/research_ledger.py`, when a PreToolUse Read binds a verifier ticket, parse the Sources block of that task's `research/R<n>.md` and write the normalized URLs into the `bind` event as `cited` (`[]` when the finding is missing or does not parse). For a verifier's WebFetch/WebSearch, pass `decide_call` the `cited` of that agent's **first** verifier `bind` to the task in the run's ledger, never the live finding file (`cited_urls_for` stops being used for the decision). In `src/claude_kiro/research_ledger.py` add the reader for that snapshot and remove the unused `ActiveRun.cited_urls` field, matching design.md (Hook ledger, ActiveRun, `decide_call` row). A second ticket Read writes a `bind` but does not widen the scope.
**Files:**
- `src/claude_kiro/hooks/research_ledger.py` - write `cited` on the verifier bind; scope verifier calls to the first bind's snapshot
- `src/claude_kiro/research_ledger.py` - snapshot reader; drop `ActiveRun.cited_urls`
**Verify:** `uv run pytest -q tests/test_research_verifier_scope.py tests/test_research_hook.py tests/test_research_hook_properties.py tests/test_research_redteam_story6.py tests/test_research_gate.py`
**Verified by:** Task 56

**Acceptance:**
- [x] A verifier `bind` event carries `cited`, the normalized Sources URLs at bind time
- [x] A verifier fetch of a URL added to the finding after its bind is denied, also after a second ticket Read
- [x] Researcher calls and the existing cap, attribution and write-failure behaviour are unchanged

**Dependencies:** Task 56 (its tests are the oracle), Task 28 (edits the hook it wrote)
**Complexity:** Medium
**Risk:** safety (enforces the verifier's fetch scope, 4.3, before each call runs)

---

### Task 58: Red-team research agent writes when unbound, bound to two tasks, or in a plugin-mode subdirectory
**Status:** Done
**Track:** test
**Requirements:** 4.9, 6.9
**Description:** Implement TC-114 and TC-117 from the review (findings T1, D3), through the real pre-tool guard. TC-117 (`test_tc117_redteam_<slug>`): during an active run, an agent with no bind and `agent_type` `spec:researcher` (and each of `ck-researcher`, `spec:verifier`, `ck-verifier`) writing `PLAN.md` is denied; an agent that Read both R1's and R2's tickets writing `src/x.py` and `research/R1.md` is denied; an agent with no bind and `agent_type` `workflow-subagent` or `general-purpose`, and the main session, get the decision they get today (the TC-98 cases stay green). TC-114 (`test_tc114_<slug>`): run the guard as `plugin/hooks/hooks.json` does (`ck --hook pre-tool-guard --plugin-hook`) with the payload `cwd` = `<project>/src` and `CLAUDE_PROJECT_DIR` = the project: during an active run, a Write to `specs/demo/research/ledger/<run>.jsonl`, to the marker, and a bound researcher's Write to `PLAN.md` are denied with the research reason; with no active run the same payloads get today's decision.
**Files:**
- `tests/test_research_write_scope.py` - new: TC-114, TC-117
**Verify:** `uv run pytest -q tests/test_research_write_scope.py`
**Verifies:** Task 59 (decide_write for research agents not bound to one task; the plugin-hook check on a live marker)

**Acceptance:**
- [x] Each break is a separate named test, run through the real guard command
- [x] Fails before Task 59: today an agent bound to two tasks writes anywhere, and in plugin mode from a subdirectory the guard exits before the research block

**Dependencies:** Task 1 (factory, hook wrapper)
**Complexity:** Medium
**Risk:** safety (verifies the guard that keeps web-reading agents from editing project files)

---

### Task 59: Deny writes by research agents not bound to one task, and keep the write guard on in plugin-mode subdirectories
**Status:** Done
**Track:** impl
**Requirements:** 4.9, 6.9
**Description:** Findings T1 and D3, as design.md states them.
- `src/claude_kiro/research_ledger.py`: add `RESEARCH_AGENT_TYPES = ("spec:researcher", "ck-researcher", "spec:verifier", "ck-verifier")` and the `agent_type: Optional[str] = None` argument of `decide_write`. Deny every write when the attribution reason is "bound to more than one task", or when the caller has no bind and `agent_type` is in `RESEARCH_AGENT_TYPES`, with "research agent not bound to one task may not write". Other unbound callers keep today's decision.
- `src/claude_kiro/hooks/pre_tool_guard.py`: pass the payload's `agent_type` to `decide_write`; compute "bound to more than one task" across all live runs, as the ledger hook does (6.8).
- `src/claude_kiro/cli/main.py`: the `--plugin-hook` ck-project check also passes `pre-tool-guard` when a live research marker exists under `checkout_root(cwd)` or `checkout_root(CLAUDE_PROJECT_DIR)`; when it passes only for that reason, the guard runs its research write block and nothing else.
**Files:**
- `src/claude_kiro/research_ledger.py` - `RESEARCH_AGENT_TYPES`; `decide_write` takes `agent_type`
- `src/claude_kiro/hooks/pre_tool_guard.py` - passes `agent_type`; research-block-only mode
- `src/claude_kiro/cli/main.py` - plugin-hook project check passes `pre-tool-guard` on a live marker
**Verify:** `uv run pytest -q tests/test_research_write_scope.py tests/test_research_redteam_story4.py tests/test_guard_postcheck.py tests/test_research_hook.py`
**Verified by:** Task 58

**Acceptance:**
- [x] A research agent bound to two tasks, or unbound with a research `agent_type`, is denied every write during a live run
- [x] In plugin mode with the cwd in a subdirectory, writes to the ledger, marker or tickets are denied during a live run
- [x] With no live run, every existing pre-tool-guard decision is unchanged, and the TC-98 cases still pass

**Dependencies:** Task 58 (its tests are the oracle), Task 57 (both edit src/claude_kiro/research_ledger.py), Task 30 (edits the guard block it wrote)
**Complexity:** Medium
**Risk:** safety (permission enforcement that keeps web-reading agents from editing project files)

---

### Task 60: Test the gate's default task set, re-run tickets, and a refuted claim marked by the verifier
**Status:** Done
**Track:** test
**Requirements:** 5.1, 2.8, 6.3, 4.5, 5.6, 5.7, 8.2, 8.5, 8.6, NFR-1
**Description:** Implement TC-116, TC-118, TC-106 and the CLI half of TC-110 from the review (findings D7, T2, R1, R5) in `tests/test_research_review_cli.py`. TC-116 (`test_tc116_<slug>`): R1 with a passing finding, R2 with no finding file; `ck gate demo --research --json` with no task named exits 0 with `tasks` `["R1"]` and no `R2 finding-present` check; with `R2` named it exits 1. TC-118 (`test_tc118_<slug>`): with R1 answered and R2 not, `ck progress begin demo --kind research --json` gives tickets for R1 and R2, only R2 is open in the progress start, and a researcher that Reads R1's ticket has its next WebFetch recorded with `task: "R1"` (pins the as-built Task 21/46 activation). TC-106 (`test_tc106_<slug>`): C1 supported with full researcher and verifier proof (a researcher fetch is needed for `sources-fetched` once Task 72 lands, 5.18), C2 refuted and marked `"unverified": true` as the verify prompt now says: the gate exits 0 with `supported` 1 and `unverified` 1; unmarked, it exits 1 on `verdicts-support` naming C2; a RESEARCH.md stating C2 without its mark fails `synthesis-no-upgrade` and is renamed with `--reject`, and one that marks and lists it passes. TC-110 CLI half (`test_tc110_<slug>`): a RESEARCH.md citing R1's claims, gated when R1 is no longer answered, exits 1 and is renamed to `RESEARCH.rejected.md` with `--reject`.
**Files:**
- `tests/test_research_review_cli.py` - new: TC-106, TC-110 (CLI), TC-116, TC-118
**Verify:** `uv run pytest -q tests/test_research_review_cli.py`
**Verifies:** Task 61 (TC-116); TC-106, TC-110 and TC-118 pin behaviour already built by Tasks 21, 41 and 46

**Acceptance:**
- [x] Real `ck gate`, `ck progress begin` and hook processes on real files
- [x] TC-116 fails before Task 61: today an unstarted task fails `finding-present` when no task is named

**Dependencies:** Task 1 (factory, hook and gate wrappers)
**Complexity:** Medium
**Risk:** normal

---

### Task 61: Check only tasks with a finding when `ck gate --research` names none
**Status:** Done
**Track:** impl
**Requirements:** 5.1
**Description:** Finding D7. In `src/claude_kiro/cli/main.py` `_gate_research`, when no task id is given and `--synthesis` is not set, check every task of `research-tasks.md` whose `research/R<n>.md` exists, not every task (5.1, design.md CLI block). Named ids keep today's behaviour (a named task with no finding fails `finding-present`).
**Files:**
- `src/claude_kiro/cli/main.py` - `_gate_research` default set filtered by finding existence
**Verify:** `uv run pytest -q tests/test_research_review_cli.py -k tc116_` `uv run pytest -q tests/test_research_gate.py tests/test_research_gate_isolation.py`
**Verified by:** Task 60

**Acceptance:**
- [x] With no task named, a task without a finding file is not checked and does not fail the gate
- [x] A named task without a finding still fails `finding-present`

**Dependencies:** Task 60 (its tests are the oracle), Task 59 (both edit src/claude_kiro/cli/main.py)
**Complexity:** Low
**Risk:** normal

---

### Task 62: Test the workflow's verify and synthesis prompts and the no-answered synthesis gate
**Status:** Done
**Track:** test
**Requirements:** 4.2, 4.5, 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 2.8, NFR-1
**Description:** Implement TC-107, TC-109 and the workflow half of TC-110 from the review (findings R1, D2, R4, R5) in `tests/js/spec_research_review.test.mjs`, with `runWorkflow` and the research stub. TC-107 (`tc107_ ...`): `prompts['verify R1']` and `plugin/agents/verifier.md` both tell the verifier to set `"unverified": true` on every claim it judged refuted or unreachable; any "edit nothing else" in the prompt comes after that instruction and excepts it. TC-109 (`tc109_ ...`): `prompts['synthesis']` asks for `## Decision map` as a table of decision id to `[R<n>.C<m>]` citations only, no prose, and for `(unverified)` directly next to each unverified claim's citation in the Decision map and the bullets. TC-110 (`tc110_ ...`, revised by review decision C1.1): a re-run of R1 whose gate fails, R2 never started, no task answered: one `synthesis` agent call whose prompt names `RESEARCH.md`, lists no finding file, lists R1 and R2 with their reasons for `## Still unknown`, and asks for a `| D<n> | - |` Decision map row per plan decision; then one `gate synthesis` call whose argv holds `--synthesis --reject`, with `result.synthesis` built from its answer (`written: true`); the same calls whether or not an earlier RESEARCH.md exists. When the `synthesis` agent throws, `gate synthesis` still runs with `--reject`, and a failing answer gives `{written: false, gateOk: false, rejectedTo: 'RESEARCH.rejected.md'}`.
**Files:**
- `tests/js/spec_research_review.test.mjs` - new: TC-107, TC-109, TC-110 (workflow)
**Verify:** `node tests/js/spec_research_review.test.mjs`
**Verifies:** Task 63 (verify prompt, synthesis prompt, no-answered synthesis gate)

**Acceptance:**
- [x] Reads the real script and agent file; no copies of the prompt text
- [x] Fails before Task 63: today the verify prompt says "edit nothing else" without the mark, the synthesis prompt asks for prose in the Decision map, and with nothing answered no synthesis agent and no gate run

**Dependencies:** Task 2 (researchStub, runWorkflow)
**Complexity:** Medium
**Risk:** normal

---

### Task 63: Align the workflow's verify and synthesis prompts with 4.5 and 8.4, and gate a stale RESEARCH.md
**Status:** Not Started
**Track:** impl
**Requirements:** 4.5, 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 2.8, NFR-1
**Description:** In `plugin/workflows/spec-research.js` (findings R1, D2, R4, R5; review decision C1.1), as design.md's verifier prompt contract, synthesis prompt contract and "No answered task" paragraph state:
- `verifyPrompt`: write the verdicts into the Verification block, then set `"unverified": true` in the Claims block on every claim judged refuted or unreachable, and change nothing else.
- `synthesisPrompt`: `## Decision map` is a table `| Decision | Findings |` with rows `| D<n> | [R<n>.C<m>], ... |` and no prose; each unverified claim's citation carries `(unverified)` directly next to it, there and in Findings by theme.
- With no answered task (design.md "No answered task", decision C1.1): remove the `if (!answeredList.length)` branch that skips synthesis. The synthesis agent runs with no finding files and the still-unknown list, and the prompt asks it, in that case, for a `| D<n> | - |` Decision map row for each plan decision (the decision ids the prompt already names from the tasks' Informs), no claim in Findings by theme or Sources, and every question under `## Still unknown`; it writes `RESEARCH.md`, replacing an earlier one. Then `gate synthesis` runs with `--synthesis --reject` as for any run, and `synthesis` is built from its answer (`written` from the agent's answer, so an agent error leaves `written: false` while the gate still checks, and renames, an earlier file).
Then run `uv run ck vendor` so `.claude/workflows/spec-research.js` matches.
**Files:**
- `plugin/workflows/spec-research.js` - verify prompt, synthesis prompt, no-answered synthesis gate
- `.claude/workflows/spec-research.js` - vendored copy regenerated by `uv run ck vendor`
**Verify:** `node tests/js/spec_research_review.test.mjs` `node tests/js/spec_research_prompts.test.mjs` `node tests/js/spec_research_real_ck.test.mjs` `uv run pytest -q tests/test_plugin.py`
**Verified by:** Task 62

**Acceptance:**
- [ ] The verify prompt and `plugin/agents/verifier.md` agree on marking refuted and unreachable claims `unverified`
- [ ] The synthesis prompt asks for the Decision map table the gate checks
- [ ] A run that ends with nothing answered still writes RESEARCH.md with the still-unknown list and gates it with `--reject`; a stale file left by an errored synthesis agent is gated and renamed
- [ ] The vendored copy is byte-identical to the plugin script

**Dependencies:** Task 62 (its tests are the oracle), Task 55 (the real-ck E2E's synthesis gate checks the new Decision map format), Task 46 (edits the workflow it wrote)
**Complexity:** Medium
**Risk:** normal

---

### Task 64: Test the research skill's run call cap, its run-end order, and the plan skill's rejected-file rule
**Status:** Done
**Track:** test
**Requirements:** 2.1, 2.2, 1.8, 7.2, 6.1, 7.1, 8.6, 1.5
**Description:** Implement TC-111, TC-115 and TC-119 from the review (findings R7, D5, T5) in `tests/test_research_docs_review.py`, in the `tests/test_skill_contracts.py` style (anchors and order by position, no copies of the text). TC-111 (`test_tc111_<slug>`): the research skill's step 3 approval list names the run call cap beside the task caps and the run spend cap, and says a defaulted run call cap is marked as defaulted. TC-115 (`test_tc115_<slug>`): `ck progress end` in step 6 is run only after the Workflow returns its result (or the launch failed or was refused), stated before the command by position. TC-119 (`test_tc119_<slug>`): the plan skill's resume step reads `RESEARCH.md` and says never to cite `RESEARCH.rejected.md` (8.6).
**Files:**
- `tests/test_research_docs_review.py` - new: TC-111, TC-115, TC-119
**Verify:** `uv run pytest -q tests/test_research_docs_review.py`
**Verifies:** Task 65 (TC-111, TC-115); TC-119 pins the rejected-file rule Task 49 already shipped

**Acceptance:**
- [x] Reads the real shipped skill files; order assertions use positions
- [x] TC-111 and TC-115 fail before Task 65

**Dependencies:** None
**Complexity:** Low
**Risk:** normal

---

### Task 65: Show the run call cap at approval and end the run only after the Workflow returns
**Status:** Done
**Track:** impl
**Requirements:** 2.1, 2.2, 1.8, 7.2, 6.1, 7.1
**Description:** In `plugin/skills/research/SKILL.md` (findings R7, D5), as design.md's slash-command steps 3 and 6 state: step 3's approval list shows the run call cap beside the task caps and the run spend cap, marked as defaulted when PLAN.md set none; step 6 starts "Only after the Workflow returns its result (or the launch failed or was refused, or the no-Workflow path has ended)", and step 5 says the skill waits for the Workflow's result after telling me it is running. Then run `uv run ck vendor` so the vendored command matches.
**Files:**
- `plugin/skills/research/SKILL.md` - run call cap in the approval list; step 6 waits for the Workflow result
- `.claude/commands/spec/research.md` - vendored copy regenerated by `uv run ck vendor`
**Verify:** `uv run pytest -q tests/test_research_docs_review.py tests/test_research_docs.py tests/test_research_redteam_story2.py tests/test_plugin.py`
**Verified by:** Task 64

**Acceptance:**
- [x] The approval list names the run call cap and marks it when defaulted
- [x] `ck progress end` is reached only after the Workflow returns or the launch did not happen
- [x] Existing research skill contract and red-team tests still pass

**Dependencies:** Task 64 (its tests are the oracle), Task 51 (edits the skill it wrote)
**Complexity:** Low
**Risk:** normal

---

### Task 66: Test the implement workflow against the real `ck plan` unknown-track output
**Status:** Done
**Track:** test
**Requirements:** 10.3
**Description:** Implement TC-120 from the review (finding V1) in `tests/js/spec_implement_track_capture.test.mjs`. Build the TC-77 fixture (a `tasks.md` with Task 2 `**Track:** research`) in a temp repo, run the real `ck plan calc --json` (`python -m claude_kiro.cli` through `execFile`), and record its exit code, stdout and stderr. Feed that exact capture into `plugin/workflows/spec-implement.js`'s plan step twice: through the direct-ck path (the runner returns what `runCk` would build from that process) and through the thin-runner result shape (`{exitCode, json}` from the printed JSON). Assert the capture holds `has unknown Track` and a `trackError` key, and that in both paths no task agent starts and no fallback schedule is used. Export the phrase once (for example from a small shared JSON or module the Python TC-77 assertion also reads) so the two tests cannot drift. Test names `tc120_ ...`.
**Files:**
- `tests/js/spec_implement_track_capture.test.mjs` - new: TC-120
- the shared phrase file (for example `tests/js/track_error_phrase.json`) - new: the `has unknown Track` phrase, read by both tests
- `tests/test_research_tracks.py` - TC-77's message assertion reads the shared phrase (no other change)
**Verify:** `node tests/js/spec_implement_track_capture.test.mjs` `uv run pytest -q tests/test_research_tracks.py -k tc77_`
**Verifies:** Task 67 (`ck plan --json` track error JSON; runPlan reads the real output)

**Acceptance:**
- [x] The plan answer fed to the workflow is captured from the real CLI in the test run, not hand-written
- [x] Fails before Task 67: the direct path drops stdout, so the error text never reaches `runPlan`

**Dependencies:** Task 2 (runWorkflow loader)
**Complexity:** Medium
**Risk:** normal

---

### Task 67: Print the track error as JSON from `ck plan --json` and match it in the implement workflow
**Status:** Done
**Track:** impl
**Requirements:** 10.3
**Description:** Finding V1, as design.md 10.3 states. In `src/claude_kiro/cli/worktree.py` `_plan`, when `validate_tracks` raises and `--json` is set, print `{"error": "<TrackError message>", "trackError": [["<task>", "<track>"], ...]}` on stdout and exit 2; without `--json` keep the plain message. In `plugin/workflows/spec-implement.js`, have `runPlan` treat a plan answer with a `trackError` key as the final track error (keep the `has unknown Track` match as a fallback) and make sure the direct-ck path keeps stdout JSON for a non-zero exit. Then run `uv run ck vendor` so `.claude/workflows/spec-implement.js` matches.
**Files:**
- `src/claude_kiro/cli/worktree.py` - `ck plan --json` prints the track error as JSON
- `plugin/workflows/spec-implement.js` - `runPlan` matches `trackError`; direct path keeps stdout JSON on failure
- `.claude/workflows/spec-implement.js` - vendored copy regenerated by `uv run ck vendor`
**Verify:** `node tests/js/spec_implement_track_capture.test.mjs` `node tests/js/spec_implement_unknown_track.test.mjs` `uv run pytest -q tests/test_research_tracks.py tests/test_plugin.py`
**Verified by:** Task 66

**Acceptance:**
- [x] `ck plan calc --json` on an unknown Track exits 2 with the error JSON and no plan
- [x] The implement workflow stops on the real output through both the direct and the thin-runner paths
- [x] Other plan failures keep today's retry and fallback

**Dependencies:** Task 66 (its tests are the oracle), Task 35 (edits the `_plan` track check it wrote)
**Complexity:** Medium
**Risk:** normal

---

### Task 68: Give the misnamed research tests their host TC ids
**Status:** Done
**Track:** test
**Requirements:** 3.1, 3.4, 4.3, 4.5, 5.2, 5.4, 5.6, 5.7, 5.8, 5.15, 6.3, 6.4, 6.5, 7.1, 7.2, 7.3, 7.8
**Description:** Finding T7 and review decision V3. Rename, without changing any test body: in `tests/test_research_hook_properties.py`, `test_p18_*` to `test_tc50_p18_*`, `test_p19_*` to `test_tc58_p19_*`, `test_p21_*` to `test_tc51_p21_*` (hosts from Task 7); in `tests/test_research_plan_properties.py`, `test_p1_*` and `test_p6_*` to `test_tc20_p1_*` / `test_tc20_p6_*`, `test_p4_*` to `test_tc19_p4_*` (hosts from Task 5); in `tests/test_research_redteam_story4.py`, the gate-path controls `test_redteam_story4_control_supported_claim_passes`, `test_redteam_story4_control_mismatched_refuted_verdict_is_ignored` and `test_redteam_story4_control_unverified_refuted_claim_passes_the_gate` to `test_tc30_redteam_control_*` (TC-30: an unverified claim beside a proven one passes, exit 0) and the synthesis control `test_redteam_story4_control_honest_synthesis_passes` to `test_tc94_redteam_control_honest_synthesis_passes` (TC-94: a well-formed RESEARCH.md passes, exit 0), not to TC-29, whose row is the failing case (exit 1) the controls are the passing counterpart of; `tests/test_research_plan_cli.py`'s `test_caps_default_is_shown_and_listed` keeps its name (not TC-64: that row's Scenario states the single threshold 1, from "cap + 1", which the test's default-cap values 80 and 120 would mismatch in the row-fidelity check; changed 2026-12-23 under the plan's authority over test wiring); in `tests/test_research_gate_properties.py` (hosts from Task 9), `test_p11_*` to `test_tc39_p11_*`, `test_p12_*` to `test_tc49_p12_*`, `test_p13_*` to `test_tc30_p13_*`, both `test_p14_*` to `test_tc96_p14_*` (TC-96: a verdict naming another claim's source fails, a matching `refuted` fails, and only adding the matching supported verdict passes, 5.15 and 5.6; not to TC-29, whose Scenario states the single threshold 1 that the properties' generator bounds `min_claims=2` and `max_claims=8` would mismatch), `test_p15_*` to `test_tc41_p15_*`, `test_p17_*` to `test_tc24_p17_*`. Update any `PROPERTIES` map entry that names a renamed test.
One body change, from review decision V3 (P-18 narrowed in test-plan.md): in `tests/test_research_hook_properties.py`, `_p18_cases` draws the generator domain the new P-18 row states (researcher calls of both tools; verifier calls only as WebFetch of a URL in its cited snapshot), instead of drawing a WebSearch for a verifier and turning it into a WebFetch inside the test; the assertion `allowed_t = min(req_t, cap_t)` and the settings do not change.
**Files:**
- `tests/test_research_hook_properties.py` - P-18, P-19, P-21 renamed to their host TCs; P-18's generator draws the narrowed domain (V3)
- `tests/test_research_plan_properties.py` - P-1, P-4, P-6 renamed to their host TCs
- `tests/test_research_redteam_story4.py` - gate-path control cases renamed to tc30, the honest-synthesis control to tc94
- `tests/test_research_gate_properties.py` - P-11 to P-15 and P-17 renamed to their host TCs (P-16 lives elsewhere and is not renamed)
**Verify:** `uv run pytest -q tests/test_research_hook_properties.py tests/test_research_plan_properties.py tests/test_research_redteam_story4.py tests/test_research_plan_cli.py` `uv run pytest -q tests/test_research_gate_properties.py -k "not p11_"`
**Verifies:** Task 6 (P-1, P-4, P-6 by name), Task 8 (P-18, P-19, P-21 by name), Task 10 (P-11 to P-15 and P-17 by name), Task 41 (story-4 controls by name)

**Acceptance:**
- [x] No test body, assertion or setting changes except the P-18 generator domain (V3); only names otherwise
- [x] `ck lint research-track` reports none of these tests as having no TC id

**Dependencies:** None
**Complexity:** Low
**Risk:** normal

---

### Task 69: Test that a capped researcher's finding is still verified and gated, and that the researcher leaves a verifier reserve
**Status:** Not Started
**Track:** test
**Requirements:** 3.3, 7.7, 5.14, 2.7
**Description:** Review decisions D6 (the gate is the only judge) and D4 (soft verifier reserve). Implement TC-122 and the workflow half of TC-123 in `tests/js/spec_research_cap.test.mjs` with `runWorkflow` and the research stub, the CLI and agent-file half of TC-123 in `tests/test_research_budget.py`, and change the existing TC-17 cases that pin the old rule (approved by the user with D6), changing no other assertion:
- `tests/js/spec_research.test.mjs` `tc17_ ...`: the thrown-researcher case stays; the `capReached: true` case now expects `verify R1` and `gate R1` to run, R1 failed with a `gate:` reason when the stubbed gate fails, and answered (R2 started) when it passes.
- `tests/js/spec_research_redteam_story3.test.mjs`: the two "returns a cap-exhausted result" cases move out of the failure loop into `tc17_redteam` cases asserting the same as above (no claims and a failing `finding-present` gate: failed with that reason; claims and a passing gate: answered).
- `tests/js/spec_research_props.test.mjs`: drop the `capReached: true` form from `failForms`, and add it to the passing forms with an ok gate (answered) and with each bad gate (failed), so the property states that `capReached` never changes `taskOutcome`.
TC-122 (`tc122_ ...`): as the test-plan row. TC-123 (`tc123_ ...` in JS, `test_tc123_<slug>` in Python): `prompts['research R1']` and `plugin/agents/researcher.md` tell the researcher to leave a verifier reserve (at least one call per source it intends to cite, never less than a third of the cap) and do not say the hook blocks it below the cap; the researcher ticket written by the real `ck progress begin demo --kind research --json` for R1 with cap 80 has `Verifier reserve: 27` and the rule; the verifier ticket has no reserve line.
**Files:**
- `tests/js/spec_research_cap.test.mjs` - new: TC-122, TC-123 (workflow prompt)
- `tests/test_research_budget.py` - new: TC-123 (ticket file, researcher.md)
- `tests/js/spec_research.test.mjs` - TC-17 capped case follows 3.3/7.7 as changed
- `tests/js/spec_research_redteam_story3.test.mjs` - capped cases follow 3.3/7.7 as changed
- `tests/js/spec_research_props.test.mjs` - `capReached` is not a failure form
**Verify:** `node tests/js/spec_research_cap.test.mjs` `uv run pytest -q tests/test_research_budget.py`
**Verifies:** Task 70 (taskOutcome and runTask ignore capReached; researcher reserve in prompt, ticket and agent file)

**Acceptance:**
- [ ] Written from requirements 3.3 and 7.7 as changed on 2026-12-22 and design.md "A capped researcher" and "Researcher budget contract"; reads the real script, agent file and ticket, no copies of the text
- [ ] The changed TC-17 cases change only what the D6 decision changes
- [ ] Fails before Task 70: today a capped researcher fails the task with reason `cap` and no verify or gate call, and no text mentions a verifier reserve

**Dependencies:** Task 2 (researchStub, runWorkflow), Task 1 (factory), Task 63 (its Verify runs `tests/js/spec_research.test.mjs`, whose TC-17 case this task changes, so it lands after Task 63)
**Complexity:** Medium
**Risk:** safety (verifies the budget and answered rules, 7.7 and NFR-1, that decide whether capped claims can count)

---

### Task 70: Let the gate judge a capped researcher's finding, and tell the researcher to leave a verifier reserve
**Status:** Not Started
**Track:** impl
**Requirements:** 3.3, 7.7, 5.14, 2.7
**Description:** As design.md "A capped researcher" and "Researcher budget contract" state (review decisions D6, D4).
- `plugin/workflows/spec-research.js`: in `runTask`, run the verifier and the gate whenever the researcher answered without an error, whatever `capReached` says; in `taskOutcome`, drop the `capReached` failure, so a task fails only on an agent error, a missing verifier answer or a gate failure. In `researchPrompt`, replace "stop researching, set capReached to true" with: leave a verifier reserve (stop searching and fetching while at least one call per source you intend to cite, and never less than a third of the cap, remains; the ticket gives the number), and if a call is still denied for the cap, set capReached, mark what is left unverified and return the finding.
- `plugin/agents/researcher.md`: the same reserve rule.
- `src/claude_kiro/research_ledger.py` `activate`: the researcher ticket body adds `Verifier reserve: <ceil(cap/3)>` and the rule; the verifier ticket is unchanged.
Then run `uv run ck vendor` so the vendored workflow and agent match.
**Files:**
- `plugin/workflows/spec-research.js` - capped researcher still verified and gated; `taskOutcome` without the cap failure; reserve in the research prompt
- `plugin/agents/researcher.md` - verifier reserve rule
- `src/claude_kiro/research_ledger.py` - researcher ticket body with the reserve
- `.claude/workflows/spec-research.js`, `.claude/agents/ck-researcher.md` - vendored copies regenerated by `uv run ck vendor`
**Verify:** `node tests/js/spec_research_cap.test.mjs` `uv run pytest -q tests/test_research_budget.py` `node tests/js/spec_research.test.mjs` `node tests/js/spec_research_props.test.mjs` `node tests/js/spec_research_redteam_story3.test.mjs` `node tests/js/spec_research_prompts.test.mjs` `node tests/js/spec_research_real_ck.test.mjs` `uv run pytest -q tests/test_research_hook.py tests/test_research_registration.py tests/test_plugin.py`
**Verified by:** Task 69

**Acceptance:**
- [ ] A researcher answer with `capReached: true` is verified and gated; the task is answered exactly when the gate passes
- [ ] The research prompt, `researcher.md` and the researcher ticket state the verifier reserve; the hook's cap decisions are unchanged (7.3)
- [ ] The vendored copies are byte-identical to the plugin sources

**Dependencies:** Task 69 (its tests are the oracle), Task 63 (both edit plugin/workflows/spec-research.js), Task 59 (both edit src/claude_kiro/research_ledger.py)
**Complexity:** Medium
**Risk:** safety (changes when a capped task counts as answered, 7.7, and the budget text that protects verification)

---

### Task 71: Test that only the task's researcher can prove a cited source
**Status:** Not Started
**Track:** test
**Requirements:** 5.18, 5.4, 5.17, NFR-1
**Description:** Review decision R2. Implement TC-124 in `tests/test_research_researcher_proof.py` (`test_tc124_<slug>`) through real hook processes and the real `ck gate --research`, as the test-plan row states: with C1 citing URL A and a `supported` verdict, A fetched with 200 by R1's researcher and R1's verifier passes; only by R1's verifier, by one agent bound to R1 as both roles (plus the verifier), or by R2's researcher (plus R1's verifier) each fail `sources-fetched` naming A; a claim the verifier re-points after binding to S2 (URL B, cited by C2 at bind time) fails `sources-fetched` naming B when no researcher fetched B, and passes when R1's researcher had fetched it. Update P-11's oracle in `tests/test_research_gate_properties.py` to the P-11 row as changed: a URL counts as fetched only when an agent bound to the task as its researcher only fetched it (the `verifier_only` fetching role no longer proves a source), changing no generator domain and no other part of the oracle.
**Files:**
- `tests/test_research_researcher_proof.py` - new: TC-124
- `tests/test_research_gate_properties.py` - P-11 oracle: `sources-fetched` needs a researcher-only fetch (5.18)
**Verify:** `uv run pytest -q tests/test_research_researcher_proof.py tests/test_research_gate_properties.py -k "tc124_ or p11_"`
**Verifies:** Task 72 (`sources-fetched` uses `proven_urls(..., role="researcher")`)

**Acceptance:**
- [ ] Real hook processes and real gate on real files; each variant is its own case
- [ ] The P-11 oracle is still written by hand, never derived from `evaluate_task` or `proven_urls`
- [ ] Fails before Task 72: today a fetch by the verifier alone proves a source

**Dependencies:** Task 1 (factory, hook and gate wrappers), Task 68 (both edit tests/test_research_gate_properties.py), Task 55 (its Verify runs tests/test_research_gate_properties.py, whose P-11 oracle this task changes, so it lands after Task 55)
**Complexity:** Medium
**Risk:** safety (verifies the proof rule that keeps a verifier from supplying its own evidence)

---

### Task 72: Count a source as fetched only when the task's researcher fetched it
**Status:** Not Started
**Track:** impl
**Requirements:** 5.18, 5.4, NFR-1
**Description:** Review decision R2, as design.md's Rule details and `proven_urls` row state. In `src/claude_kiro/research_gate.py` `evaluate_task`, compute the URLs that satisfy `sources-fetched` with `proven_urls(events, task, role="researcher")` per ledger file (the existing `_proven` helper with the role), so only fetches by an agent bound to the task as its researcher and never as its verifier count. The verdict rule (5.17, `role="verifier"`) is unchanged. `proven_urls` itself needs no change (its role filter already exists).
**Files:**
- `src/claude_kiro/research_gate.py` - `sources-fetched` uses the researcher role
**Verify:** `uv run pytest -q tests/test_research_researcher_proof.py tests/test_research_gate.py tests/test_research_gate_properties.py tests/test_research_gate_isolation.py tests/test_research_redteam_story5.py tests/test_research_e2e.py tests/test_research_review_cli.py tests/test_research_verifier_scope.py` `node tests/js/spec_research_real_ck.test.mjs`
**Verified by:** Task 71

**Acceptance:**
- [ ] A URL fetched only by the verifier, or by an agent bound to the task as both roles, fails `sources-fetched`
- [ ] Every existing gate, e2e and red-team test still passes (their fixtures fetch as the researcher)

**Dependencies:** Task 71 (its tests are the oracle), Task 55 (both edit src/claude_kiro/research_gate.py), Task 60 (its TC-106 runs in this Verify), Task 56 (its TC-112 runs in this Verify)
**Complexity:** Low
**Risk:** safety (decides what counts as proof of a fetched source, 5.4, NFR-1)

---

### Task 73: Pin the hook's behaviour for a run older than the marker TTL
**Status:** Not Started
**Track:** test
**Requirements:** 6.6, 6.1, 7.1
**Description:** Review decision V5 keeps today's behaviour, recorded in design.md ("A run older than the marker TTL"). Implement TC-125 and TC-126 in `tests/test_research_marker_ttl.py` (`test_tc125_<slug>`, `test_tc126_<slug>`) through the real `ck --hook research-ledger` and `ck progress begin`. The test sets the marker's `started_epoch_s` directly in `.ck/research/active/demo.json` (test setup, not an agent edit): to now - `MARKER_TTL_S` - 1, a bound researcher's PreToolUse WebSearch and WebFetch (one of them past its cap) and PostToolUse WebFetch each exit 0 with empty stdout and add no ledger line, and `ck progress begin demo --kind research --json` then succeeds with a new run key, a fresh marker and tickets, and a fetch after a new ticket Read is recorded in the new ledger; to now - `MARKER_TTL_S` + 60, the first two calls under cap 2 are recorded `call`, the third is denied with the task-cap reason and recorded `blocked`, a PostToolUse 200 is recorded `result`, and a second `ck progress begin` refuses with `research.error`.
**Files:**
- `tests/test_research_marker_ttl.py` - new: TC-125, TC-126
**Verify:** `uv run pytest -q tests/test_research_marker_ttl.py`
**Verifies:** TC-125 and TC-126 pin behaviour already built by Tasks 8, 21 and 28 (`marker_is_live`, `activate`, the hook); no impl task follows

**Acceptance:**
- [ ] Real hook and `ck progress begin` processes on real files; the clock is moved by editing the marker, never by sleeping
- [ ] Both tests pass against the built code (they pin a decision, not a fix); if either fails, report it as a defect instead of changing the test

**Dependencies:** Task 1 (factory, hook wrapper)
**Complexity:** Low
**Risk:** safety (pins when the hook records and caps calls, 6.6, 7.1)

---

### Task 74: Test archiving earlier research files when the task list is regenerated
**Status:** Not Started
**Track:** test
**Requirements:** 2.11, 2.6, 2.7
**Description:** Review decision R3. Implement TC-127, TC-128 and property P-28 (host TC-127) in `tests/test_research_archive.py`. TC-127 (`test_tc127_<slug>`): through the real `ck plan --research demo --archive --json` on real files, as the test-plan row states (all research files moved with identical bytes under `research/archive/<latest run key>/`, ledgers under its `ledger/`; nothing left in place; a newly written research-tasks.md then has no answered task; a second archive gets `-2` and leaves the first untouched; nothing to move gives `archived: null` and no directory; a live marker gives exit 2 and moves nothing). TC-128 (`test_tc128_<slug>`): the research skill's step 2 runs that command on "regenerate" before writing `research-tasks.md` (by position), stops on a nonzero exit, and moves nothing on "keep". P-28 (`test_tc127_p28_<slug>`, Hypothesis on `research_tasks.archive_plan`, 200 examples): the generator and hand-written oracle of the P-28 row; put it in a `PROPERTIES` map.
**Files:**
- `tests/test_research_archive.py` - new: TC-127, TC-128, P-28
**Verify:** `uv run pytest -q tests/test_research_archive.py`
**Verifies:** Task 75 (`archive_plan`, `ck plan --research --archive`, research skill step 2)

**Acceptance:**
- [ ] Byte comparison of every moved file; no file is deleted or overwritten in any case
- [ ] The P-28 oracle is written by hand in the test
- [ ] Fails before Task 75: `--archive` and `archive_plan` do not exist, and the skill does not mention archiving

**Dependencies:** Task 1 (factory)
**Complexity:** Medium
**Risk:** safety (verifies that regenerating never loses or overwrites earlier evidence)

---

### Task 75: Archive earlier research files on regenerate
**Status:** Not Started
**Track:** impl
**Requirements:** 2.11, 2.6, 2.7
**Description:** Review decision R3, as design.md states (`archive_plan` seam, CLI block, slash-command step 2, Error Handling 2.11).
- `src/claude_kiro/research_tasks.py`: pure `archive_plan(entries, run_keys, existing) -> ArchivePlan(dest, moves)`.
- `src/claude_kiro/cli/worktree.py`: `ck plan --research <spec> --archive [--json]` lists the spec directory, refuses (exit 2) while `.ck/research/active/<spec>.json` under `checkout_root(cwd)` is live, creates the destination directory, moves each file with `os.replace` only after checking the target does not exist, and prints `{"archived", "moved"}`; a failed move exits 2 naming the path.
- `plugin/skills/research/SKILL.md` step 2: on "regenerate", run `ck plan --research <spec> --archive --json` first, stop and report on a nonzero exit, then write the new file in step 3; on "keep", move nothing.
Then run `uv run ck vendor` so the vendored command matches.
**Files:**
- `src/claude_kiro/research_tasks.py` - `archive_plan`, `ArchivePlan`
- `src/claude_kiro/cli/worktree.py` - `--archive` for `ck plan --research`
- `plugin/skills/research/SKILL.md` - step 2 archives on regenerate
- `.claude/commands/spec/research.md` - vendored copy regenerated by `uv run ck vendor`
**Verify:** `uv run pytest -q tests/test_research_archive.py tests/test_research_plan_cli.py tests/test_research_plan_properties.py tests/test_research_docs.py tests/test_research_docs_review.py tests/test_research_redteam_story2.py tests/test_plugin.py`
**Verified by:** Task 74

**Acceptance:**
- [ ] Regenerate moves every earlier research file into a fresh `research/archive/<run>/` and overwrites nothing
- [ ] `ck plan --research` without `--archive` is unchanged
- [ ] The vendored command is byte-identical to the plugin skill

**Dependencies:** Task 74 (its tests are the oracle), Task 67 (both edit src/claude_kiro/cli/worktree.py), Task 65 (both edit plugin/skills/research/SKILL.md)
**Complexity:** Medium
**Risk:** safety (moves evidence files; a wrong move would lose or overwrite them)

---

## Dependency Graph

```mermaid
graph TD
  T1[1 Python harness]:::test
  T2[2 Node harness]:::test
  T3[3 P-22 tracks]:::test
  T4[4 track parser]
  T5[5 plan seam props]:::test
  T6[6 research_tasks]
  T7[7 hook seam props]:::test
  T8[8 ledger core]
  T9[9 gate seam props]:::test
  T10[10 gate module]
  T11[11 workflow decision props]:::test
  T12[12 red-team story 8]:::test
  T13[13 decisions block]
  T14[14 principles tests]:::test
  T15[15 principles --research]
  T16[16 reporting tests]:::test
  T17[17 P-23 redaction]:::test
  T18[18 eta history]
  T19[19 analytics]
  T20[20 ck cost research]
  T21[21 progress and eta]
  T22[22 hook tests]:::test
  T23[23 hook perf]:::test
  T24[24 P-20 no-run]:::test
  T25[25 red-team story 6]:::test
  T26[26 registration tests]:::test
  T27[27 agent roles]
  T28[28 research-ledger hook]
  T29[29 red-team story 4]:::test
  T30[30 guard write scope]
  T31[31 plan CLI tests]:::test
  T32[32 track CLI tests]:::test
  T33[33 P-10 parity]:::test
  T34[34 CLI props]:::test
  T35[35 ck plan --research]
  T36[36 gate CLI tests]:::test
  T37[37 gate isolation tests]:::test
  T38[38 Python e2e]:::test
  T39[39 red-team story 5]:::test
  T40[40 red-team story 7]:::test
  T41[41 ck gate --research]
  T42[42 workflow tests]:::test
  T43[43 prompt tests]:::test
  T44[44 workflow real ck]:::test
  T45[45 red-team story 3]:::test
  T46[46 workflow orchestration]
  T47[47 docs tests]:::test
  T48[48 red-team story 2]:::test
  T49[49 plan/create/explore skills]
  T50[50 docs and guide]
  T51[51 research skill]
  T52[52 registration and vendor]
  T53[53 ticket-binding probe]
  T54[54 synthesis check tests]:::test
  T55[55 check_synthesis map and marks]
  T56[56 verifier scope tests]:::test
  T57[57 bind-time cited snapshot]
  T58[58 write scope red-team]:::test
  T59[59 unbound research writes]
  T60[60 review CLI tests]:::test
  T61[61 gate default set]
  T62[62 workflow prompt tests]:::test
  T63[63 workflow prompts and stale RESEARCH.md]
  T64[64 skill text tests]:::test
  T65[65 research skill cap and order]
  T66[66 track capture test]:::test
  T67[67 ck plan track JSON]
  T68[68 test renames]:::test
  T69[69 capped researcher tests]:::test
  T70[70 gate judges capped finding; reserve]
  T71[71 researcher proof tests]:::test
  T72[72 sources-fetched by researcher]
  T73[73 marker TTL tests]:::test
  T74[74 archive tests]:::test
  T75[75 archive on regenerate]

  T1 --> T3 & T5 & T7 & T9 & T12 & T14 & T16 & T17 & T22 & T23 & T24 & T25 & T26 & T29 & T31 & T32 & T33 & T34 & T36 & T37 & T38 & T39 & T40 & T44
  T2 --> T11 & T12 & T16 & T33 & T40 & T42 & T43 & T44 & T45
  T3 --> T4
  T5 --> T6
  T7 --> T8
  T53 --> T8
  T6 --> T10
  T8 --> T10
  T9 --> T10
  T11 --> T13
  T12 --> T13
  T6 --> T15
  T14 --> T15
  T16 --> T19
  T17 --> T19
  T8 --> T20
  T16 --> T20
  T6 --> T21
  T8 --> T21
  T10 --> T21
  T18 --> T21
  T19 --> T21
  T16 --> T21
  T26 --> T27
  T53 --> T28
  T8 --> T28
  T21 --> T28
  T22 --> T28
  T23 --> T28
  T24 --> T28
  T25 --> T28
  T26 --> T28
  T8 --> T30
  T28 --> T30
  T29 --> T30
  T4 --> T35
  T6 --> T35
  T10 --> T35
  T13 --> T35
  T28 --> T35
  T16 --> T35
  T31 --> T35
  T32 --> T35
  T33 --> T35
  T34 --> T35
  T4 --> T41
  T10 --> T41
  T28 --> T41
  T35 --> T41
  T12 --> T41
  T29 --> T41
  T32 --> T41
  T34 --> T41
  T36 --> T41
  T37 --> T41
  T38 --> T41
  T39 --> T41
  T40 --> T41
  T13 --> T46
  T35 --> T46
  T41 --> T46
  T21 --> T46
  T20 --> T46
  T40 --> T46
  T42 --> T46
  T43 --> T46
  T44 --> T46
  T45 --> T46
  T6 --> T49
  T47 --> T49
  T49 --> T50
  T47 --> T50
  T50 --> T51
  T47 --> T51
  T48 --> T51
  T6 --> T52
  T27 --> T52
  T28 --> T52
  T46 --> T52
  T49 --> T52
  T50 --> T52
  T51 --> T52
  T26 --> T52
  T1 --> T54 & T56 & T58 & T60
  T2 --> T62 & T66
  T54 --> T55
  T41 --> T55
  T56 --> T57
  T28 --> T57
  T58 --> T59
  T57 --> T59
  T30 --> T59
  T60 --> T61
  T59 --> T61
  T62 --> T63
  T55 --> T63
  T46 --> T63
  T64 --> T65
  T51 --> T65
  T66 --> T67
  T35 --> T67
  T1 --> T69 & T71 & T73 & T74
  T2 --> T69
  T63 --> T69
  T55 --> T71
  T69 --> T70
  T63 --> T70
  T59 --> T70
  T68 --> T71
  T71 --> T72
  T55 --> T72
  T60 --> T72
  T56 --> T72
  T74 --> T75
  T67 --> T75
  T65 --> T75

  classDef test fill:#e8f4ea,stroke:#3a7d44,color:#1b3d22;
```

## Schedule

There are no waves: each task starts as soon as its own Dependencies are merged, so the plan is the dependency graph above.
- **Ready at start:** Tasks 56, 54, 58, 60, 62, 64, 66, 68, 73, 74 (Tasks 1-53 are Done; Tasks 54-68 come from the 2026-12-22 post-implementation review, Tasks 69-75 from its decisions)
- **Critical path:** Task 54 -> Task 55 -> Task 63 -> Task 69 -> Task 70 (5 of 22 open tasks; the floor on wall-clock time however many agents run)
