# Test Plan: Research Track

Written from `requirements.md` and `PLAN.md` (D1-D17) and from how this repository is tested today, without reading
`design.md`. Where a test needs an interface the requirements do not name, the interface is fixed in the Harness
Contract below. File formats are not fixed here: every on-disk format (research-tasks.md, `R<n>.md`, ledger JSON) is
written and read by tests through one factory module (`tests/research_helpers.py`), so the format design.md picks is
adopted in that one file.

## Strategy

**Levels used**

| Level | What it covers here | How it runs |
|-------|---------------------|-------------|
| CLI integration (Python, the main level) | `ck plan --research`, `ck gate --research`, `ck progress begin|end --kind research`, `ck progress/eta/stats/cost/agents/principles/graph/vendor`, the unknown-track error in `ck plan`/`ck gate` | real `ck` entry point: `subprocess` (`python -m claude_kiro.cli`, as `stats_helpers.ck_sub`) or `click.testing.CliRunner` on `claude_kiro.cli.main.cli` (as `test_agents.py`), in `tmp_path` git repos with real files |
| Hook integration (Python) | the fetch-ledger/cap hook: recording, attribution, blocking, no-run pass-through, write failure, two runs | the real hook entry point: `ck --hook <research hook>` as a subprocess with Claude Code-shaped JSON on stdin (payload shape from EXPLORE.md Q1 and `tests/fixtures/hook_inputs/workflow-agent-pretooluse.json`), plus `claude_kiro.cli.runner.execute_hook` for fast property runs |
| Workflow control flow (Node) | `plugin/workflows/spec-research.js`: ready queue, parallelism, failure propagation, spend cap, rerun, gate requirement, summary, labels, models | `tests/js/*.test.mjs` through `tests/js/load_workflow.mjs::runWorkflow` with a stub agent answering by label and thin `ck` calls answered by argv (the `fake_create.mjs::thinCkDefault` pattern); collected by `tests/test_workflow_scripts.py` |
| Workflow + real ck (Node, end-to-end) | the workflow driving the real `ck gate --research`, `ck plan --research`, `ck progress` on a temp git project, with scripted researcher/verifier agents that call the real hook and write findings through the factory | the `tests/js/real_agents.mjs` / `guard_ladder.test.mjs` pattern: a scripted agent executes the prompt's own `ck` commands with `execFile` |
| Contract tests over shipped text | skills, agents frontmatter, output style, README, without-workflow guide, plugin.json, docs site | read the real files in `plugin/`, `README.md`, `docs/commands.html` (the `tests/test_skill_contracts.py` style: anchors and order, no copies of the text under test) |
| Registration / packaging | pinned SKILLS/AGENTS/WORKFLOWS lists, `VENDOR_MAP`, hooks.json vs `HOOK_SETTINGS`, dogfood vendored copies | `tests/test_plugin.py` (updated) plus a new file |
| Property tests | every universally quantified criterion (see Properties) | Python: Hypothesis on the pure decision seams and, with fewer examples, through the CLI; Node: a seeded generator (no fast-check in this repo: no package.json for tests, and no new dependencies) over the workflow's pure decisions block |
| Unit tests | only the pure seams with real branching (gate rules, cap decision, ready ordering, track classification) | inside the property files; no separate unit layer |

**Integration-first rule, as applied here.** Every criterion that touches files, the CLI, a hook process, a
workflow-to-ck boundary, or the analytics store is proven through that real boundary: real temp git repos, real
`specs/<f>/research-tasks.md` and `research/R<n>.md` files, real hook processes fed JSON on stdin, real `ck`
subprocesses, a real fake Claude home on disk for analytics (`stats_helpers.FakeClaudeHome`). Nothing in the project is
mocked: not the gate, not the parser, not the ledger, not the filesystem. The only things replaced are what this
project does not own: the LLM agents (stubbed or scripted in the workflow tests), Claude Code itself (its hook payloads
are synthesized in the recorded shape), the network (no test fetches a URL; `no_network` fixture on hook tests), and
the clock (`CK_NOW`-style env used by existing eta tests, virtual clock in Node). Pure seams are property-tested in
addition, never instead: each seam has at least one integration case proving the CLI or hook actually calls it
(TC-36, TC-57, TC-12).

**Every test fails first for the right reason:** the `--research` flags, the research hook, `spec-research.js`, the
`researcher`/`verifier` roles, the research skill and the seams do not exist today, so each test fails with an unknown
option, a missing hook, a missing file or a missing import. Story 10 tests fail because today an unknown Track parses
as impl (exit 0). Docs tests fail because no shipped text mentions `/spec:research`.

## Test Infrastructure

**Exists (reuse as is)**
- `tests/conftest.py`: autouse isolation of `CK_CONFIG_HOME`, `XDG_DATA_HOME`, `CLAUDE_CONFIG_DIR`, git identity, gate
  registry, headless markers; `no_network` fixture; `git()` helper; `serial` marker.
- `tests/stats_helpers.py`: `fresh_env()`, `FakeClaudeHome`, `FakeSession` (`implement_run`, `create_run`,
  `foreign_run`, `_write_run`), `AgentSpec`, `ck_sub`, `stats`, `store_files`, `load_record`, `all_bytes`, `begin`.
- `tests/eta_helpers.py`: `eta`, `eta_json`, `begin`, `event`, `end`, `progress_file_of`, `install_pool`,
  `history_records`.
- `tests/test_cost.py` helpers `usage_line`, `budget_line` (transcript lines for `ck cost`).
- `tests/js/load_workflow.mjs`: `runWorkflow(scriptPath, {agent, args, slots, clock, ck, scriptDate, scriptMath})`,
  `throwingGlobals()`, `loadFunction`, `labelCorpus` (`CK_DUMP_LABELS`), `useVirtualTime`, `sleep`.
- `tests/js/fake_project.mjs`: `isCkCall`, `shellWords`; `tests/js/fake_create.mjs::thinCkDefault` (argv-answered
  thin ck steps); `tests/js/real_agents.mjs::promptCommands` and `exec` (run the prompt's own ck commands).
- `tests/js/virtual_clock.mjs`; `tests/test_workflow_scripts.py` (collects every `tests/js/*.test.mjs`;
  `SLOW_TIMEOUTS` for real-ck scripts).
- `tests/test_skill_contracts.py` helpers `split_fences`, `strip_frontmatter`, `first`, `paragraphs`, `para_with`.
- `tests/fixtures/hook_inputs/*.json` (recorded Claude Code hook payload shapes).
- `tests/js/fake_project.mjs` (stub project for `spec-implement.js`, used by TC-79).

**Must be added**

1. `tests/research_helpers.py` (the only file that knows the research file formats; usable as a module and as a
   script `python tests/research_helpers.py <cmd> ...` so Node tests can call it):
   - `research_project(tmp_path, *, spec="demo", tasks=None, plan_decisions=("D1","D2","D3"), research_section=True,
     status="Research planned", run_spend_cap=5.0, run_call_cap=None, ck_json=None, tasks_md=None) -> ResearchProject`
     builds a git repo (`main` branch, committed) with `specs/<spec>/PLAN.md` (Status, `## Principles` bullet,
     `## Decisions` with `### D<n>` headings, optional `## Research`), `specs/<spec>/research-tasks.md` from `tasks`
     (list of `RTask`), optional `tasks.md` text, optional `specs/ck.json`.
   - `RTask(id="R1", question="...", informs=("D1",), deps=(), depth="standard", calls=None, status="Not Started")`;
     `calls=None` omits the cap so defaults apply.
   - `Claim(id, text, source="S1"|None, unverified=False, verdict="supported"|"refuted"|"unreachable"|None, note="")`,
     `Source(id, url, quote, fetched=True)`.
   - `write_finding(project, task, *, informs=("D1",), claims=..., sources=..., text="...") -> Path` writes
     `specs/<spec>/research/<task>.md` in design.md's format (finding text, `Informs:` line, agent ledger, verdicts).
   - `corrupt(path, how)` with `how` in `truncate`, `bad-json`, `wrong-type`, `empty`, `binary`, `unreadable`
     (chmod 000; skipped as root).
   - `ResearchProject.ck(*args, stdin=None) -> Result` (subprocess, cwd = repo root, env from `fresh_env` overrides).
   - `begin_run(project) -> RunInfo(run, ledger)`, `end_run(project, run)` (wrap `ck progress begin|end <spec> --kind
     research --json`), `status(project, run) -> dict` (derived from the hook ledger file and the marker, as the
     Harness Contract states).
   - `hook(project, event, tool, url, *, task=None, tasks=(), role="researcher", agent_id="agent-0001", code=200,
     response=True) -> Result`: builds a Claude Code-shaped PreToolUse/PostToolUse payload (fields from EXPLORE.md
     Q1: `session_id`, `agent_id`, `agent_type: "workflow-subagent"`, `cwd`, `tool_name`, `tool_input.url`,
     `tool_input.prompt`, `tool_response.{code, codeText, bytes, url, result, durationMs}`, `tool_use_id`), first sends
     a PreToolUse `Read` of the (task, role) ticket for that agent id (ticket binding; tickets of every id in `tasks`
     build an ambiguous call), and runs `ck --hook research-ledger` with it on stdin. `is_blocked(result)` is true for exit 2 or a
     `permissionDecision: "deny"` JSON.
   - `gate(project, *tasks) -> (exit_code, dict|None)` runs `ck gate <spec> --research --json [--task T ...]`.
   - `sentinel_ck_json(path)`: a `specs/ck.json` whose verify command writes a sentinel file, and a `tasks.md` whose
     Verify line does too (detects any test run).
2. `tests/stats_helpers.py`: `FakeSession.research_run(run_id=None, *, agents=None, ...)` writing a `spec-research`
   run file, launch line (`name: "spec:spec-research"`, `scriptPath .../spec-research.js`) and transcripts, with default
   agents labelled `research R1`, `verify R1`, `synthesis`; `_default_research_agents()`.
3. `tests/js/fake_research.mjs`: `researchStub(overrides)` -> `{agent, calls, prompts, opts}`; answers `research R<n>`,
   `verify R<n>`, `synthesis` by label and thin ck steps by argv (`ck gate ... --research`, `ck cost --run`,
   `ck progress event`), each overridable per key, with optional per-label delays on the
   virtual clock so tests control completion order.
4. `tests/js/load_research_decisions.mjs`: loads the pure block between `// --- decisions (pure; loaded by tests) ---`
   and `// --- end decisions ---` in `plugin/workflows/spec-research.js` (same mechanics as `load_decisions.mjs`).
5. `tests/js/research_gen.mjs`: seeded PRNG (mulberry32, seed 42) and generators: random DAGs (1-12 tasks), graphs
   with injected cycles and unknown ids, answered/failed subsets, slot counts 1-8, spend sequences, cost-call failure
   forms.
6. `tests/test_workflow_scripts.py`: add `spec_research_real_ck.test.mjs: 300` to `SLOW_TIMEOUTS`.
7. `tests/test_plugin.py`: `SKILLS += ["research"]`, `AGENTS += {"researcher": "researcher", "verifier": "verifier"}`,
   `WORKFLOWS += ["spec-research"]`, workflows dir listing `["spec-create.js", "spec-implement.js", "spec-research.js"]`,
   `test_hooks_json_reproduces_the_hooks_ck_init_configured` also accepts
   `"${CLAUDE_PLUGIN_ROOT}/bin/ck-research-hook" --hook research-ledger` and compares with `HOOK_SETTINGS` without its
   optional `command` key; the installed-hook lists pinned in `tests/test_gate.py`
   (`test_init_installs_hooks_and_keeps_foreign_ones`) and `tests/test_guard_postcheck.py` (`test_tc19_registration`)
   gain the `research-ledger` entries; launch-skill assertions extended to `research` (`name: "spec:spec-research"`, vendor-mode fallback
   `.claude/workflows/spec-research.js`), `AGENTS` loop in the guide check covers `spec:researcher`/`spec:verifier`.

## Test Cases

Files: `tests/test_research_plan_cli.py` (PLAN), `tests/test_research_gate.py` (GATE),
`tests/test_research_gate_properties.py` (GATEP), `tests/test_research_hook.py` (HOOK),
`tests/test_research_hook_properties.py` (HOOKP), `tests/test_research_hook_perf.py` (PERF, serial),
`tests/test_research_tracks.py` (TRACK), `tests/test_research_reporting.py` (REPORT),
`tests/test_research_registration.py` (REG), `tests/test_research_docs.py` (DOCS), `tests/test_research_e2e.py` (E2E),
`tests/test_research_ready_parity.py` (PARITY), `tests/js/spec_research.test.mjs` (WF),
`tests/js/spec_research_props.test.mjs` (WFP), `tests/js/spec_research_real_ck.test.mjs` (WFE2E),
`tests/test_plugin.py` (PLUGIN), `tests/test_principles.py` (PRIN), `tests/test_research_gate_isolation.py` (GATEISO),
`tests/test_research_redteam_story4.py` (REDTEAM4), `tests/js/spec_implement_unknown_track.test.mjs` (IMPLTRACK).

Added by the post-implementation review (2026-12-22): `tests/test_research_synthesis_checks.py` (SYNTH),
`tests/test_research_verifier_scope.py` (VSCOPE), `tests/test_research_write_scope.py` (WSCOPE),
`tests/test_research_review_cli.py` (REVIEWCLI), `tests/test_research_docs_review.py` (DOCSREVIEW),
`tests/js/spec_research_review.test.mjs` (WFREVIEW), `tests/js/spec_implement_track_capture.test.mjs` (IMPLTRACK2).

Added by the review decisions (2026-12-22): `tests/js/spec_research_cap.test.mjs` (WFCAP),
`tests/test_research_budget.py` (BUDGET), `tests/test_research_researcher_proof.py` (RPROOF),
`tests/test_research_marker_ttl.py` (TTL), `tests/test_research_archive.py` (ARCHIVE); also
`tests/js/spec_research_prompts.test.mjs` (WFPROMPTS), which already hosts the workflow half of TC-54.

| ID | Criterion | Level | Scenario (Given / When / Then) | Real boundary exercised | Test file |
|----|-----------|-------|--------------------------------|-------------------------|-----------|
| TC-1 | 1.1, 1.8 | Contract | Given the shipped plan skill / When read / Then it offers a `## Research` section listing per question: question, scope, depth, caps (searches plus fetches, verifier calls included), decision informed, plus a run spend cap; and says missing caps get the documented defaults, shown to me; the default numbers it states equal `DEFAULT_CAPS`; its fenced `## Research` example, put in a minimal PLAN.md with Status `Research planned`, passes the real readiness parser (1.7, 2.5) | `plugin/skills/plan/SKILL.md` + `claude_kiro.research_tasks.DEFAULT_CAPS` | DOCS |
| TC-2 | 1.2, 1.4, 1.7 | Contract | Given the plan skill / Then it names Status `Research planned`, requires the same `ck principles check` as `Decided`, tells me to run `/spec:research <spec>` next, and asks which decision a question feeds before the plan may become `Research planned` (the ask precedes the status change in the text) | shipped skill text, order by position | DOCS |
| TC-3 | 1.3 | CLI integration | Given a repo whose PLAN.md has `**Status:** Research planned` and a `## Principles` bullet / When `ck principles check demo --json` / Then `{"ok": true, "reason": "ok"}`, exit 0, identical output to the same plan with Status `Decided` | real `ck principles check` subprocess, real git repo | PRIN |
| TC-4 | 1.3 (error) | CLI integration | Given Status `Research planned` and an empty `## Principles` / Then exit 1, `ok: false` (same as for `Decided`) | same | PRIN |
| TC-5 | 1.5 | Contract | Given the plan skill / Then the resume step reads `RESEARCH.md` when present and cites its findings and still-unknown list in the rationale of the decisions they inform | shipped text | DOCS |
| TC-6 | 1.6 | Contract | Given `plugin/skills/create/SKILL.md` / Then Status `Research planned` is handled as not Decided: it lists open decisions and points to `/spec:research` or `/spec:plan`, and the `Decided` branch does not match it | shipped text | DOCS |
| TC-7 | 1.9, 11.4 | Contract | Given `plugin/skills/explore/SKILL.md` and `plugin/output-styles/spec-driven.md` / Then explore is described for experiments on code and systems and research as the separate route for answering questions from sources; the output style suggests `/spec:research` after a `Research planned` plan and `/spec:explore` for experiments | shipped text | DOCS |
| TC-8 | 2.1, 2.2, 2.3 | Contract | Given `plugin/skills/research/SKILL.md` / Then it writes `research-tasks.md` (one task per question with question, informs, dependencies, depth, caps, and the run spend cap), shows it, waits for my approval before the Workflow call (approval text precedes the Workflow launch by position), and on requested changes revises and shows again; the research section of `plugin/resources/without-workflow-tool.md` states the approval condition before its first `ck stats begin`, `ck progress begin` or agent start | shipped text | DOCS |
| TC-9 | 2.4, 2.5, 2.6 | Contract | Given the research skill / Then it refuses when PLAN.md is missing or Status is neither `Research planned` nor `Decided` (pointing to `/spec:plan`), refuses without `## Research`, and asks keep-or-regenerate when `research-tasks.md` exists, never overwriting first | shipped text | DOCS |
| TC-10 | 2.7, 2.8, 3.1, 3.2 | Workflow | Given args with `answered: ["R1"]`, deps R1<-R2, R3 independent / When run / Then no `research R1` call; `research R2` and `research R3` run. With `rerun: ["R1"]` and R1 answered / Then only `research R1` + `verify R1` + gate R1 run among task calls, R2/R3 untouched, and `synthesis` runs after | `spec-research.js` via `runWorkflow`, stub agents | WF |
| TC-11 | 2.8, 8.5 | E2E (workflow + real ck) | Given a project with R1, R2 answered (findings written, gate passing) / When the workflow re-runs R2 alone / Then `research/R1.md` bytes are unchanged, `research/R2.md` is replaced, `ck gate --research --task R2` ran (seen in the real ck argv log), and `RESEARCH.md` is rewritten | real ck CLI on temp git repo | WFE2E |
| TC-12 | 2.9, 9.5 | CLI integration + Contract | Given `ck stats begin --kind research --spec demo --json` / Then exit 0 and a research record is started (`begin` helper reads it back with kind research); the without-workflow guide documents the research no-Workflow path, names `ck stats begin --kind research`, names the agent types `spec:researcher` and `spec:verifier`, tells each to Read its ticket first, and says main-session fetches prove nothing | real `ck stats begin`, `plugin/resources/without-workflow-tool.md` | REPORT, DOCS |
| TC-13 | 2.10, 3.8 | Workflow | Given R1 answered, R2 gate-failed, R3 depends on R2, R4 unverified-heavy / When the run ends / Then `result.answered` = [R1, R4], `result.failed` = [{task: R2, reason: gate}], `result.notStarted` = [{task: R3, reason: depends on failed R2}], `result.unverifiedHeavy` includes R4; the skill text asks back-to-plan vs on-to-create | workflow result + skill text | WF, DOCS |
| TC-14 | 3.1, NFR-5 | Workflow | Given 4 independent tasks and `slots: 4` / Then all four `research R*` starts precede the first end in `trace`; with `slots: 2` and chain R1<-R3, R2 independent, R4 independent / Then the first two started are R1 (longest chain) then R2 (task number) | `runWorkflow` trace with slots | WF |
| TC-15 | 3.2 | Workflow | Given R1 fast, R2 slow, R3 depends on R1 / Then `research R3` starts before `research R2` ends | trace on virtual clock | WF |
| TC-16 | 3.3, 5.14 | Workflow | Given verifier says all supported but the stubbed `ck gate --research --task R1` returns `{ok: false}` and a failing exit code / Then R1 is failed, R2 (depends on R1) never gets a `research` call, independent R3 is answered | thin ck gate answer, stubbed with exit 1 | WF |
| TC-17 | 3.3, 7.7 | Workflow | Given `research R1` throws (or answers nothing) / Then R1 failed with reason agent-error, dependents in `notStarted`, others continue. Given `research R1` returns `capReached: true` / Then `verify R1` and `gate R1` still run, and R1 is failed (reason gate, dependents in `notStarted`) when the gate answer fails, and answered (dependents start) when it passes; no task is failed for `capReached` alone | stub agent | WF |
| TC-18 | 3.4 | Workflow | Given deps with a cycle R1->R2->R1, or R3 depending on unknown R9 / Then no `research` or `verify` call is made and `result.outcome == "refused"` naming R1, R2 (and R3/R9) | workflow refusal | WF |
| TC-19 | 3.4, 3.5 | CLI integration | Given research-tasks.md with a cycle and an unknown dep / When `ck plan demo --research` / Then JSON `cycles` contains the cycle's ids, `unknown` maps R3 -> [R9], `ready` excludes them | real `ck plan` subprocess | PLAN |
| TC-20 | 3.5 | CLI integration | Given R1 Answered, R2 deps R1, R3 deps R2, R4 none / When `ck plan demo --research` / Then `answered` = [R1], `remaining` = [R2, R3, R4], `ready` = [R2, R4] (chain first, then number), `deps` as written | real `ck plan` | PLAN |
| TC-21 | 3.5 | CLI integration | Given a spec with both research-tasks.md and a tasks.md that holds different tasks (and an unknown Track that would error if parsed) / When `ck plan --research` / Then output lists only research tasks and exits 0 | real `ck plan`, real files | PLAN |
| TC-22 | 3.6 | CLI integration | Given a spec with tasks.md but no research-tasks.md / When `ck plan demo --research` / Then nonzero exit, message names `research-tasks.md` | real `ck plan` | PLAN |
| TC-23 | 3.7 | Workflow + E2E | Given a full run / Then no prompt or thin ck argv contains `worktree`, `git checkout -b`, `git merge`, `land`; in WFE2E `git worktree list` and `git branch` are unchanged after the run | prompts/argv; real git repo | WF, WFE2E |
| TC-24 | 4.1 | E2E | Given the scripted researcher writes its finding / Then `research/R1.md` exists and `research_gate.parse_finding` returns the finding text, `informs: ["D1"]`, one ledger entry per claim with source id, URL, quote, fetch status | real file + `parse_finding` seam | WFE2E, E2E |
| TC-25 | 4.2 | Workflow | Given `research R1` returns a finding with 7 claims / Then exactly one `verify R1` call (or calls covering) receives all 7 claim ids in its prompt; none omitted | prompt inspection | WF |
| TC-26 | 4.3, 4.9 | Registration | Given `plugin/agents/verifier.md` / Then `tools` includes `WebFetch`, excludes `WebSearch`, `MultiEdit`, `Write`, `Bash`, `NotebookEdit` (it has `Edit` for its own finding only, held to that by the write guard, TC-98 and the Story 4 red-team); `plugin/agents/researcher.md` tools include `WebSearch`, `WebFetch`, `Read`, exclude `Edit`, `MultiEdit`, `Bash`, `NotebookEdit` | real agent frontmatter | REG |
| TC-27 | 4.3 | Contract | Given the verifier prompt (agent body and the workflow's `verify` prompt) / Then it re-fetches only the URL cited for each claim, never searches, never substitutes a source | shipped text + `prompts['verify R1']` | REG, WF |
| TC-28 | 4.4, 4.5 | Contract + Workflow | Given the verifier prompt / Then a failed re-fetch is `unreachable`, never `supported`. Given a `verify R1` answer whose verdict is outside {supported, refuted, unreachable}, or missing for a claim / Then the workflow treats that claim as not supported (never confirmed) and the gate step still decides | prompt text; workflow normalization | WF |
| TC-29 | 4.5, 5.6 | CLI integration | Given claim C1 (not unverified) with verdict `refuted`, and C2 with `unreachable` / When `ck gate --research --task R1` / Then exit 1, the refuted check fails naming C1 and C2 | real `ck gate` | GATE |
| TC-30 | 4.6, 5.7 | CLI integration | Given C1 marked unverified with no source and no verdict, C2 fully proven / Then gate exit 0 and `summary` counts 1 unverified, 1 confirmed | real `ck gate` | GATE |
| TC-31 | 4.7 | CLI integration | Given no prefs / When `ck agents --json` / Then roles `researcher` = (sonnet, medium) and `verifier` = (sonnet, high); after `ck agents set researcher --model opus --effort high` the next `ck agents --json` shows it | real `ck agents` (CliRunner) with isolated `CK_CONFIG_HOME` | REG |
| TC-32 | 4.7 | Registration | Given plugin agent frontmatter / Then `researcher.md` and `verifier.md` model/effort match `ck agents` defaults (`test_agent_defaults_match_ck_agents_defaults` with the extended `AGENTS`) | real files + `agents.resolve` | PLUGIN |
| TC-33 | 4.8 | Workflow | Given `args.agents = {researcher: {model: "opus", effort: "low"}, verifier: {model: "haiku", effort: "max"}}` / Then every `research R*` call's opts carry model opus / effort low and every `verify R*` call haiku / max, with `agentType` from `args.researcherAgent` / `args.verifierAgent` | opts captured by stub | WF |
| TC-34 | 4.9 | Contract | Given the researcher agent body and the workflow `research` prompt / Then it may write only `specs/<f>/research/R<n>.md` (its own path appears; no other write target) | text | REG, WF |
| TC-35 | 5.1 | CLI integration | Given R1 and R2 both with findings, R2 passing and R1 failing / When `ck gate demo --research --json` (no task named) / Then both checked, `schema: "ck-gate/1"`, one named check per rule per task, exit 1; with `--task R2` only, exit 0 | real `ck gate` | GATE |
| TC-36 | 5.1 (seam wiring) | CLI integration | Given the same finding and hook ledger / Then the CLI's checks (name, ok) equal `research_gate.evaluate_task(task, finding_text, hook_events, None, decision_ids).checks` | CLI vs seam | GATE |
| TC-37 | 5.2 | CLI integration | Given C1 (not unverified) with `source: None` / Then exit 1, source check fails and detail names C1 | real `ck gate` | GATE |
| TC-38 | 5.3 | CLI integration | Given C1 citing S9 absent from the agent ledger; separately C2 citing S2 recorded `fetched: false` / Then exit 1 on the agent-ledger check, both named | real `ck gate` | GATE |
| TC-39 | 5.4 | CLI + hook integration | Given the agent ledger says S1 fetched, but the hook ledger (written by real hook calls) has: no record for S1's URL / a 404 for it / a 200 attributed to R2 / an unattributed 200 / Then each variant fails R1's hook-ledger check; only a 2xx attributed to R1 passes | real hook + real gate | GATE |
| TC-40 | 5.5 | CLI integration | Given C1 with no verdict (unverified false) / Then exit 1, verdict check names C1; the same claim marked unverified does not fail it (5.7) | real `ck gate` | GATE |
| TC-41 | 5.8 | CLI integration | Given finding with no `Informs`, or `Informs: D9` where PLAN.md has D1-D3 / Then exit 1, informs check fails; `Informs: D4` where only `## Research` names D4 passes; `Informs: Q2` (a question id, not a decision id) fails | real `ck gate`, real PLAN.md | GATE |
| TC-42 | 5.9 | CLI integration | Given research-tasks.md lists R1, R2 and only R1 has a finding / When `--task R2` / Then exit 1, a finding-missing check fails for R2 | real `ck gate` | GATE |
| TC-43 | 5.10 | CLI integration | For each of finding / agent ledger / verdict record / hook ledger and each corruption (`truncate`, `bad-json`, `wrong-type`, `empty`, `binary`, `unreadable`) / Then exit 1, never 0, never a traceback, and a check detail names the unreadable input. Exception: an emptied hook ledger is valid (every run starts with one), so it fails the hook-ledger check for the claim's URL instead | real `ck gate`, real corrupted files | GATE |
| TC-44 | 5.11 | CLI integration | Given no research-tasks.md / Then exit 2 naming the file; given `--task R7` not in it / Then exit 2 naming R7 | real `ck gate` | GATE |
| TC-45 | 5.12 | CLI integration | Given `specs/ck.json` verify and a tasks.md Verify line that both write a sentinel, and a tasks.md with an unknown Track / When `ck gate --research` (passing and failing findings) / Then no sentinel file exists, and no unknown-track error appears; a `specs/ck.json` that is invalid JSON or invalid UTF-8 does not change a passing result (exit 0), because this path does not load it; with `--synthesis`, no RESEARCH.md and a tasks.md that is a directory, the gate still answers with its checks (a missing RESEARCH.md is a failed check, exit 1, not a usage error) | real `ck gate`, sentinel files | GATE |
| TC-46 | 5.13, NFR-4 | CLI integration | Given the conftest `project` fixture plus a research-tasks.md and research/ beside its tasks.md / When `ck gate calc --task 1 --json` / Then output (minus `durationS`) equals the output without the research files; the whole existing gate suite stays green | real `ck gate` | GATE |
| TC-47 | 5.14 | Workflow | Given `verify R1` all supported, gate stub exit 1 / Then R1 is not in `answered`; and in every run, each task in `answered` has a prior thin `ck gate <spec> --research --task R<n>` call with exit 0 | thin ck argv | WF |
| TC-48 | 6.1 | Hook integration | Given an active run (`ck progress begin demo --kind research --json`) and an agent bound to R1 by its ticket Read / When PreToolUse and PostToolUse WebFetch, code 200 / Then the hook ledger file `specs/demo/research/ledger/<run>.jsonl` holds one `result` event with url, code 200, agent id, `seq` and task R1 (status is read from the ledger file and the marker; there is no status command); a second call gets a higher `seq` | real hook subprocess, real ledger file | HOOK |
| TC-49 | 6.2 | Hook + gate | Given PostToolUse codes 404, 500, 301 (final), missing `tool_response`, and a PreToolUse that was blocked (no Post) / Then no record is a success record; a claim citing that URL fails the gate's hook-ledger check | real hook + real gate | HOOK |
| TC-50 | 6.3, 7.1 | Hook integration | Given R1 cap 2 / When three attributed PreToolUse WebFetch calls / Then the first two pass, the third is blocked before running (PreToolUse result) with a message saying R1's cap is reached | real PreToolUse hook | HOOK |
| TC-51 | 6.4 | Hook + gate | Given a call from an agent that read no ticket and a call from an agent that read the tickets of R1 and R2 (ambiguous) / Then both recorded unattributed, both counted in the run total, and neither proves an R1 or R2 claim at the gate | real hook + real gate | HOOK |
| TC-52 | 6.5 | Hook integration | Given a call from an agent bound to R1 by its verifier ticket / Then it is attributed to R1 and counts toward R1's cap (cap 2: one researcher + one verifier call, then a third verifier call is blocked) | real hook | HOOK |
| TC-53 | 6.6 | Hook integration | Given no active run (none begun, or begun then `ck progress end demo --outcome completed`) / When Pre/Post WebFetch and WebSearch payloads with and without ticket binds / Then exit 0, empty stdout, no file created or changed under the repo, XDG data dir or config dir (tree snapshots equal) | real hook, filesystem snapshot | HOOK |
| TC-54 | 6.7 | Hook integration + Workflow | Given an active run whose ledger location is made unwritable (chmod; skipped as root) / When an attributed PostToolUse 200 / Then the hook exits 0 without crashing the tool call and returns PostToolUse `additionalContext` "research ledger write failed: ...", the ledger holds no `result` with `ok: true` for the fetch, and the gate fails `sources-fetched` for a claim citing it. In the workflow, a researcher or verifier answer carrying that message in its `ledgerErrors` reaches `result.ledgerErrors` prefixed with the task id (`tc54` in `spec_research_prompts.test.mjs`) | real hook, real permissions, real gate; stub workflow | HOOK, WFPROMPTS |
| TC-55 | 6.8 | Hook integration | Given runs begun for specs `alpha` and `beta` in one repo / When attributed fetches for alpha R1 and beta R1 / Then each status shows only its own fetch, and caps count separately | real hook, two runs | HOOK |
| TC-56 | 6.1, 7.1 (registration) | Registration | Given `plugin/hooks/hooks.json` and `HOOK_SETTINGS` / Then a PreToolUse group matches `WebFetch`, `WebSearch` and `Read`, a PostToolUse group matches `WebFetch`, and both run the research hook; `test_hooks_json_reproduces_the_hooks_ck_init_configured` (extended for the shim) still passes; `ck init` settings include the guarded vendor command exactly once after a second install, and hook status and the switch to plugin mode recognise it | real files | REG, PLUGIN |
| TC-57 | 7.1-7.3 (seam wiring) | Hook integration | Given a sequence of calls through the real hook / Then each allow/block equals `research_ledger.decide_call(call, attribution, counts, caps, cited_urls).allow`, with `attribution`, `counts` and `caps` computed from the hook ledger file and the marker before the call (`attribute_agent`, `counts_from_events`, `RunCaps`) | hook vs seam | HOOK |
| TC-58 | 7.2 | Hook integration | Given run call cap 3, task caps 10 / When 2 attributed + 1 unattributed + 1 attributed PreToolUse / Then the 4th is blocked (run cap) | real hook | HOOK |
| TC-59 | 7.3 | Hook integration | Given R1 cap 5 / When exactly 5 attributed calls (mixed WebSearch and WebFetch) / Then none blocked | real hook | HOOK |
| TC-60 | 7.4 | Workflow | Given cap $5 and stubbed `ck cost --run` answering `{priced_usd: 1.0}`, then `{priced_usd: 5.0}` / Then the first task starts, the second gets no `research` call and is listed in `notStarted` with reason spend cap | thin ck cost | WF |
| TC-61 | 7.5 | Workflow | Given R1, R2 running when cost reaches the cap before R3 / Then R1 and R2 finish verify + gate, `synthesis` runs over answered tasks, `result.outcome == "stopped-spend-cap"`, `result.notStarted` lists R3 | workflow | WF |
| TC-62 | 7.6 | Workflow | For cost answers: exit 1; `json: null`; `{priced_usd: null, transcripts: 2}` (transcripts with no usage yet); `{priced_usd: "1.2"}`; missing `priced_usd`; `{usd: 1.2}` with no `priced_usd`; thrown agent error / Then the task is not started and `notStarted` gives reason "spend unknown"; its dependent is in `notStarted` naming it; a later independent task whose own check answers `{priced_usd: 1.0}` starts | thin ck cost failure forms | WF |
| TC-63 | 7.7 | CLI integration | Given a researcher stopped by cap with claims lacking verdict or hook proof but not marked unverified / Then the gate fails; with those claims marked unverified the gate passes and counts them unverified | real gate | GATE |
| TC-64 | 7.8, 1.8 | Hook + CLI | Given R1 with depth `brief` and no cap in research-tasks.md / When `ck progress begin demo --kind research --json` / Then R1's cap in the marker `.ck/research/active/demo.json` equals `DEFAULT_CAPS["brief"]`; the hook blocks call `DEFAULT_CAPS["brief"] + 1` and not the one before (calls counted from the hook ledger file); `ck plan --research` shows the default cap in `caps` and lists R1 in `capsDefaulted` | real hook, real marker and ledger files | HOOK, PLAN |
| TC-65 | 8.1, 8.3 | Workflow | Given R1 answered, R2 failed, R3 never started / Then the `synthesis` prompt names `RESEARCH.md` with sections findings by theme, sources, still-unknown, decision map; passes R1's finding as input; lists R2 and R3 questions with reasons for still-unknown; does not pass R2's finding as confirmed input | prompt inspection | WF |
| TC-66 | 8.2, 8.4 | Contract | Given the synthesis prompt / Then it keeps `unverified` marks, lists unverified claims under still-unknown, never upgrades status, cites finding and source for every claim | prompt text | WF |
| TC-67 | 8.1 | E2E | Given the scripted synthesis agent writes RESEARCH.md / Then the file exists in the spec dir after the run | real files | WFE2E |
| TC-68 | 9.1 | E2E | Given the workflow with a progress run (real `ck progress begin demo --kind research`) / When it runs against real ck / Then the progress file has phase-start, task start and end for each task, and run end; `ck eta demo --json` shows the research run's tasks | real ck progress + eta | WFE2E |
| TC-69 | 9.2 | CLI integration | Given `ck progress begin demo --kind research --json` / Then exit 0 and a run key; `ck eta demo --kind research --json` exits 0; `--kind implement` and `--kind create` outputs unchanged against a fixed clock | real ck subprocess | REPORT |
| TC-70 | 9.3 | CLI integration | Given an installed implement+create history pool and no research history / When `ck eta demo --kind research --json` / Then no estimate (finish null, confidence none); after collecting research runs only, an estimate appears and does not change when implement history is removed | real eta + pools | REPORT |
| TC-71 | 9.4 | CLI integration | Given a fake Claude home with one finished `spec-research` run (agents `research R1`, `verify R1`, `synthesis`) and one foreign run / When `ck stats collect --all` / Then the research run is stored (record `workflow: "spec-research"`, listed as kind `research`), agent roles researcher, verifier, synthesis; the foreign run still dropped | real `ck stats collect` subprocess, fake home on disk | REPORT |
| TC-72 | 9.6 | CLI integration | Given stored implement, create and research records / When `ck stats show --kind research --json` / Then only the research run; `--kind spec-implement` lists as before | real `ck stats show` | REPORT |
| TC-73 | 9.7 | CLI integration | Given transcripts of a research run (researcher + verifier agents with usage lines) / When `ck cost --run <id> --json` / Then `priced_usd` and the by-model totals include both agents, and the output's key set equals the captured answer the JS stub uses (plus `researchRun`) | real `ck cost` | REPORT |
| TC-74 | 9.8 | CLI integration | Given a stored research record with secret-looking strings in labels, prompts, URLs and paths / When share/export / Then output keys are the allowlisted set used for create runs and none of the strings appear | real `ck stats` share/export | REPORT |
| TC-75 | 9.9 | CLI integration | Given a spec with research-tasks.md and research/ files / When `ck graph demo --json` / Then output equals the output without them | real `ck graph` | REPORT |
| TC-76 | 10.1, 10.4 | CLI integration | Given tasks.md with Tracks `test`, `Test`, `impl`, `impl ` (trailing space), and one task with no Track / When `ck plan calc --json` / Then exit 0, tracks as before (no-Track task = impl) | real `ck plan` | TRACK |
| TC-77 | 10.2, 10.3 | CLI integration | Given Task 2 `**Track:** research` / When `ck plan calc` / Then nonzero exit, message names Task 2 and `research`; tasks.md bytes unchanged | real `ck plan` | TRACK |
| TC-78 | 10.3 | CLI integration | Given the same tasks.md and a sentinel verify / When `ck gate calc` and `ck gate calc --task 1` / Then exit 1 with one failed `track-known` check in the `ck-gate/1` result naming Task 2 and the track, no sentinel, tasks.md unchanged, no gate pass recorded (`ck verified`-style stamp absent) | real `ck gate` | TRACK |
| TC-79 | 10.3 | Workflow | Given spec-implement launched with deps args and a stubbed `ck plan` answering the unknown-track error (exit nonzero) / Then no task agent is started and no status change (no `task` label call). Mid-run: the start plan is ok, then a refill plan answers the error / Then no further task agent, gate, landing (`worktree land`) or status call starts, the running tasks are reported as not landed with their branches, and the result reports the track error, not a fallback schedule | `spec-implement.js` via `runWorkflow` | IMPLTRACK |
| TC-80 | 10.5 | CLI integration | For every `specs/*/tasks.md` in this repository / When parsed via `ck plan <spec> --json` (copied into a temp repo) / Then no unknown-track error | real repo specs | TRACK |
| TC-81 | 11.1 | Contract | Given README.md, `plugin/output-styles/spec-driven.md`, `plugin/resources/without-workflow-tool.md`, `plugin/.claude-plugin/plugin.json` description, `docs/commands.html` / Then each mentions `/spec:research` and the route `plan -> research -> (back to plan | create)` (arrow forms `->` or `→` accepted) near the existing routes | real files | DOCS |
| TC-82 | 11.2 | Registration | Given `pl.vendor_files()` / Then it contains `.claude/commands/spec/research.md`, `.claude/workflows/spec-research.js` (byte-identical to plugin), and generated `ck-researcher.md`/`ck-verifier.md`; the dogfood check passes (this repo re-vendored) | `claude_kiro.plugin`, real `.claude/` | PLUGIN, REG |
| TC-83 | 11.3 | Contract | Given README and the research skill / Then they say research runs in-session only, not under `ck run`, and give the WebFetch permission allow rule | real text | DOCS |
| TC-84 | 11.3 (posture) | CLI integration | Given `ck run demo --dry-run --json` / Then WebFetch is still denied (no change to `ck run`) | real `ck run --dry-run` | REG |
| TC-85 | NFR-1 | E2E | Paths: cap hit, spend cap, verifier refuted, unattributed fetch, malformed ledger / Then no task reaches `answered` with a claim that lacks a 2xx attributed hook record and a supported verdict unless marked unverified (checked from the real files after each scenario with `parse_finding` and the hook ledger file) | real ck + files | WFE2E, E2E |
| TC-86 | NFR-2 | CLI integration | Given one research spec / When `ck gate --research --json` twice and `ck plan --research` twice / Then stdout byte-identical (gate: identical after dropping `durationS`, see Concerns) | real CLI | GATE, PLAN |
| TC-87 | NFR-2 | Workflow | Given `throwingGlobals()` / When the full research workflow runs / Then it completes (no Date/Math.random use) | `runWorkflow` with throwing globals | WF |
| TC-88 | NFR-3 | Hook (serial perf) | Given an active run / When 20 PreToolUse + PostToolUse calls through `ck --hook` / Then median added time per call (vs `ck --version` baseline as `eta_helpers.baseline_startup_s`) < 200 ms; with no run, a `Read` payload through the plugin shim and through the vendored command exits without writing and without starting `ck`, so it adds no Python startup | real hook subprocess | PERF |
| TC-89 | NFR-4 | Suite | Full existing suite passes | `uv run pytest` | all |
| TC-90 | E2E smoke | E2E | Critical Path A end to end: plan research spec -> `ck plan --research` -> begin run -> scripted researcher fetches through the real hook, writes finding -> scripted verifier re-fetches through the hook, writes verdicts -> `ck gate --research` passes -> plan shows R1 answered, R2 ready -> ... -> RESEARCH.md written -> `ck progress end demo --outcome completed` -> hook no longer records | real ck, real hook, real files | WFE2E, E2E |
| TC-91 | 3.4 | CLI | Given research-tasks.md with a self-dependency R1->R1 / Then `ck plan --research` lists the cycle [R1] | real `ck plan` | PLAN |
| TC-92 | 3.5 (parity) | Differential | For generated graphs, the workflow's ready order equals `ck plan --research`'s | node subprocess + real ck | PARITY |
| TC-93 | 9.4 (labels) | Workflow | The label corpus of the research workflow (`CK_DUMP_LABELS`) is parsed by `roles.match_label(label, "spec-research")` into researcher / verifier / synthesis (or a thin-ck role) for every label, none `other` | label corpus + analytics grammar | REPORT |
| TC-94 | 8.2, 8.3, 8.4 | CLI integration | Given a well-formed RESEARCH.md (four sections, every bullet cited `[R<n>.C<m>]`, unverified claims marked on their line and listed under Still unknown, failed and unstarted tasks listed) / When `ck gate demo --research --synthesis --json` / Then exit 0 and `synthesis-cites`, `synthesis-no-upgrade`, `synthesis-unknowns-listed` all ok. One minimal change per check (an uncited bullet or a prose line in Findings by theme; an unverified claim without its mark; an unverified claim missing from Still unknown) / Then exit 1 and exactly that check fails | real `ck gate` | GATE |
| TC-95 | 8.2, 8.4, NFR-1 | Workflow | Given `gate synthesis` answers exit 1 with `synthesis-cites` failed / Then `result.synthesis` is `{written: true, gateOk: false, failures: [...], rejectedTo: "RESEARCH.rejected.md"}` naming it (taken from the answer's `summary.rejectedTo`), answered tasks stay answered; with exit 0 and `ok: true`, `gateOk` is true and `rejectedTo` null; the gate call passes `--reject` | thin ck gate answer | WF |
| TC-105 | 8.6, NFR-1 | CLI integration | Given a RESEARCH.md failing one synthesis check / When `ck gate demo --research --synthesis --reject --json` / Then exit 1, `RESEARCH.md` is gone, `RESEARCH.rejected.md` holds its exact bytes (replacing an older one) and `summary.rejectedTo` names it; without `--reject` no file changes; a passing file is never renamed; `--reject` without `--synthesis` is a usage error (exit 2) | real `ck gate` | GATE |
| TC-96 | 4.3, 5.15 | CLI integration | Given C1 citing S1 and C2 citing S2, and C1's only verdict `supported` with source S2 (or with source S1 but S2's URL, or with no source) / Then exit 1 and the verdict check names C1; adding a matching supported verdict passes, and a mismatched `refuted` next to it still passes (5.15); a matching `refuted` next to it fails (5.6) | real `ck gate` | GATE |
| TC-104 | 5.17, 5.5 | CLI + hook integration | Given C1 citing S1 with a `supported` verdict on S1 and its URL, and a ledger where S1 was fetched: only by the researcher / by the verifier with a 404 / by the verifier of R2 / by an agent bound as both researcher and verifier of R1 / Then each fails the verdict check naming C1, while the hook-ledger check passes in the researcher-only case; adding a 200 by R1's verifier passes | real hook + real `ck gate` | GATE |
| TC-97 | 5.4, 5.16, 5.10 | CLI + hook integration | Given a ledger made by real hook calls, then appended by hand with: a 200 `result` for R1 with no `bind`; with a `bind` but no `call`; with a `call` of another agent id or tool use id; a `seq` gap; a repeated `seq` / Then the first three exit 1 and fail R1's hook-ledger check, and the `seq` cases exit 1 and fail the readable check; the untouched ledger exits 0 and passes both checks | real hook + real `ck gate` | GATEISO |
| TC-98 | 6.9 | Hook integration | Given an active run / When the pre-tool guard sees Edit or Write to the hook ledger, the marker or a ticket (also through `..` and a symlink) from an unbound agent, the main session, a bound researcher and a bound verifier / Then each is denied; an unbound Write elsewhere is decided as before; with no active run nothing changes | real pre-tool guard | REDTEAM4 |
| TC-99 | 6.1, 6.6, 7.1 | Hook integration | Given the exact command strings from `plugin/hooks/hooks.json` (with `CLAUDE_PLUGIN_ROOT` set) and from `HOOK_SETTINGS` as `ck init` writes them, run by a shell with `CLAUDE_PROJECT_DIR` = the repo and cwd = a subdirectory / When a bound agent fetches / Then the ledger gains one `call` and one `result` per fetch and an over-cap call gets the deny shape. With no marker and a PATH whose `ck` writes a sentinel / Then exit 0 and no sentinel | real shell command, real hook | HOOK |
| TC-100 | 6.1, 6.6, 6.8 | Hook integration | Given a linked worktree of the repo with its own spec copy / When `ck progress begin demo --kind research` runs there and a fetch arrives with cwd and `CLAUDE_PROJECT_DIR` in the worktree / Then marker, tickets and ledger are under the worktree and the fetch is recorded there; the main checkout has none, and a payload from a session in the main checkout is neither recorded nor blocked | real `git worktree`, real hook | HOOK |
| TC-101 | 5.4 | Table | `normalize_url` against a fixed table. Equal: scheme case, host case, `:443` on https, `:80` on http, fragment, `https://h` vs `https://h/`. Not equal: added query, changed query value, path case, trailing slash on a non-empty path, http vs https, a non-default port, another path | pure seam, hand-written expectations | HOOKP |
| TC-102 | 2.9, 7.4, 7.6, 9.7 | CLI integration | Given a ledger binding two agents whose transcripts are at `projects/<p>/<session>/subagents/agent-<id>.jsonl`, beside an unrelated main-session transcript with usage / When `ck cost --run <key> --json` / Then `priced_usd` is the sum of those two agents only; with one transcript missing, exit 1 | real `ck cost` | REPORT |
| TC-103 | 7.4, 7.5 | E2E | Given the real-ck workflow with transcripts whose usage puts `priced_usd` over `spendCapUsd` after R1 / Then the `spend R2` call exits 0 with a numeric `priced_usd`, R2 is in `notStarted` with the spend-cap reason, and synthesis runs; with usage under the cap R2 starts | real `ck cost`, transcripts on disk | WFE2E |
| TC-106 | 4.5, 5.6, 5.7, 8.2, NFR-1 | E2E (Python) | Given R1 with C1 supported (full bind-call-result proof by its researcher and by its verifier) and C2 cited, fetched, and judged `refuted` by the verifier, which then did what the verify prompt says (wrote both verdicts and set `"unverified": true` on C2, nothing else) / When `ck gate demo --research R1 --json` / Then exit 0, `summary.unverified` 1 and `supported` 1; the same finding with C2 left unmarked exits 1 on `verdicts-support` naming C2. Then a RESEARCH.md stating C2 without its `(unverified)` mark fails `synthesis-no-upgrade` and is renamed with `--reject`, while one that marks it and lists it under Still unknown passes | real `ck gate`, real hook ledger, real files | REVIEWCLI |
| TC-107 | 4.5, 4.2 | Contract (Workflow) | Given `prompts['verify R1']` from a stub run and `plugin/agents/verifier.md` / Then both tell the verifier to set `"unverified": true` on every claim it judged refuted or unreachable, the prompt's "edit nothing else" (if any) comes after and excepts that mark, and neither tells it to leave such a claim unmarked | prompt text + shipped agent file | WFREVIEW |
| TC-108 | 8.1, 8.2, 8.4, NFR-1 | CLI integration | Given a passing RESEARCH.md whose Decision map is a table `\| D<n> \| [R<n>.C<m>], ... \|` / When one change at a time: a prose line under `## Decision map`; a row with a third cell; a row whose cell holds words and no citation, or is empty; a row citing a claim of an unanswered task; a row citing unverified R1.C2 without `(unverified)`; `## Decision map` removed; `## Sources` removed / Then exit 1 and the matching check fails (`synthesis-cites` for prose, shape, missing citation, missing section; `synthesis-no-upgrade` for the unmarked or unanswered claim), and the untouched file passes, also with an added `\| D<n> \| - \|` row for a decision no answered finding informs (8.1) | real `ck gate --synthesis` | SYNTH |
| TC-109 | 8.1, 8.2, 8.4 | Contract (Workflow) | Given `prompts['synthesis']` / Then it asks for `## Decision map` as a table of decision id to `[R<n>.C<m>]` citations only, with no prose, and for the `(unverified)` mark directly next to each unverified claim's citation in the Decision map and in Findings by theme | prompt text | WFREVIEW |
| TC-110 | 8.1, 8.3, 8.5, 8.6, 2.8, NFR-1 | Workflow + CLI integration | Given a re-run of R1 (the only task answered before) whose gate now fails, R2 never started, and a RESEARCH.md from the earlier run citing R1's claims / Then one `synthesis` agent call whose prompt names `RESEARCH.md`, lists no finding file, lists R1 and R2 with their reasons for `## Still unknown` and asks for a `\| D<n> \| - \|` Decision map row per plan decision; then one `gate synthesis` call with `--synthesis --reject`, and `result.synthesis` built from its answer (`written: true`); with no earlier RESEARCH.md, the same two calls. When the synthesis agent errors, `gate synthesis` still runs with `--reject`, and a failing answer gives `{written: false, gateOk: false, rejectedTo: "RESEARCH.rejected.md"}`. Through the real CLI: the stale file, gated with no answered task, exits 1 and is renamed; a RESEARCH.md with only `\| D<n> \| - \|` rows, no claim and R1, R2 under `## Still unknown` passes | stub workflow; real `ck gate --synthesis --reject` | WFREVIEW, REVIEWCLI |
| TC-111 | 2.1, 2.2, 1.8, 7.2 | Contract | Given `plugin/skills/research/SKILL.md` / Then the approval list in step 3 names the run call cap beside the task caps and the run spend cap, and says a defaulted run call cap is marked as defaulted | shipped skill text | DOCSREVIEW |
| TC-112 | 4.3, 5.17, 6.9 | Hook + CLI integration | Given an active run and R1's finding citing only URL A, a verifier bound by its ticket Read / When the finding is then edited to add source S2 with URL B (and C1 re-pointed to S2), the verifier Reads its ticket again and fetches B / Then the first `bind` event carries `cited` = [normalized A], the fetch of B is denied with the verifier-scope reason and recorded `blocked`, a fetch of A is allowed; `ck gate --research R1` with a `supported` verdict on S2 fails `claims-have-verdict` ("no verifier fetch of B") | real hook, real gate | VSCOPE |
| TC-113 | 4.3 | Hook integration | Given an active run, R1 cap 50 and run cap 500 (no cap near binding), a verifier bound to R1 whose finding cites URL A / When its WebSearch, a WebFetch of URL B cited only by R2's finding, a WebFetch of A with an added query, and a WebFetch of A / Then the first three are denied with the deny shape and a reason naming the verifier rule (not a cap), each recorded `blocked`, and the fetch of A is allowed and recorded `call` | real `ck --hook research-ledger` | VSCOPE |
| TC-114 | 4.9, 6.9 | Hook integration | Given plugin mode (`ck --hook pre-tool-guard --plugin-hook` as `plugin/hooks/hooks.json` runs it), an active run, and a payload whose `cwd` is `<project>/src` / When Write to `specs/demo/research/ledger/<run>.jsonl`, to the marker, and a bound researcher's Write to `PLAN.md` / Then each is denied with the research reason; with no active run the same payloads get today's decision | real pre-tool guard command | WSCOPE |
| TC-115 | 6.1, 7.1 | Contract | Given `plugin/skills/research/SKILL.md` / Then `ck progress end` (step 6) is run only after the Workflow returns its result (or the launch failed or was refused), stated before the command by position, and step 5 does not end at "it is running" with step 6 following unconditionally | shipped skill text | DOCSREVIEW |
| TC-116 | 5.1 | CLI integration | Given research-tasks.md listing R1 and R2, R1 with a passing finding, R2 with no finding file / When `ck gate demo --research --json` (no task named) / Then exit 0, `tasks` is `["R1"]` and no `R2 finding-present` check appears; with `R2` named, exit 1 on `R2 finding-present` | real `ck gate` | REVIEWCLI |
| TC-117 | 4.9 | Hook integration (red-team) | Given an active run / When an agent with no bind and `agent_type` `spec:researcher` (and each of `ck-researcher`, `spec:verifier`, `ck-verifier`) writes `PLAN.md`; an agent bound to R1 and R2 tickets writes `src/x.py` and `research/R1.md` / Then each is denied; an agent with no bind and `agent_type` `workflow-subagent` or `general-purpose`, and the main session, get today's decision (TC-98) | real pre-tool guard | WSCOPE |
| TC-118 | 2.8, 6.3 | CLI + hook integration | Given a spec where R1 is already answered (gate-passing finding) and R2 is not / When `ck progress begin demo --kind research --json` / Then `research.tickets` has R1 and R2 tickets, the progress start lists only R2 as open, and a researcher that Reads R1's ticket has its next WebFetch recorded with `task: "R1"` | real `ck progress begin`, real hook | REVIEWCLI |
| TC-119 | 8.6, 1.5 | Contract | Given `plugin/skills/plan/SKILL.md` / Then its resume step reads `RESEARCH.md` and says never to cite `RESEARCH.rejected.md` | shipped skill text | DOCSREVIEW |
| TC-120 | 10.3 | Workflow + real CLI | Given the TC-77 fixture / When the real `ck plan calc --json` runs (exit code, stdout, stderr captured) and that exact capture is fed to `spec-implement.js`'s plan step through the direct-ck path and through the thin-runner result shape / Then the capture holds `has unknown Track` and a `trackError` key, and in both paths no task agent starts and no fallback schedule is used; the phrase is imported from one place shared with the Python assertion | real `ck plan` capture; `spec-implement.js` via `runWorkflow` | IMPLTRACK2 |
| TC-121 | 8.2, 8.4, NFR-1 | CLI integration (red-team) | Given R1.C1 unverified and R1.C2 verified / When RESEARCH.md bullets `- X [R1.C1]; Y (unverified) [R1.C2]`, `- X [R1.C1] (https://h/(unverified))`, `` - X [R1.C1] `(unverified)` ``, and the Decision map row `\| D1 \| [R1.C1], [R1.C2] (unverified) \|` / Then each fails `synthesis-no-upgrade` naming R1.C1; `- X [R1.C1] (unverified); Y [R1.C2]` and `- X (unverified) [R1.C1]` pass | real `ck gate --synthesis` | SYNTH |
| TC-122 | 3.3, 7.7, 5.14, 2.7 | Workflow | Given R1 whose researcher returns `capReached: true` with claims C1 (sourced) and C2 (marked unverified), R2 depending on R1, R3 independent / When the gate answer for R1 passes / Then `verify R1` and `gate R1` ran, R1 is in `answered`, R2 starts, and no reason mentions `cap`. When the gate answer for R1 fails / Then R1 is failed with a `gate:` reason and R2 is in `notStarted` naming R1. When the capped researcher wrote no finding and the gate answers `finding-present` failed / Then R1 is failed with that reason. `taskOutcome({researcher: {capReached: true, ...}, verifier, gate})` equals the outcome for the same input without `capReached` | stub workflow; decisions block | WFCAP |
| TC-123 | 7.7 (budget; design "Researcher budget contract") | Contract + CLI integration | Given `prompts['research R1']` from a stub run, `plugin/agents/researcher.md`, and the researcher ticket that the real `ck progress begin demo --kind research --json` writes for R1 with cap 80 / Then each tells the researcher to leave a verifier reserve (at least one call per source it intends to cite, and never less than a third of the cap); the ticket states `Verifier reserve: 27` beside `Cap: 80`; the verifier ticket has no reserve line; none of the three says the hook blocks the researcher below the task cap | shipped text; real ticket file | WFCAP, BUDGET |
| TC-124 | 5.18, 5.4, 5.17 | CLI + hook integration | Given C1 citing S1 (URL A) with a `supported` verdict, and a hook ledger made by real hook calls in which A was fetched with 200: by R1's researcher and R1's verifier / only by R1's verifier / by one agent bound to R1 as both researcher and verifier, plus the verifier / by R2's researcher and R1's verifier / Then the first passes, and each other variant exits 1 with `sources-fetched` failing and naming A. Given the verifier, after binding, edits the finding so that C1 cites S2 (URL B, cited by C2 at bind time) and fetches B, while no researcher fetched B / Then `sources-fetched` fails naming B; when R1's researcher had fetched B, it passes | real hook, real `ck gate --research` | RPROOF |
| TC-125 | 6.6 (review V5) | Hook integration | Given an active run whose marker `started_epoch_s` is set to now - `MARKER_TTL_S` - 1 (older than the TTL) / When a bound researcher's PreToolUse WebSearch and WebFetch (also one past its cap) and PostToolUse WebFetch / Then each exits 0 with empty stdout (nothing blocked) and the ledger gains no line; then `ck progress begin demo --kind research --json` succeeds, writes a new marker (new run key, fresh `started_epoch_s`) and its tickets, and a fetch after a ticket Read is recorded in the new ledger | real hook, real `ck progress begin`, marker edited by the test | TTL |
| TC-126 | 6.6, 6.1, 7.1 (review V5) | Hook integration | Given an active run whose marker `started_epoch_s` is now - `MARKER_TTL_S` + 60 (still live) / When a bound researcher with cap 2 makes three PreToolUse WebFetch calls and one PostToolUse 200 / Then the first two are recorded `call`, the third is denied with the task-cap reason and recorded `blocked`, and the result is recorded; a second `ck progress begin demo --kind research --json` refuses with `research.error` | real hook, real `ck progress begin` | TTL |
| TC-127 | 2.11, 2.7 | CLI integration | Given a spec with research-tasks.md, `research/R1.md`, `research/R2.md`, two ledgers `research/ledger/<k1>.jsonl` and `<k2>.jsonl` (k2 later), `RESEARCH.md` and `RESEARCH.rejected.md`, and R1 answered / When `ck plan --research demo --archive --json` / Then exit 0, `archived` is `research/archive/<k2>`, `moved` lists exactly the spec-relative source paths of the moved files (e.g. `research/R1.md`, `research/ledger/<k1>.jsonl`, `RESEARCH.md`), not their destinations, each file is under it with identical bytes (ledgers under its `ledger/`), none is left in place, and `ck plan --research` on a newly written research-tasks.md reports no answered task. Run again with new files: a second directory `<k2>-2` is used and the first is unchanged. With nothing to move: exit 0, `archived` null, no directory. With a live marker for the spec: exit 2 naming the active run, no file moved | real `ck plan` subprocess, real files | ARCHIVE |
| TC-128 | 2.6, 2.11 | Contract | Given `plugin/skills/research/SKILL.md` / Then step 2 says that on "regenerate" it runs `ck plan --research <spec> --archive --json` before writing `research-tasks.md` (by position), stops on a nonzero exit, and on "keep" moves nothing | shipped skill text | ARCHIVE |

## Properties

Libraries and settings:
- **Python: Hypothesis.** Pure seams: `@settings(derandomize=True, max_examples=200, database=None, deadline=None)`.
  Properties through the real CLI or hook process: `@settings(derandomize=True, max_examples=25, database=None,
  deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])`, using `fresh_env()`/a temp dir inside
  the body (as `stats_helpers.fresh_env` documents).
- **Node: no property library is installed** (no test package.json; constraint: no new dependencies). Each JS
  property runs over `tests/js/research_gen.mjs` (mulberry32, seed 42, 200 cases), plus the enumerated edge cases
  listed in its row, as a table-driven test. The cross-language parity property (P-10) is driven by Hypothesis.

| ID | Requirement | Property | Generator domain | Expected decision |
|----|-------------|----------|------------------|-------------------|
| P-1 | 3.1, 3.5 | For any acyclic research graph with answered set A and running set U, `research_tasks.plan_research(doc, A, U).ready` is exactly the tasks not in A or U whose deps are all in A, ordered by longest remaining chain desc, then numeric id asc (R2 < R10) | DAGs of 1-15 tasks with canonical ids `R1..R15` (so numeric order R2 < R10 is exercised); random answered/running subsets; forced ties on chain length. Non-canonical forms (`r1`, `R01`) are negatives in P-4 | ready set and order as stated |
| P-2 | 3.1, NFR-5 | For any graph and slots k, the workflow's `readyResearch` starts min(k, |ready|) tasks, the same prefix as P-1's order | seeded DAGs, k in 1..8 | prefix of ready order |
| P-3 | 3.3 | For any graph and any failed set F, no task with a transitive ancestor in F is ever started; every task with no ancestor in F and not answered is started by run end (slots ≥ 1) | seeded DAGs, F random subset, slots 1-4, random completion order | started set = descendants-free set |
| P-4 | 3.4 | For any graph with at least one cycle (self-loop, 2-cycle, long cycle) or a dependency on an id not in the file (near-misses: `R0`, `R{n+1}`, `r1`, `R01`, `Task 1`, `1`, a test-track task number from tasks.md), `plan` reports every task on the cycle in `cycles` / every bad edge in `unknown`, none of them is ready, and the workflow refuses with no `research` call | generated graphs with injected cycles and unknown ids | refused; offending ids named |
| P-5 | 3.5 | For any tasks.md content (absent, empty, valid, unknown Track, binary garbage), `ck plan --research` output is byte-identical (metamorphic: tasks.md never read) | Hypothesis text/binary for tasks.md, 25 examples, real CLI | identical output |
| P-6 | 3.2 | Metamorphic: for any graph, marking one more ready task answered never removes a task from ready except that task itself; every newly ready dependent appears | DAGs, random answered task | ready' ⊇ ready \ {t} ∪ newly-unblocked |
| P-7 | 2.7, 2.8 | For any answered set A and rerun list X ⊆ known ids, the set of tasks given a `research` call = all − A when X is empty, and exactly X when it is not (2.8: named tasks run alone, TC-10), in both cases minus tasks with a failed or unanswered dependency; no other task gets a `research`, `verify` or gate call | seeded: A, X random; X with unknown ids (rejected, no call) | as stated |
| P-8 | 7.4, 7.5 | For any sequence of spend readings s1..sn and cap c, a task is started only right after a cost check returning a number s < c; once a check returns s ≥ c, no later task starts; running tasks still finish | spend values: 0, c−0.01, c, c+0.01, large; caps 0.5-50; boundary pairs | start iff s < c, monotone stop |
| P-9 | 7.6 | For any cost-check answer outside "exit 0 and finite non-negative number `priced_usd`", the task does not start and the reason is spend unknown | exitCode ∈ {1, 2, -1}; json ∈ {null, {}, {priced_usd: null}, {priced_usd: null, transcripts: 2}, {priced_usd: "1.2"}, {priced_usd: "$1.20"}, {priced_usd: NaN}, {priced_usd: -1}, {priced_usd: Infinity}, {priced_usd: true}, {usd: 1.2}}; thrown error | not started |
| P-10 | 3.1, 3.5 | Differential: for any DAG, the JS workflow's ready order (decisions block, via node) equals `ck plan --research`'s `ready` for the same research-tasks.md | Hypothesis DAGs 1-10 tasks, 25 examples | equal lists |
| P-11 | 5.2, 5.3, 5.4, 5.5, 5.6, 5.15, 5.16, 5.17, 5.18, NFR-1 | For any finding and hook fetch list, `evaluate_task(...).ok` is true iff every claim not marked unverified has: a source id, that id in the agent ledger with `fetched: true`, a fetch of the same URL with int code 200-299 attributed to this task by an agent bound to it as its researcher only (a hook-recorded bind, call and result, 5.16, 5.18), verdict `supported` on one of the claim's own sources and its URL (4.3, 5.15), a fetch as above of that URL by the task's verifier (5.17), and no matching verdict other than `supported`; mismatched verdicts change nothing (5.15); plus informs valid | generated findings 0-12 claims; each field independently present/absent/wrong; URL surface forms: exact, trailing slash, `http` vs `https`, different case host, added query, fragment, URL of another claim; verdict forms: `supported`, `Supported`, `SUPPORTED `, `refuted`, `unreachable`, `partially supported`, `""`, null; verdict source/URL: the claim's, another claim's source, the right source with another URL, missing; ledger records: full bind-call-result, no bind, no call, call of another agent; fetching role: researcher only, verifier only, both agents, one agent bound as both; an extra mismatched verdict of each form | ok iff the conjunction holds; URL equality from TC-101's fixed table, never from `normalize_url` itself |
| P-12 | 5.4, 6.2, 6.4 | Complement: for any hook fetch that is not (int 2xx AND attributed to this task), adding it to the fetch list never turns a failing claim into a passing one | codes: 100, 199, 200, 204, 299, 300, 301, 304, 399, 404, 500, 0, -1, "200", 200.0, True, None, missing; task attribution: this task, other task of the same spec, same id of another spec's run, None (unattributed), ambiguous | proof only for int 200-299 attributed to this task |
| P-13 | 5.7 | Metamorphic: for any finding whose gate passes, marking any subset of claims unverified (and removing their source/verdict) keeps it passing and the unverified count rises by the subset size | passing findings; random subsets | still ok; counts move as stated |
| P-14 | 5.6, 4.5 | Metamorphic: for any passing finding, changing one non-unverified claim's verdict to refuted or unreachable turns it failing, and so does pointing its only verdict at another claim's source (5.15); changing a failing finding's claims never moves fail -> pass except by adding the missing proof, or by marking the unproven claims `unverified` or dropping them (4.5, 5.7, TC-63) | passing findings, one mutation | pass -> fail |
| P-15 | 5.8 | For any `Informs` value, the informs check passes only for ids present in PLAN.md's Decisions or `## Research`; negatives from the real PLAN.md: decision ids present in another spec's PLAN, `D0`, `D{max+1}`, `d1`, `D1.1`, any `Q<n>` id (a question, listed in `## Research` or not), `Task 1`, `1.1` (a criterion id), empty, missing line | PLAN.md fixtures with decisions D1-Dn, questions Q1-Qm and a D id named only in `## Research` | pass iff id ∈ allowed set; all listed negatives fail |
| P-16 | 5.10 | For any corruption of any one input file (truncation at a random byte, a random byte flipped to invalid UTF-8, JSON type swaps, empty, missing keys), `ck gate --research` exits 1 (never 0, never 2 unless usage, never a traceback) and names the input; a hook ledger emptied or cut at a line boundary is a valid shorter ledger, so such cuts are generated to drop a proof record and the hook-ledger check fails instead; a finding cut just before its Verification block is a valid finding with no verdicts, so the verdict check fails instead (5.5) | Hypothesis over corruption kind × input × offset, 25 examples, real CLI | fail closed |
| P-17 | 5.2-5.10 | Round trip: for any finding model, `parse_finding` of the text `write_finding(model)` wrote equals the model | generated models incl. unicode, pipes, backticks, colons and newlines in claim text, URLs with query strings | equal |
| P-18 | 7.1, 7.3, 6.3, 6.5 | For any sequence of attributed calls to tasks with caps (researcher WebSearch and WebFetch, and verifier WebFetch of URLs in its cited snapshot), the number allowed per task equals min(requests, cap) when the run cap is not binding; blocked calls do not consume cap; every call up to the cap is allowed | caps 0-20; sequences 0-60 calls over 1-4 tasks; researcher calls of both tools, verifier WebFetch of cited URLs only | allowed_t = min(req_t, cap_t) |
| P-19 | 7.2, 6.4 | For any interleaving of attributed and unattributed calls, the total allowed never exceeds the run call cap, and a call is blocked as soon as allowing it would exceed it | run caps 0-30; unattributed fraction 0-100% | Σ allowed ≤ runCap |
| P-20 | 6.6 | For any payload (any tool name incl. `WebFetch`, `WebSearch`, `Bash`, `Edit`; with/without ticket binds; any code) with no active run, the real hook exits 0 with empty stdout and writes nothing | tool names, ticket binds, events Pre/Post | no record, no deny, no write |
| P-21 | 6.4 | For any agent bound by ticket Reads to 0 or ≥2 distinct tasks, its recorded task is null (unattributed); with exactly one, it is that task | bind sets from the spec's real task ids plus one from another active spec | attribution as stated |
| P-22 | 10.2, 10.1 | For any Track value, `ck plan` succeeds iff the value is a known track (case-insensitive `test` / `test ...` prefixed forms as today, `impl`, surrounding whitespace allowed) or the line is absent; otherwise it fails naming the task and value | known: `test`, `Test`, `TEST`, ` test `, `impl`, `Impl`, `impl `; unknown: `research`, `Research`, `docs`, `implementation`, `imp`, `i mpl`, `impl/test`, `spike`, `` `impl` ``. An empty `**Track:**` value is left out of the domain (design says whether it means "absent" per 10.4). Values that start with `test` (e.g. `test-only`, `test (property)`) stay known, matching today's `startswith("test")`, so 10.1 holds | pass iff known or absent |
| P-23 | 9.8 | For any research record with arbitrary text in labels, prompts, results, URLs and spec names, share/export output keys ⊆ the create/implement allowlist and contain none of those texts | Hypothesis text incl. URLs, emails, paths; 25 examples, real CLI | allowlisted keys, no leak |
| P-24 | NFR-2 | For any generated research spec, two runs of `ck gate --research --json` and of `ck plan --research` give identical output (gate: except `durationS`) | generated specs, 25 examples | identical |
| P-25 | 4.2, 5.5 | For any finding with n claims, the verify step's prompt lists all n claim ids, and the gate fails if any of the n not marked unverified lacks a verdict (5.5, 5.7) | n 1-30 (seeded), one random verdict removed | all listed; missing -> fail |
| P-26 | 8.2, 8.4, NFR-1 | For any RESEARCH.md and findings, `synthesis-no-upgrade` passes only if every cited unverified claim has its own `(unverified)` mark directly next to its own `[R<n>.C<m>]` citation (only spaces between), outside URLs and backtick code spans, in `## Findings by theme` and in `## Decision map` | lines citing 1-3 claims with mixed unverified flags; the mark placed directly before or after the right citation, next to another claim's citation, elsewhere on the line, inside a URL (`https://h/(unverified)/p`, `(https://h/(unverified))`), in backticks, case variants (`(Unverified)`, `(UNVERIFIED)`), and `unverified` without parentheses; bullets and Decision map rows | pass iff every cited unverified claim is marked as stated; the oracle is a hand-written rule in the test, not `check_synthesis` |
| P-27 | 4.3 | For any verifier-bound call, `decide_call` denies every WebSearch, and allows a WebFetch only if its URL equals a URL in the verifier's `cited` snapshot by TC-101's fixed table (when no cap binds) | URLs drawn from the negative space: another task's cited URL, the cited URL with an added query, a trailing slash on a non-empty path, http vs https, another path, path case; plus the exact cited URL and its TC-101-equal forms (host case, fragment, default port); caps far above the call count | deny every search; allow fetch iff URL in the snapshot by the TC-101 table, never by `normalize_url` itself |
| P-28 | 2.11 | For any set of spec-relative entries and existing archive directory names, `archive_plan` moves exactly the entries that are `research/R<n>.md`, `research/ledger/*.jsonl`, `RESEARCH.md`, `RESEARCH.rejected.md` or `research-tasks.md`, each to a distinct destination under one `research/archive/<name>/` whose name is not in the existing set; with no such entry it returns no destination and no move | entry sets mixing research files with near-misses (`research/R1.md.bak`, `research/notes.md`, `research/archive/x/R1.md`, `research/ledger/x.json`, `tasks.md`, `PLAN.md`); run keys 0-3; existing names including the chosen name and its `-2` | moves = the research files, injective, under a fresh name; the oracle is written in the test, not `archive_plan` |

## Harness Contract

Names below are what the tests import or invoke, as built (rewritten to the built names by the 2026-12-22 review
decisions, V4). If a name changes, the reconciliation changes the tests and this table in the same task (PLAN.md:
names and formats may change without asking); the behavior may not.

**CLI**
- `ck plan --research <spec> [--exclude R1,R2] [--json]` -> `ck-research-plan/1` JSON (keys sorted: `order`, `titles`,
  `deps`, `informs`, `caps`, `capsDefaulted`, `spendCapUsd`, `runCallCap`, `answered`, `remaining`, `ready`, `chain`,
  `cycles`, `unknownDeps`, `problems`); exit 0, exit 1 with the JSON still printed on cycles, unknown deps or parse
  problems, exit 2 naming `research-tasks.md` when it is missing. Never reads tasks.md. `--archive` (2.11) prints
  `{"archived": str|null, "moved": [str]}`, `moved` holding each moved file's spec-relative source path (not its destination); exit 2 while a live marker exists for the spec.
- `ck gate --research <spec> [R<n> ...] [--task R<n>] [--synthesis [--reject]] [--json]` -> `ck-gate/1` object (`schema`,
  `spec`, `tasks`, `ok`, `checks: [{name, ok, detail, warning}]`, `failures`, `summary` with `claims`, `supported`,
  `unverified` and, with `--reject`, `rejectedTo`, `durationS: 0.0`); exit 0 all pass, 1 any fail, 2 usage (no
  research-tasks.md, unknown task id).
- Run activation: `ck progress begin <spec> --kind research --json` -> JSON with `run` and `research: {active, marker,
  ledger, tickets}` (or `research: {error}`); deactivation `ck progress end <spec> --outcome
  completed|stopped-spend-cap|failed --json`. There is no `ck research` command group. Run status is derived by the
  tests from the hook ledger `specs/<f>/research/ledger/<run key>.jsonl` (`ck-research-ledger/1`, events
  `bind|call|blocked|result|error`) and the marker `.ck/research/active/<spec>.json` (`caps`, `run_call_cap`,
  `started_epoch_s`); `research_helpers.status(project, run)` computes `used`, `unattributed`, `total`, `caps`,
  `runCap`, `fetches` and the count of `error` events from them.
- `ck eta <spec> --kind research`, `ck stats begin --kind research`, `ck stats show --kind research`, `ck cost --run
  <key> --json` (spend in `priced_usd`) as in the requirements; `ck progress event` accepts the research workflow's
  phase titles and `task-start` / `task-end --outcome answered|failed|skipped`.
- `ck --hook research-ledger` (`claude_kiro.hooks.research_ledger:hook`) registered in `HookRegistry` and
  `HOOK_SETTINGS` with matcher `WebFetch|WebSearch|Read` for PreToolUse and `WebFetch` for PostToolUse; plugin shim
  `plugin/bin/ck-research-hook`, vendored `RESEARCH_HOOK_COMMAND`. Block = the `hookSpecificOutput` deny shape
  (`permissionDecision: "deny"`) or exit 2. A PostToolUse ledger write failure returns `additionalContext` "research
  ledger write failed: ...".

**Python seams** (pure, no I/O unless stated)
- `claude_kiro.research_tasks`: `parse_research_tasks_text(text) -> ResearchTasksDoc` (defaults applied),
  `plan_research(doc, answered, exclude) -> ResearchPlan`, `research_readiness(plan_text) -> Readiness`,
  `archive_plan(entries, run_keys, existing) -> ArchivePlan` (2.11), `DEFAULT_CAPS = {"brief": 30, "standard": 80,
  "deep": 160}`, `DEFAULT_SPEND_CAP_USD = 25.0`.
- `claude_kiro.research_gate`: `parse_finding(text) -> Finding` (raises `FindingError` with `.block`),
  `evaluate_task(task, finding_text, hook_events, hook_error, decision_ids) -> TaskEvaluation` (`.ok`, `.checks`,
  `.claims`, `.supported`, `.unverified`), `check_synthesis(research_md, findings, answered, all_tasks) ->
  List[Check]`, `run_research_gate(...)`, `CHECKS` (the eight rule names).
- `claude_kiro.research_ledger`: `normalize_url(url)` (pinned by TC-101's table; P-11 takes its expected URL equality
  from that table), `is_success(code)` (true only for an int 200-299), `attribute_agent(events, agent_id) ->
  Attribution`, `decide_bind(marker, ticket_path)`, `decide_call(call: CallAttempt, attribution: Attribution, counts:
  CallCounts, caps: RunCaps, cited_urls: FrozenSet[str]) -> CallDecision(allow, reason)`, `counts_from_events(events)`,
  `proven_urls(events, task, role=None)`, `decide_write(attribution, target, run, agent_type=None)`,
  `marker_is_live(marker, now_epoch_s)`, `MARKER_TTL_S`, `checkout_root(path)`.
- Attribution in tests is ticket binding: the factory's `hook(..., task=, role=)` sends the ticket Read first.
- `claude_kiro.hooks._shared.spec_parser`: `classify_track(raw)`, `validate_tracks(tasks)` raising `TrackError` (with
  `.problems`) for an unknown Track (TC-76/77 go through the CLI; P-22 may call them directly).
- `claude_kiro.analytics.roles.match_label(label, "spec-research")` -> role researcher / verifier / synthesis.

**Workflow `plugin/workflows/spec-research.js`**
- `export const meta = { name: 'spec-research', ... phases: [Plan, Research, Synthesis] }`.
- args as design.md states (`feature`, `projectRoot`, `specDir`, `planPath`, `date`, `progressRun`, `etaLine`,
  `tickets`, `rerun`, `agents`, `researcherAgent`, `verifierAgent`, `runnerAgent`, `agentSlots`); deps and answered
  come from the `plan research` thin call, not from args.
- Agent labels: `plan research`, `spend R<n>`, `research R<n>`, `verify R<n>`, `gate R<n>`, `synthesis`, `gate
  synthesis`, `progress <event>`; thin ck calls use the `CK_CALL` schema (`exitCode`, `json`) and are answered by
  argv: `ck -C <root> gate --research <spec> R<n> --json`, `ck -C <root> cost --run <key> --json` (spend in
  `priced_usd`, a number or null; there is no `usd` field; the stub's default answer is a captured real output),
  `ck -C <root> gate --research <spec> --synthesis --reject --json`, `ck progress event ...`.
- `research R<n>` result `{task, path, claims: [{id}], capReached: bool, ledgerErrors?: [str]}`; `verify R<n>` result
  `{task, verdicts: [{claim, verdict, note}], ledgerErrors?: [str]}`.
- Return value: `{outcome: 'completed'|'stopped-spend-cap'|'refused', answered: [id], failed: [{task, reason}],
  notStarted: [{task, reason}], unverifiedHeavy: [id], ledgerErrors: [str], synthesis: {written, gateOk, failures,
  rejectedTo}}`; failed reasons start with `gate:` or `agent-error:`; notStarted reasons are `depends on failed R<n>`,
  `depends on unstarted R<n>`, `spend cap reached`, `spend unknown: <msg>`, `not named in this re-run`.
- Pure block between `// --- decisions (pure; loaded by tests) ---` and `// --- end decisions ---` exposing
  `readyTasks`, `chainLengths`, `readyResearch`, `readSpend`, `mayLaunch`, `taskOutcome`, `synthesisInputs`,
  `runSummary`. No `Date`, no `Math.random`.

**Agents and skill**
- `plugin/agents/researcher.md`, `plugin/agents/verifier.md` with frontmatter `name`, `description`, `model`,
  `effort`, `tools`; `ck agents` roles `researcher`, `verifier`; generated `ck-researcher.md`, `ck-verifier.md`.
- `plugin/skills/research/SKILL.md` launching `name: "spec:spec-research"` with the vendor-mode
  `.claude/workflows/spec-research.js` fallback, and referencing `without-workflow-tool.md`.

## Critical Paths

A. **Research run, happy path** (in-session, Workflow available)
1. Plan has Status `Research planned`, `## Research` with questions and caps; `ck principles check` ok - TC-3, TC-1, TC-2.
2. `/spec:research` writes research-tasks.md, shows it, waits for approval - TC-8, TC-9.
3. `ck plan --research` gives deps/ready - TC-20, TC-92.
4. Run activated; researchers start in parallel by chain order - TC-14, TC-15, TC-48; a regenerated task list archives
   the earlier run's files first - TC-127, TC-128.
5. Researcher fetches recorded and attributed by the hook, caps enforced - TC-48, TC-50, TC-52, TC-59.
6. Finding written; verifier re-checks every claim with WebFetch only - TC-24, TC-25, TC-26, TC-27.
7. `ck gate --research` passes; task answered; dependents start - TC-35, TC-47, TC-16.
8. Synthesis writes RESEARCH.md and its gate passes; run ends; summary and route question - TC-65, TC-67, TC-94, TC-95,
   TC-13.
9. Run visible in progress, eta, stats, cost - TC-68, TC-69, TC-71, TC-73.
10. End to end - TC-90.

B. **Evidence failures are caught**
1. Page failed to load (404/blocked) though the agent ledger says fetched - TC-39, TC-49.
2. Misread line: verifier refutes -> gate fails or claim unverified - TC-29, TC-30.
3. Unattributed, other-task or forged fetch offered as proof - TC-51, TC-39, TC-97, TC-98; verdict on another claim's
   source - TC-96.
4. Malformed inputs fail closed - TC-43.
5. Workflow never marks answered without a passing gate - TC-47, TC-85.
6. A refuted claim marked unverified keeps the task answered and never reaches RESEARCH.md as confirmed - TC-106,
   TC-107; RESEARCH.md cannot state an unverified claim unmarked, in any section - TC-108, TC-121; a stale RESEARCH.md
   is rejected when nothing is answered - TC-110.
7. The verifier cannot widen its fetch scope or search - TC-112, TC-113; research agents not bound to one task cannot
   write, also from a subdirectory in plugin mode - TC-114, TC-117; a source only the verifier fetched proves nothing -
   TC-124.

C. **Budget**
1. Per-task cap blocks over-cap call - TC-50, TC-52; run cap - TC-58; a capped researcher's finding is still verified
   and gated, and its prompt and ticket leave a verifier reserve - TC-17, TC-122, TC-123; a run older than the marker
   TTL is neither recorded nor capped, a younger one is - TC-125, TC-126.
2. Spend cap stops launches, running tasks finish, synthesis over answered - TC-60, TC-61; unknown spend fails closed - TC-62; real `ck cost` output feeds the check - TC-73, TC-102,
   TC-103.

D. **Re-run one task** - TC-10, TC-11.

E. **Fail closed on tasks.md** - TC-77, TC-78, TC-79, TC-80.
   The real `ck plan` output reaches the implement workflow's fail-closed branch - TC-120.

F. **No-Workflow path** - TC-12, TC-102.

G. **The installed hook runs where the session is** - TC-56, TC-99, TC-100, TC-88.

## Commands

All from the project root.

| Level | Command |
|-------|---------|
| Whole suite (gate verify) | `uv run pytest -q -n auto -m "not serial"` and `uv run pytest -q -m serial` |
| Research plan CLI | `uv run pytest -q tests/test_research_plan_cli.py` |
| Research gate | `uv run pytest -q tests/test_research_gate.py` |
| Gate properties | `uv run pytest -q tests/test_research_gate_properties.py` |
| Hook ledger and caps | `uv run pytest -q tests/test_research_hook.py` |
| Hook properties | `uv run pytest -q tests/test_research_hook_properties.py` |
| Hook overhead (serial) | `uv run pytest -q -m serial tests/test_research_hook_perf.py` |
| Unknown tracks | `uv run pytest -q tests/test_research_tracks.py` |
| Reporting | `uv run pytest -q tests/test_research_reporting.py` |
| Registration | `uv run pytest -q tests/test_research_registration.py tests/test_plugin.py` |
| Docs contracts | `uv run pytest -q tests/test_research_docs.py` |
| Principles | `uv run pytest -q tests/test_principles.py` |
| E2E (Python) | `uv run pytest -q tests/test_research_e2e.py` |
| Ready parity | `uv run pytest -q tests/test_research_ready_parity.py` |
| Workflow control flow | `node tests/js/spec_research.test.mjs` |
| Workflow properties | `node tests/js/spec_research_props.test.mjs` |
| Workflow + real ck | `node tests/js/spec_research_real_ck.test.mjs` |
| All JS via pytest | `uv run pytest -q tests/test_workflow_scripts.py -k spec_research` |
| Implement workflow (TC-79) | `node tests/js/spec_implement_unknown_track.test.mjs` |
| Vendoring before PLUGIN dogfood | `uv run ck vendor` then `uv run pytest -q tests/test_plugin.py` |
| Review fixes (Python) | `uv run pytest -q tests/test_research_synthesis_checks.py tests/test_research_verifier_scope.py tests/test_research_write_scope.py tests/test_research_review_cli.py tests/test_research_docs_review.py` |
| Review fixes (Node) | `node tests/js/spec_research_review.test.mjs` and `node tests/js/spec_implement_track_capture.test.mjs` |
| Review decisions (Python) | `uv run pytest -q tests/test_research_budget.py tests/test_research_researcher_proof.py tests/test_research_marker_ttl.py tests/test_research_archive.py` |
| Review decisions (Node) | `node tests/js/spec_research_cap.test.mjs` |

## Not Tested

- **Real LLM behavior.** Whether a real researcher finds good sources, or a real verifier judges "quote present /
  supports claim" correctly, is not testable deterministically (PLAN Risks: WebFetch returns a model-processed answer).
  Tests check the prompts say the right things (TC-27, TC-28, TC-66) and that the deterministic gate refuses whatever a
  wrong agent output would produce.
- **Whether RESEARCH.md's wording is faithful.** Citations, `unverified` marks and the still-unknown list are checked
  deterministically (TC-94); whether a cited bullet paraphrases its claim correctly is a judgment and is not tested.
- **Real Claude Code hook delivery.** That Claude Code fires PreToolUse/PostToolUse for WebFetch in Workflow agents
  was confirmed once in EXPLORE.md Q1, and that Read and WebSearch fire it too with the same `agent_id`, in Workflow
  agents and Agent-tool subagents, was confirmed by the one-time probe of Task 53 (EXPLORE.md Q2). Tests replay those
  payload shapes instead of launching `claude`; no automated test repeats the probe.
- **Whether a real researcher keeps the verifier reserve.** The reserve is a prompt and ticket rule (TC-123), not
  enforced by the hook (7.3); a researcher that ignores it can still use the whole cap, and its unchecked claims then
  pass only as `unverified` or fail the gate.
- **Real network fetches.** No test fetches a URL (`no_network` on hook tests).
- **Interactive approval (2.2, 2.3, 2.6) and the route question (2.10)** are checked as skill text, not as a live
  session obeying it.
- **Per-domain permission prompts in a long run (11.3)**: documented allow rule only, checked as text.
- **OpenCode** behavior beyond vendoring (out of scope).
- **`ck run` research runs** (out of scope); TC-84 only checks `ck run` still denies WebFetch.
- **Shell writes to the hook ledger.** The runtime write guard (4.9, 6.9) covers the edit tools and is tested (TC-98
  and the Story 4 red-team); a shell command that writes a complete, consistent forged record is not prevented or
  tested.
