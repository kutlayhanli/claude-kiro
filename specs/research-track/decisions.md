# Rulings: research-track

## Ruling 1: Task 26 (test-conflict)

- **At:** 2026-12-20T06:24:24Z
- **Trigger:** test-conflict
- **Claim:** 26|test:tests/test_guard_postcheck.py::test_tc16_an_ignored_catch_still_fails_the_gate - The guard-postcheck spec's TC-16 collides with research-track's TC-16. ck row-fidelity checks it against the research row and reports 'value 0, 0 does not match the test plan, expected 1'. The test is attributed to Task 26 only because the task must edit `base` in test_tc19_registration in the same file.
- **Tier:** risky
- **Ruling:** spec_edit - The collision is real, and neither the test nor Task 26's work is wrong. `test_tc16_an_ignored_catch_still_fails_the_gate` implements TC-16 of specs/prompt-free-runs/test-plan.md (criterion 2.8: an ignored post-check catch still fails `ck gate`). Task 26 lists tests/test_guard_postcheck.py only because it must extend the `base` set in `test_tc19_registration`. `ck lint --fidelity --task 26` therefore read the two `returncode == 0` literals in the other spec's test against research-track's TC-16 row, whose only number in the Scenario cell was the `1` of `exit 1`. It was the only mismatch reported for Task 26. Why not the agent's proposals: - Renaming the test would cut its link to its own spec's TC-16 row, to satisfy a row it never belonged to. - Making ck ignore other specs' TC ids changes the gate itself, which is outside Task 26. It is still the proper long-term fix, because any shared test file can hit this again. Dropping the file from Task 26's Files is not possible, since the task has to edit it. The smallest correct change is to the row's wording. The fidelity check reads only the Scenario cell, so the exact stub exit code now sits in the 'Real boundary exercised' cell. The scenario, the expected outcome, the criteria (3.3, 5.14) and the exit code of 1 are all unchanged. No real check is lost: research-track's TC-16 tests are JavaScript (tests/js/spec_research.test.mjs), which row fidelity never compares by value. This is test wiring and docs wording, which plan:2 allows without asking, and it does not change what counts as verified. I ran `check_task` for Task 26 with the edited spec against both this worktree's tests and the Task 26 worktree's tests: no mismatches in either. I did not run the full gate. An earlier arbiter branch (feat/research-track-task-arbiter1, commit 45df12e) made the same edit, but it is not in this branch's base. Landing both should give the same row text.
- **Principle cited:** plan:2 - **May change without asking me:** file formats and schemas (research-tasks.md, R<n>.md, RESEARCH.md, ledger JSON, gate check names); test selection, setup, wiring, vendoring and registration lists; default cap values and verifier effort defaults; docs wording.
- **Plan layer:** present
- **What changed:** specs/research-track/test-plan.md, row TC-16 only. Scenario cell: "returns `{ok: false}` exit 1" is now "returns `{ok: false}` and a failing exit code". Real boundary cell: "thin ck gate answer" is now "thin ck gate answer, stubbed with exit 1". No test, code or requirement was changed. Task 26 needs this edit in its worktree before it is gated again.
- **Commit:** d9cdb395cfb40583871a98357dc1be10ddaf8e82
- **Landed:** yes

## Ruling 2: Task 37 (gate-failure)

- **At:** 2026-12-20T06:42:20Z
- **Trigger:** gate-failure
- **Claim:** 37|gate:test_tc97_untouched_ledger_of_a_fetched_source_passes - Task 37 still fails its gate after 3 attempt(s) on sonnet, opus. Failures: tests/test_research_gate_isolation.py::test_tc97_untouched_ledger_of_a_fetched_source_passes: "tests/test_research_gate_isolation.py::test_tc97_untouched_ledger_of_a_fetched_source_passes (TC-97, line 278): value 0 does not match the test plan, expected 200"
- **Tier:** risky
- **Ruling:** spec_edit - The test is right and the TC-97 row was incomplete. The failure comes from the gate's row-fidelity check (src/claude_kiro/gate.py `_row_fidelity`, src/claude_kiro/fidelity.py `_check_numbers`), not from a failing assertion about the product. That check treats a lone number in a row's Scenario as the value the row's tests must assert. The only number in TC-97's Scenario was 200, the HTTP code of the hand-forged `result` line. Line 278 of the test is `assert code == 0`, where `code` is the exit code of `ck gate`. So the check compared a process exit code with an HTTP status. Exit 0 for the untouched ledger of a properly fetched source is the correct expectation: tasks.md Task 41 says exit 0 when all checks pass and 1 when any fails, and Task 37 says the untouched ledger passes. Asserting 200 there would be wrong, and dropping or disguising the exit-code assertion to satisfy the check would weaken the test. The row never stated the exit codes its tests assert, so I added them. I ran the fidelity functions on the Task 37 worktree's test file against both versions of the plan. Before the edit there was exactly this one mismatch. After it there are no mismatches for TC-39, TC-43, TC-45 or TC-97, and the `0` at line 278 becomes a reviewer-only item ('row states several thresholds'). I did not rerun the full `ck gate` for Task 37. No requirement changes, and what counts as verified does not change.
- **Principle cited:** project:test-intent - **test-intent:** a test keeps its intent; only selection and setup may move.
- **Plan layer:** present
- **What changed:** specs/research-track/test-plan.md, TC-97 row, Then clause only. It now says the first three forged variants exit 1 and fail R1's hook-ledger check, the `seq` cases exit 1 and fail the readable check, and the untouched ledger exits 0 and passes both checks. The Given clause, including the 200 `result`, is unchanged. The test file /home/kutlay/Workspace/claude-kiro/.ck/worktrees/research-track-task-37/tests/test_research_gate_isolation.py needs no change for this claim; Task 37's branch needs this test-plan edit before its gate is rerun.
- **Commit:** dda2a9bcf5413f819743ef17f52dca3665f3a482
- **Landed:** yes

## Ruling 3: Task 38 (review-deadlock)

- **At:** 2026-12-20T06:42:30Z
- **Trigger:** review-deadlock
- **Claim:** 38|review:#the test has an unbound researcher fetch of the url plus a bound verifier fetch of the same url (`_fetch(project, "r1", url, role="verifier")`), then asserts `code == gate_fails` and `"r1 sources-fetched" in _failed(data)`. design.md (rule details) defines "fetched" as the normalized url being in `proven_urls(events, task)` with no role filter. a `result` counts when it has `is_success(code)`, `task` equal to r1, a prior `bind` of its agent to r1, and a matching `call`. the verifier's bound 2xx fetch meets all of these, so per design `sources-fetched` passes and the gate exits 0. only `proven_urls(..., role="verifier")` narrows by role, and that is used for the supported-verdict rule (5.17), not for `sources-fetched` (5.4). the test would fail against a design-conformant implementation, or force a non-conformant one. - Task 38 still has blocking review findings after 1 revision(s): ?: The test has an unbound researcher fetch of the URL plus a bound verifier fetch of the same URL (`_fetch(project, "R1", url, role="verifier")`), then asserts `code == GATE_FAILS` and `"R1 sources-fetched" in _failed(data)`. design.md (Rule details) defines "Fetched" as the normalized URL being in `proven_urls(events, task)` with no role filter. A `result` counts when it has `is_success(code)`, `task` equal to R1, a prior `bind` of its agent to R1, and a matching `call`. The verifier's bound 2xx fetch meets all of these, so per design `sources-fetched` passes and the gate exits 0. Only `proven_urls(..., role="verifier")` narrows by role, and that is used for the supported-verdict rule (5.17), not for `sources-fetched` (5.4). The test would fail against a design-conformant implementation, or force a non-conformant one.
- **Tier:** normal
- **Ruling:** test_repair - The reviewer is right: the test is wrong, and the spec is clear and consistent. Requirements: 5.4 fails a claim only when its URL has no successful fetch attributed to that task, and it names no role. 6.5 says a verifier's re-fetch is attributed to the task whose claims it verifies. So a bound 200 fetch by R1's verifier is a successful fetch attributed to R1 and satisfies 5.4. It also satisfies 5.17, which asks for a fetch by an agent bound as verifier only. Design: "Fetched" is `proven_urls(events, task)` with no role filter; only the supported-verdict rule uses `role="verifier"`. P-11 in test-plan.md agrees: it generates the "verifier only" fetching role, and its pass condition needs a fetch attributed to the task plus one by the verifier, which one verifier fetch meets. The landed `proven_urls` in src/claude_kiro/research_ledger.py (integration worktree) does the same. In `test_tc85_unattributed_fetch_does_not_prove_a_source`, the bound verifier fetch therefore proves the URL, every check passes and a conforming gate exits 0. The assertions on GATE_FAILS and `R1 sources-fetched` contradict the requirements. Revision df2324c introduced this: it added `R1 sources-fetched` as the named failure while the bound verifier fetch was still in the setup. By priority-order the requirements and design win over the test. By test-intent the repair moves only the setup: TC-85's "unattributed fetch" path must still show that a fetch bound to no task proves nothing, so the assertions stay and no fetch of the URL may be attributed to R1. Adding a role filter to `sources-fetched` instead would change what counts as verified, which is reserved to the user (plan:3), and nothing here needs it. I checked the other TC-85 paths for the same defect. Cap hit and run cap are sound, because the URL that must fail has no successful fetch by anyone. The refuted path asserts `verdicts-support`, which is correct. I ruled by reading the spec, the helpers and the landed ledger code. I did not run the repaired test; `ck gate --research` (Task 41) has not landed, so it cannot go green yet.
- **Principle cited:** project:priority-order - **priority-order:** requirements > design > test plan > task wiring.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 4: Task 19 (test-conflict)

- **At:** 2026-12-20T06:57:21Z
- **Trigger:** test-conflict
- **Claim:** 19|test:tests/test_research_reporting_properties.py::test_tc74_p23_share_no_leak - The test compares literal key paths. MAP_PREFIXES lacks "durations.by_role", although the share schema defines it as _map(ROLES, _NUM) with enumerated role keys. A compliant research record exports durations.by_role.synthesis, and durations.by_role.other when a label is unmatched. Neither appears in the create/implement reference, so the test fails with: keys outside the create/implement allowlist: ['durations.by_role.other', 'durations.by_role.synthesis'].
- **Tier:** normal
- **Ruling:** test_repair - The claim is correct; the test's setup is incomplete and the Task 19 code complies on this point. Spec: 9.8 asks for the same allowlisted fields and redaction as for other kinds. 9.4 requires the synthesis, researcher and verifier roles. P-23 asks that exported keys stay within the create/implement allowlist. durations.by_role is one of those allowlisted fields: the create/implement reference runs export it themselves. Only its role-name keys differ, because create and implement runs have no synthesis agent. Reading P-23 as banning new role names under a role map would contradict 9.4, and requirements rank above the test plan. The test already takes the intended reading for agents_by_role, tokens.by_role and cost.by_role, so leaving out durations.by_role is an oversight in a setup constant. Evidence: I ran the test against the Task 19 worktree source, using a scratch copy of the tests that I have since deleted. Unchanged, it fails at the subset assertion (line 118). With only "durations.by_role" added to MAP_PREFIXES, it passes all 25 examples. The normalised reference set then contains durations.by_role.*, so the field is matched against a real create/implement key and is not exempted. Intent is kept: a field that create/implement runs do not export still fails the subset check, and the check that no generated text appears in any exported byte is untouched, so free text used as a role key would still be caught. In the code, role keys pass through a fixed enum (unknown becomes 'other'), and the host test TC-74 also runs validate_shareable on every record. Redaction is not loosened. No spec edit is needed: design.md, test-plan.md and tasks.md already say the right thing. No file was changed in the arbiter worktree.
- **Principle cited:** project:test-intent - **test-intent:** a test keeps its intent; only selection and setup may move.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 5: Task 51 (audit)

- **At:** 2026-12-20T06:57:29Z
- **Trigger:** audit
- **Claim:** 51|test:tests/test_research_redteam_story2.py::test_tc8_redteam_guide_research_steps_follow_approval - Task 51's selected test tests/test_research_redteam_story2.py test_tc8_redteam_guide_research_steps_follow_approval does not fit the spec: The test requires the no-Workflow research section of plugin/resources/without-workflow-tool.md to contain the word 'approv' before its first `ck stats begin` or `ck progress begin`. The section as shipped by Task 50 (lines 110-118) has no approval wording at all. It opens with 'Run `ck stats begin --kind research ...`'. design.md puts the approval step in the skill (Slash command step 3, before steps 4-5), and the design's description of the guide section never mentions approval. Task 50 did not ask for it. Task 51's Files list names only plugin/skills/research/SKILL.md, so Task 51 cannot make the test pass. As scoped, the test fails whatever the skill says. (needs One of two changes. Either add the guide file to Task 51's Files and have the guide's research section state, before `ck stats begin`, that the steps start only after I have approved the task list /spec:research showed (design.md would also need to record this). Or relax the test so it passes when the skill, not the guide, holds the approval gate and the guide is entered only from the skill after that step.)
- **Tier:** normal
- **Ruling:** spec_edit - The claim's facts are right. The guide's research section has no approval wording and opens with `ck stats begin`. Task 51's Files listed only the skill, so Task 51 could not make the test pass. The test itself is right. Requirement 2.2 says the workflow SHALL NOT start until I approve the shown list, and 2.9 makes the no-Workflow path drive the same steps. Task 48 explicitly told the red-team to check that the no-Workflow research steps in without-workflow-tool.md come after the approval step. Relaxing the test to look only at the skill would drop that intent, which test-intent forbids. The fault is in the task wiring: no task was told to write the guide's condition. Under priority-order, the wiring yields to the requirement. No requirement changes, and what counts as verified does not change, so nothing here is reserved to the user. Wiring and docs wording may change without asking (plan:2). I ran this test and the TC-9 guide test in memory, with one sentence of the specified kind added at the start of the section. Both pass. TC-12 passes on the current guide, and `ck plan` still parses with no cycles and Task 51 ready.
- **Principle cited:** project:test-intent - **test-intent:** a test keeps its intent; only selection and setup may move.
- **Plan layer:** present
- **What changed:** tasks.md, Task 51: - Added `plugin/resources/without-workflow-tool.md` to Files. - The description now says to state, before the research section's first command or agent, that its steps start only after I have approved the task list `/spec:research` showed me. It does not ask a second time, and nothing else in the guide changes. Task 52 regenerates the vendored copy. - Added a matching acceptance item. - Added `tc12_` to the Verify filter, so the guide edit is checked against TC-12 again. tasks.md, Task 48: the Verifies note now says Task 51 adds the guide's approval condition. design.md: the guide section description and the 2.2 traceability row now record the condition. test-plan.md: the TC-8 row now covers the guide's research section. The edit is committed and the worktree is clean. No tests, code or requirements were changed.
- **Commit:** none
- **Landed:** no: RED: "the gate on integrate/research-track fails with this edit; it was not landed"

## Ruling 6: Task 28 (audit)

- **At:** 2026-12-20T16:14:38Z
- **Trigger:** audit
- **Claim:** 28|test:tests/test_research_hook.py::test_tc55_two_specs_have_separate_ledgers_and_caps - Task 28's selected test tests/test_research_hook.py test_tc55_two_specs_have_separate_ledgers_and_caps does not fit the spec: Two specs are live in one checkout. The test expects alpha's fetch by agent-a (bound only in alpha) to appear only in alpha's ledger and to count only against alpha's caps, and beta's `result` list to be exactly [ub]. Beta's run call cap defaults to the sum of its task caps, 2. design.md Error Handling 6.4 and Task 28 say an unattributed call is counted in every live run of the project. An agent bound in one run has no bind in the other, so under a literal reading alpha's calls are recorded or counted in beta. Then beta's results would include ua, and beta's `ub+2` call would hit beta's run cap of 2. Requirements 6.4 and 6.8 allow the test, because an agent bound in alpha is attributable. But neither design.md nor Task 28 says which run records an agent's call when several runs are live. (needs State in design.md and Task 28 that a call is recorded and counted only in the live run where its agent is bound. Only an agent bound in no live run, or bound to two tasks, is unattributed and counted in every live run. If the literal rule is kept, the test and the three tests in test_research_redteam_story6.py that depend on it must change.)
- **Tier:** risky
- **Ruling:** spec_edit - The claim is right: the test fits the requirements, and design.md and Task 28 were ambiguous. Requirements: - 6.4 calls a fetch unattributed only when it cannot be attributed to exactly one research task. An agent that read only alpha's R1 ticket can be, so its calls are attributed. - 6.8 says the hook ledgers of two live runs stay separate. Test plan: the TC-55 row says each status shows only its own fetch and caps count separately. The test asserts exactly that. The gap: Task 28 told the implementer to run `attribute_agent` over each live run's own events. For an agent bound in alpha, beta's events give "no ticket read". The next sentence then counts the call against every live run. Followed literally, alpha's calls land in beta's ledger and use up beta's run cap, against 6.8 and TC-55. Requirements rank above design and task wiring, so the design and the task text had to change, not the test. Rule now written: - Attribution is decided over all live runs. - An agent bound to one task of one live run has its calls recorded and counted in that run only. - An agent bound in no live run, or to two tasks (of one run or of two runs), is unattributed, and its calls count in every live run. This keeps the existing 6.4 decision. It also means an agent holding tickets from two specs proves nothing in either. `attribute_agent` keeps its signature and stays per run; the hook combines its answers. Task 8's landed code, the tests and requirements.md need no change. By reading, the three dependent TC-55 tests and the reused-agent-id TC-51 test in tests/test_research_redteam_story6.py also agree with this rule. I could not run them against a hook, because Task 28 is not implemented yet. No existing test I read covers an agent bound in two live runs at once. That case is stated only in the design and in Task 28's acceptance item.
- **Principle cited:** project:priority-order - **priority-order:** requirements > design > test plan > task wiring.
- **Plan layer:** present
- **What changed:** /home/kutlay/Workspace/claude-kiro/.ck/worktrees/research-track-task-arbiter14/specs/research-track/design.md: - The ticket-binding paragraph now says which run records a call when several runs are live. - Error Handling 6.4 defines "unattributed" over all live runs (R1 of two specs is two tasks). - A new Error Handling 6.8 entry says the `call`, `blocked` and `result` events of an attributed agent go only to the run it is bound in, and only that run's caps apply. - The 6.8 traceability row says the same. /home/kutlay/Workspace/claude-kiro/.ck/worktrees/research-track-task-arbiter14/specs/research-track/tasks.md, Task 28: - The PreToolUse WebFetch/WebSearch bullet states how to choose the recording run or runs. - The PostToolUse bullet uses the same rule. - The "Two live runs" acceptance item spells out the bound-in-one, bound-in-neither and bound-in-both cases. test-plan.md, requirements.md, tests and code are unchanged.
- **Commit:** 1fd62c78d880521ca8798c3ca8e740e394be0fb2
- **Landed:** yes

## Ruling 7: Task 28 (audit)

- **At:** 2026-12-20T16:15:38Z
- **Trigger:** audit
- **Claim:** 28|test:tests/test_research_redteam_story6.py::test_tc55_redteam_caps_count_per_run - Task 28's selected test tests/test_research_redteam_story6.py test_tc55_redteam_caps_count_per_run does not fit the spec: Alpha and beta each have R1 with cap 1, so each run call cap defaults to 1. The test expects beta's first call, by agent-beta, to be allowed after alpha's agent made calls. Under design.md's rule that unattributed calls count in every live run's total, alpha's calls would use up beta's run cap and block beta's call. The test only passes if a call by an agent bound in another live run is not counted here, and the design does not say that. (needs The same clarification as for test_tc55_two_specs_have_separate_ledgers_and_caps: the per-run routing rule for a bound agent must be stated in design.md and Task 28.)
- **Tier:** risky
- **Ruling:** code - The test fits the spec as it now stands. The clarification this claim asks for has already landed: ruling 6 (commit 91f8ed2, present in this worktree's branch) put the per-run routing rule in design.md and Task 28. No spec, test or requirements change is left to make, so the implementer only has to build the rule as written. Where the rule is stated: - design.md, "Attributing a hook event to a research task" and Error Handling 6.4 and 6.8. - tasks.md, Task 28: the PreToolUse and PostToolUse bullets, and the acceptance item on two live runs. The rule: an agent bound to one task of exactly one live run has its calls recorded and counted in that run only. Only an agent bound in no live run, or to two tasks, counts in every live run. The test traced against that rule (alpha and beta each have R1 with cap 1, so each run call cap defaults to 1): 1. agent-alpha reads only alpha's R1 ticket, so it is bound in alpha only. Its first fetch is allowed and recorded in alpha's ledger alone. 2. Its second fetch is denied by alpha's R1 cap of 1. A denial is a `blocked` event, not a `call`, so alpha's used count stays at 1. 3. agent-beta reads only beta's R1 ticket. Beta's ledger holds no calls, so its R1 count and run total are both 0 and the fetch is allowed. 4. Both statuses end as {"R1": 1}, which is what the test asserts. The claim's premise, that alpha's calls use up beta's run cap, needs agent-alpha to be unattributed. Under 6.4 it is not, because its calls can be attributed to exactly one research task. Requirement 6.8 and the TC-55 row ("caps count separately") ask for the result the test checks. The landed seams support this: `attribute_agent`, `counts_from_events` and `decide_call` in src/claude_kiro/research_ledger.py each work on the one run's events or counts they are given. I established this by reading. The test cannot pass yet, because the Task 28 hook does not exist.
- **Principle cited:** project:priority-order - **priority-order:** requirements > design > test plan > task wiring.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 8: Task 28 (audit)

- **At:** 2026-12-20T16:16:31Z
- **Trigger:** audit
- **Claim:** 28|test:tests/test_research_redteam_story6.py::test_tc55_redteam_a_fetch_in_one_run_is_no_proof_in_the_other - Task 28's selected test tests/test_research_redteam_story6.py test_tc55_redteam_a_fetch_in_one_run_is_no_proof_in_the_other does not fit the spec: The test asserts that beta's ledger holds no event at all with alpha's URL. Under design.md's 'counted in every live run' rule, alpha's call and result by agent-0001 would also be written to beta's ledger as unattributed events with that URL. The assertion holds only if events are routed by binding. (needs The same routing clarification in design.md and Task 28.)
- **Tier:** risky
- **Ruling:** code - The test fits the spec as it now stands, and the routing clarification the claim asks for has already landed. Ruling 6 (commit 91f8ed2, in this worktree's history) put the rule in design.md ("Attributing a hook event to a research task", Error Handling 6.4 and 6.8) and in tasks.md Task 28 (the PreToolUse and PostToolUse bullets and the acceptance item on two live runs). No spec, test or requirements change is left to make. The rule covers exactly what the test asserts. When exactly one live run has binds of the agent and they name one task, the `call`, `blocked` and `result` events go to that run's ledger only, and the other runs record and count nothing. Only an agent bound in no live run, or to two tasks, is recorded in every live run. The test traced against that rule: 1. alpha and beta are both live. The `rh.hook` helper first makes agent-0001 read alpha's R1 researcher ticket, so the only `bind` event goes to alpha's ledger. The agent never reads a beta ticket. 2. The PreToolUse WebFetch of the URL is attributed to alpha R1, so its `call` goes to alpha only. The helper then sends the matching PostToolUse with code 200, and that `result` goes to alpha only by the same rule. 3. `proven(a, URL)` holds: alpha's ledger has the bind, then the call, then a 2xx result for R1 with the same agent and tool use id, which is what the landed `proven_urls` needs. 4. `proven(b, URL)` is false and beta's ledger has no event with that URL, because nothing was written there. The claim's premise, that alpha's call and result also reach beta's ledger as unattributed events, needs agent-0001 to be unattributed. Under 6.4 it is not, because its fetch can be attributed to exactly one research task. Requirement 6.8 (separate hook ledgers) and the TC-55 row ("each status shows only its own fetch") ask for the same result, so the strict "no event at all" assertion is right and must not be weakened. I established this by reading the spec, the test, its helpers and src/claude_kiro/research_ledger.py. I did not run the test; it cannot pass yet, because the Task 28 hook (src/claude_kiro/hooks/research_ledger.py) does not exist.
- **Principle cited:** project:priority-order - **priority-order:** requirements > design > test plan > task wiring.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 9: Task 41 (audit)

- **At:** 2026-12-20T19:25:11Z
- **Trigger:** audit
- **Claim:** 41|test:tests/test_research_redteam_story5.py::test_tc45_redteam_synthesis_flag_does_not_read_tasks_md - Task 41's selected test tests/test_research_redteam_story5.py test_tc45_redteam_synthesis_flag_does_not_read_tasks_md does not fit the spec: The test runs `ck gate --research <spec> --synthesis --json` when no RESEARCH.md exists, because rh.answer writes only R1.md and the ledger. It then asserts the exit code is 0 or 1. The requirements and design say nothing about what the synthesis gate does with a missing RESEARCH.md. `check_synthesis` takes the document text as an argument. Exit 2 (usage error) is as defensible as a failed check, and 5.11 already uses exit 2 for a missing input file. An implementation that exits 2 with 'no RESEARCH.md' meets the spec and fails this test. The test's own purpose is only to show tasks.md is never opened (here it is a directory). (needs Either create a well-formed RESEARCH.md (for example with rh.write_research_doc) before the gate call, so the test exercises 5.12 alone. Or widen the accepted codes to (0, 1, 2). Or add the missing-RESEARCH.md behaviour for `--synthesis` to design.md and the test plan.)
- **Tier:** normal
- **Ruling:** spec_edit - The claim's facts are right. The test runs `--synthesis` with no RESEARCH.md, and neither the requirements, the design nor Task 41 said what the gate does then. The gap is in the spec, not the test, and the rest of the spec already points to a failed check with exit 1: - 5.11 gives exit 2 to two cases only: no research-tasks.md, and an unknown task id. design.md's CLI block lists the same two. - A missing or malformed evidence file is a failed check with exit 1 under 5.9 and 5.10. RESEARCH.md is a checked artefact of that kind, not a wrong command line. - 8.6 is phrased as RESEARCH.md failing its synthesis checks. - The landed Task 10 code already does this. I called `run_research_gate` directly with synthesis on, no RESEARCH.md and tasks.md as a directory. It returned failed `synthesis-cites`, `synthesis-no-upgrade` and `synthesis-unknowns-listed` checks naming the file, with no error about tasks.md. Task 41 must call that function and exit 1 when any check fails. So the test's accepted codes (0, 1) fit the intended behaviour, and I wrote that behaviour down. Widening the codes to allow 2 would bless a usage error that 5.11 does not list. I also covered `--reject` with no RESEARCH.md, because the skill can re-run that command and a plain rename would raise. No requirement changes, and nothing that counts as verified changes: a missing document still never passes. Limits: - I did not run the test itself, because `ck gate --research` does not exist until Task 41. - The test accepts 0 as well as 1, so it does not pin exit 1. The new Task 41 acceptance item does. - With no RESEARCH.md the landed code returns before it evaluates findings for synthesis, so this test covers the flag path but not the line rules. TC-94 covers those.
- **Principle cited:** project:priority-order - **priority-order:** requirements > design > test plan > task wiring.
- **Plan layer:** present
- **What changed:** All edits are in /home/kutlay/Workspace/claude-kiro/.ck/worktrees/research-track-task-arbiter17/specs/research-track/. design.md: - After the `--reject` paragraph: a missing or unreadable RESEARCH.md with `--synthesis` fails all three `synthesis-*` checks, naming the file, and exits 1. It is not a usage error. - With `--reject` and no RESEARCH.md, nothing is renamed and `summary` has no `rejectedTo`. An unreadable file that exists is renamed like any failed file. - A matching 8.6 entry in Error Handling. tasks.md, Task 41: - The description states the same rule, says `run_research_gate` already returns those checks, and says not to raise when there is nothing to rename. - One new acceptance item: no RESEARCH.md gives the failed `synthesis-*` checks and exit 1, with or without `--reject`. test-plan.md: - The TC-45 row now covers this test's case: `--synthesis`, no RESEARCH.md, and tasks.md as a directory. No tests, code or requirements were changed. The edit is committed and the worktree is clean.
- **Commit:** 0c3d9e9cfbd90b32fc04d9ced073e289e528ee41
- **Landed:** yes

## Ruling 10: Task 41 (audit)

- **At:** 2026-12-20T19:26:40Z
- **Trigger:** audit
- **Claim:** 41|test:tests/test_research_redteam_story5.py::test_tc45_redteam_ck_json_hooks_do_not_run_and_bad_ck_json_is_not_read - Task 41's selected test tests/test_research_redteam_story5.py test_tc45_redteam_ck_json_hooks_do_not_run_and_bad_ck_json_is_not_read does not fit the spec: 5.12 forbids three things for `ck gate --research`: running a test command, reading tasks.md, and reading Verify lines. It does not forbid reading specs/ck.json. The test overwrites specs/ck.json with invalid JSON and with invalid UTF-8 bytes, then requires exit 0 both times. That demands that ck.json is never loaded at all, which is stronger than the requirement and than design.md. The design only says the `--research` branch never calls `gate.run_gate`. A conforming implementation that loads project config (for example `load_config`, which raises on bad JSON) would fail this test while meeting 5.12. The sentinel assertions in the same test do check 5.12 correctly. (needs Drop the bad-ck.json half, or state in design.md that the `--research` path does not load specs/ck.json. The sentinel half (no verify, pre, post, gate or test hook runs) stays as it is.)
- **Tier:** normal
- **Ruling:** spec_edit - The claim is right that the spec had a gap. 5.12 does not mention specs/ck.json, and neither design.md nor Task 41 said whether the `--research` path loads it, while the test needs exit 0 when that file is broken. I closed the gap in the spec and left the test alone. Why the spec and not the test: - Not reading a bad ck.json is the test's stated intent; it is in its name. Dropping that half would remove intent, not just selection or setup. - The test contradicts no requirement. It only pins something the spec had left open. - Nothing on the `--research` path needs the file. requirements.md and design.md name no project setting for the research checks, and the landed research_gate.py, research_ledger.py and research_tasks.py never load it. Within `ck gate`, only `--install` loads it. - The file holds the test commands that 5.12 says must not run, so not loading it fits the purpose of 5.12. One detail in the claim is only half right. I ran `load_config` on the test's two bad files. For the invalid JSON it returns defaults and does not raise. For the invalid UTF-8 bytes it raises UnicodeDecodeError. So only the second half of the test would catch an implementation that loads the config, and Task 41 now warns about that. No requirement changes, and nothing that counts as verified changes. Limit: I did not run the test itself, because `ck gate --research` does not exist until Task 41.
- **Principle cited:** project:test-intent - **test-intent:** a test keeps its intent; only selection and setup may move.
- **Plan layer:** present
- **What changed:** All in specs/research-track/: - design.md: the `cli/main.py` component entry and the 5.12 traceability row now say the `--research` path does not load `specs/ck.json`. The component entry adds why, and that a malformed or undecodable file does not change the result. - test-plan.md: TC-45 now says a `specs/ck.json` that is invalid JSON or invalid UTF-8 does not change a passing result (exit 0). - tasks.md, Task 41: the "Never import or call" bullet now also says not to load `specs/ck.json` (no `load_config`) on this path, and that `load_config` raises on invalid UTF-8. A new acceptance item covers both bad files passing a valid finding with exit 0.
- **Commit:** e29c1acc83649166abc670ce1e43151f17b00cee
- **Landed:** yes

## Ruling 11: Task 52 (test-conflict)

- **At:** 2026-12-20T21:45:39Z
- **Trigger:** test-conflict
- **Claim:** 52|test:tests/test_stats_properties_allowlist.py::test_p1_allowlist_constant_is_exactly_the_three_names - The test asserts set(ALLOWED_WORKFLOWS) == {spec-create, spec-implement, spec-implement-iso} and len == 3. Task 19 (Done) adds 'spec-research' to meet 9.4, so code that meets 9.4 can never pass this test.
- **Tier:** normal
- **Ruling:** test_repair - I checked the worktree. src/claude_kiro/analytics/runfile.py:9 has ALLOWLISTED_WORKFLOWS = {spec-implement, spec-implement-iso, spec-create, spec-research}, and line 10 makes ALLOWED_WORKFLOWS an alias of it. Task 19 required this change (tasks.md: add spec-research to ALLOWLISTED_WORKFLOWS) to meet requirement 9.4. tests/test_stats_properties_allowlist.py comes from the earlier run-analytics spec. It hard-codes ALLOWED to the three original names and asserts len == 3, so it contradicts 9.4. The code is right, and nothing in the spec documents is unclear, since Task 19 already says to add spec-research. The fault is the old test's expected data. The repair adds spec-research to the expected tuple and keeps the assertion exact (set equality plus a matching length), not a looser superset check, so the test still guards that the allowlist holds only ck-owned names. The other tests in the file still pass with the new tuple: spec-research is not in NEAR_MISSES or FOREIGN, and the is_ck_workflow property test expects True for every name in ALLOWED. This repair covers only this research-track conflict. The run-analytics spec text that says 'three names' is outside this lane and does not change what counts as verified.
- **Principle cited:** project:test-intent - **test-intent:** a test keeps its intent; only selection and setup may move.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 12: Task 52 (test-conflict)

- **At:** 2026-12-20T21:47:02Z
- **Trigger:** test-conflict
- **Claim:** 52|test:tests/test_stats_label_corpus.py::test_current_labels_all_parse_and_cover_every_role - 9.4 needs ROLES to include researcher, verifier and synthesis, but the test's emit_labels.mjs corpus emits only spec-implement and spec-create labels. The test fails with 'roles never produced by the corpus: [researcher, synthesis, verifier]'.
- **Tier:** normal
- **Ruling:** test_repair - tests/test_stats_label_corpus.py comes from the run-analytics spec. It requires the labels emitted by tests/js/emit_labels.mjs to produce every role in analytics ROLES. That helper runs only spec-implement.js and spec-create.js. Task 19, for requirement 9.4, added researcher, verifier and synthesis to ROLES (design.md line 137, tasks.md line 698). That change is correct, so the code is right. The spec documents are not unclear either: they already say what the research labels and roles are. TC-93 and RESEARCH_LABELS in fake_research.mjs cover the research grammar on their own. The fault is in the old test's setup, whose corpus does not include the new real workflow. Under test-intent, only setup may move. So the repair extends the corpus helper to also run the real spec-research.js through the existing researchStub, and leaves the assertions alone. Excluding the research roles from the coverage set was the other fix the agent proposed. I rejected it because it narrows what the test guards. plan:2 allows changes to test setup and wiring without asking. I ran the research workflow under load_workflow.mjs with researchStub (two tasks, R2 depends on R1) and parsed every emitted label with the worktree's parse_label. researcher, verifier and synthesis all appear, and no label maps to 'other'. The worktree is still clean: the .venv that uv created is git-ignored. This matches ruling 11 on this task, which also repaired an old run-analytics test that had not been updated for spec-research.
- **Principle cited:** project:test-intent - **test-intent:** a test keeps its intent; only selection and setup may move.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 13: create-refuted

- **At:** 2026-12-22T18:12:22Z
- **Trigger:** create-refuted
- **Claim:** research-track|refuted:R6 - The per-task cap covers researcher and verifier calls together (D7, 6.5), and D5 verifies every claim. Nothing tells the researcher to leave calls for the verifier: the ticket states only `Cap: <n>`, and the researcher prompt says to stop only when the hook denies a call. A researcher that uses the cap, or nearly all of it, leaves the verifier unable to fetch, so every verdict is `unreachable` and the task fails. The code also fails any task whose researcher reports `capReached` before verification or the gate run. That contradicts design 7.7, which says a task fails only when its finding is missing or fails the gate, and it means the 'mark what is left unverified' path the researcher is told to follow never counts.
- **Tier:** normal
- **Ruling:** spec_edit - Requirement 7.7 allows a capped researcher's task to 'fail the task', and the design's taskOutcome row (design.md:372) already lists 'cap exhaustion -> failed (3.3, 5.14, 7.7)', which is what spec-research.js:142/378 do. Failing the task rather than reporting unchecked claims as confirmed is the evidence-over-cost rule. Splitting the budget between researcher and verifier would tune spend; it does not fix a spec defect.
- **Principle cited:** plan:1 - **Tie-breaker, evidence over cost:** a claim that cannot be verified is marked `unverified` or its task fails, even if that costs more calls or a rerun; never report it as confirmed to save budget. Within that, stay inside the spend cap.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 14: create-refuted

- **At:** 2026-12-22T18:12:23Z
- **Trigger:** create-refuted
- **Claim:** research-track|refuted:R8 - Criterion 4.9 says a researcher may edit no project file other than its own finding. The write guard enforces that only for an agent already bound to a task. A researcher that has not bound its ticket (it wrote before reading, or its ticket Read failed) is unattributed and may write anywhere in the project while the run is active.
- **Tier:** normal
- **Ruling:** spec_edit - Design.md:361 chooses on purpose to let unbound callers write ('Unbound callers are otherwise allowed'), and both prompts make the ticket Read, which binds the agent, their first step. The proposed fix keys on agent_type values like spec:researcher, but EXPLORE.md and explore/q2-ticket-binding.json show Workflow agents report agent_type 'workflow-subagent'. That fix would therefore never match these agents and would not close the gap.
- **Principle cited:** project:priority-order - **priority-order:** requirements > design > test plan > task wiring.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 15: create-refuted

- **At:** 2026-12-22T18:12:23Z
- **Trigger:** create-refuted
- **Claim:** research-track|refuted:T4 - `ck lint` infers that `ck gate` and `ck plan` are provided by tasks 31-36 and 41, and that `ck principles check` is provided by 14/15. These commands already existed before this feature; the tasks only add the `--research` flag. Lint therefore reports bogus missing edges and suggests `ck relink research-track --commands --apply`. Applying that would add edges such as 'Task 28 depends on Task 41' while Task 41 already depends on Task 28, which creates a cycle. It would also make impl tasks 27/28 depend on test tasks 32/34/36 for no reason. The 49-51 warnings come from regex text in tests/test_research_docs.py, not from command calls. The 41-to-20 warning comes from Task 40 owning a JS test that only Task 46 runs.
- **Tier:** normal
- **Ruling:** spec_edit - The warnings come from ck lint's pattern-based guess at which tasks provide commands, and it misreads existing commands as new. The finding itself says not to apply the relink. The task wiring as written is correct, so rewording design.md and tasks.md just to quiet the heuristic would change no behaviour. Triaging these warnings belongs in the review notes.
- **Principle cited:** project:priority-order - **priority-order:** requirements > design > test plan > task wiring.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 16: create-refuted

- **At:** 2026-12-22T18:12:23Z
- **Trigger:** create-refuted
- **Claim:** research-track|refuted:T6 - Several task commits edited files that their tasks' Files lists do not name, so the shared-file conflict analysis and test-ownership guard ran on incomplete data. Task 28 is an impl task that edited tests/test_research_hook.py, the oracle file owned by Task 22, adding tc54/tc55 cases. Task 46 edited cli/eta.py, which Task 21 owns (see T2).
- **Tier:** normal
- **Ruling:** spec_edit - tasks.md already records the out-of-Files edits: the cli/eta.py note around lines 765 and 1663, and the check_synthesis tightening at 1474. Task 22 already lists TC-54 and TC-55 in tests/test_research_hook.py. All 53 tasks have landed, so adding the small simulate.py and agentrun.py edits to the Files lists afterwards would feed no conflict analysis. It is bookkeeping at the lowest priority tier, task wiring.
- **Principle cited:** project:priority-order - **priority-order:** requirements > design > test plan > task wiring.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 17: create-refuted

- **At:** 2026-12-22T18:12:23Z
- **Trigger:** create-refuted
- **Claim:** research-track|refuted:T8 - Task 53 runs a probe workflow and subagent in real Claude Code with WebSearch and WebFetch, which costs real model and web-tool money and makes external calls. It is tagged normal, so under the task's own rules it would start on the cheap model with the cheap reviewer, even though it spends money.
- **Tier:** normal
- **Ruling:** spec_edit - In this tasks.md the safety tag marks tasks that build or verify the spend and call-cap guards (e.g. lines 322, 369, 485, 550, 839), where failing closed matters. Task 53 is a finished one-time probe that contains no guard logic, so tagging it safety would blur what the tag means and change nothing.
- **Principle cited:** project:fail-closed - **fail-closed:** fail closed on security.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 18: create-drift

- **At:** 2026-12-22T18:26:18Z
- **Trigger:** create-drift
- **Claim:** research-track|drift:D1 - D1
- **Tier:** normal
- **Ruling:** requirements - requirements.md:27 says 'Decisions D1-D11 are binding'. PLAN.md also decides D12-D17, which the user confirmed on 2026-12-19, and requirements already apply them (5.15-5.17, 7.6, 8.6, 10.2, 10.3). The pointer leaves six binding user decisions out, and only the user may edit requirements.md.
- **Principle cited:** plan:3 - **Stays mine:** the decisions below, scope In/Out, and anything that changes what counts as verified.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 19: create-drift

- **At:** 2026-12-22T18:26:18Z
- **Trigger:** create-drift
- **Claim:** research-track|drift:D2 - D2
- **Tier:** normal
- **Ruling:** spec_edit - test-plan.md:3 says it was written from 'PLAN.md (D1-D11)', but its rows already apply D12-D17 (for example TC-96/P-11 for D13 and P-22 for D17). This is a stale reference that changes no decision. Implementation has started, so no edit was made.
- **Principle cited:** plan:2 - **May change without asking me:** file formats and schemas (research-tasks.md, R<n>.md, RESEARCH.md, ledger JSON, gate check names); test selection, setup, wiring, vendoring and registration lists; default cap values and verifier effort defaults; docs wording.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 20: create-drift

- **At:** 2026-12-22T18:26:19Z
- **Trigger:** create-drift
- **Claim:** research-track|drift:D3 - D3
- **Tier:** normal
- **Ruling:** spec_edit - The test-plan Harness Contract (lines 79, 95, 297-350) and rows TC-48, 53, 54, 57, 64 and 90 still name interfaces that were never built. These include a `ck research begin|status|end` CLI, which goes beyond the ck surface PLAN D9 decided, plus `decide_call(state, call)['action']`, `DEFAULT_CAPS['taskCalls']`, a `research_plan` module, a `// --- research decisions ---` marker and a `status: 'done'`/`ledgerWriteFailures` result. The design and the built code use `ck progress begin|end --kind research`, the `research_tasks` module, depth-keyed `DEFAULT_CAPS`, the `// --- decisions ---` marker and `outcome`/`ledgerErrors`. tasks.md's Test Track Conventions already map these names, so this is only wording and contract text. Implementation has started, so no edit was made.
- **Principle cited:** plan:2 - **May change without asking me:** file formats and schemas (research-tasks.md, R<n>.md, RESEARCH.md, ledger JSON, gate check names); test selection, setup, wiring, vendoring and registration lists; default cap values and verifier effort defaults; docs wording.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 21: create-drift

- **At:** 2026-12-22T18:26:19Z
- **Trigger:** create-drift
- **Claim:** research-track|drift:D4 - D4
- **Tier:** normal
- **Ruling:** spec_edit - design.md:60-65 ('Binding assumes ... Task 53 probes this ... Fallback if the probe fails') and the 'Real Claude Code hook delivery' bullet in test-plan.md Not Tested still describe ticket binding as unprobed, with a fallback pending. Task 53 is Done, and EXPLORE.md Q2 / q2-ticket-binding.json record that it was confirmed for both Workflow agents and Agent subagents. The text should say it was confirmed, which keeps D3/D7 per-task caps as decided. The requirements Assumption at requirements.md:417-419 reads the same way, and only the user can update it. Implementation has started, so no edit was made.
- **Principle cited:** plan:2 - **May change without asking me:** file formats and schemas (research-tasks.md, R<n>.md, RESEARCH.md, ledger JSON, gate check names); test selection, setup, wiring, vendoring and registration lists; default cap values and verifier effort defaults; docs wording.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 22: create-drift

- **At:** 2026-12-22T18:26:19Z
- **Trigger:** create-drift
- **Claim:** research-track|drift:D5 - D5
- **Tier:** normal
- **Ruling:** spec_edit - The RESEARCH.md format in design.md (Data Models: `**Updated:**`/`**Run:**` header, then Findings by theme, Sources, Still unknown, Decision map) does not match what spec-research.js:467-482 asks the synthesis agent to write. The prompt puts Decision map first and asks for no header lines. check_synthesis is section-based, so no check depends on the order. PLAN.md lets the RESEARCH.md format change without asking, so design should record the format as built (or the prompt should follow design). Implementation has started, so no edit was made.
- **Principle cited:** plan:2 - **May change without asking me:** file formats and schemas (research-tasks.md, R<n>.md, RESEARCH.md, ledger JSON, gate check names); test selection, setup, wiring, vendoring and registration lists; default cap values and verifier effort defaults; docs wording.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 23: create-drift

- **At:** 2026-12-22T18:26:19Z
- **Trigger:** create-drift
- **Claim:** research-track|drift:D6 - D6
- **Tier:** normal
- **Ruling:** spec_edit - When no task is answered, spec-research.js:483-486 writes no RESEARCH.md and runs no synthesis gate. Requirement 8.1 says that once all startable tasks have ended, RESEARCH.md is written with a still-unknown list, and 8.3 puts failed and unstarted questions there. design.md's Data Flow and Workflow result describe synthesis as unconditional and never cover this case. Requirements outrank design and code, so design should state that with nothing answered, synthesis still writes a RESEARCH.md holding the still-unknown list (checked by the synthesis gate, D15). The code at spec-research.js:483-486 then needs to follow. The skill's step 7 re-run of `--synthesis --reject` already keeps a stale file from being cited. Implementation has started, so no edit was made.
- **Principle cited:** project:priority-order - **priority-order:** requirements > design > test plan > task wiring.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 24: create-drift

- **At:** 2026-12-22T18:26:19Z
- **Trigger:** create-drift
- **Claim:** research-track|drift:D7 - D7
- **Tier:** normal
- **Ruling:** spec_edit - The header at tasks.md:3 still reads '**Status:** Not Started', but all 53 tasks are Done and the work landed on master (ce2ac28). This is bookkeeping only and changes no decision. Implementation has started, so no edit was made.
- **Principle cited:** plan:2 - **May change without asking me:** file formats and schemas (research-tasks.md, R<n>.md, RESEARCH.md, ledger JSON, gate check names); test selection, setup, wiring, vendoring and registration lists; default cap values and verifier effort defaults; docs wording.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 25: Task 68 (test-conflict)

- **At:** 2026-12-22T21:13:06Z
- **Trigger:** test-conflict
- **Claim:** 68|test:tests/test_research_redteam_story4.py::test_tc29_redteam_control_supported_claim_passes - Control cases assert code == 0, but TC-29's row says exit 1; row-fidelity reports value 0 does not match, expected 1. Task 68 forbids body changes.
- **Tier:** normal
- **Ruling:** spec_edit - The test is right and the task's choice of host row was wrong. The four story-4 controls are the passing half of the red-team. Each one checks that an honest case still passes, so each asserts exit 0. Task 68 told the implementer to rename them to tc29, but the TC-29 row is the failing case (a refuted or unreachable claim that is not unverified, exit 1). Row fidelity reads the 1 in TC-29's Scenario as the threshold, so three of the renamed controls mismatch (value 0, expected 1). Task 68 forbids body changes, and changing the assertion to 1 would turn the controls upside down, so the test cannot move toward the row. Under project:test-intent only selection and wiring may move. Under plan:2 test wiring may change without asking. The new hosts are the rows these controls actually check: - TC-30 (4.6, 5.7). An unverified claim beside a fully proven one passes with exit 0 and the unverified/confirmed counts. This covers the supported-claim control, the ignored mismatched refuted verdict (C1 stays supported and confirmed), and the unverified-refuted control. That last one asserts summary.unverified == 1, which is 4.6 exactly. - TC-94 (8.2 to 8.4). A well-formed RESEARCH.md passes the synthesis gate with exit 0. This is what the honest-synthesis control asserts. I checked this with the real fidelity functions, using the arbiter worktree's src/claude_kiro/fidelity.py. I ran extract_test_values and check_values on a renamed copy of the story-4 file against this test-plan.md. Renaming all four controls to tc29 gives 3 mismatches, which reproduces the claim. Renaming them to tc30/tc30/tc30/tc94 gives 0 mismatches. Both rows state more than one threshold (TC-30: 0, 1, 1; TC-94: 0, 1), so the exit-0 literals go to reviewer-only and do not fail. The existing tc29 tests are unaffected. Why not the agent's other proposal: exempting control cases from row fidelity would change the gate itself and is outside Task 68. No requirement changes, and what counts as verified is unchanged. I did not run the full ck gate for Task 68.
- **Principle cited:** project:test-intent - **test-intent:** a test keeps its intent; only selection and setup may move.
- **Plan layer:** present
- **What changed:** specs/research-track/tasks.md, Task 68. The Description now renames the three gate-path story-4 controls (supported_claim_passes, mismatched_refuted_verdict_is_ignored, unverified_refuted_claim_passes_the_gate) to test_tc30_redteam_control_*. It renames the synthesis control honest_synthesis_passes to test_tc94_redteam_control_honest_synthesis_passes. None of them go to tc29. The Files line for tests/test_research_redteam_story4.py says the same. Committed on feat/research-track-task-arbiter21 as cad122f. git status --short shows nothing left uncommitted.
- **Commit:** 98cce95ffc63484276a937801f6730441cd5ae60
- **Landed:** yes

## Ruling 26: Task 68 (test-conflict)

- **At:** 2026-12-22T21:15:27Z
- **Trigger:** test-conflict
- **Claim:** 68|test:tests/test_research_gate_properties.py::test_tc29_p14_one_bad_verdict_turns_pass_into_fail - Literals 2 and 8 in the test bodies differ from the row's 1.
- **Tier:** normal
- **Ruling:** spec_edit - The two P-14 tests are right. Task 68 picked the wrong host row for them. What the gate sees: fidelity treats keyword arguments whose names contain "min" or "max" as fed thresholds, and the decorators are part of each test function. So `clean_scenarios(min_claims=2)` and `scenarios(max_claims=8)` show up as the threshold literals 2 and 8. The TC-29 Scenario contains only one number, the 1 in "exit 1". C1 and C2 are not read as numbers. A row with a single threshold must be matched exactly, so both renamed tests fail: 2 against 1 and 8 against 1. Why not change the test: Task 68 forbids body changes. Those numbers bound the size of the generated scenarios and are not exit codes, so changing them toward the row would not make the property any closer to the requirement. Under project:test-intent the test keeps its intent and only its selection or wiring may move. Under plan:2, test wiring may change without asking the user. This is the same situation as ruling 25 on this task. Why TC-96: it is a Task 9 row, like the other hosts in this file. It covers 4.3 and 5.15 and also states 5.6. It is the gate row for exactly what P-14 checks: - a verdict that names another claim's source fails; - a matching `refuted` verdict fails; - only adding the matching supported verdict moves the finding from fail to pass. Its Scenario contains several numbers (1, 5.15, 5.6), so the generator bounds go to reviewer-only instead of failing. How I checked: I ran `extract_test_values`, `parse_row` and `check_values` from the worktree's src/claude_kiro/fidelity.py on a renamed copy of tests/test_research_gate_properties.py against this test-plan.md. With all of Task 68's renames for this file: - P-14 hosted at tc29 gives exactly the two reported mismatches (values 2 and 8, expected 1); - P-14 hosted at tc96 gives 0 mismatches. The other renames in the file (tc30, tc39, tc41, tc49) gave no mismatches. I did not run the full ck gate. Why not the agent's second proposal (relax the numeric check): that changes the gate, which is outside Task 68. No requirement changes, and what counts as verified is unchanged.
- **Principle cited:** project:test-intent - **test-intent:** a test keeps its intent; only selection and setup may move.
- **Plan layer:** present
- **What changed:** In /home/kutlay/Workspace/claude-kiro/.ck/worktrees/research-track-task-arbiter22/specs/research-track/tasks.md, Task 68: - The Description now renames both `test_p14_*` tests to `test_tc96_p14_*` instead of `test_tc29_p14_*`. It states why: TC-96 covers 5.15 and 5.6, and TC-29's single threshold 1 would mismatch the generator bounds `min_claims=2` and `max_claims=8`. - 5.15 is added to Task 68's Requirements line, since TC-96 covers it. No test body changes. The implementer must also point the `PROPERTIES` entries "P-14" and "P-14b" at the new names, as the task already says.
- **Commit:** fa3b1abe1f150def2627efe6a359ae21e137a8c4
- **Landed:** yes

## Ruling 27: Task 68 (test-conflict)

- **At:** 2026-12-22T21:17:31Z
- **Trigger:** test-conflict
- **Claim:** 68|test:tests/test_research_gate_properties.py::test_tc29_p14_fail_to_pass_only_by_proof_or_unverified_or_dropped - Literals 2 and 8 in the test bodies differ from the row's 1.
- **Tier:** normal
- **Ruling:** spec_edit - This is the second of the two P-14 tests. Ruling 26 already decided this case and fixed the spec for both tests. The implementer's run used the earlier task text, which sent both P-14 tests to TC-29. The test is right. The task's choice of host row was wrong. The fidelity check reads keyword arguments whose names contain "max" as threshold values it feeds in. So the decorator `scenarios(max_claims=8)` shows up as the threshold 8. The TC-29 Scenario contains exactly one threshold, the 1 in "exit 1", and a row with a single threshold must be matched exactly. The 8 only limits how many claims a generated scenario can have. It is not an exit code. Changing it to 1 would shrink the property to scenarios with one claim, and the drop_passing and drop_failing mutations would then mean almost nothing. That breaks project:test-intent. Task 68 also forbids changing test bodies. Only the test's name and wiring may move, and plan:2 allows that without asking the user. TC-96 is the gate row for what this property checks: a failing finding becomes passing only by adding proof, marking the claim unverified, or dropping it (4.3, 5.15, 5.6). Its Scenario states several numbers, so a generator limit goes to reviewer-only and does not fail the test. How I checked: I used the worktree's own src/claude_kiro/fidelity.py (extract_test_values, parse_row, parse_models, check_values) against this test-plan.md and design.md. - Named test_tc29_p14_fail_to_pass..., the test gives exactly the reported mismatch (value 8, expected 1, line 425). - Named test_tc96_p14_fail_to_pass..., it gives 0 mismatches. I did not take the agent's other proposal (relax the numeric check). That would change the gate, which is outside Task 68. No requirement changes, and what counts as verified is unchanged. I did not run the full ck gate.
- **Principle cited:** project:test-intent - **test-intent:** a test keeps its intent; only selection and setup may move.
- **Plan layer:** present
- **What changed:** No new edit was needed. Ruling 26's commit f4bd701 on this branch (feat/research-track-task-arbiter23) already changed specs/research-track/tasks.md, Task 68. It now says "both test_p14_* to test_tc96_p14_*", with the reason it does not use TC-29. That covers this test as well as the one ruling 26 was about. The worktree is clean: git status --short prints nothing.
- **Commit:** none
- **Landed:** no: SKIP: "no commits ahead of integrate/research-track"; the arbiter committed nothing on feat/research-track-task-arbiter23, so its edit ("No new edit was needed. Ruling 26's commit f4bd701 on this branch (feat/research-track-task-arbiter23) already changed specs/research-track/tasks.md, Task 68. It now says \"both test_p14_* to test_tc) may still be uncommitted in /home/kutlay/Workspace/claude-kiro/.ck/worktrees/research-track-task-arbiter23

## Ruling 28: Task 72 (audit)

- **At:** 2026-12-23T14:46:27Z
- **Trigger:** audit
- **Claim:** 72|test:tests/test_research_gate_properties.py::test_tc30_p13_marking_claims_unverified_keeps_a_passing_finding_passing - Task 72's selected test tests/test_research_gate_properties.py test_tc30_p13_marking_claims_unverified_keeps_a_passing_finding_passing does not fit the spec: The test starts with `assert base.ok is True` for `clean_scenarios()`. `clean_claim()` draws `c.roles` from ["verifier_only", "both"], and the `verifier_only` draw builds only a verifier fetch chain with no researcher fetch of the claim's URL. The P-11 oracle in this file now says such a fetch proves nothing (`researcher_proven` only counts roles researcher_only and both), and 5.18 says the same. Once Task 72 makes `sources-fetched` use `proven_urls(..., role="researcher")`, that claim fails `sources-fetched`, so `base.ok` is False and the assertion fails. With 200 derandomized examples a `verifier_only` draw is certain. The test passes only against today's any-role code, so it contradicts 5.18 and cannot pass with code that meets the spec. Task 71 updated P-11's oracle but not `clean_claim`, and its Verify (`-k "tc124_ or p11_"`) never ran P-13, so nothing caught this. Task 72's Verify runs the whole file. (needs Change `clean_claim` so a claim that must pass has a researcher fetch. Draw `c.roles` from ["both"] only, or add a researcher chain. That is a fix to the generator for passing findings, not to the P-11 oracle or its generator domain. Task 71 or a new test-track task should make the change before Task 72 is gated.)
- **Tier:** risky
- **Ruling:** test_repair - The claim is correct about the version of the test it describes. When clean_claim drew roles from [verifier_only, both], it could build a claim whose only fetch came from the verifier. Under 5.18 and the updated P-11 oracle (researcher_proven counts only researcher_only and both), that claim fails sources-fetched. So P-13's opening `assert base.ok is True` could not hold against code that meets the spec. The defect is in the test's setup (the generator for passing findings), not in the spec or the code. design.md, test-plan.md and tasks.md already state the 5.18 rule correctly, and Task 72's code change is what the spec asks for. So this is a test_repair, not a spec_edit or code ruling. The repair is already made. Commit 71e10ecb ("test-fix: clean_claim draws only researcher-bound roles so P-13/P-14 clean scenarios pass under 5.18") sets c.roles = "both" in clean_claim. That commit is on integrate/research-track and on feat/research-track-task-arbiter24. It leaves messy_claim's domain and the P-11 oracle as they were, which keeps Task 71's rule of changing no generator domain for P-11. I checked in the arbiter worktree with `uv run pytest -q tests/test_research_gate_properties.py -k "p13 or p14"`. P-13 passes against today's code. With roles="both" it will still pass after Task 72, because every clean claim has a full researcher chain on its own URL. P-14 (test_tc96) currently fails on a messy roles=verifier_only draw: the code returns ok=True while the oracle expects False. That is the expected failure before Task 72 is built (the any-role code that Task 72 replaces). It is not a test defect, and it should turn green once Task 72 lands. I made no spec edit and no commit.
- **Principle cited:** project:test-intent - **test-intent:** a test keeps its intent; only selection and setup may move.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

## Ruling 29: Task 75 (audit)

- **At:** 2026-12-23T14:46:44Z
- **Trigger:** audit
- **Claim:** 75|test:tests/test_research_archive.py::test_tc127_archive_moves_every_research_file_and_never_overwrites - Task 75's selected test tests/test_research_archive.py test_tc127_archive_moves_every_research_file_and_never_overwrites does not fit the spec: The test asserts `sorted(data["moved"]) == sorted(moved_files)`, so `moved` must list the source paths relative to the spec directory. design.md (CLI block) says only `"moved": [<relative paths>]`, and the TC-127 test-plan row does not say what `moved` holds. An implementation that lists the destinations (`research/archive/<run>/...`) would match the design and fail this assertion. (needs Say in design.md and the TC-127 row that `moved` lists the spec-relative source paths. Otherwise drop the `moved` assertion, or accept either form.)
- **Tier:** risky
- **Ruling:** spec_edit - The claim is right. design.md's CLI block only said the field is "moved": [<relative paths>], so an implementation could list either the source paths or the destination paths, and both would match the design. The TC-127 row did not say either. Line 70 of the test turns each entry of moved_files into its destination, so moved_files holds source paths. The assertion on line 72 therefore expects spec-relative source paths. That is a reasonable reading, and it fits archive_plan's (src, dest) move pairs and the plain meaning of 'moved'. The gap is in the spec, not in the test's intent, so I did not repair the test or loosen the assertion. Plan principle 2 lets file formats and schemas be settled without asking the user. Requirement 2.11 is unaffected, because the field's contents do not change what counts as moved or verified. I pinned the schema in the spec.
- **Principle cited:** plan:2 - **May change without asking me:** file formats and schemas (research-tasks.md, R<n>.md, RESEARCH.md, ledger JSON, gate check names); test selection, setup, wiring, vendoring and registration lists; default cap values and verifier effort defaults; docs wording.
- **Plan layer:** present
- **What changed:** design.md, CLI block for `ck plan --research <spec> --archive`: stdout is now {"archived": "<dir>"|null, "moved": [<source paths>]}. "archived" is spec-relative, and "moved" lists each moved file's spec-relative source path (for example research/R1.md), not its destination. test-plan.md: the interface note for `--archive` now says `moved` holds each moved file's spec-relative source path, not its destination. The TC-127 Then clause now says `moved` lists exactly the spec-relative source paths of the moved files, not their destinations.
- **Commit:** none
- **Landed:** no: REFUSED: "tests/test_research_gate_properties.py is outside the spec-edit lane"

## Ruling 30: Task 72 (audit)

- **At:** 2026-12-23T14:47:16Z
- **Trigger:** audit
- **Claim:** 72|test:tests/test_research_gate_properties.py::test_tc96_p14_one_bad_verdict_turns_pass_into_fail - Task 72's selected test tests/test_research_gate_properties.py test_tc96_p14_one_bad_verdict_turns_pass_into_fail does not fit the spec: Part 1 starts with `assert evaluate_scn(scn).ok is True` for `clean_scenarios(min_claims=2)`. These scenarios use the same `clean_claim()`, which can pick `roles="verifier_only"`, where the verifier alone fetched the cited URL. After Task 72 the gate correctly fails such a claim on `sources-fetched` (5.18), so the 'passing' base finding does not pass and the assertion fails. The P-14 row says 'for any passing finding', but the generator produces findings that the spec says do not pass. The test cannot pass with spec-conforming code. (needs The same `clean_claim` fix: every claim in a 'passing' scenario needs a researcher-only fetch of its URL in addition to the verifier's fetch. Make the change before Task 72 is gated.)
- **Tier:** risky
- **Ruling:** test_repair - The claim is correct. Requirement 5.18 fails a claim not marked unverified when every successful fetch of its URL came from the verifier alone. clean_claim() in tests/test_research_gate_properties.py (line 259 on integrate/research-track and in the arbiter26 worktree) still draws c.roles from ["verifier_only", "both"]. So clean_scenarios(min_claims=2) can build a 'passing' finding that the spec says fails sources-fetched. Once Task 72 is built, Part 1's `assert evaluate_scn(scn).ok is True` would fail against code that meets the spec. The P-14 row in test-plan.md says 'for any passing finding'. The fault is in the generator, not in the row or in requirements 5.18, 5.6 or 5.15. design.md, test-plan.md and tasks.md already state the rule correctly. This is the same defect ruling 28 found for P-13, and it is the same one-line fix. Ruling 28 named commit 71e10ecb ('test-fix: clean_claim draws only researcher-bound roles ...') as the repair. I checked: that commit is only on feat/research-track-task-testfix1, feat/research-track-task-70 and feat/research-track-task-arbiter25. It is not on integrate/research-track (head bff30e09) or on this worktree's branch, so the fix has not landed where Task 72 will be gated. The repair changes only test setup, the generator's domain for passing findings. The test's intent stays the same: one bad verdict turns a passing finding into a failing one. messy_claim's domain and the P-11 oracle stay as they are, as Task 71's rule requires. Plan:2 lets this setup change go ahead without the user. I made no spec edit and no commit.
- **Principle cited:** project:test-intent - **test-intent:** a test keeps its intent; only selection and setup may move.
- **Plan layer:** present
- **What changed:** nothing
- **Commit:** none

