# Spec Review: research-track

**Date:** 2026-12-19
**Mode:** create
**Result:** Needs work

## Fixed
| ID | File | Severity | Problem | Fix applied |
|----|------|----------|---------|-------------|
| R1 | requirements.md, design.md, tasks.md | critical | Ticket binding rests on Read/WebSearch hook events and a shared `agent_id` that nobody has checked | New Assumption; new Task 53 probes it in real Claude Code, and Tasks 8 and 28 depend on it. Design names the fallback. The fallback takes searches out of the per-task cap (D7), so a failed probe comes back to you instead of being adopted |
| R2 | requirements.md, design.md, test-plan.md, tasks.md | major | A verdict on another claim's source passed the gate | New 5.15: such a verdict is not a verdict for the claim (applies 4.3 and 5.5). TC-96, P-11 and P-14 cases. One matching verdict per claim is enough, not one per cited source, because 4.2 asks for a verdict per claim |
| R3 | requirements.md, design.md, test-plan.md, tasks.md | major | A hand-written ledger line could prove a fetch | New 5.16 and the `proven_urls` seam: proof needs a hook-recorded bind, call and result, with contiguous `seq`. New 6.9: no agent may edit the ledger, marker or tickets during a run. TC-97, TC-98. Shell writes are not blocked; this is listed under Not Tested |
| R4 | requirements.md, design.md, tasks.md | major | The no-Workflow path could not run more than its first tasks | 2.9 says the main session drives Agent-tool researcher and verifier subagents that read tickets; `ck cost --run` also prices those subagents' transcripts (TC-102). Where no transcripts are readable, the skill warns before approval and 7.6 applies as written. It does not refuse up front, since 7.4 and 7.6 allow the first tasks at a known $0 |
| R5 | requirements.md, test-plan.md | major | 5.5 contradicted 5.7 on `unverified` claims | 5.5 covers only claims not marked `unverified`; P-25 and TC-40 match |
| R6 | design.md, test-plan.md, tasks.md, requirements.md | major | The documents disagreed on the stored kind | Settled the other way round from the proposed fix, so that 9.4 holds as written: the kind is `research` everywhere, and `spec-research` is only the record's `workflow` value, as with `spec-implement`. `agentcollect` must map the kind to that workflow name |
| R8 | requirements.md, tasks.md | minor | Unverified-heavy and the NFR-3 statistic were undefined or contradictory | 2.10 defines it as at least half the claims; NFR-3 is a median over 20 calls relative to `ck --version`; Task 28 uses the median |
| D1 | design.md, test-plan.md, tasks.md | critical | In vendored projects every Read would start Python, and pinned tests blocked the shim | `HOOK_SETTINGS` entries may carry a `command`; the research entries use an inline shell marker guard. Install, status and removal recognise it. Task 26 also updates two more pinned hook lists, in `tests/test_gate.py` and `tests/test_guard_postcheck.py` |
| D2 | design.md, test-plan.md, tasks.md | major | The marker could land in a different checkout from the one the hook checks | One root rule, `checkout_root` (the session's checkout, never `main_root`), used by activation, hook, guard and cost lookup. TC-100 covers a worktree session |
| D4 | design.md, test-plan.md, tasks.md | major | The no-Workflow path could not attribute fetches or price itself | Fixed together with R4 |
| D7 | design.md, tasks.md | minor | `readyTasks` copied verbatim ignores `R<n>` numbers in ties | The copy's number parser accepts the `R` prefix; the helpers `decisionIds` and `hasKey` are copied too |
| D8 | design.md, test-plan.md, tasks.md | minor | `synthesis-cites` could not be decided mechanically | Line-based rule: under Findings by theme, only `###` headings and one-line cited bullets. TC-94 |
| T1 | tasks.md, test-plan.md | major | The hooks.json parity test would fail on the shim, and Task 52 could not fix it | Task 26 extends the test to accept the shim; Task 28's Verify runs it |
| T2 | tasks.md, design.md, test-plan.md | major | The guide's path proved nothing and did not name the new agent types | Task 50 starts `spec:researcher` and `spec:verifier` subagents that read tickets; TC-12 checks this at Task 50 |
| T3 | design.md, tasks.md, test-plan.md | major | PLAN.md `## Research` had no defined format | Grammar added to design Data Models; Tasks 1, 6, 49 and 51 point to it; TC-1 runs the plan skill's own example through the parser |
| T5 | design.md, tasks.md | minor | `ck gate` behaviour on an unknown track was unclear and checked twice | Only `run_gate` checks; the CLI prints its failed `track-known` result and exits 1 |
| T6 | tasks.md, test-plan.md | minor | TC-79 ran at a task that could not fix what it checks | Moved to `tests/js/spec_implement_unknown_track.test.mjs` (Task 32), run in Task 35's Verify |
| T7 | tasks.md, design.md, test-plan.md | minor | Vendored Read overhead was not bounded | Fixed by D1's guard; TC-88 and TC-99 check that a Read with no active run starts no `ck` |
| V1 | test-plan.md, tasks.md, design.md | critical | The spend tests used `usd`, a field real `ck cost` never prints | `priced_usd` everywhere; new `readSpend` seam; `priced_usd: null` or only `usd` is unknown spend (7.6). The stub's default answer is captured real output, and TC-73 checks its keys |
| V2 | tasks.md, test-plan.md | major | The real-ck end-to-end test had no transcripts, so spend checks could not work | Task 44 builds a fake Claude home with a transcript per scripted agent; TC-103 covers the spend cap against real `ck cost` |
| V4 | tasks.md, test-plan.md | major | `normalize_url` was its own oracle | Hand-written truth table (TC-101, Task 7), which P-11 uses for expected equality |
| V5 | tasks.md, test-plan.md | major | A shim that always exits 0 passed every test | TC-99 runs the shipped command strings from a subdirectory and checks the ledger and the deny |
| V6 | test-plan.md, tasks.md, design.md | major | The synthesis gate had no passing test, and the workflow's use of its result was untested | TC-94 (pass, and one failure per check), TC-95 (the result reports a failed gate), TC-67 asserts `gateOk`; stale Not Tested bullet replaced |
| V7 | tasks.md, design.md, test-plan.md | major | The implement workflow could still schedule tasks after a mid-run track error | Task 35 makes `runPlan` treat that error as final, with no retry or fallback; TC-79 gains the mid-run case |

## Needs Your Decision
All six are decided and applied to the spec files.

| ID | Question | Options | Conflicts with | Raised by | Decision (2026-12-19) |
|----|----------|---------|----------------|-----------|----------|
| V3 | Should a claim count as verified only when the hook ledger shows a verifier-role fetch of its cited URL? That would stop a researcher-written verdict block from passing the gate. Or is a verdict entry in R<n>.md enough, as design.md has it now? | (a) Require a verifier-role fetch of the cited URL in the hook ledger. (b) Keep the design as it is: a verdict entry in R<n>.md is enough. | None recorded; PLAN.md Principles keep "anything that changes what counts as verified" with you | adversarial review | (a) Require a verifier-role fetch. PLAN.md D12 |
| C1.1 | A claim has a matching `supported` verdict and also a `refuted` verdict that records another claim's source. Should its task pass the gate (a mismatched verdict is ignored, 5.15), or fail (any `refuted` verdict carrying the claim's id counts)? | (a) Follow 5.15 as written: ignore the mismatched verdict, the task passes. (b) Keep the design: the task fails, and 5.15 gets an exception for `refuted` and `unreachable`. | 5.15, P-11 vs design.md Rule details, TC-96 | found by the consistency check | (a) Ignore the mismatched verdict. PLAN.md D13 |
| C1.2 | An unknown track appears in `tasks.md` while the implement workflow is running. Should tasks already running be stopped before their gate, landing and Done status, or allowed to finish them? | (a) Follow 10.3 as written: start no task, run no gate, change no status; running work stays on its branch, unlanded. (b) Let running tasks finish, gate and land as usual; only new starts stop. (c) Let running agents finish their work, but hold gates and landings until `tasks.md` is fixed. | 10.3 vs design.md Error Handling 10.3, TC-79, Task 35 | found by the consistency check | (a) Nothing more gates, lands or changes status. PLAN.md D14 |
| C1.3 | Synthesis writes a RESEARCH.md that fails the synthesis gate, for example because it states an unverified claim as confirmed. Should that file stay in place with a warning in the summary, or not be left as RESEARCH.md? `/spec:plan` reads the file on resume (1.5) and would not see the warning. | (a) Follow NFR-1 as written: a file that fails the gate is not left as RESEARCH.md (for example, renamed to a rejected draft). (b) Keep the design: the file stays, the run still reports `completed`, and the summary says not to rely on it. (c) The file stays, and `/spec:plan` re-runs the synthesis gate before citing it. | NFR-1, 8.2 vs design.md Workflow result | found by the consistency check | (a) Rename to RESEARCH.rejected.md. PLAN.md D15 |
| C1.4 | `ck cost` cannot give the spend at one task start, which can be momentary: `priced_usd` is null until an agent's transcript has usage in it. Should that hold back only that task, with a new check at each later start, or stop all further starts in the run? | (a) Follow 7.6 as written: that task does not start; later tasks get their own check. (b) Keep the design: no further task starts in the run. (c) Retry the check a few times, then do as in (b). | 7.6, 3.2 vs design.md Error Handling 7.6, Task 46 | found by the consistency check | (a) Hold only that task. PLAN.md D16 |
| C2.1 | Should a task in `tasks.md` with `**Track:** implementation` be accepted as an impl task, or refused as an unknown track? | (a) Refuse it, the strict reading of 10.2: the known tracks are `test` and `impl`, as the error message says, and P-22 stays as it is. (b) Accept it as impl, as design.md and Task 4 have it; P-22 then drops it from its unknown values and the error message names it. | 10.2, P-22 vs design.md `classify_track`, Task 4 | found by the consistency check | (a) Refuse it. PLAN.md D17 |

## Refuted
| ID | Problem | Why it was refuted |
|----|---------|--------------------|
| R7 | 5.8 accepts any decision id that appears in `## Research`, and design builds `decision_ids` from that same section, so the check is close to circular: `Informs: D9` passes when no D9 decision exists. | 5.8 deliberately accepts ids from `## Research`, because a `Research planned` plan has pending product decisions by definition (D11) that may have no `### D<n>` heading yet. The fix adds a PLAN.md convention the user never decided, and the residual risk (a typo in the plan's own section) is minor. |
| D3 | Ticket binding rests on three unchecked facts: PreToolUse fires for Read in Workflow agents, the `agent_id` is the same on Read and WebFetch/WebSearch, and WebSearch fires the hooks at all. | The evidence is weak: the separate `web-fetch` agent appeared only for the main session, and a Workflow agent's WebFetch carried that agent's own `agent_id`. Read hooks use the same path, and WebSearch delivery is already an Assumption. A probe would be speculative hardening. |
| D5 | The progress events the design relies on do not fit the current progress code (`task-start`, `task-end`, phase titles, `--outcome`, `stopped-spend-cap`). | The spec already covers this: design.md and Task 21 say `progress event` and `progress end` accept these for research runs, and Task 21's acceptance and TC-68/69 test it. The finding describes the change the spec asks for. |
| D6 | One per-task cap covers researcher and verifier calls with nothing reserved for the verifier, so a researcher can use it all and the task fails every time. | The fix contradicts the requirements: D7, 1.1, 6.5 and 7.1 define one cap with verifier calls included, and 7.3 forbids blocking calls at or under it. 7.7 covers a cap hit, and cap values are a tunable default. |
| D9 | Names do not match across the spec: label `synthesis` vs `synthesize`, and kind `research` vs `spec-research`. | tasks.md, which implementers follow, already uses design's label and kind throughout, so no implemented test would fail. The rest is stale wording. |
| D10 | The design adds a runtime write guard, but the test plan says it is not required and not tested. | Task 29 tests the guard adversarially through `pre_tool_guard` with `decide_write`, and Task 30 lists it as its oracle. The test-plan line was stale. |
| T4 | Several impl tasks break pinned tests in test_plugin.py that stay red until Task 52. | The premise about the gate is wrong: while a test-first spec is in progress, the gate runs only suites whose verified tasks are all Done. Task 26's suite does not run until Task 52 is Done, and Task 52 re-vendors first. |
| T8 | `ck lint` suggests `ck relink --commands --apply`, which is a false positive and would create cycles. | Not a spec defect: the spec never tells anyone to run it, and the reviewer agrees the warnings are false positives. |
| V8 | Attribution depends on hook facts no recorded payload confirms, and every test replays synthesized payloads. | Low value and speculative: a real Bash capture already shows PreToolUse firing in Workflow agents with `agent_id` for other tools. WebSearch delivery is an explicit Assumption and is listed under Not Tested. |

## Unverified
None

## Should-exist
The should-exist lens found nothing to cut.

## Arbiter
These arbiter steps returned no usable ruling: refuted. Their findings and cuts stand as they were, so the result is Needs work.

## Schedule
- critical path (10 of 53 open tasks): 1 -> 5 -> 6 -> 10 -> 21 -> 28 -> 35 -> 41 -> 46 -> 52
- ready now: 1, 2, 53, 18, 47, 48

## Drift
| ID | Action | Outcome | Principle | Reasoning |
|---|---|---|---|---|
| drift | lost |  |  | the drift check did not run or returned nothing valid |

## Consistency Check

Pass 1 (2026-12-19): 13 contradictions, 9 fixed, 4 need your decision.

- **C1.1** property-conflict, decision: requirements.md:205 (5.15 does not count a mismatched verdict) and test-plan.md:254 (P-11) vs design.md:516-517 and test-plan.md:222 (TC-96 fails on a mismatched `refuted`)
- **C1.2** behaviour, decision: requirements.md:326 (10.3: run no gate, change no status) vs design.md:826, test-plan.md:205 (TC-79) and tasks.md:1237 (running tasks finish)
- **C1.3** behaviour, decision: requirements.md:353 (NFR-1: no such claim reaches RESEARCH.md) vs design.md:302 (a failed synthesis gate is only reported)
- **C1.4** behaviour, decision: requirements.md:260 (7.6: that task does not start) and 3.2 vs design.md:816-818 and tasks.md:1627 (no further task starts)
- **C1.5** drift, fixed: TC-56 and the Harness Contract had PostToolUse matching WebSearch and left out `Read`; design.md:146 has PreToolUse `WebFetch|WebSearch|Read` and PostToolUse `WebFetch`
- **C1.6** drift, fixed: TC-41, P-15 and Task 9 accepted `Informs: Q2`; 5.8 and the new `## Research` grammar make `Q<n>` a question id, not a decision id
- **C1.7** drift, fixed: TC-26 barred `Edit` from the verifier; design.md:192 and `decide_write` give it `Edit` for its own finding
- **C1.8** drift, fixed: design.md:616 and Task 8 wrote `seq` as strictly increasing; the new ledger rule (design.md:510) rejects any gap
- **C1.9** property-conflict, fixed: TC-43, P-16 and Tasks 34 and 37 called an emptied hook ledger unreadable; every run starts with an empty ledger, and TC-11 needs earlier answers to keep passing
- **C1.10** drift, fixed: Tasks 35 and 41 did not use `checkout_root` for `--research` lookups, as design.md:64-67 requires
- **C1.11** drift, fixed: Task 27's verifier instructions did not ask for the source id and URL that 5.15 needs for a verdict to count
- **C1.12** drift, fixed: the Harness Contract lacked verdict source and URL, bind and call records, and the `synthesis` result that TC-95, TC-96 and TC-97 check
- **C1.13** drift, fixed: six `synthesize` labels in test-plan.md now read `synthesis`, as in TC-71 and design.md

Pass 2 (2026-12-19): 9 contradictions, 8 fixed, 1 needs your decision. C1.1 to C1.4 are still open and are not repeated here.

- **C2.1** property-conflict, decision: test-plan.md:265 (P-22 refuses the track `implementation`) vs design.md:329 and tasks.md:210 (it is a known impl track). Task 3 leaves the value untested
- **C2.2** property-conflict, fixed: P-7 and Tasks 11 and 46 started every unanswered task alongside the ones named for a re-run; requirements.md:99 (2.8) and TC-10 re-run the named task alone. Tasks left out are reported as "not named in this re-run"
- **C2.3** property-conflict, fixed: P-14 and Task 9 said only added proof can turn a failing finding into a passing one; requirements.md:190 (5.7) and TC-63 also pass it once the unproven claims are marked `unverified`
- **C2.4** drift, fixed: design.md and Task 49 set `Research planned` only after `ck principles check --research` passed, but that check refuses a plan that does not have the Status yet, so 1.2 could never be met. The plain check now comes first, as 1.2 says, and the `--research` check confirms it afterwards
- **C2.5** property-conflict, fixed: P-16 and Task 34 expected an unreadable-input failure for a finding cut just before `## Verification`; design.md:481 reads that as a finding with no verdicts, so the verdict check fails (5.5). The gate still exits 1
- **C2.6** drift, fixed: 2.9 applies 4.8 to the no-Workflow path, but design.md and Task 50 did not pass the configured model and effort to the subagents
- **C2.7** drift, fixed: Task 20 looked for the hook ledger only under `specs/`, while Task 35 also accepts specs in `.claude/specs/`; spend there would always have been unknown
- **C2.8** drift, fixed: Task 36 left out the `Informs: Q2` failure that TC-41 gained in pass 1
- **C2.9** drift, fixed: Task 19 still mapped the old `synthesize` label, which C1.13 replaced with `synthesis`
