# Spec Review: antigravity-compatibility

**Date:** 2026-12-19
**Mode:** create
**Result:** Ready after decisions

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

| ID | Question | Options | Conflicts with | Raised by |
|---|---|---|---|---|
| T1 | The OpenCode test suite already fails 9 of 166 tests on the current code. Should this spec first repair those outdated tests (which changes existing assertions), or treat the 9 failures as a known baseline and only require that no further test breaks? | (a) Repair the tests first; (b) treat the 9 failures as a known baseline | NFR-1, TC-103 | adversarial review |
| V8 | In an unattended run, should a git commit message that only mentions a credential file (for example `git commit -m "load settings from .env"`) be allowed, as the design assumes, or denied, as 10.3 literally says? Other commands that name such a file, including `echo`, would stay denied. | (a) Allow it, as the design assumes; (b) deny it, as 10.3 says | 10.3, 10.4 | adversarial review |
| R2 | 6.8 and 10.2 apply to every unattended run, and Terms count any headless `agy` run as one. The design recognizes a run as unattended only by `CK_RUN_HEADLESS=1`. If you type `agy -p ... --dangerously-skip-permissions` without it, the always-denied list is off and a broken guard lets calls through. Should the promise be narrowed, or should ck recognize such runs? | (a) Follow Terms, 6.8 and 10.2 as written: ck must also recognize a headless `agy` without the marker. No tested way to do this exists yet, so it needs an experiment first. (b) Narrow Terms to "by the documented direct command, which sets the unattended marker", and have 11.2, TC-75 and Tasks 60 and 61 require the README to say what is lost without the marker. (c) Treat every `agy` session as unattended unless a marker says it is interactive; this changes 6.4 and 6.7 for ordinary sessions | Terms ("or by `agy` directly in headless mode"), 6.5, 6.8, 10.2 | raised while applying fixes |
| R3 | Same choice as V8, plus a gap in the design's exemption. 10.3 denies any shell command whose text names a credential file. The design does not check the message of `git commit`, `tag`, `merge` and `notes` at all, so `git commit -m "$(cat ~/.ssh/id_rsa)"` would also pass. Which messages should be exempt? | (a) Follow 10.3 as written: no exemption. Both forms are denied, and a commit message that names `.env` has to be reworded. (b) Exempt only literal message text: add to 10.3 "except in the literal message text of git commit, tag, merge or notes; a command substitution inside that text is still checked", and test both forms in P-26 and P-27. (c) Keep the design's full exemption and accept the gap | 10.3 ("the text of a shell command names a credential file"), 10.4, P-26, P-27 | raised while applying fixes |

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

- critical path (17 of 81 open tasks): 1 -> 2 -> 3 -> 4 -> 6 -> 7 -> 9 -> 79 -> 23 -> 26 -> 31 -> 34 -> 43 -> 50 -> 53 -> 71 -> 78
- ready now: 1

## Drift
| ID | Action | Outcome | Principle | Reasoning |
|---|---|---|---|---|
| D1 | apply | spec_edit | project:priority-order | PLAN.md's Order of Work puts the long-run and sandbox checks "before anything is built on top", but Task 13 (Story 14 evidence tests) depended only on Task 3, so it could start before Tasks 7 and 8 had passed. The decided order ranks above task wiring, so only the wiring moved; Tasks 3 and 4 stay ahead of the checks because the checks are built from them. |
| D2 | apply | spec_edit | project:priority-order | PLAN.md's Order of Work says the work "ends with a realistic small spec that forces a retry and a merge conflict", and test-plan.md Critical Path 7 also puts the final spec last. In tasks.md, Tasks 20, 77 and 81 could still finish after the final check, Task 78. |
| D3 | apply | spec_edit | project:priority-order | The design.md Overview summed up D3 as "JS unchanged", while its Existing Components section and Task 18 add an optional `agentRoles` argument to both workflow files. I read D3's "runs the existing JS scripts unchanged" through its stated reason ("the logic stays in one copy") and requirement 8.1: the host runs the same files as Claude Code, byte for byte, so only the summary was wrong. |
