# Rulings: antigravity-compatibility

## Ruling 1: create-refuted

- **At:** 2026-12-20T02:49:10Z
- **Trigger:** create-refuted
- **Claim:** antigravity-compatibility|refuted:R6 - The arbiter's guard lane is granted on prompt text that anyone can write. In Claude Code the guard uses the agent type in the hook input. Here, any subagent whose first prompt contains `[ck-role: ck-arbiter]` gets the lane, so a main agent that starts a subagent can give it the arbiter's write access to the spec lane. The same call gets a different decision than in Claude Code, which breaks 6.1. It also loosens a guard rule, which PLAN.md says never changes without asking. No requirement mentions it.
- **Tier:** normal
- **Ruling:** spec_edit - In Claude Code a main agent can also start a subagent of type spec:arbiter or ck-arbiter with any prompt, so choosing the role there is no stronger a check than the marker. In both harnesses the real limit is decide_arbiter_edit, which allows only tasks.md, design.md and test-plan.md in an arbiter worktree or under an open lane ticket (requirements.md only under a ticket before implementation starts) and denies every other edit. design.md reads the marker once from the first input, Task 40 red-teams forged markers, and the proposed token hash would sit in .ck/antigravity/ files that the design says agents can write. So the guarantee matches Claude Code and the fix adds no real barrier.
- **Principle cited:** plan:guarantees-first - **guarantees-first:** when goals conflict, the same guarantees as in Claude Code win over shipping sooner.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 2: create-refuted

- **At:** 2026-12-20T02:49:10Z
- **Trigger:** create-refuted
- **Claim:** antigravity-compatibility|refuted:R9 - PLAN.md's first success condition, that `agy` loads all skills and role agents, has no committed evidence from the real `agy`. 2.1 is tested against the stand-in. The only real comparison is TC-3, which is skipped in the normal gate and leaves no record. The Verify lines of the live tasks do not check the loaded lists.
- **Tier:** normal
- **Ruling:** spec_edit - Requirement 2.5 already makes the install compare the skills and agents that agy loaded with the plugin source, name each missing one and exit non-zero even when agy reports success; Task 34 implements it. Task 76 runs that install with the real signed-in agy before its live checks, and Task 78 runs ck doctor first. The finding asks for a new Story 14 criterion and a second record of a check the requirements already enforce, so the requirement as written settles it.
- **Principle cited:** project:priority-order - **priority-order:** requirements > design > test plan > task wiring.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 3: create-refuted

- **At:** 2026-12-20T02:49:11Z
- **Trigger:** create-refuted
- **Claim:** antigravity-compatibility|refuted:V10 - The test plan still describes commands, record paths and result keys that the design and tasks replaced. Four of the listed live commands will not exist, because Task 12 builds only `commands` and `direct` in the script. Test authors and the maintainer read these rows directly.
- **Tier:** normal
- **Ruling:** spec_edit - The mismatch is real: test-plan.md's live Commands table and TC-1/TC-2 rows name agy_checks.py long-run, sandbox, roles and final, but Task 12 builds only commands and direct there, and design.md uses ck antigravity live-check, live-checks/<name>-<time>.json, status and resetsAt. The tasks.md convention covers the Harness Contract names for test authors, but the test plan's 'proposals' note does not cover the Commands table or the TC rows. Design ranks above the test plan, so the test plan should be aligned now: once implementation starts, agents may not reword existing test-plan.md rows, and the auditor checks tests against both documents. The fix changes names, paths and test file locations only, and must leave what each test case asserts unchanged.
- **Principle cited:** project:priority-order - **priority-order:** requirements > design > test plan > task wiring.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 4: create-drift

- **At:** 2026-12-20T02:59:33Z
- **Trigger:** create-drift
- **Claim:** antigravity-compatibility|drift:D1 - D1
- **Tier:** normal
- **Ruling:** spec_edit - PLAN.md's Order of Work puts the long-run and sandbox checks "before anything is built on top", but Task 13 (Story 14 evidence tests) depended only on Task 3, so it could start before Tasks 7 and 8 had passed. The decided order ranks above task wiring, so only the wiring moved; Tasks 3 and 4 stay ahead of the checks because the checks are built from them.
- **Principle cited:** project:priority-order - **priority-order:** requirements > design > test plan > task wiring.
- **Plan layer:** present
- **What changed:** tasks.md: Task 13 now also depends on Tasks 7 and 8. The Order convention at the top covers Story 14 tasks, and the dependency graph matches. `ck lint` passes, and every task except 1-8 now depends on both checks.
- **Commit:** none

## Ruling 5: create-drift

- **At:** 2026-12-20T02:59:33Z
- **Trigger:** create-drift
- **Claim:** antigravity-compatibility|drift:D2 - D2
- **Tier:** normal
- **Ruling:** spec_edit - PLAN.md's Order of Work says the work "ends with a realistic small spec that forces a retry and a merge conflict", and test-plan.md Critical Path 7 also puts the final spec last. In tasks.md, Tasks 20, 77 and 81 could still finish after the final check, Task 78.
- **Principle cited:** project:priority-order - **priority-order:** requirements > design > test plan > task wiring.
- **Plan layer:** present
- **What changed:** tasks.md: Task 78 now also depends on Tasks 20, 77 and 81, so it is the last task. The Order convention, the dependency graph and the critical path (now 18 of 81 tasks, ending 50 -> 67 -> 75 -> 81 -> 78) are updated. `ck lint` passes with no cycles.
- **Commit:** none

## Ruling 6: create-drift

- **At:** 2026-12-20T02:59:33Z
- **Trigger:** create-drift
- **Claim:** antigravity-compatibility|drift:D3 - D3
- **Tier:** normal
- **Ruling:** spec_edit - The design.md Overview summed up D3 as "JS unchanged", while its Existing Components section and Task 18 add an optional `agentRoles` argument to both workflow files. I read D3's "runs the existing JS scripts unchanged" through its stated reason ("the logic stays in one copy") and requirement 8.1: the host runs the same files as Claude Code, byte for byte, so only the summary was wrong.
- **Principle cited:** project:priority-order - **priority-order:** requirements > design > test plan > task wiring.
- **Plan layer:** present
- **What changed:** design.md, Overview, D3 bullet: the heading now says "one copy of the JS". The text says that the host runs the same files as Claude Code, and that both gain the optional `agentRoles` argument, which only `prepare` sets and without which their calls stay as before.
- **Commit:** none

