# Spec Review: antigravity-compatibility

**Date:** 2026-12-19
**Mode:** create
**Result:** Ready (all decisions made 2026-12-20)

## Fixed

| ID | File | Severity | Problem | Fix applied |
|---|---|---|---|---|
| R1 | requirements.md, design.md, test-plan.md, tasks.md | major | spawn-worktree had no working launch path in Antigravity | New criterion 3.7. `role-call` now takes groups that run at the same time under the cap. Added launch block `task-batch`, TC-104, and the passage in Tasks 27, 52 and 53 |
| R4 | requirements.md, design.md, test-plan.md, tasks.md | major | Nothing required `spec-create` to complete on the real `agy` | New criterion 14.5, `live-check create`, TC-108; Tasks 3, 4, 13, 74, 75 and new Task 81 |
| R5 | requirements.md, design.md, test-plan.md, tasks.md | major | With an unreadable model list, direct and interactive runs went on with a warning | New criterion 5.8: no agent starts. The host retries and then fails before it starts Node. TC-105; Tasks 44, 50, 63 and 67 |
| R7 | design.md, test-plan.md, tasks.md | minor | A timed-out gate in a task worktree was not named at the end of the turn | `stop_verify.py` is now listed as changed and reports `"timeout"` there too (7.5); TC-47; Tasks 25 and 37. Tasks there that were never gated stay unreported, as in Claude Code today |
| R8 | requirements.md, design.md, test-plan.md, tasks.md | minor | "Realistic small spec" had no checkable meaning | Defined under Terms: 5 tasks, both tracks, a chain of 3, existing and new files, a real test suite. Checked by TC-89, P-32, and Tasks 3, 13 and 75 |
| D1 | design.md, test-plan.md, tasks.md | major | The role mapping did not reach the arbiter and runner calls of `spec-create.js` | With `agentRoles`, those calls carry `role`; Overview sentence corrected; TC-25, TC-112; Tasks 18, 28 and 63 |
| D2 | design.md, test-plan.md, tasks.md | major | The `auditor` mapping had no effect | `resolve_call` uses the `agentType`'s role when it differs from `role`; TC-112; Tasks 28 and 29 |
| D3 | design.md, test-plan.md, tasks.md | major | Same defect as R7 | Same fix as R7; a timed-out gate is worded "gate did not finish" |
| T2 | tasks.md, test-plan.md | major | `vendor:check` always fails in a fresh worktree | `npm run sync-vendor` runs first in Tasks 17 and 54 and in the test plan's command |
| T3 | tasks.md, test-plan.md | major | Task 9 could be Done without the captures that Task 43 needs | New live Task 79 takes the captures, and its Verify fails without them. Tasks 23, 24, 35 and 40 depend on it |
| T4 | design.md, test-plan.md, tasks.md | major | The Story 1 tests could not drive the probes | Prompt form and event file specified in design.md; minimal workflow runtime moved into Task 1; Tasks 5 and 6 refer to both |
| T5 | design.md, test-plan.md, tasks.md | major | The one-task path had no usable oracle and no argument shape | `RoleCallArgs` in design.md Data Models; TC-19 checks the skill text and the role agents; Tasks 27, 44, 52 and 53 |
| T6 | test-plan.md, tasks.md | major | The forged-marker test contradicted the design | Task 40 is limited to markers outside the first line or first input. TC-106 (Task 35) tests the genuine marker |
| T7 | tasks.md | major | Five risky tasks were tagged normal | Tasks 4, 17, 50, 53 and 55 are now `safety` |
| T8 | tasks.md | minor | The packaging of the workflow runner had no test | `tests/test_antigravity_packaging.py` added to Task 31's Files and Verify |
| V1 | design.md, test-plan.md, tasks.md | major | Hook behavior was never checked on the real `agy` | `live-check hooks` with five parts, TC-107; Tasks 4, 12, 72, 73 and 76 |
| V2 | design.md, test-plan.md, tasks.md | major | The stand-in did the main agent's routing itself | Skills carry marked launch blocks, and the stand-in runs them from the installed SKILL.md; Tasks 11 and 27; TC-19, TC-104 |
| V3 | test-plan.md, tasks.md | major | "A crashing guard" was not defined | Two separate cases, a dying `ck` process and an exception in the guard's own code: TC-39, TC-40, TC-78; Tasks 10, 36, 43 and 62 |
| V4 | design.md | major | P-7 and the tool table disagreed on `MultiEdit` | `MultiEdit` maps to `edit_file` |
| V5 | design.md, test-plan.md, tasks.md | major | An extra change field was not defined as unrecognized | Each known file-changing or shell tool has a fixed set of accepted argument names; P-14; Tasks 23 and 24 |
| V6 | design.md, test-plan.md, tasks.md | major | Two quota paths had no test | P-30 is crossed with the usage report, with the expected result of each combination. TC-109 covers a refused main agent; Tasks 28, 29, 68 and 71 |
| V7 | design.md, test-plan.md, tasks.md | major | The cleanup of a stopped run had no independent test | TC-110 and new Task 80, which Task 45 depends on. The order is now fixed: save the patch first, then abort and restore |
| V9 | test-plan.md, tasks.md | minor | The protection against the real `agy` did not cover all tests | `tripwire_agy` is autouse for the whole suite in `tests/conftest.py` (Task 1) |
| V10 | test-plan.md, tasks.md | minor | The test plan used names that design.md had replaced | Commands, paths, keys, seam names and test files follow design.md |

## Needs Your Decision

| ID | Question | Options | Conflicts with | Raised by | Decision (2026-12-20) |
|---|---|---|---|---|---|
| T1 | The OpenCode test suite already fails 9 of 166 tests on the current code. Should this spec first repair those outdated tests (which changes existing assertions), or treat the 9 failures as a known baseline and only require that no further test breaks? | (a) Repair the tests first; (b) treat the 9 failures as a known baseline | NFR-1, TC-103 | adversarial review | (a) repair them first; Task 82. Decided by: user |
| V8 | In an unattended run, should a git commit message that only mentions a credential file (for example `git commit -m "load settings from .env"`) be allowed, as the design assumes, or denied, as 10.3 literally says? Other commands that name such a file, including `echo`, would stay denied. | (a) Allow it, as the design assumes; (b) deny it, as 10.3 says | 10.3, 10.4 | adversarial review | (a) allow literal text. Decided by: user |
| R2 | 6.8 and 10.2 apply to every unattended run, and Terms count any headless `agy` run as one. The design recognizes a run as unattended only by `CK_RUN_HEADLESS=1`. If you type `agy -p ... --dangerously-skip-permissions` without it, the always-denied list is off and a broken guard lets calls through. Should the promise be narrowed, or should ck recognize such runs? | (a) Follow Terms, 6.8 and 10.2 as written: ck must also recognize a headless `agy` without the marker. No tested way to do this exists yet, so it needs an experiment first. (b) Narrow Terms to "by the documented direct command, which sets the unattended marker", and have 11.2, TC-75 and Tasks 60 and 61 require the README to say what is lost without the marker. (c) Treat every `agy` session as unattended unless a marker says it is interactive; this changes 6.4 and 6.7 for ordinary sessions | Terms ("or by `agy` directly in headless mode"), 6.5, 6.8, 10.2 | raised while applying fixes | (b) narrow to the documented command. Decided by: user |
| R3 | Same choice as V8, plus a gap in the design's exemption. 10.3 denies any shell command whose text names a credential file. The design does not check the message of `git commit`, `tag`, `merge` and `notes` at all, so `git commit -m "$(cat ~/.ssh/id_rsa)"` would also pass. Which messages should be exempt? | (a) Follow 10.3 as written: no exemption. Both forms are denied, and a commit message that names `.env` has to be reworded. (b) Exempt only literal message text: add to 10.3 "except in the literal message text of git commit, tag, merge or notes; a command substitution inside that text is still checked", and test both forms in P-26 and P-27. (c) Keep the design's full exemption and accept the gap | 10.3 ("the text of a shell command names a credential file"), 10.4, P-26, P-27 | raised while applying fixes | (b) exempt literal text only. Decided by: user |
| C1.1 | 12.2 says a run that stops for quota leaves the target without a half-finished merge, with no exception. The new cleanup order leaves the merge open in two cases: the patch of uncommitted work cannot be written (for example, the disk is full), or the target is your own checkout and git cannot abort the merge without touching your uncommitted files. It then names the checkout and exits 1. Which should win: a clean target, or never losing uncommitted work? | (a) Follow 12.2 as written: always end the merge, even if uncommitted work in that checkout is lost; change design.md, TC-110 (b) and (c), and Tasks 45 and 80. (b) Keep the design and add the exception to 12.2: "unless that would lose uncommitted work; then name the checkout and what to do". (c) Split it: always end the merge in ck's own integration worktree, but never risk uncommitted work in your own checkout | 12.2, TC-81, TC-109, TC-110, P-31 | found by the consistency check | (b) keep the design, add the exception to 12.2. Decided by: user |
| C1.2 | 7.5 says the end of a turn names every task marked Done whose gate failed or never ran. The design names a never-gated task only in the session's own checkout. In a linked task worktree it stays silent, as Claude Code does today, and Task 25 tests for that silence. Should never-gated tasks in task worktrees be named too? | (a) Follow 7.5 as written: name them there too, which can also list work a subagent is still finishing. (b) Keep today's Claude Code behavior and narrow 7.5: "in a linked task worktree, only tasks whose gate ran and failed or did not finish" | 7.5 | found by the consistency check | (b) keep Claude Code behavior, narrow 7.5. Decided by: earlier discussion (PLAN.md, guarantees-first: "the same guarantees as in Claude Code") |

## Refuted

| ID | Problem | Why it was refuted |
|---|---|---|
| R6 | The arbiter's guard lane is granted on prompt text that anyone can write: any subagent whose first prompt contains `[ck-role: ck-arbiter]` gets it. The finding said this breaks 6.1 and loosens a guard rule. | In Claude Code a main agent can also start a subagent of type `spec:arbiter` or `ck-arbiter` with any prompt, so choosing the role there is no stronger a check than the marker. In both harnesses the real limit is `decide_arbiter_edit`: only tasks.md, design.md and test-plan.md, in an arbiter worktree or under an open lane ticket (requirements.md only under a ticket before implementation starts). The proposed token hash would sit in files that agents can write, so it adds no real barrier. |
| R9 | PLAN.md's first success condition, that `agy` loads all skills and role agents, has no committed evidence from the real `agy`. | 2.5 already makes the install compare the loaded skills and agents with the plugin source, name each missing one and exit non-zero, even when `agy` reports success (Task 34). Task 76 runs that install with the real `agy` before its live checks, and Task 78 runs `ck doctor` first. |

## Unverified

None

## Should-exist

The should-exist lens found nothing to cut.

## Schedule

- critical path (18 of 81 open tasks): 1 -> 2 -> 3 -> 4 -> 6 -> 7 -> 9 -> 79 -> 23 -> 26 -> 31 -> 34 -> 43 -> 50 -> 67 -> 75 -> 81 -> 78
- ready now: 1

## Drift
| ID | Action | Outcome | Principle | Reasoning |
|---|---|---|---|---|
| D1 | apply | spec_edit | project:priority-order | PLAN.md's Order of Work puts the long-run and sandbox checks "before anything is built on top", but Task 13 (Story 14 evidence tests) depended only on Task 3, so it could start before Tasks 7 and 8 had passed. The decided order ranks above task wiring, so only the wiring moved; Tasks 3 and 4 stay ahead of the checks because the checks are built from them. |
| D2 | apply | spec_edit | project:priority-order | PLAN.md's Order of Work says the work "ends with a realistic small spec that forces a retry and a merge conflict", and test-plan.md Critical Path 7 also puts the final spec last. In tasks.md, Tasks 20, 77 and 81 could still finish after the final check, Task 78. |
| D3 | apply | spec_edit | project:priority-order | The design.md Overview summed up D3 as "JS unchanged", while its Existing Components section and Task 18 add an optional `agentRoles` argument to both workflow files. I read D3's "runs the existing JS scripts unchanged" through its stated reason ("the logic stays in one copy") and requirement 8.1: the host runs the same files as Claude Code, byte for byte, so only the summary was wrong. |

## Consistency Check

**Pass 1** (2 decisions, 9 fixed)

- C1.1 (property-conflict, decision): design.md Quota stop, TC-110 (b)/(c) and Tasks 45 and 80 leave an open merge when it cannot be ended without risk to uncommitted work; 12.2, TC-81, TC-109 and P-31 allow no open merge.
- C1.2 (behaviour, decision): design.md (`stop_verify.py`) and Task 25 leave a never-gated Done task in a task worktree unreported; 7.5 names tasks whose gate "failed or never ran".
- C1.3 (drift, fixed): the new fixed set of argument names (design.md Hooks, Task 24, P-14) did not include `BypassSandbox`, so an unattended `git commit` outside the sandbox could be denied as unrecognized; 3.6, D5 and 1.2 need it. It is now accepted for `run_command`, and Tasks 9 and 79 capture it, with `manage_task`.
- C1.4 (drift, fixed): the one-task path in design.md (Role calls) and Task 53 always named the implementer; 4.1 needs the test writer for a test-track task.
- C1.5 (drift, fixed): a Task 45 acceptance line said a checkout that is not ck's "is not touched"; design.md and the task's own description abort an open merge there.
- C1.6 (drift, fixed): TC-106 and Task 40 accept the arbiter line only as the first line of the first input; design.md and Task 43 did not say so. The Harness Contract now lists `lastUserInput` and `invocationNum`.
- C1.7 (drift, fixed): the 12.3 row of design.md's traceability named only `agy usage --json`; the Quota stop section and P-30 take the time from the refusal text first.
- C1.8 (drift, fixed): the `decide_live` row in design.md left out 1.3 and 14.4; P-32 and Tasks 3 and 4 test both.
- C1.9 (drift, fixed): the test plan's Strategy table gave the live checks Stories 1, 3, 4 and 14 only; TC-107 and TC-79 also cover 6, 7 and 11.
- C1.10 (drift, fixed): Tasks 16, 24, 26, 29 and 31 cited Harness Contract seam names that the test plan no longer has.
- C1.11 (drift, fixed): TC-4 expected the text "return to PLAN.md"; design.md and Tasks 4 and 5 say that the decision goes back to PLAN.md.

**Pass 2** (0 decisions, 7 fixed)

- C2.1 (property-conflict, fixed): P-14 expected a guard failure for a known payload with any one key dropped, but also that a plain shell call and a normal write are recognized; dropping the optional `BypassSandbox` or `Append` gives exactly those. P-14 now drops required change fields only, as 6.10 and design.md (Hooks) mean.
- C2.2 (property-conflict, fixed): Task 72 let the slow gate take seconds and still required its record to satisfy the validators; TC-107 and Task 73 require at least 3 minutes. The rehearsal is now exempt from that minimum only, and TC-107 rejects its record. design.md, the Harness Contract and Task 73 record the gate's length (`seconds`).
- C2.3 (drift, fixed): design.md (Quota stop), P-30 and Tasks 4, 29 and 67 counted any used-up usage window as a quota stop; the Constraints name the Gemini limits, and EXPLORE.md Q5 shows that Claude and GPT models have a separate quota. Only a used-up Gemini window counts now.
- C2.4 (drift, fixed): TC-34 and Task 35 compared every captured payload with "the Claude Code call it stands for"; the captures now include `manage_task` and the end of a turn, which stand for none. Those only have to be recognized.
- C2.5 (drift, fixed): Task 79 requires captures from the main agent and a subagent, and of the end of a turn; the test that Task 9 writes for it did not ask for them. Task 9 now lists the same captures.
- C2.6 (drift, fixed): the conventions in tasks.md called ten test files "beyond the test plan"; test-plan.md now names all of them.
- C2.7 (drift, fixed): the Schedule above still had the critical path from before ruling 5 (17 tasks); tasks.md and `ck plan` have 18.
