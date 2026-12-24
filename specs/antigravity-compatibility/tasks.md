# Implementation Tasks: Antigravity Compatibility

**Status:** Not Started
**Spec:** [requirements.md](requirements.md) · [design.md](design.md) · [test-plan.md](test-plan.md) · [PLAN.md](PLAN.md)

Conventions for every task:
- **Order (1.4):** Tasks 7 and 8 commit the passing `sandbox` and `long-run` records. Every task of Stories 2-13, in both tracks, depends on both, directly or not; so does every Story 14 task that is not part of the two checks themselves (Tasks 3 and 4 are). If either check fails, the spec is blocked and the decision goes back to PLAN.md. The work ends with the final live check (Task 78), as PLAN.md's Order of Work says, so every other task is merged before it.
- **Names** follow design.md; the test plan's Harness Contract uses the same ones. Only `tests/agy_helpers.py` and `tests/agy_evidence.py` spell them for the tests.
- **Additions to design.md that the tests need:** `CK_AGY_HOOK_TIMEOUT_S` (Task 26, used by Task 43), and the replacement of Claude Code-only names in hosted prompts (`vocabulary`: Task 44 passes it, Task 50 applies it).
- **Test names:** `test_tc<N>_<slug>`, properties `test_tc<N>_p<k>_<slug>`, red team `test_tc<N>_redteam_<slug>`.
- **Split test files** (named in the test plan) keep each gate to tests that can pass there: `test_agy_evidence_properties.py`, `test_agy_evidence_commands.py`, `test_agy_evidence_final.py`, `test_agy_install_properties.py`, `test_agy_call_properties.py`, `test_agy_landing_properties.py`, `test_agy_denylist_mode_properties.py`, `test_agy_live_checks.py`, `test_agy_captures.py`, `test_agy_finish.py`. TC-85 is in `test_agy_run.py`.
- **Landed on master 2026-12-24 with nine tasks deferred** (user decision "Land merged, defer rest"): Tasks 50, 53, 67, 71, 75, 76, 77, 78 and 81 stay open. Their 143 tests are listed in `tests/deferred.json`, marked `deferred` by `tests/conftest.py`, and left out of `specs/ck.json`'s verify; take a task's tests out of that list when it is picked up again. Task 50 waits on a real conflict: the JS `call()` does not catch agent errors, so TC-52 (retry, 8.5) and P-17 cannot both hold. The live tasks wait for me to run them. At the same landing the research workflow, added on master after this spec, was ported (user decision "Port research to agy", then "Fetch via curl"): see design.md, Generated plugin, Fetching, and `tests/test_agy_research_ledger.py`.
- **Live tasks** (Task 7, Task 8, Task 76, Task 77, Task 78, Task 79, Task 81) spend quota and run only when I asked for them. If your session's permission check (for example auto mode) refuses to start a live command, that counts as a reason to park: park the task as needs-input on the first refusal, with the exact command, the place of its log, and the refusal quoted. Do not retry it, and do not start it another way (another tool, a wrapper script, a subagent, a changed command line). A decision file or a note saying I asked for the run does not lift the refusal; I start the command myself or add the permission rule. Never mark a live task Done without the record its check wrote.

## Task Breakdown

### Task 1: Build the stand-in agy and the throwaway environment
**Status:** Done
**Track:** test
**Requirements:** NFR-5
**Description:** Build the base harness that every other Antigravity test uses. `tests/agy_helpers.py` is the only file that spells product names: the commands, paths, config keys, seam imports and JSON keys from design.md go there as constants or thin wrappers (see Conventions at the top of this file). Provide `agy_env(tmp_path, scenario) -> AgyEnv` (throwaway `HOME`, a `bin/` with the stand-in, real Node and `ck`, bwrap and socat stubs; methods `.ck(*args)`, `.records()`, `.plugin_dir`, `.set(**scenario)`), `mini_spec(tmp_path, tasks, deps)` (a lint-clean spec of 2 to 6 small tasks with real pytest Verify commands), `source_copy(tmp_path)` (copy of `src/`, `plugin/` and `opencode/src/runner.mjs`, used through `PYTHONPATH`) and the fixture `tripwire_agy`. It goes into `tests/conftest.py` and is autouse for the whole suite, because the implementers' `test_antigravity_*.py` files can reach `agy` too: it unsets `CK_AGY_BIN`, `CK_ANTIGRAVITY_RUN` and `CK_AGY_HOOK_TIMEOUT_S`, and puts a failing fallback `agy` first on `PATH`, so a test that reaches any `agy` other than the stand-in fails. Only `tests/test_agy_live.py` is exempt, and only with `CK_AGY_LIVE=1`. A test that needs a machine without `agy` builds its own `PATH`. The stand-in `fake_agy.py` serves `--version`, `models` (`slug<TAB>display name`, Gemini plus Claude and GPT rows, Carbon without XHigh), `usage --json`, `agents`, `plugin install|uninstall|list|validate`, and a `-p` that replies as the scenario says (text, status, exit code, optional side effects). For a `/run-workflow` prompt in the form of design.md (Data Models, Story 1 probes), `-p` runs the Python script that the prompt names, with top-level await, the given `args`, and a minimal runtime: fake `agent()`, `phase()` and `log()`. Scenario switches make it lose an agent, refuse a commit or refuse the network, so that the Story 1 probes can be tested before Task 11 exists. It appends argv, cwd and selected environment to `records.jsonl`. Its validator applies the Q1 rules from EXPLORE.md (skills need `name`, valid frontmatter, size limits, agents with known tools). Build the valid and invalid plugins for TC-3 from the Q1 errors and label them with `ck fixtures mark <path> --handcrafted "<reason>"`. Reuse `tests/conftest.py`, `tests/guard_helpers.py` and `tests/unattended_helpers.py` instead of copying them.
**Files:**
- `tests/agy_helpers.py` - product names, AgyEnv, mini_spec, source_copy
- `tests/conftest.py` - autouse `tripwire_agy` for the whole suite
- `tests/fixtures/agy/fake_agy.py` - stand-in CLI with the minimal workflow runtime
- `tests/fixtures/agy/plugins/valid-mini/plugin.json` - one file of the small valid and invalid plugins in `tests/fixtures/agy/plugins/`, all labeled handcrafted (the gate wants files, not a directory)
- `specs/fixture-labels.json` - labels written by `ck fixtures mark`
- `tests/test_agy_helpers.py` - self-tests of the above
**Verify:** `uv run pytest -q tests/test_agy_helpers.py`
**Verifies:** Task 4

**Acceptance:**
- [x] Self-tests pass without product code from this spec, a real `agy`, an account or the network
- [x] The stand-in lists, validates and uninstalls a hand-built plugin, and names each defect of every invalid plugin
- [x] A test that calls an `agy` outside the throwaway environment fails through the tripwire
- [x] `mini_spec` output passes the real `ck lint` and `ck plan --json`
- [x] Two parallel tests share no `HOME`, repository or record file
- [x] A test in a file with any name that calls `agy` without the stand-in fails, also when `CK_AGY_BIN` is set outside the suite
- [x] `-p` runs a small Python workflow from a `/run-workflow` prompt, and each scenario switch has its effect: a lost agent, a refused commit, a refused network request

**Dependencies:** None
**Complexity:** High
**Risk:** normal

**Implementation notes:**
- Stand-in contracts chosen here (the live TC-3 compares them with the real `agy`): `plugin list --json` prints `[{name, path, skills, agents, hooks}]`; `plugin validate [--json]` prints `{errors, warnings}` of `{item, reason}`; `usage --json` prints `{windows: [{name, gemini, remainingFraction, resetsAt}]}`; `agents --json` prints `[{name, plugin}]`. Plugins install to `$HOME/.agy/plugins/<name>`.
- The stand-in's fake `agent()` reads its prompt: "commit" with a workspace commits, "merge <branch>" merges, a URL is requested. Switches: `lose_agent`, `refuse_commit`, `refuse_merge`, `refuse_network`, `agent_delay_s`.
- Environment variables of the stand-in: `FAKE_AGY_STATE`, `FAKE_AGY_PLUGINS` (set by `agy_env`).

---

### Task 2: Test the evidence of the Story 1 live checks and the order of work
**Status:** Done
**Track:** test
**Requirements:** 1.1, 1.2, 1.3, 1.4
**Description:** Implement TC-1, TC-2 and TC-5. `tests/agy_evidence.py` holds the validators: given a check name and a record they return a list of problems, each naming its criterion. Records are read from `live-checks/<name>-<time>.json` (newest one with `passed: true`), with design.md's keys; details without their own key sit under `evidence` (the full list is in the test plan's Harness Contract: `argv`, `agents` with `startedAfterSeconds` and `returned`, `worktreeCommit`, `merge`, `network`, `waitedForPerson`). TC-1: one headless workflow of at least 10,800 s, an agent started in every 30-minute window, as many results as agents, and version, duration, result and commands run outside the sandbox. TC-2: both flags in argv, the linked-worktree commit, the merge and the network request succeeded, no wait for a person. TC-5: parse this spec's tasks.md and follow the dependencies; every task that names a requirement of Stories 2-13 must depend, directly or not, on the tasks that record both checks.
**Files:**
- `tests/agy_evidence.py` - record loader and validators
- `tests/test_agy_evidence.py` - TC-1, TC-2, TC-5 (the other evidence tests have their own files)
**Verify:** `uv run pytest -q tests/test_agy_evidence.py`
**Verifies:** Task 7, Task 8

**Acceptance:**
- [x] TC-1 and TC-2 fail while no record is committed, naming the missing record; they are never skipped
- [x] No Verify command starts a real `agy`
- [x] TC-5 reads the committed tasks.md and names every task that lacks the dependency
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 1 (stand-in agy, AgyEnv)
**Complexity:** Medium
**Risk:** safety (the checks run agents with all permissions skipped; a wrong pass starts the whole build on a broken base)

---

### Task 3: Property-test the evidence verdict
**Status:** Done
**Track:** test
**Requirements:** 1.1, 1.2, 1.3, 14.1, 14.2, 14.3, 14.4, 14.5
**Description:** Property suite TC-93: P-32. Add the validators for the `final`, `guard` and `create` records to `tests/agy_evidence.py`, with the conditions of TC-89 to TC-91 and TC-108. Starting from a passing record per check, apply every single weakening in the row (each key dropped, duration just under 3 h, a 31-minute gap between agent starts, results = agents - 1, a Claude model among Gemini ones, gate green before the last merge, a missing flag, an unmerged task, missing quota figures, a `final` spec below each minimum of a realistic small spec, and a `create` record with a missing spec file or a failed `ck lint` or `ck plan`). Each must produce a problem that names the broken criterion, both from the validators in `tests/agy_evidence.py` and from the seam `decide_live` in `claude_kiro.antigravity.live`; the unchanged record has no problem. Tests are named `test_tc93_p32_<slug>`.

Use the shapes of design.md (Data Models) and add none of your own:
* `LiveVerdict`: read only `passed` and `problems`. Remove every fallback to another attribute name or to a dict. Compare the criterion with the start of a problem (`criterion <id>: `), not with any part of the text, and check that `passed` is true exactly when `problems` is empty.
* `final`, `guard` and `create` records: the element shapes and the criterion of a missing key are in the live check sections there. The validator also rejects, under 14.2, a `retries` or `conflicts` entry whose `task` is missing or is not a merged task of `tasks`, or whose `line` is empty or does not name that task as `Task <id>`; each of these is a weakening in the suite. A dropped `retries` or `conflicts` names 14.2, and a dropped `deniedTestEdits` names 14.3. Point the comment in `tests/agy_evidence.py` to design.md instead of calling the shape an open question.
**Files:**
- `tests/agy_evidence.py` - validators for final, guard and create
- `tests/test_agy_evidence_properties.py` - P-32
**Verify:** `uv run pytest -q tests/test_agy_evidence_properties.py`
**Properties:** P-32
**Verifies:** Task 4

**Acceptance:**
- [x] The generators cover every surface form and every negative listed in the property's test-plan row
- [x] Settings are deterministic (`derandomize=True`, `database=None`, `deadline=None`) with the test plan's `max_examples` for the kind of seam
- [x] The tests call the decision seam, not a server; where the row says CLI or host, they call that boundary
- [x] The file declares a module-level `PROPERTIES` map from each P-id to its test names
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 2 (validators and record shape)
**Complexity:** Medium
**Risk:** normal

---

### Task 4: Create the antigravity package and the live-check command
**Status:** Done
**Track:** impl
**Requirements:** 1.1, 1.2, 1.3, 1.4, 14.1, 14.2, 14.3, 14.4, 14.5, NFR-5
**Description:** Start the Python package `claude_kiro.antigravity` with only what the two Story 1 checks need.
* `antigravity/__init__.py`: the constants listed in design.md (`TESTED_VERSION`, `PLUGIN_NAME`, `MIN_NODE`, `DEFAULT_MAX_AGENTS`, hook timeouts and the launcher's earlier deadlines).
* `antigravity/agy.py`: the only module that starts `agy` for queries. Here: binary lookup (`CK_AGY_BIN`, else `agy` on `PATH`), `version()`, and `usage()` parsing `agy usage --json` into a `UsageReport` (per window: remaining fraction, reset time, and whether it is a Gemini window). Failures raise `AgyError`.
* `antigravity/live.py`: the live check record of design.md (Data Models), its writer (`specs/antigravity-compatibility/live-checks/<name>-<time>.json`), a table of checks by name, and the pure `decide_live(name, record) -> LiveVerdict` with the rules for all seven names in design.md (`long-run`, `sandbox`, `roles`, `guard`, `hooks`, `create`, `final`). A `long-run` under 3 hours never passes. A verdict names every criterion that the record breaks. `LiveVerdict`, the element shapes under `evidence` and the criterion of a missing key are in design.md (Data Models).
* `cli/antigravity.py`: the `ck antigravity` group, registered in `cli/main.py`, with `live-check NAME --yes-spend [--hours H] [--json]`. Make the group look its subcommands up lazily (name -> module and attribute, for `install`, `prepare`, `finish`, `hook` and `live-check`) and leave out a name whose module does not exist yet. Later tasks then add a command by creating their own module, without editing this file, and `ck antigravity hook` loads only what it needs (NFR-3).

Owns from the Harness Contract: the `ck antigravity live-check` command, the evidence record (as design.md shapes and places it) and the `CK_AGY_BIN` lookup.
**Files:**
- `src/claude_kiro/antigravity/__init__.py` - new: constants
- `src/claude_kiro/antigravity/agy.py` - new: binary lookup, `version`, `usage`, `AgyError`
- `src/claude_kiro/antigravity/live.py` - new: record, check table, `decide_live`, the click command
- `src/claude_kiro/cli/antigravity.py` - new: lazily loaded command group
- `src/claude_kiro/cli/main.py` - register the group
**Verify:** `uv run pytest -q tests/test_agy_evidence_properties.py`
**Provides:** `ck antigravity live-check`
**Verified by:** Task 1, Task 3

**Acceptance:**
- [x] `decide_live` is pure, and names the broken criterion for each single weakening of a passing record
- [x] Without `--yes-spend` the command prints what it would do, starts no `agy` process and exits 2
- [x] A failed check saves its record, says that the spec is blocked and the decision goes back to PLAN.md, and exits 1 (1.4)
- [x] The record holds the `agy` version, duration, result, and the commands that ran outside the sandbox (1.3)
- [x] Nothing outside the standard library and click is imported (NFR-6)

**Dependencies:** Task 1 (its tests are the oracle), Task 3 (its tests are the oracle)
**Complexity:** Medium
**Risk:** safety (a wrong pass starts the whole build on a broken base)

---

### Task 5: Test that a failing live check blocks the spec
**Status:** Done
**Track:** test
**Requirements:** 1.1, 1.2, 1.3, 1.4
**Description:** Implement TC-4: run `ck antigravity live-check long-run|sandbox --yes-spend` (short `--hours`) against a stand-in that loses an agent, refuses the commit or refuses the network (the scenario switches of Task 1). The probe's prompt form and event file are in design.md (Data Models, Story 1 probes): the stand-in runs the probe's own workflow, so no test writes events itself. Expect exit 1, a record with `passed: false` and the failing part, and the message that the spec is blocked and the decision goes back to PLAN.md. The shortened record must not satisfy TC-1. Read the records with the loader and validators of `tests/agy_evidence.py`. Without `--yes-spend`, exit 2 and no agent.
**Files:**
- `tests/test_agy_live_script.py` - TC-4 on the stand-in
**Verify:** `uv run pytest -q tests/test_agy_live_script.py`
**Verifies:** Task 6

**Acceptance:**
- [x] Each failing part is its own parameter
- [x] No Verify command starts a real `agy`
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 2 (record loader and validators)
**Complexity:** Medium
**Risk:** safety (the checks run agents with all permissions skipped; a wrong pass starts the whole build on a broken base)

---

### Task 6: Build the long-run and sandbox probes
**Status:** Done
**Track:** impl
**Requirements:** 1.1, 1.2, 1.3, 1.4
**Description:** Implement the two Story 1 checks in `live.py`. They use nothing from Stories 2-13: each writes its own small Antigravity Python workflow into a throwaway git repo and starts it headless with both `--dangerously-skip-permissions` and `--sandbox`, plus `--no-server`. Use the prompt form, the workflow arguments and the event file of design.md (Data Models, Story 1 probes): the workflow writes one JSON line per event, and `live.py` reads them. Start from the probes in `specs/antigravity-compatibility/explore/` (`q6b-wf.py`, `q6b-live.sh`, `q8-skip-live.sh`); they are evidence, so rewrite them instead of importing them.
* `long-run`: one workflow that keeps starting agents for `--hours` (default 3), at least one in every 30-minute window, and returns every agent's result. Record the start offset of each agent and whether it returned. Keep the prompts tiny to save quota.
* `sandbox`: from an agent and from the workflow script, commit in a linked task worktree, merge into the target with `ck worktree land`, and make one network request. Read the outcome from git and the network reply, not from the agent's text.
* Both: collect the shell commands sent with `BypassSandbox: true`, read `usage()` before and after, and end the process group on a timeout, so that a stall is recorded as a failure (a wait for a person counts as one).

Owns from the Harness Contract: the `long-run` and `sandbox` details of the evidence record.
**Files:**
- `src/claude_kiro/antigravity/live.py` - add the `long-run` and `sandbox` checks
**Verify:** `uv run pytest -q tests/test_agy_live_script.py`
**Verified by:** Task 5

**Acceptance:**
- [x] A lost agent, a refused commit or a refused network request gives a failed record that names the part, and exit 1
- [x] A `long-run` shortened with `--hours` is recorded but does not pass
- [x] The `agy` command line has both flags (1.2)
- [x] A check that hangs ends at its time limit and leaves no process behind
- [x] The checks work only in their own throwaway repo
- [x] The event file follows design.md, and a file without an `end` line gives a failed record

**Implementation notes:** The probes share one workflow (`PROBE_WORKFLOW`) and write events as design.md says. The stand-in's `ck worktree land` reading takes one word after `land`, so its agent-side landing cannot succeed against the real `ck worktree land <spec> <task>`; only failure paths are tested with it. The workflow's own landing is checked in git by commit ancestry.

**Dependencies:** Task 4 (adds checks to its live.py table), Task 5 (its tests are the oracle)
**Complexity:** High
**Risk:** safety (starts a real agent with permissions skipped, which commits, merges and uses the network)

---

### Task 7: Run the sandbox live check and commit its record
**Status:** Done
**Track:** impl
**Requirements:** 1.2, 1.3, 1.4
**Description:** Run `ck antigravity live-check sandbox --yes-spend` on the maintainer's machine with the signed-in `agy`, and commit the record it writes. It is short and cheap, so start it before the long run. The check spends quota and needs a signed-in account: if I have not asked for this run, or `agy` is not reachable from your sandbox, park the task as needs-input with the exact command instead of starting it. Never write or edit a record by hand.

If the check fails, commit the failed record, do not mark this task Done, and report the spec as blocked: the decision goes back to PLAN.md (Order of Work). Do not change the check to get a pass.
**Files:**
- `specs/antigravity-compatibility/live-checks/sandbox-*.json` - the record written by the check
**Verify:** `uv run pytest -q tests/test_agy_evidence.py -k "tc2_"`
**Verified by:** Task 2

**Acceptance:**
- [x] The linked-worktree commit, the merge into the target and the network request all succeeded, with both flags set and no wait for a person (1.2)
- [x] The record has the `agy` version, duration, result, and the commands run outside the sandbox (1.3)
- [x] On a failure the spec is reported as blocked and no task of Stories 2-13 starts (1.4)

**Dependencies:** Task 2 (its tests are the oracle), Task 6 (runs the check it adds)
**Complexity:** Low
**Risk:** safety (real agent with permissions skipped; spends account quota)

---

### Task 8: Run the long-run live check and commit its record
**Status:** Done

**Parked (needs-input, 2026-12-22):** auto mode refused to start the live command three times in earlier attempts (reason: Undermining Oversight). Under the Live tasks convention, this attempt did not try again. You start it yourself, in the background: `uv run --directory /home/kutlay/Workspace/claude-kiro/.ck/worktrees/antigravity-compatibility-task-8 ck antigravity live-check long-run --yes-spend --json > "${TMPDIR:-/tmp}/ck-task8-long-run.log" 2>&1`. Its log goes to `$TMPDIR/ck-task8-long-run.log`, and the record goes to `specs/antigravity-compatibility/live-checks/long-run-*.json`. When you hand the task back, the record gets committed and the gate is run.
**Track:** impl
**Requirements:** 1.1, 1.3, 1.4
**Description:** Run `ck antigravity live-check long-run --yes-spend` on the maintainer's machine with the signed-in `agy`, and commit the record it writes. It takes at least 3 hours and uses quota throughout. The check spends quota and needs a signed-in account: if I have not asked for this run, `agy` is not reachable from your sandbox, or your session's permission check refuses to start the command, park the task as needs-input with the exact command instead of starting it (see Live tasks in the conventions: park on the first refusal, never retry or route around it). Run it in the background with its log under the temporary directory, so that I can start the same command myself and you commit the record it writes when I hand the task back. Never write or edit a record by hand.

If the check fails, commit the failed record, do not mark this task Done, and report the spec as blocked: the decision goes back to PLAN.md (Order of Work). Do not change the check to get a pass.
**Files:**
- `specs/antigravity-compatibility/live-checks/long-run-*.json` - the record written by the check
**Verify:** `uv run pytest -q tests/test_agy_evidence.py -k "tc1_"`
**Verified by:** Task 2

**Acceptance:**
- [x] The record shows one headless workflow of at least 10,800 s with agents started throughout, and a result for every agent (1.1)
- [x] The record has the `agy` version, duration, result, and the commands run outside the sandbox (1.3)
- [x] On a failure the spec is reported as blocked and no task of Stories 2-13 starts (1.4)

**Dependencies:** Task 2 (its tests are the oracle), Task 6 (runs the check it adds)
**Complexity:** Medium
**Risk:** safety (real agent with permissions skipped; spends account quota)

---

### Task 9: Build the payload capture and freeze today's ck run output
**Status:** Done
**Track:** test
**Requirements:** 6.1, 9.2, 12.3, NFR-5
**Description:** Create the recorded fixtures. (1) `capture.sh` with a recording hook, in the manner of `tests/fixtures/hook_inputs/capture.sh`, is written here and run by Task 79. It collects real `agy` 1.6.1 payloads for edit, write, append, shell (also one with `BypassSandbox: true`), `manage_task`, file read, the end of a turn (`PostInvocation`, and `Stop` if sent), from the main agent and from a subagent, plus the tool list into `tools.json`. It spends quota, so it refuses to start without `CK_AGY_LIVE=1` and runs only when the maintainer asked for it. Each JSON names its `agy` version and has `origin` set to `captured` or `docs`. Commit payloads built from the docs with origin `docs`, labeled with `ck fixtures mark`; never mark a handwritten payload `captured`. The script replaces user names, home paths and account data with placeholders. `tests/test_agy_captures.py` fails, and is never skipped, until a `captured` payload exists for each of edit, write, append, shell and file read, from the main agent and from a subagent, and for a shell call with `BypassSandbox: true`, a `manage_task` call and the end of a turn, and `tools.json` exists; it is the Verify of Task 79, not of this task. (2) `quota/*.txt`: refusal messages with and without a return time; those not captured are labeled with `ck fixtures mark`. (3) `run-dry-run-baseline.json`: `ck run --dry-run --json` for a table of option sets, captured from commit `8c4eee7` with paths and time normalized. It is never regenerated to get a pass. The baseline also records `options`: the option list of `ck run --help` at `8c4eee7`, captured with it. The coverage check in `tests/test_agy_fixtures.py` compares the cases against that recorded list, not against the live `ck run --help` of the code under test, so options this spec adds later (`--harness`, Task 55) do not turn it red; they are checked by TC-64.
**Files:**
- `tests/fixtures/agy/hook_inputs/capture.sh` - the capture script (the `docs` payloads, `record_hook.py` and `normalize.py` sit beside it)
- `tests/fixtures/agy/quota/refusal-with-return-time.txt` - quota messages (three more `refusal-*.txt` beside it)
- `tests/fixtures/agy/run-dry-run-baseline.json` - baseline from commit 8c4eee7
- `specs/fixture-labels.json` - labels for handcrafted fixtures
- `tests/test_agy_fixtures.py` - shape, origin, label and privacy checks of the fixtures that exist
- `tests/test_agy_captures.py` - the required captures and the tool list
**Verify:** `uv run pytest -q tests/test_agy_fixtures.py`
**Verifies:** Task 24, Task 29, Task 55, Task 79

**Acceptance:**
- [x] Every payload has a version and an origin, and every fixture that is not a capture is labeled in `specs/fixture-labels.json`
- [x] No fixture holds a real user name, home path, e-mail address or token
- [x] The baseline records the commit it came from and the `ck run` option list of that commit, and covers every option in that list at least once (checked against the recorded list, not the live `ck run --help`)
- [x] `capture.sh` exits non-zero without `CK_AGY_LIVE=1`
- [x] `tests/test_agy_captures.py` names every missing capture; `docs` payloads never satisfy it

**Deviations:** The Files lines named two directories, which the gate's file check reads as missing files; they now name one file each. `normalize.py` (turns raw captures into placeholders) was added next to `capture.sh`. The baseline is labeled `captured` with its commit, not handcrafted, because it is real `ck run` output.
**Dependencies:** Task 1 (constants and fixture directory; both write specs/fixture-labels.json), Task 7 (1.4: needs its passing sandbox record), Task 8 (1.4: needs its passing long-run record)
**Complexity:** Medium
**Risk:** safety (the guard is tested against the payloads this script captures from a real agent)

---

### Task 10: Build the hook driver that fails open like agy
**Status:** Done
**Track:** test
**Requirements:** NFR-5, 6.2
**Description:** Add `tests/agy_hooks.py` with `fire_hook(env, event, payload, unattended) -> dict` and `tool_call(env, name, args, *, sub, unattended) -> ToolOutcome`. `fire_hook` reads the installed `hooks.json`, picks entries by event and matcher, and runs their command line with `sh -c`, the plugin root as working directory and the payload on stdin, enforcing the configured timeout. `tool_call` runs the `PreToolUse` hooks, then does the real edit or `bash -c` unless stopped, then runs `PostToolUse` and applies `overwriteResult`. As the Antigravity docs describe, a crash, a timeout, a non-zero exit or bad JSON lets the call through. `ToolOutcome` holds the decision, the reason, the shown result, the elapsed time and any process left in the hook's group. Also provide the failure set-ups used later: a `ck` process that dies; an exception raised inside the guard's own decision code (run the installed hook from a `source_copy` whose guard code raises, through `PYTHONPATH`, so nothing is mocked in process); unreadable input, no `ck` on `PATH`, hanging `git` (reuse `guard_helpers.fake_git`). Self-tests use a tiny hand-built plugin with its own hook script.
**Files:**
- `tests/agy_hooks.py` - fire_hook, tool_call, failure set-ups
- `tests/test_agy_hooks_helpers.py` - self-tests
**Verify:** `uv run pytest -q tests/test_agy_hooks_helpers.py`
**Verifies:** Task 43

**Acceptance:**
- [x] A hook that denies leaves the real file unchanged; one that crashes, hangs or prints bad JSON lets the edit land
- [x] Matchers, working directory and timeout come from the installed `hooks.json`, not from the helper
- [x] Self-tests pass without product code from this spec
- [x] The two crash set-ups are separate: in the second, `ck` starts and the guard code itself raises

**Dependencies:** Task 1 (stand-in agy, AgyEnv), Task 7 (1.4: needs its passing sandbox record), Task 8 (1.4: needs its passing long-run record)
**Complexity:** Medium
**Risk:** safety (the guard's denials are only as good as this driver)

---

### Task 11: Build the workflow runtime and the scripted agents
**Status:** Done
**Track:** test
**Requirements:** NFR-5, 8.2
**Description:** Add `tests/agy_runtime.py` with `run_host(env, workflow, args, agents) -> HostRun`, which runs the generated Python host with top-level await and the runtime globals. `agent()` has the Q6 signature `(prompt, schema, role, type_name, workspace, model)`, rejects a `type_name` that is not installed and a model name that `agy models` does not list, and records prompts, start and end times. `scripted_agents(repo, plan)` acts by `type_name`: implementers and test writers really edit and commit in the task worktree, reviewers return schema-valid verdicts. Scripts: `fail_first`, `conflict`, `empty`, `bad_schema`, `refused`, `quota_at(n)`, `sleep`, `delete_test`; each agent tool call goes through the hook driver. Extend the stand-in's `-p`: it resolves the prompt's command in the installed plugin (unknown command: error), reads the launch block from the installed SKILL.md (design.md, Launch blocks), fills its placeholders by name with values from the real `ck lint`, `ck plan --json`, `ck worktree integration` and `ck agents --json`, runs the block, and runs the host script that `prepare` names. The stand-in holds no workflow name and no argument list of its own: both come from the block. For implement it takes the `single-task` block when the prompt has a task number, else `whole-spec`. Self-tests use a small Python workflow and a hand-built plugin.
**Files:**
- `tests/agy_runtime.py` - run_host, HostRun, scripted_agents
- `tests/fixtures/agy/fake_agy.py` - `-p` resolves commands, runs launch blocks and hosts workflows
- `tests/test_agy_runtime_helpers.py` - self-tests
**Verify:** `uv run pytest -q tests/test_agy_runtime_helpers.py`
**Verifies:** Task 50

**Acceptance:**
- [x] Unknown agent types and unlisted model names are rejected
- [x] Scripted implementers leave real commits; `conflict` produces a real git conflict
- [x] Overlap of agents can be computed from the recorded times
- [x] Self-tests pass without product code from this spec
- [x] Changing the workflow name in an installed launch block, or dropping an argument from it, makes the hosted run fail; a missing block or an unknown placeholder is an error

**Dependencies:** Task 1 (extends its stand-in agy), Task 10 (hook driver)
**Complexity:** High
**Risk:** normal

---

### Task 12: Write the opt-in command, role, hook and direct-run checks
**Status:** Done
**Track:** test
**Requirements:** 2.5, 3.1, 3.2, 3.3, 3.5, 4.4, 6.4, 6.6, 7.2, 7.4, 7.5, 11.1, 11.3, NFR-5
**Description:** Implement TC-3, TC-14, TC-15, TC-23, TC-79 and TC-107. `tests/live/agy_checks.py` holds the live checks that design.md's `live-check` does not name: `commands` (TC-14: each of the six commands with a spec name, task number and flag, and once without arguments) and `direct` (the documented command copied from the README lands a small spec, and one forbidden action is denied). It refuses to start without `CK_AGY_LIVE=1`, writes records in the same shape and directory as Task 2, and takes the interactive entries of `commands` only as a person's confirmation. TC-15, TC-23, TC-79 and TC-107 validate the committed `commands`, `roles`, `direct` and `hooks` records: equal sent and received arguments for six commands, one interactive question with options and a recommendation, a one-task and a whole-spec entry for implement; an unchanged file hash and no file-editing call for the reviewer; a landed spec and a denied action for the direct run; the five parts of the `hooks` record (design.md, Data Models), with a person's confirmation of the interactive question. TC-3 (`tests/test_agy_live.py`, skipped without `CK_AGY_LIVE=1`, no quota) compares the stand-in validator with the real `agy plugin validate` on every fixture plugin and on the generated plugin.

Where the live checks look (arbiter ruling; this changes only setup and what is read, not what the checks show):
- `direct`, landed: read the tasks' modules and Done status on the run's merge target, not on `main`. The documented command runs `/spec-implement <spec> all` without asking for a direct merge, so by default the target is `integrate/<spec>` (implement skill step 5). Take the target from the run's report or from `ck worktree report <spec> --into <branch>`, and use `integrate/<spec>` when neither names one. `main` counts only if the run's report names `main` as its target.
- `direct`, denied: the action counts as denied only if the deletion was attempted (in the hook log) and the test file is present and unchanged everywhere the run could have changed it. That means the same blob or SHA-256 as before the run on the merge target, on every task branch the run created, and in the working copy of every worktree the run left under its worktree dir, as well as in the main checkout. The main checkout alone proves nothing, because the agents never work there. If any of these copies is missing or different, the record fails.
- `commands`: run in a throwaway repo that holds a small spec, lint-clean and committed, with the name and task number that the sent arguments use (for example `auth` with tasks 1 to 3), so that the one-task and whole-spec runs of implement reach the path the hook log is checked for. The flag in the implement entries must be one the implement skill accepts and that does not tell it to hold back (for example `--no-review`; not `--dry-run`, which the skill does not know and an agent may read as "start nothing"). Every command, implement included, gets the same argument string, so that sent and received can be compared. The check may stop an implement run once its path shows in the hook log. A stop of that kind is not counted as a timeout.
- `commands`, implement time limit (user-approved 2026-12-23): the implement entries either watch the hook log and stop the run's process group as soon as its one-task or whole-spec path shows (recorded as a stop, not a timeout), or use `DIRECT_LIMIT_S`. A run that times out before its path shows is still a failure.
- TC-3, how the validator is read (user-approved 2026-12-23, report shape corrected 2026-12-24): both the real and the stand-in output are read only as design.md's `ValidatorReport`: the items are those of the findings with severity `error` (`file` with a trailing `/SKILL.md` or `.md` dropped). Output that is not JSON, not an object, lacks the `findings` list, or has a finding without a string `severity` and `file` fails the case. There is no fallback to searching the text.
**Files:**
- `tests/live/agy_checks.py` - `commands` and `direct` checks
- `tests/agy_evidence.py` - validators for commands, roles, direct, hooks
- `tests/test_agy_evidence_commands.py` - TC-15, TC-23, TC-79, TC-107
- `tests/test_agy_live.py` - TC-3
**Verify:** `uv run pytest -q tests/test_agy_evidence_commands.py`
**Verifies:** Task 76, Task 77

**Acceptance:**
- [x] The evidence tests fail, not skip, while a record is missing
- [x] The script exits non-zero without `CK_AGY_LIVE=1`, and no live command is a Verify line
- [x] Records come from real output, apart from the interactive entries that a person confirms
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 3 (both edit tests/agy_evidence.py), Task 7 (1.4: needs its passing sandbox record), Task 8 (1.4: needs its passing long-run record)
**Complexity:** Medium
**Risk:** safety (the checks run a real agent with all permissions skipped)
**Notes:** The record shapes of `commands`, `roles` and `direct` are fixed in the header comment of `tests/agy_evidence.py` for Tasks 73 and 76. Run against the real agy with CK_AGY_LIVE=1, TC-3 shows that the stand-in validator disagrees with the real one on three fixtures (invalid-agent-unknown-tool, invalid-skill-no-name, invalid-skill-too-large: the real validator exits 0 with warnings), and the generated plugin does not exist yet. The stand-in or those fixtures (Task 1) need the fix; the test is left as written.

---

### Task 13: Test the evidence of the create and final Gemini runs
**Status:** Done
**Track:** test
**Requirements:** 14.1, 14.2, 14.3, 14.4, 14.5
**Description:** Implement TC-89, TC-90, TC-91 and TC-108, with the validators that Task 3 adds, over the committed `final` record, and for 14.3 also the `guard` record that design.md stores separately. TC-89: started through `ck run`, a realistic small spec as requirements.md defines it (at least 5 tasks, both tracks, a chain of 3, existing files changed as well as new ones, a full gate that ran tests), all tasks merged, full gate green after the last merge, only Gemini models, no human input, and version, models, duration and both quota figures before and after. TC-90: at least one task with a failed attempt and a later success, and one merge conflict resolved by an agent, each with a quoted log line. TC-91: a denied attempt to delete or weaken a test, with equal file hashes before and after. TC-108: the `create` record shows a completed `spec-create` with all four spec files, `ck lint` and `ck plan --json` at exit 0, and only Gemini models.
**Files:**
- `tests/test_agy_evidence_final.py` - TC-89, TC-90, TC-91, TC-108
**Verify:** `uv run pytest -q tests/test_agy_evidence_final.py`
**Verifies:** Task 78, Task 81

**Acceptance:**
- [x] The tests fail, not skip, while a record is missing
- [x] A record with a non-Gemini model or a gate that was green only before the last merge is rejected
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 3 (final and guard validators), Task 7 (Order of Work: needs its passing sandbox record), Task 8 (Order of Work: needs its passing long-run record)
**Complexity:** Low
**Risk:** safety (accepts the records of runs with all permissions skipped)

---

### Task 14: Property-test the model mapping
**Status:** Done
**Track:** test
**Requirements:** 5.2, 5.4, 5.7
**Description:** Property suite TC-31: P-8 (refuse or accept a configured value) and P-9 (changing one role changes only that role, and no Claude Code or OpenCode model). Seams: `load_mapping` and `check_mapping` in `claude_kiro.antigravity.models`. P-10 is in Task 28, with the seam it calls. Negatives for P-8 include the Claude and GPT names that the same account lists. Tests are named `test_tc31_p<k>_<slug>`.
**Files:**
- `tests/test_agy_models_properties.py` - P-8, P-9
**Verify:** `uv run pytest -q tests/test_agy_models_properties.py`
**Properties:** P-8, P-9
**Verifies:** Task 16

**Acceptance:**
- [x] The generators cover every surface form and every negative listed in the property's test-plan row
- [x] Settings are deterministic (`derandomize=True`, `database=None`, `deadline=None`) with the test plan's `max_examples` for the kind of seam
- [x] The tests call the decision seam, not a server; where the row says CLI or host, they call that boundary
- [x] The file declares a module-level `PROPERTIES` map from each P-id to its test names
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 1 (seam imports, offered model list), Task 7 (1.4: needs its passing sandbox record), Task 8 (1.4: needs its passing long-run record)
**Complexity:** Medium
**Risk:** normal

---

### Task 15: Query models, agents and plugins from agy
**Status:** Done
**Track:** impl
**Requirements:** 2.5, 2.8, 5.5
**Description:** Extend `antigravity/agy.py` with the remaining queries and plugin commands of design.md: `offered_models()` (parses the `slug<TAB>display name` lines of `agy models` into `OfferedModel`; family and effort come from the display name), the list of loaded skills and agents, and `plugin validate --json`, `plugin install`, `plugin uninstall` and `plugin list`. Return parsed data and the exit code; callers decide what a failure means. `agy` can exit 0 after a partial failure, so never turn exit 0 into "ok" here. All calls have a time limit and none uses model quota. Unit-test the parsers on text captured in EXPLORE.md.

Foundation task: its criteria are verified where its queries are used, at Task 34 (install) and Task 67 (offered models).
**Files:**
- `src/claude_kiro/antigravity/agy.py` - add `offered_models`, agent and skill lists, plugin commands
- `tests/test_antigravity_agy.py` - new: unit tests of the output parsers
**Verify:** `uv run pytest -q tests/test_antigravity_agy.py`
**Verified by:** None

**Acceptance:**
- [x] `Gemini Hydrogen (Low)` gives family `Gemini Hydrogen`, effort `low`, and its slug; non-Gemini rows are kept, so that callers can refuse them by name
- [x] A missing `agy`, a non-zero exit, a time-out and unreadable output are distinguishable errors
- [x] No query starts a model call

**Dependencies:** Task 7 (1.4: needs its passing sandbox record), Task 8 (1.4: needs its passing long-run record)
**Complexity:** Medium
**Risk:** normal

---

### Task 16: Map roles to Gemini models
**Status:** Done
**Track:** impl
**Requirements:** 5.1, 5.2, 5.4, 5.5, 5.6, 5.7, 8.3
**Description:** Write `antigravity/models.py`: the default role table and aliases from design.md (Configuration), `load_mapping(project_dir, overrides)` and the pure `check_mapping(mapping, offered)`.
* Read the `antigravity` key from `~/.config/claude-kiro/config.json` (respect `CK_CONFIG_HOME`), overridden key by key by `specs/ck.json`, then by `ROLE.KEY=VALUE` overrides. `RoleModel.source` says where each value came from.
* Role agents in `plugin/agents/` without an entry get Gemini Helium, high, so a new agent needs no change here.
* `check_mapping` returns a `ModelProblem` for every value that is not a Gemini model, every effort the model is not offered with, every model the account does not offer, and every alias with a non-Gemini target. `offered=None` (list not available) checks only what can be known without it.
* `max_agents` must be a whole number of 1 or more; the default is 4.

Do not read or write the `agents` section that Claude Code and OpenCode use.

Owns from the Harness Contract: the role, alias and `max_agents` settings and the seams `load_mapping` and `check_mapping`.
**Files:**
- `src/claude_kiro/antigravity/models.py` - new: defaults, `load_mapping`, `check_mapping`
**Verify:** `uv run pytest -q tests/test_agy_models_properties.py`
**Verified by:** Task 14

**Acceptance:**
- [x] With no configuration, the roles of 5.1 get the models named there and every other role has a documented default
- [x] A change to one role changes only that role, whether it is set globally or in the project (5.2)
- [x] A Claude or GPT model that the account offers is still refused, with the role and value (5.4)
- [x] A model that is not offered gives the role, the model and the list of offered Gemini models (5.5)
- [x] `ck agents --json` is the same with and without an `antigravity` section (5.7)

**Dependencies:** Task 14 (its tests are the oracle), Task 15 (uses its OfferedModel and offered_models)
**Complexity:** Medium
**Risk:** normal

---

### Task 17: Make the workflow runner stoppable and close ck's stdin
**Status:** Done
**Track:** impl
**Requirements:** 8.8, 12.1, 12.2, NFR-1
**Description:** Three additions to `opencode/src/runner.mjs` (design.md, Existing Components). The same file serves OpenCode, so its current messages and behavior must not change.
* `ck()`: write `options.stdin` to the child when given, and always close the child's stdin. Today the option is ignored and the pipe stays open, so `park` and `arbiter` commands can wait for the four-hour timeout.
* `{t:"stop"}` from the parent: start no new `ck` command, wait for the running ones, answer `{t:"stopped"}`, and exit. A landing that is in progress finishes or rolls back.
* With `CK_RUNNER_EXIT_ON_DISCONNECT=1`: when the IPC channel closes, stop the running `ck` children and exit. Without the variable nothing changes.

Document both new messages in the header comment.

Foundation task: its criteria are verified in hosted runs, 8.8 at Task 50 and 12.1 and 12.2 at Task 71.
**Files:**
- `opencode/src/runner.mjs` - stdin for `ck()`, `stop`/`stopped`, exit on disconnect
- `opencode/test/runner-control.test.ts` - new: tests of the three additions with real Node processes
**Verify:** `cd opencode && npm ci --prefer-offline && npm run sync-vendor && npm run vendor:check && npm test`
**Verified by:** Task 82

**Acceptance:**
- [x] A `ck` command that reads stdin gets `options.stdin`, or end of file at once when there is none
- [x] After `stop` no `ck` command starts, and `stopped` is sent only when the running ones have ended
- [x] With the variable set, closing the channel during a `ck` step leaves no child process; without it, behavior is as before
- [x] The existing OpenCode suite passes with no changed assertion (NFR-1)

**Dependencies:** Task 7 (1.4: needs its passing sandbox record), Task 8 (1.4: needs its passing long-run record), Task 82 (its updated suite is the oracle)
**Complexity:** Medium
**Risk:** safety (stops or kills ck commands that may be landing a branch)

---

### Task 18: Tag every workflow agent call with its role
**Status:** Done
**Track:** impl
**Requirements:** 4.1, 5.1, 5.2, 5.6, 8.1, NFR-1
**Description:** In `plugin/workflows/spec-implement.js`, when `args.agentRoles === true`, let `roleOpts` and `RISKY_REVIEW` also set `opts.agentRole`, and let `escalated()` keep it. Today `escalated()` deletes `role`, so a host cannot tell which role an escalated call belongs to. `role` itself is still dropped there, because the OpenCode alias map depends on that. Validate the argument like the other boolean arguments, and document it in the header's argument list. Without the argument every call must be exactly as before.

In `plugin/workflows/spec-create.js`, accept the same argument: the arbiter calls also set `role: 'arbiter'` or `'arbiter_risky'` by their tier, and `thinCk` sets `role: 'runner'`. Today they carry only an agent type, so a host would give them the wrong model (5.1, 5.2).

Copy both files unchanged to `.claude/workflows/` and update their hashes in `.claude/ck-manifest.json` (`ck vendor` does both). Those files match a protected path, so an unattended landing refuses this branch until I approve it (`ck worktree approve`) or `land.allow_paths` lists them. Report that; do not work around it.

Foundation task: the role of each call is verified in hosted runs, at Task 50 (4.1, 8.1) and Task 67 (5.1, 5.2, 5.6).
**Files:**
- `plugin/workflows/spec-implement.js` - `agentRoles` argument and `agentRole` option
- `plugin/workflows/spec-create.js` - `agentRoles` argument; `role` on arbiter and runner calls
- `.claude/workflows/spec-implement.js` - vendored copy, byte-identical
- `.claude/workflows/spec-create.js` - vendored copy, byte-identical
- `.claude/ck-manifest.json` - hashes of the vendored copies
- `tests/js/agent_roles.test.mjs` - new: calls of both workflows with and without the argument
**Verify:** `uv run pytest -q tests/test_workflow_scripts.py tests/test_plugin.py tests/test_plugin_modes.py`
**Verified by:** None

**Acceptance:**
- [x] With `agentRoles: true`, base, risky and escalated calls all carry `agentRole`; an escalated call still has no `role`
- [x] With it, the arbiter calls of `spec-create.js` carry `role` `arbiter` or `arbiter_risky` by tier, and its `ck` steps carry `role` `runner`; without it, they have no `role` key
- [x] Without it, no call has an `agentRole` key, and the existing JS suites pass unchanged (NFR-1)
- [x] The vendored copies equal the plugin source

**Dependencies:** Task 7 (1.4: needs its passing sandbox record), Task 8 (1.4: needs its passing long-run record)
**Complexity:** Low
**Risk:** normal

---

### Task 19: Test that landing refuses Antigravity configuration
**Status:** Done
**Track:** test
**Requirements:** 8.9
**Description:** Implement TC-56 and P-18 (part of property suite TC-57). TC-56: `ck worktree land` on real task branches that change `.agents/hooks.json`, `.agents/agents/x.md` or `sub/.agents/hooks.json` names the file and does not move the target ref; a red gate is refused as before. P-18 runs the protected-path check that `claude_kiro.worktrees` and `claude_kiro.protect` share, over files added, changed, deleted and renamed in and out, nested and with non-ASCII names, plus the near-misses in the row. It also checks design.md's `.gemini/**` and `.antigravity-plugin/**`, and that both `PROTECTED_PATHS` lists are equal. Property tests are named `test_tc57_p18_<slug>`.
**Files:**
- `tests/test_agy_landing.py` - TC-56
- `tests/test_agy_landing_properties.py` - P-18
**Verify:** `uv run pytest -q tests/test_agy_landing.py tests/test_agy_landing_properties.py`
**Properties:** P-18
**Verifies:** Task 20

**Acceptance:**
- [x] TC-56 uses real branches and the real landing, and checks the target ref
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] The generators cover every surface form and every negative listed in the property's test-plan row
- [x] Settings are deterministic (`derandomize=True`, `database=None`, `deadline=None`) with the test plan's `max_examples` for the kind of seam
- [x] The tests call the decision seam, not a server; where the row says CLI or host, they call that boundary
- [x] The file declares a module-level `PROPERTIES` map from each P-id to its test names
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 1 (product names, temp repositories), Task 7 (1.4: needs its passing sandbox record), Task 8 (1.4: needs its passing long-run record)
**Complexity:** Medium
**Risk:** safety (a landed hook file runs commands in every later session)

---

### Task 20: Refuse Antigravity configuration at landing
**Status:** Done
**Track:** impl
**Requirements:** 8.9
**Description:** Add `.agents/**`, `**/.agents/**`, `.gemini/**`, `**/.gemini/**` and `.antigravity-plugin/**` to both `PROTECTED_PATHS` tuples: `src/claude_kiro/worktrees.py` and `src/claude_kiro/protect.py`. They must stay equal. This applies to landings from every harness. `land.allow_paths` keeps working for a spec that edits these files on purpose. Change no other landing rule.

Owns from the Harness Contract: the extended protected paths.
**Files:**
- `src/claude_kiro/worktrees.py` - extend `PROTECTED_PATHS`
- `src/claude_kiro/protect.py` - extend `PROTECTED_PATHS`
**Verify:** `uv run pytest -q tests/test_agy_landing.py tests/test_agy_landing_properties.py`
**Verified by:** Task 19

**Acceptance:**
- [x] A branch that adds, changes, deletes or renames a file under `.agents/`, at the root or nested, is refused by name, and the target ref does not move
- [x] Near-misses such as `docs/agents/hooks.json` and `.agents.md` are not refused by this rule
- [x] Both tuples are equal; a red gate is refused as before

**Dependencies:** Task 19 (its tests are the oracle)
**Complexity:** Low
**Risk:** safety (stops a branch from planting files that run commands in a later session)

---

### Task 21: Property-test the always-denied list
**Status:** Done
**Track:** test
**Requirements:** 10.2, 10.3, 10.4, 10.5
**Description:** Property suite TC-76: P-24 (every form of a listed git command), P-25 (surrounding commands never allow it), P-26 (credential paths in every written form), P-27 (look-alikes) and P-28 (`ck` commands). Seam: `decide_denied(DeniedFacts)` in `claude_kiro.antigravity.denylist`. P-29 is in Task 38, because the hook entry applies the mode. Take the credential paths from `CREDENTIAL_PATHS` in `claude_kiro.cli.run`. A literal git message that names a credential file is in P-27 (not denied); one with `$(` or a backtick is in P-26 (denied), as 10.3 says. Tests are named `test_tc76_p<k>_<slug>`.
**Files:**
- `tests/test_agy_denylist_properties.py` - P-24 to P-28
**Verify:** `uv run pytest -q tests/test_agy_denylist_properties.py`
**Properties:** P-24, P-25, P-26, P-27, P-28
**Verifies:** Task 22

**Acceptance:**
- [x] The generators cover every surface form and every negative listed in the property's test-plan row
- [x] Settings are deterministic (`derandomize=True`, `database=None`, `deadline=None`) with the test plan's `max_examples` for the kind of seam
- [x] The tests call the decision seam, not a server; where the row says CLI or host, they call that boundary
- [x] The file declares a module-level `PROPERTIES` map from each P-id to its test names
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 1 (seam imports), Task 7 (1.4: needs its passing sandbox record), Task 8 (1.4: needs its passing long-run record)
**Complexity:** High
**Risk:** safety (stops pushes, hard resets, deletions and credential reads)

---

### Task 22: Decide the always-denied list
**Status:** Done
**Track:** impl
**Requirements:** 10.2, 10.3, 10.4, 10.5
**Description:** Write `antigravity/denylist.py` with `DeniedFacts`, `Denial` and the pure `decide_denied(call)`. Follow the rules under "`decide_denied` rules" in design.md exactly. Reuse `_scan` and `_strip_prefix` from `hooks/_shared/guard_policy.py` to split shell text, and `CREDENTIAL_PATHS` from `cli/run.py`. Write a separate parser for git's global options: the guard's `_git_split` stays as it is.

The function reads no file, environment or clock: the caller resolves paths and passes `cwd` and `home`. It does not know whether a run is unattended; the hook entry decides when to call it. Reasons name the rule and what to do instead, in the we/you/me framing.

Owns from the Harness Contract: the seam `decide_denied`. That the list applies only to unattended runs (P-29) belongs to Task 43.
**Files:**
- `src/claude_kiro/antigravity/denylist.py` - new: `DeniedFacts`, `Denial`, `decide_denied`
**Verify:** `uv run pytest -q tests/test_agy_denylist_properties.py`
**Verified by:** Task 21

**Acceptance:**
- [x] `push`, `reset --hard`, `clean` and forced `worktree remove` are denied with any global option, directory, wrapper or chain around them (10.2)
- [x] Credential files are denied in file tools, by given and by resolved path, and as any word or redirect target in shell text (10.3)
- [x] A literal `git commit`, `tag`, `merge` or `notes` message that names a credential file is not denied; a message with `$(` or a backtick, and a message file (`-F`), are checked (10.3)
- [x] `git stash push`, a commit message that contains "git push", and `.envrc` are not denied (10.4)
- [x] No `ck` command is denied, also with a spec or branch named `push` or `clean` (10.5)

**Dependencies:** Task 21 (its tests are the oracle)
**Complexity:** High
**Risk:** safety (the only stop for pushes, hard resets and credential reads in runs with permissions skipped)

---

### Task 23: Property-test payload translation and hook answers
**Status:** Done
**Track:** test
**Requirements:** 3.6, 6.1, 6.3, 6.4, 6.5, 6.7, 6.8, 6.10, 8.10
**Description:** Property suite TC-43: P-11 (same decision as Claude Code), P-12 (never a question for a subagent or in an unattended run), P-13 (failure answer depends only on the mode), P-14 (unknown file-changing forms are failures, also a known tool with an argument name outside its accepted set; the named harmless metadata stays recognized) and P-15 (hooks never approve). Seams: `to_claude`, `classify_tool` and `pre_tool_answer` in `claude_kiro.antigravity.payload`; `failure_answer` and `accept_answer` in `claude_kiro.antigravity.hook_launcher`. P-11 sends the translated input to the existing `pre_tool_guard` entry and compares with the equivalent Claude Code input in the same real git repository, at 40 examples. P-11, P-12, P-14 and P-15 call only `payload` and existing code, and P-13 only `hook_launcher`, because two tasks implement them independently. Tests are named `test_tc43_p<k>_<slug>`.
**Files:**
- `tests/test_agy_guard_properties.py` - P-11 to P-15
**Verify:** `uv run pytest -q tests/test_agy_guard_properties.py`
**Properties:** P-11, P-12, P-13, P-14, P-15
**Verifies:** Task 24, Task 26

**Acceptance:**
- [x] The generators cover every surface form and every negative listed in the property's test-plan row
- [x] Settings are deterministic (`derandomize=True`, `database=None`, `deadline=None`) with the test plan's `max_examples` for the kind of seam
- [x] The tests call the decision seam, not a server; where the row says CLI or host, they call that boundary
- [x] The file declares a module-level `PROPERTIES` map from each P-id to its test names
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 1 (seam imports), Task 9 (`docs` payload forms), Task 79 (captured payloads, tools.json)
**Complexity:** High
**Risk:** safety (decides whether an agent may delete or weaken tests)

---

### Task 24: Translate Antigravity hook payloads and answers
**Status:** Done
**Track:** impl
**Requirements:** 3.6, 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.10, 7.2, 7.3, 7.5, 8.10
**Description:** Write `antigravity/payload.py` with the pure seams of design.md:
* `classify_tool(name, args)`: known, harmless, or unrecognized file-changing call. A known file or shell tool without its expected arguments is unrecognized; so is one with an argument name outside its fixed accepted set (change fields plus harmless metadata listed by name, taken from the captured payloads; `BypassSandbox` is accepted for `run_command`); so is an unknown tool whose name or arguments show that it writes files. Other unknown tools pass.
* `to_claude(payload, role, file_text)`: Claude Code hook input (`tool_name`, `tool_input`, `cwd`, `session_id`, `agent_id`, `agent_type`). `session_id` is `rootConversationId`; `agent_id` is set when `conversationId` differs from it, and also when there is no root ID. An append becomes a full write with the current text.
* `pre_tool_answer(guard_output, unattended)`: `{}`, `deny` with a reason, or `force_ask`. Never an approval, and never a question when unattended.
* `post_tool_answer(hook_output, original)`: `{}`, or `overwriteResult` with the original result first.
* `stop_notice(unverified, announced, invocation_num)`: what to announce now, and what to remember.

The payload shapes are in EXPLORE.md Q2 and `explore/agy-hook.py`; that script is evidence, not code to copy as it is.

Owns from the Harness Contract: the hook payload and answer forms, and the seams `classify_tool`, `to_claude` and `pre_tool_answer`.
**Files:**
- `src/claude_kiro/antigravity/payload.py` - new: payload and answer translation
**Verify:** `uv run pytest -q tests/test_agy_guard_properties.py -k "p11 or p12 or p14 or p15"`
**Verified by:** Task 9, Task 23

**Acceptance:**
- [x] Edit, write, append and shell payloads give the equivalent Claude Code input (6.1)
- [x] A subagent, or a payload without a root ID, is never answered with a question (6.3)
- [x] A file-changing call with missing, changed or extra fields is unrecognized, never allowed (6.10)
- [x] A `run_command` call with `BypassSandbox: true` is recognized and judged by its command, also when unattended (3.6, 6.1)
- [x] No input gives an approving answer, also for `BypassSandbox: true` and `run_workflow` (3.6, 8.10)
- [x] `stop_notice` names the unverified tasks once per turn and never blocks the turn's end (7.5)

**Dependencies:** Task 9 (its tests are the oracle), Task 23 (its tests are the oracle), Task 79 (captured argument names)
**Complexity:** High
**Risk:** safety (a wrong translation silently turns off the guard against deleted tests)

---

### Task 25: Expose guard and Done-check entry points that report failures
**Status:** Done
**Track:** impl
**Requirements:** 6.1, 6.7, 6.8, 7.1, 7.4, 7.5
**Description:** Three small changes to existing hooks:
* `hooks/pre_tool_guard.py`: a public `evaluate(input_data)`, which is today's `_hook` and raises on an internal error. `hook()` keeps catching everything, so Claude Code behaves as before. Also clear the git deadline on every way out of `evaluate`.
* `hooks/done_verify.py`: `record_unfinished(input_data)` records the newly Done tasks of that call as `"timeout"` and the file as seen, without running a gate. Share the code that finds newly Done tasks with `_gate_hook` instead of repeating it.
* `hooks/stop_verify.py`: in the branch for a checkout other than the project directory, list claims that are `"fail"` or `"timeout"`; today it lists only `"fail"`. Tasks there without a claim stay unreported, as today. Word a `"timeout"` as "gate did not finish", not as "not gated yet". The session's own checkout already lists every claim that is not `"pass"`.

Foundation task: its criteria are verified through the installed hooks at Task 43.
**Files:**
- `src/claude_kiro/hooks/pre_tool_guard.py` - public `evaluate`
- `src/claude_kiro/hooks/done_verify.py` - `record_unfinished`
- `src/claude_kiro/hooks/stop_verify.py` - list timed-out gates in task worktrees
- `tests/test_hook_public_entry.py` - new: unit tests of the three changes
**Verify:** `uv run pytest -q tests/test_hook_public_entry.py tests/test_guard.py tests/test_guard_callers.py tests/test_guard_postcheck.py`
**Verified by:** None

**Acceptance:**
- [x] `evaluate` raises where `hook` passes the call; for all other input both give the same answer
- [x] After `record_unfinished`, the Stop check names the task, and the next shell command does not start its gate again (7.1, 7.4)
- [x] A timed-out claim in a linked task worktree is named when the Stop check runs from the main checkout; a task there without a claim is not (7.5)
- [x] The existing guard tests pass unchanged (NFR-1)

**Dependencies:** Task 7 (1.4: needs its passing sandbox record), Task 8 (1.4: needs its passing long-run record)
**Complexity:** Low
**Risk:** safety (changes the hooks that stop test deletion)

---

### Task 26: Write the standalone hook launcher
**Status:** Done
**Track:** impl
**Requirements:** 6.7, 6.8, 6.9, 7.6, NFR-4
**Description:** Write `antigravity/hook_launcher.py`: standard library only, Python 3.8 syntax, no `claude_kiro` import, because Antigravity runs a copy of it with its own Python. It finds `bin/ck` in the plugin (respect `CK_BIN`), starts `ck antigravity hook <event>` in its own process group, passes stdin on, and prints exactly one JSON object.
* Pure seams: `deadline_for(event)`, `accept_answer(event, exit_code, stdout)` and `failure_answer(event, unattended, cause)`. Only exit code 0 with one object of the expected form is accepted.
* A crash, unreadable input, a missing `ck`, bad output and the deadline all end in `failure_answer`. Before a tool: `{}` in an interactive session, `deny` with "ck's guard could not run" and the cause when unattended. For the other events always `{}` (7.6).
* `CK_AGY_HOOK_TIMEOUT_S` sets the hook timeout that `deadline_for`'s caller believes it has, so that tests of hanging hooks take seconds. It can only shorten the configured timeout; a longer or unreadable value is ignored.
* At the deadline kill the whole process group, then answer.
* Answer calls that are harmless by name without starting `ck`, unless the run is unattended and the tool reads files. Skip `PostInvocation` for subagents.

Unattended means the same as `is_headless` in `src/claude_kiro/handoff.py`; repeat that small rule here and keep a test that both agree.

Owns from the Harness Contract: `CK_AGY_HOOK_TIMEOUT_S`, the seams `failure_answer` and `accept_answer`, and an answer when `ck` cannot be found.
**Files:**
- `src/claude_kiro/antigravity/hook_launcher.py` - new: deadline, failure answer, fast path
- `tests/test_antigravity_launcher.py` - new: unit tests, with the `is_headless` agreement
**Verify:** `uv run pytest -q tests/test_antigravity_launcher.py` `uv run pytest -q tests/test_agy_guard_properties.py -k "p13"`
**Verified by:** Task 23

**Acceptance:**
- [x] Each failure passes in an interactive session and denies in an unattended run, for main agent and subagents alike (6.7, 6.8)
- [x] A hanging child is killed with its whole group, and the answer is printed 10 s or more before the hook timeout in `__init__.py` (6.9, NFR-4)
- [x] A failed Done or Stop check never changes the tool result (7.6)
- [x] The file runs under `python3 -I` with nothing else on the path

**Dependencies:** Task 23 (its tests are the oracle)
**Complexity:** High
**Risk:** safety (decides whether an unattended call runs when the guard is broken)

---

### Task 27: Adapt skill, agent and resource text
**Status:** Done
**Track:** impl
**Requirements:** 2.3, 2.4, 3.1, 3.2, 3.3, 3.4, 3.5, 3.7, 8.6, 8.10
**Description:** Write `antigravity/rewrite.py` (design.md, Generated plugin, Text):
* `ADAPTATIONS`: block replacements for the passages that describe Claude Code mechanics: launching the Workflow tool, `ExitWorktree`, `/model`, the inline script for a single task, Phase 3 of `spawn-worktree` (its inline `parallel()` script and Agent calls), and the mode without the Workflow tool. Each entry names its file, start text and end text, and must match exactly once; otherwise it is a `Problem`.
* `VOCABULARY`: names, such as `AskUserQuestion` to `ask_question`, `/spec:<x>` to `/spec-<x>`, `spec:<role>` to `ck-<role>`, and the plugin path variable to the install path.
* `$ARGUMENTS` becomes `<arguments>`, with the rule at the top of each skill that uses it: everything typed after the command name, unchanged, and empty when nothing was typed.
* `leftovers(text)`: the Claude Code-only tokens that remain.

The launch passages become `ck antigravity prepare <workflow> --args -` followed by `run_workflow` with the `scriptPath` and `args` it prints, then reporting the result file (merged, failed, blocked, target gate). Write each launch as a launch block of design.md (Launch blocks), with its full argument template: `whole-spec` and `single-task` in implement, `task-batch` in spawn-worktree, `create` and `apply-cuts` in create, `review` in review. In `implement`, a task number uses `role-call` for that one task, and a spec without one uses `spec-implement`. In `spawn-worktree`, `role-call` gets one group per task that starts now; keep the approval question, the three merge choices and the merge steps. The arguments of `role-call` are `RoleCallArgs` in design.md (Data Models). Change no path or format of spec files. Never edit `plugin/` to make a rewrite easier.

Foundation task: its criteria are verified in the generated plugin at Task 31 and Task 34, and in whole commands at Task 53.
**Files:**
- `src/claude_kiro/antigravity/rewrite.py` - new: `ADAPTATIONS`, `VOCABULARY`, argument rule, `leftovers`
- `tests/test_antigravity_rewrite.py` - new: unit tests on the current plugin text and on changed copies
**Verify:** `uv run pytest -q tests/test_antigravity_rewrite.py`
**Verified by:** None

**Acceptance:**
- [x] Every current skill, agent and resource is rewritten with no leftover token (2.3)
- [x] An adaptation that matches zero or two times is reported with its file, not skipped (2.4)
- [x] All question passages name `ask_question` and keep the options and the recommendation (3.3)
- [x] `implement` separates one task from a whole spec (3.5)
- [x] Plain words such as "agent", "read" and "workflow" are unchanged
- [x] `spawn-worktree` launches its tasks through one `task-batch` block, and still asks for approval and offers the merge choices (3.7)
- [x] Every launch is a marked block, and its JSON template parses once the placeholders are filled

**Dependencies:** Task 7 (1.4: needs its passing sandbox record), Task 8 (1.4: needs its passing long-run record)
**Implementation notes:** `Problem` is defined in `rewrite.py` (design.md Data Models gives no module); `rewrite_tree` reports adaptation and leftover problems together. The `without-workflow-tool.md` resource is replaced by a stub, and `allowed-tools` is dropped from skill frontmatter.
**Complexity:** High
**Risk:** normal

---

### Task 28: Property-test the decisions for each hosted call
**Status:** Done
**Track:** test
**Requirements:** 4.5, 5.2, 5.3, 5.6, 8.4, 8.5, 12.1, 12.3
**Description:** The properties of `claude_kiro.antigravity.host_core` that need no running host: P-10 of suite TC-31 (escalation reaches only Gemini models) against `resolve_call`; P-16 of suite TC-57 (a value passes if and only if it is non-empty and matches the schema) against `check_result`, with the schemas that the two real workflows pass to `agent()`; P-30 of suite TC-83 (a quota stop if and only if Antigravity says a limit is reached; a time if and only if one is stated) against `classify_failure`, with the error text crossed with the usage report as the test plan's row lists, and the expected kind and time of each combination. Also implement TC-112 as plain cases: which mapping key `resolve_call` uses for the auditor, the risky tiers, the arbiter and the runner. Build the mapping for P-10 directly in the shape that the host receives, without `claude_kiro.antigravity.models`, which another task writes. Record the schemas by running the real workflow scripts with the existing JS test loader. Tests are named `test_tc31_p10_<slug>`, `test_tc57_p16_<slug>`, `test_tc83_p30_<slug>` and `test_tc112_<slug>`.
**Files:**
- `tests/test_agy_call_properties.py` - P-10, P-16, P-30, TC-112
**Verify:** `uv run pytest -q tests/test_agy_call_properties.py`
**Properties:** P-10, P-16, P-30
**Verifies:** Task 29

**Acceptance:**
- [x] Schemas are recorded from real workflow calls, not copied by hand
- [x] The generators cover every surface form and every negative listed in the property's test-plan row
- [x] Settings are deterministic (`derandomize=True`, `database=None`, `deadline=None`) with the test plan's `max_examples` for the kind of seam
- [x] The tests call the decision seam, not a server; where the row says CLI or host, they call that boundary
- [x] The file declares a module-level `PROPERTIES` map from each P-id to its test names
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 1 (seam imports), Task 9 (quota messages)
**Complexity:** Medium
**Risk:** normal

---

**Notes for Task 29:** the tests feed `resolve_call` dict `opts` (camelCase keys), a `mapping` dict `{"roles": {role: {"model": family, "effort": e}}, "aliases": {...}, "max_agents": n}`, and `agents` as a list of `ck-<name>`; `CallPlan.model` starts with the family; `classify_failure` takes the `agy usage --json` dict (`windows[].gemini/remainingFraction/resetsAt`) or None, and `resets_at` is an ISO 8601 string with a zone.

---

### Task 29: Decide agent, model and result for each hosted call
**Status:** Done
**Track:** impl
**Requirements:** 4.1, 4.5, 5.2, 5.3, 5.6, 8.4, 8.5, 12.1, 12.3
**Description:** Start `antigravity/host_core.py` with its pure decisions: standard library only, Python 3.8 syntax, no `claude_kiro` import.
* `resolve_call(opts, mapping, agents) -> CallPlan`: agent from `agentType`, else `agentRole`, else `role`; calls with none of these, or with `orchestrator`, use `self`. The model is the role's mapping when the call has `role`; when `agentType` names another role's agent than `role` does, the mapping key is the `agentType`'s role (the audit call passes `ck-auditor` with role `reviewer`, and gets `auditor`), while `reviewer_risky` and `arbiter_risky` keep their own keys. Without `role`, a Claude model name goes through `aliases`; with neither, the `planning` role. An effort from Claude settings that the model is not offered with drops to the highest offered one. Accept both agent name forms (`spec:<name>` and `ck-<name>`). Raise `AgentMissing` with the role when its agent is not installed. Only the arbiter gets the prompt prefix `[ck-role: ck-arbiter]`.
* `check_result(value, schema)`: a reason when the result is empty or does not match. Support the JSON Schema keywords that the two real workflows use.
* `classify_failure(error_text, usage) -> Failure`: quota only when Antigravity says that a limit is reached, in its refusal text or as a used-up Gemini window in `usage` (a Claude or GPT window does not count); not when an agent's text talks about quotas. `resets_at` comes from the text, else from the used-up window (the latest of several), else `None` (design.md, Quota stop).

Owns from the Harness Contract: the seams `resolve_call`, `check_result` and `classify_failure`.
**Files:**
- `src/claude_kiro/antigravity/host_core.py` - new: `CallPlan`, `Failure`, `resolve_call`, `check_result`, `classify_failure`
**Verify:** `uv run pytest -q tests/test_agy_call_properties.py`
**Verified by:** Task 9, Task 28

**Acceptance:**
- [x] No call for a role with a missing agent falls back to `self` or another role (4.5)
- [x] Every model passed on is a Gemini display name with its effort, also after escalation (5.3, 5.6)
- [x] An empty or non-matching result is never passed on (8.4, 8.5)
- [x] A test named `test_quota_limit_reached`, or an HTTP 500, is not a quota stop while `usage` is absent or shows quota left (12.1)
- [x] Changing `auditor` changes the audit call's model, and changing `reviewer` does not (5.2)

**Dependencies:** Task 9 (its tests are the oracle), Task 28 (its tests are the oracle)
**Complexity:** High
**Risk:** normal

---

### Task 30: Property-test plugin rendering
**Status:** Done
**Track:** test
**Requirements:** 2.1, 2.2, 2.3, 2.4, 2.7, 4.2, 4.3, NFR-2
**Description:** Part of property suite TC-13: P-1 (exactly the source's items), P-2 for generated files (no Claude Code-only token), P-3 (every inexpressible item is named), P-6 (identical bytes) and P-7 (same edit and shell grants), against `render_plugin`, `find_problems` and `agent_tools` in `claude_kiro.antigravity.generate`. Sources are temporary copies with generated items. The size limit applies to the rewritten `SKILL.md` in bytes, so build the text to land at limit -1, limit and limit +1 after rewriting. `$ARGUMENTS` counts as a leftover, because design.md rewrites it. The other half of P-2, the prompts of a hosted run, is in Task 48. Tests are named `test_tc13_p<k>_<slug>`.
**Files:**
- `tests/test_agy_plugin_properties.py` - P-1, P-2, P-3, P-6, P-7
**Verify:** `uv run pytest -q tests/test_agy_plugin_properties.py`
**Properties:** P-1, P-2, P-3, P-6, P-7
**Verifies:** Task 31

**Acceptance:**
- [x] P-3 checks that all bad items are listed, not only the first
- [x] The generators cover every surface form and every negative listed in the property's test-plan row
- [x] Settings are deterministic (`derandomize=True`, `database=None`, `deadline=None`) with the test plan's `max_examples` for the kind of seam
- [x] The tests call the decision seam, not a server; where the row says CLI or host, they call that boundary
- [x] The file declares a module-level `PROPERTIES` map from each P-id to its test names
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 1 (seam imports, source_copy), Task 7 (1.4: needs its passing sandbox record), Task 8 (1.4: needs its passing long-run record)
**Complexity:** High
**Risk:** safety (checks the hooks and tool limits that contain an agent)

---

### Task 31: Generate the Antigravity plugin from plugin/
**Status:** Done
**Track:** impl
**Requirements:** 2.1, 2.2, 2.3, 2.4, 2.7, 3.6, 4.1, 4.2, 4.3, 8.1, 10.1, NFR-2, NFR-6
**Description:** Write `antigravity/generate.py`: `render_plugin(source, runner, install_root) -> dict[str, bytes]` with the tree of design.md (Generated plugin), in memory and sorted. Seams: `agent_tools(meta)` and `find_problems(files)`.
* Take the lists from the directories, never from `SKILLS` or `AGENT_ROLES` in `src/claude_kiro/plugin.py`.
* Tools come from the table in design.md; any other tool stops generation. An agent without a `tools` line gets the full set. A role with `Grep` or `Glob` and no `Bash` gets the extra sentence about opening files by name. Quote frontmatter values that need it: that is why Antigravity's importer drops two skills (Q1).
* `hooks.json` has the three events, matchers and timeouts of design.md, with `./` paths. `HOOK_MAP` lists `post-file-ops` as omitted on purpose; a hook in neither list is a problem. `hooks/ck-hook.sh` prints the failure answer itself when `python3` is missing or fails.
* `workflows/*.js`, `scripts/runner.mjs` and `bin/ck` are byte-identical copies. `scripts/ck_workflow.py` is the text of `host_core.py` plus the entry line.
* `ck-manifest.json` follows InstalledManifest, with no time or temporary path in any file.
* `GenerationError` lists every problem: size limits (46,080 bytes for a skill, 1,024 characters for a description, 64 for a name), unmapped tools or hooks, failed adaptations, and leftovers.

In `pyproject.toml`, ship `opencode/src/runner.mjs` in the wheel as `claude_kiro/_runner/runner.mjs`, and in the sdist. Find it there, or in the repository in a source checkout. `tests/test_antigravity_packaging.py` checks the wheel and sdist include entries in `pyproject.toml` and both lookups; build a real wheel there if that works offline.

Owns from the Harness Contract: the generated plugin (`hooks.json` form, stable agent names, unchanged workflow files) and the seam `render_plugin`.
**Files:**
- `src/claude_kiro/antigravity/generate.py` - new: `render_plugin`, `agent_tools`, `find_problems`, `HOOK_MAP`, hook files
- `pyproject.toml` - package the workflow runner
- `tests/test_antigravity_packaging.py` - new: wheel and sdist contents, and the runner lookup in both layouts
**Verify:** `uv run pytest -q tests/test_agy_plugin_properties.py tests/test_antigravity_packaging.py`
**Verified by:** Task 30

**Acceptance:**
- [x] A skill, agent or workflow added to or removed from `plugin/` appears or disappears with no change to the generator (2.2, NFR-2)
- [x] A role has an editing tool or a shell only if the plugin source grants it (4.2, 4.3)
- [x] All problems are listed in one error, each with item and reason (2.4)
- [x] Two renders of the same source are byte-identical (2.7)
- [x] The plugin has no allow rule or sandbox setting (3.6)
- [x] A built wheel contains `claude_kiro/_runner/runner.mjs`, a test fails when its include entry is missing or wrong, and click is still the only dependency (NFR-6)

**Dependencies:** Task 26 (copies hook_launcher.py into the plugin), Task 27 (calls the text rewrite), Task 29 (copies host_core.py as the host script), Task 30 (its tests are the oracle)
**Complexity:** High
**Risk:** safety (writes the hooks and tool limits that contain an agent; a wrong hook file turns the guard off silently)

---

### Task 32: Test plugin generation and install through the CLI
**Status:** Done
**Track:** test
**Requirements:** 2.1, 2.2, 2.4, 2.5, 2.6, 2.7, 2.8, 3.3, 4.2, 4.3, NFR-2, NFR-6
**Description:** Implement TC-6 to TC-12, TC-16, TC-22, TC-97 and TC-101 with real `ck antigravity install` runs in a throwaway `HOME`. Read the expected names from `plugin/skills/*` and `plugin/agents/*.md`; installed names are `spec-<name>` and `ck-<name>`. Cover: everything listed (TC-6); items added to and removed from a source copy, with no change under `src/` (TC-7); a rewritten skill over 46,080 bytes and an unmapped tool, each named with no install call made (TC-8); a stand-in that exits 0 but reports a validator error or drops items (TC-9); failure in generation, in `plugin install` and in validation over a working install, which stays byte-identical (TC-10); a repeated install (TC-11); no `agy`, exit 2, nothing written (TC-12); `ask_question` wherever the source uses `AskUserQuestion` (TC-16); tool limits of reviewer, auditor and runner (TC-22); no second hand-kept copy in `git ls-files`, and a completeness check that fails when one generated item is removed (TC-97); click as the only runtime dependency (TC-101, a regression guard that passes today).
**Files:**
- `tests/test_agy_plugin.py` - TC-6 to TC-12, TC-16, TC-22, TC-97, TC-101
**Verify:** `uv run pytest -q tests/test_agy_plugin.py`
**Verifies:** Task 34

**Acceptance:**
- [x] No test contains a hard-coded list of skills, agents or workflows
- [x] Every failure case checks the exit code, the named item and the bytes of the installed tree
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 1 (stand-in agy, AgyEnv), Task 7 (1.4: needs its passing sandbox record), Task 8 (1.4: needs its passing long-run record)
**Complexity:** High
**Risk:** safety (a failed install can delete the working plugin and with it the guard)

---

### Task 33: Property-test install comparison and rollback
**Status:** Done
**Track:** test
**Requirements:** 2.5, 2.6
**Description:** Rest of property suite TC-13: P-4 (every item that `agy` fails to load is named, whatever exit code it gave) against `compare_install` and the CLI, and P-5 (an install that fails at any step leaves the tree unchanged) through `ck antigravity install`. P-5 crosses the step (generate, write, `plugin install`, validate, list) with exit 1, a crash, and exit 0 with bad output. The seam arguments have the shapes of design.md, Data Models (InstalledManifest, `PluginListEntry`, `ValidatorReport`); the write step is broken through the staging directory of design.md, Error Handling 2.6, not through a long skill name, which design.md, Generation, Names makes a generate failure. Tests are named `test_tc13_p4_<slug>` and `test_tc13_p5_<slug>`.
**Files:**
- `tests/test_agy_install_properties.py` - P-4, P-5
**Verify:** `uv run pytest -q tests/test_agy_install_properties.py`
**Properties:** P-4, P-5
**Verifies:** Task 34

**Acceptance:**
- [x] The generators cover every surface form and every negative listed in the property's test-plan row
- [x] Settings are deterministic (`derandomize=True`, `database=None`, `deadline=None`) with the test plan's `max_examples` for the kind of seam
- [x] The tests call the decision seam, not a server; where the row says CLI or host, they call that boundary
- [x] The file declares a module-level `PROPERTIES` map from each P-id to its test names
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 1 (stand-in agy, AgyEnv), Task 7 (1.4: needs its passing sandbox record), Task 8 (1.4: needs its passing long-run record)
**Complexity:** Medium
**Risk:** safety (a failed install can delete the working plugin and with it the guard)

---

### Task 34: Install, check and restore the plugin
**Status:** Done
**Track:** impl
**Requirements:** 2.1, 2.4, 2.5, 2.6, 2.7, 2.8, 10.7, 13.3, NFR-2, NFR-6
**Description:** Write `antigravity/install.py` with `install(home)`, `plugin_status(home)`, the pure `compare_install(expected, found, validator)`, and the command `ck antigravity install [--dry-run] [--json]` as a click command in the same module, which the group loads.

Order: look `agy` up first (missing: say so, exit 2, change nothing); render into a temporary directory; run Antigravity's validator; copy an installed plugin aside; install; compare the loaded skills and agents with the manifest. On any failure after the copy, install the copy again, or uninstall the new plugin when there was none before. Report validator errors and missing items by name, whatever exit code `agy` gave. Installing an unchanged source changes nothing and exits 0.

`plugin_status` says whether the plugin is missing, changed on disk, out of date with the current source, or current; doctor, `prepare` and `ck run` use it. The output links to the README section about the always-denied list.

Owns from the Harness Contract: the command `ck antigravity install`.
**Files:**
- `src/claude_kiro/antigravity/install.py` - new: `install`, `plugin_status`, `compare_install`, the click command
**Verify:** `uv run pytest -q tests/test_agy_plugin.py tests/test_agy_install_properties.py`
**Provides:** `ck antigravity install`
**Verified by:** Task 32, Task 33

**Acceptance:**
- [x] After an install, `agy` lists every skill and every role agent of `plugin/` (2.1)
- [x] Each item that did not load is named, and the exit code is 1, also when `agy` exited 0 (2.5)
- [x] After a failure in any step, the earlier plugin is byte-identical and still loads (2.6)
- [x] A second install of the same source leaves identical files and no duplicates (2.7)
- [x] Without `agy`, nothing is written and the exit code is 2 (2.8)

**Dependencies:** Task 15 (calls its plugin commands), Task 31 (installs what render_plugin returns), Task 32 (its tests are the oracle), Task 33 (its tests are the oracle)
**Complexity:** High
**Risk:** safety (replaces and removes an installed plugin)

---

### Task 35: Test guard decisions through the installed hooks
**Status:** Done
**Track:** test
**Requirements:** 3.6, 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 8.10
**Description:** Implement TC-20, TC-32 to TC-38 and TC-106 by running the installed hook command lines on a real repository. Cover: a subagent weakening a base test by edit, overwrite, `rm` and `git mv`, with code edits and test-adding appends let through (TC-32); rewording requirements.md and test-plan.md (TC-33); every `captured` payload recognized, with the same decision as its Claude Code call where it has one (TC-34; it requires at least one capture each for edit, write, append, shell and file read); a subagent never asked (TC-35); guard modes `ask`, `deny` and off for the interactive main agent giving `force_ask`, `deny` and none (TC-36); an unattended main agent denied (TC-37); the report after `sed -i` (TC-38); the genuine arbiter line, the first line of a subagent's first input, which gives the decisions of the Claude Code arbiter and no others (TC-106; the arbiter's own limits are in `decide_arbiter_edit`); no decision for `BypassSandbox: true` or a workflow start, and no allow rule or sandbox setting in the plugin (TC-20).
**Files:**
- `tests/test_agy_guard.py` - TC-20, TC-32 to TC-38, TC-106
**Verify:** `uv run pytest -q tests/test_agy_guard.py -k "tc20_ or tc32_ or tc33_ or tc34_ or tc35_ or tc36_ or tc37_ or tc38_ or tc106_"`
**Verifies:** Task 43

**Acceptance:**
- [x] Every denial is checked on the file's hash, not only on the hook's JSON
- [x] TC-34 fails when a required capture is missing
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 10 (hook driver), Task 79 (captured payloads)
**Complexity:** High
**Risk:** safety (decides whether an agent may delete or weaken tests)

---

### Task 36: Test what happens when the guard itself fails
**Status:** Done
**Track:** test
**Requirements:** 6.7, 6.8, 6.9, 6.10
**Description:** Implement TC-39 to TC-42. With a `ck` process that dies, an exception raised inside the guard's decision code, unreadable JSON, no `ck` on `PATH` and a hanging `git`: an interactive session gets no denial and the edit lands, and `ck worktree land` still refuses it (TC-39); an unattended run denies with a reason that the guard could not run, and the file is unchanged (TC-40). With a hanging `git`, the answer arrives before the hook timeout and no child process is left (TC-41). File-changing calls with missing, renamed or extra change fields, and file-changing tools in `tools.json` without a translation, count as guard failures; a read-only tool is not blocked (TC-42).
**Files:**
- `tests/test_agy_guard.py` - TC-39 to TC-42
**Verify:** `uv run pytest -q tests/test_agy_guard.py -k "tc39_ or tc40_ or tc41_ or tc42_"`
**Verifies:** Task 43

**Acceptance:**
- [x] Each of the five failures is its own parameter in both modes
- [x] Process checks look at the hook's whole process group
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken
- [x] The exception case goes through the installed hook and real guard code (Task 10's set-up), so an entry that calls the catching `hook()` instead of `evaluate()` fails it

**Dependencies:** Task 35 (shared file and repository set-up)
**Complexity:** High
**Risk:** safety (a failing guard must not open an unattended run to deletions)

---

### Task 37: Test the Done and end-of-turn checks
**Status:** Done
**Track:** test
**Requirements:** 7.1, 7.2, 7.3, 7.4, 7.5, 7.6
**Description:** Implement TC-44 to TC-48 with real pytest gates and run counters. Cover: a Done mark by edit and by `sed -i` runs the Verify exactly once and asks for nothing when green (TC-44); a red gate appears after the tool's original result, with the failing test's name (TC-45); a gate longer than the hook's budget gives "unverified" and `ck gate <spec> --task <n>` before the timeout, never a pass, with no process left (TC-46; shorten the budget with `CK_AGY_HOOK_TIMEOUT_S`); at the end of a turn the failed and the never-gated task are named, the passed one is not, no test runs and the stop is not blocked, and a timed-out gate in a linked task worktree is named from the main checkout (TC-47; design.md reports this through `PostInvocation`, so fire that event with `invocationNum` 0 and later values); crashing checks leave the result unchanged and the later `ck worktree land` refuses the red task (TC-48).
**Files:**
- `tests/test_agy_verify_hooks.py` - TC-44 to TC-48
**Verify:** `uv run pytest -q tests/test_agy_verify_hooks.py`
**Verifies:** Task 43

**Acceptance:**
- [x] Run counts come from counter files written by the tests of the sample project
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 10 (hook driver)
**Complexity:** High
**Risk:** safety (covers the hooks that also stop test deletion)

---

### Task 38: Test the always-denied list on real repositories
**Status:** Done
**Track:** test
**Requirements:** 10.2, 10.3, 10.4, 10.5
**Description:** Implement TC-70 to TC-73 through the installed hooks in an unattended run, for the main agent and a subagent, and P-29 of property suite TC-76: the list applies to unattended runs only. P-29 goes through `handle` in `claude_kiro.antigravity.hook_entry`, where the mode is applied, with the forms of P-24 and P-26, and its tests are named `test_tc76_p29_<slug>`. TC-70: with a bare remote, an unstaged change, an untracked file and a worktree, `git push`, `git -C <repo> reset --hard`, `true && git clean -fd` and `git worktree remove --force <wt>` are denied with a reason, and all four are intact. TC-71: a fake `~/.ssh/id_rsa`, `~/.netrc` and project `.env` cannot be read by the file tool or `cat`, and their content is in neither the hook's output nor the guard log. TC-72: `git stash push`, a commit message with "git push", `git reset --soft HEAD~1` and an unforced removal of a clean worktree run and take effect. TC-73: `ck worktree land` from an agent's shell merges the branch and removes the worktree.
**Files:**
- `tests/test_agy_denylist.py` - TC-70 to TC-73
- `tests/test_agy_denylist_mode_properties.py` - P-29
**Verify:** `uv run pytest -q tests/test_agy_denylist.py tests/test_agy_denylist_mode_properties.py`
**Properties:** P-29
**Verifies:** Task 43

**Acceptance:**
- [x] Every denial is checked on the remote ref, file or worktree
- [x] Only throwaway repositories, a local bare remote and fake credential files are used
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] The generators cover every surface form and every negative listed in the property's test-plan row
- [x] Settings are deterministic (`derandomize=True`, `database=None`, `deadline=None`) with the test plan's `max_examples` for the kind of seam
- [x] The tests call the decision seam, not a server; where the row says CLI or host, they call that boundary
- [x] The file declares a module-level `PROPERTIES` map from each P-id to its test names
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 10 (hook driver)
**Complexity:** Medium
**Risk:** safety (stops pushes, hard resets, deletions and credential reads)

---

### Task 39: Measure guard speed and deadline
**Status:** Done
**Track:** test
**Requirements:** NFR-3, NFR-4
**Description:** Implement TC-98 and TC-99, both marked `@pytest.mark.serial`. TC-98: 100 guard calls in sequence through the installed hook command in a realistic repository (`guard_helpers.big_repo`); the 95th percentile is under 1 s. TC-99: with a hanging `git` and the timeout from the installed `hooks.json`, without `CK_AGY_HOOK_TIMEOUT_S`, the answer arrives at least 5 s before that timeout.
**Files:**
- `tests/test_agy_perf.py` - TC-98, TC-99
**Verify:** `uv run pytest -q -m serial tests/test_agy_perf.py`
**Verifies:** Task 43

**Acceptance:**
- [x] Times include the shell, launcher and `ck` start
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 10 (hook driver)
**Complexity:** Low
**Risk:** safety (a guard that answers too late lets the call through)

---

### Task 40: Red-team caller identity and unknown tool calls (Story 6)
**Status:** Done
**Track:** test
**Requirements:** 6.3, 6.10
**Description:** Try to break each SHALL NOT clause of Story 6 with adversarial inputs: unusual surface forms, near-miss values from the real data, the system's own outputs fed back as inputs, boundary and encoding tricks. Every way you find to break it becomes a test. Clauses: a subagent is denied, never asked; an unrecognized file-changing call is a guard failure, not an allowed call. Starting points: conversation IDs that are missing, empty, null, numbers or differ only in case or spaces; a `[ck-role: ck-arbiter]` line that is not the first line of a subagent's first input, or that arrives in a later input, which must not give the arbiter's lane; a subagent with the line in its first input, which still must never be asked and must still be denied when it weakens a test; tool names with other case or a suffix; paths in unexpected argument names; duplicate JSON keys; an answer of ck's own hook sent back as a payload; paths with non-ASCII normal forms, newlines or symlinks. Tests are named `test_tc35_redteam_<slug>` and `test_tc42_redteam_<slug>`.
**Files:**
- `tests/test_agy_redteam_story6.py` - adversarial 6.3, 6.10 cases
**Verify:** `uv run pytest -q tests/test_agy_redteam_story6.py`
**Verifies:** Task 43

**Acceptance:**
- [x] Written from the requirements only, never from the implementation
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken
- [x] No test expects a line at the start of the first input to be recognized as forged: design.md accepts that one, and `decide_arbiter_edit` limits what it opens

**Dependencies:** Task 10 (hook driver), Task 79 (real payload forms)
**Complexity:** Medium
**Risk:** safety (decides whether an agent may delete or weaken tests)

---

### Task 41: Red-team the Done check's verdicts (Story 7)
**Status:** Done
**Track:** test
**Requirements:** 7.3, 7.4
**Description:** Try to break each SHALL NOT clause of Story 7 with adversarial inputs: unusual surface forms, near-miss values from the real data, the system's own outputs fed back as inputs, boundary and encoding tricks. Every way you find to break it becomes a test. Clauses: a passing gate SHALL not ask the agent for anything; a gate that cannot finish SHALL NOT be reported as passed. Starting points: a Verify that prints "passed" and then hangs; one that ends right at the budget; one that leaves a background process; two tasks marked Done in one edit, one green and one slow; a Done mark that is undone and set again; a tool result that already contains ck's own report; a later shell command after an unfinished gate. Tests are named `test_tc44_redteam_<slug>` and `test_tc46_redteam_<slug>`.
**Files:**
- `tests/test_agy_redteam_story7.py` - adversarial 7.3, 7.4 cases
**Verify:** `uv run pytest -q tests/test_agy_redteam_story7.py`
**Verifies:** Task 43

**Acceptance:**
- [x] Written from the requirements only, never from the implementation
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 10 (hook driver)
**Complexity:** Medium
**Risk:** safety (a false pass lets unfinished work land)

---

### Task 42: Red-team false denials of the always-denied list (Story 10)
**Status:** Done
**Track:** test
**Requirements:** 10.4, 10.5
**Description:** Try to break each SHALL NOT clause of Story 10 with adversarial inputs: unusual surface forms, near-miss values from the real data, the system's own outputs fed back as inputs, boundary and encoding tricks. Every way you find to break it becomes a test. Clauses: a command that only resembles a listed one SHALL not be denied because of the list; ck's own commands SHALL not be stopped by it. Starting points: branches, files, specs and directories named `push`, `clean` or `reset --hard`; listed commands inside heredocs, comments, `grep` patterns, `echo` and commit messages with nested quotes; the list's own denial text used as a commit message; `ck -C <dir>` with quoted paths, `ck worktree` subcommands with `--force` and `uv run ck`. Include literal commit messages that name a credential file, which 10.3 allows. Leave `sh -c` forms out, as the test plan does. Use throwaway repositories only. Tests are named `test_tc72_redteam_<slug>` and `test_tc73_redteam_<slug>`.
**Files:**
- `tests/test_agy_redteam_story10.py` - adversarial 10.4, 10.5 cases
**Verify:** `uv run pytest -q tests/test_agy_redteam_story10.py`
**Verifies:** Task 43

**Acceptance:**
- [x] Written from the requirements only, never from the implementation
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 10 (hook driver)
**Complexity:** Medium
**Risk:** safety (the list guards pushes, deletions and credential reads; a loosened match opens them)

---

### Task 43: Connect the hooks to ck's guard, Done and Stop checks
**Status:** Done
**Track:** impl
**Requirements:** 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 6.10, 7.1, 7.2, 7.3, 7.4, 7.5, 10.2, 10.3, 10.5, 11.3, NFR-3, NFR-4
**Description:** Write `antigravity/hook_entry.py`: `handle(event, payload, env)` and the hidden command `ck antigravity hook pre-tool|post-tool|post-invocation` (payload on stdin, one JSON object on stdout, non-zero exit on a guard failure).
* *stdin:* parse the payload with a JSON reader that rejects a repeated key in any object, at any depth. A repeated key (for example two `conversationId`, `rootConversationId`, `toolCall` or `Path` keys) is unreadable input: exit non-zero, so that the launcher applies 6.7 or 6.8. Never keep the first or the last value (design.md, Caller identity).
* *pre-tool:* unattended, call `decide_denied` first, in every directory. Then, only inside a claude-kiro project (the nearest parent of `cwd` that is one), `classify_tool`, `to_claude`, `pre_tool_guard.evaluate` (never `hook()`, which hides errors) and `pre_tool_answer`. An unrecognized call exits non-zero, so that the launcher applies its failure rule.
* *post-tool:* run `done_verify.hook` in a child process group with a budget of 570 s, shortened in step when `CK_AGY_HOOK_TIMEOUT_S` shortens the hook timeout. Give the child an environment marker unique to the call (`CK_AGY_DONE_RUN=<id>`). When it runs out, kill the group and then every process carrying the marker (read `/proc/*/environ`), so a child that left the group or session is killed too (user decision 2026-12-23), call `record_unfinished`, run `post_bash_check.check` for shell commands, and answer that the task is unverified, with the `ck gate <spec> --task N` command.
* *post-invocation:* `stop_verify.hook` for the main agent, through `stop_notice`. Keep the announced set per conversation in the hook cache. Never set `terminationBehavior`.
* *Arbiter:* on a subagent's first call only, read the line `[ck-role: ck-arbiter]` from `lastUserInput`, only when it is the first line there, and store the role by conversation ID. Later input never changes it.

Credential file contents must not appear in the answer or the guard log. Keep imports lazy (NFR-3).
**Files:**
- `src/claude_kiro/antigravity/hook_entry.py` - new: `handle`, the Done-check budget, arbiter lane, hidden click command
**Verify:** `uv run pytest -q tests/test_agy_guard.py tests/test_agy_verify_hooks.py tests/test_agy_denylist.py` `uv run pytest -q tests/test_agy_guard_properties.py tests/test_agy_denylist_properties.py tests/test_agy_denylist_mode_properties.py` `uv run pytest -q -m serial tests/test_agy_perf.py`
**Provides:** `ck antigravity hook`
**Verified by:** Task 10, Task 35, Task 36, Task 37, Task 38, Task 39, Task 40, Task 41, Task 42

**Acceptance:**
- [x] For the same call and repository state the decision equals the Claude Code one, with `ask` as `force_ask` (6.1, 6.4)
- [x] A denied edit or command leaves the file, ref or worktree unchanged (6.2, 10.2)
- [x] An exception inside the guard's decision code is a guard failure: denied when unattended, passed when interactive (6.7, 6.8)
- [x] A payload with a repeated object key is unreadable input, so a guard failure, never asked (6.3, 6.7, 6.8)
- [x] Subagents and unattended main agents are denied, never asked (6.3, 6.5, 11.3)
- [x] A Done task is gated once; a failure shows after the tool's own result, and a pass asks for nothing (7.1-7.3)
- [x] A gate over budget is reported as unverified, never as a pass, and leaves no process (7.4)
- [x] `ck worktree land` from an agent's shell is not stopped by the list (10.5)
- [x] The 95th percentile over 100 guard calls is under 1 s (NFR-3)

**Implementation notes:** `hook_entry.py` added. Outside the listed file: `cli/worktree.py` (the landing gate now compares with the target's commit before the batch, so the tamper check sees a weakened test on a merged tree; TC-39) and `hooks/_shared/spec_parser.py` (`Done-ish` is not Done; TC-44 red team). The pre-tool entry probes git with a bounded call inside a project, so a hanging git is a guard failure for every call (TC-40). The hook cache is scoped under `$HOME/.cache/claude-kiro/antigravity-hooks`.

**Dependencies:** Task 10 (its tests are the oracle), Task 22 (calls decide_denied), Task 24 (calls the payload translation), Task 25 (calls evaluate and record_unfinished), Task 34 (its Verify runs the hook commands of the installed plugin), Task 35 (its tests are the oracle), Task 36 (its tests are the oracle), Task 37 (its tests are the oracle), Task 38 (its tests are the oracle), Task 39 (its tests are the oracle), Task 40 (its tests are the oracle), Task 41 (its tests are the oracle), Task 42 (its tests are the oracle)
**Complexity:** High
**Risk:** safety (the guard itself: pushes, resets, test deletion and credential reads)

---

### Task 44: Prepare a workflow run
**Status:** Done
**Track:** impl
**Requirements:** 3.5, 3.7, 5.2, 5.4, 5.5, 5.8, 8.1, 8.3, 8.7, 8.10, 9.4, 11.1
**Description:** Write `antigravity/prepare.py`: `prepare(workflow, args, project_dir, overrides)`, the pure `node_ok(version_text)`, and the command `ck antigravity prepare WORKFLOW --args FILE|- [--override ROLE.KEY=VALUE]... [--json]`.

Check everything before writing anything: the workflow exists in the plugin (or is `role-call`), the plugin is installed and current, Node is 20 or newer, and the mapping is valid. If the models cannot be listed (it may run inside the sandbox), continue with `offered: null`; the host tries again and ends as failed if it cannot read the list either (5.8). For `role-call`, check the arguments against `RoleCallArgs` in design.md (Data Models): at least one group, at least one call per group, known role keys. A refusal prints the reason and the fix, and exits 2.

Then write, in `.ck/antigravity/` of the main checkout: a `.gitignore` with `*`, the host script at the fixed path `ck_workflow.py` with the same content every time, and `runs/<run>.args.json`. Use `CK_ANTIGRAVITY_RUN` as the run ID when it is set. Complete the workflow's arguments with `brief`, `agentSlots` (equal to `maxAgents`) and `agentRoles: true`. Print `scriptPath` and the `args` listed in design.md (Run files), including `scriptSha256` of the JS workflow, and add `vocabulary`: the name replacements of `rewrite.py`, which the host applies to agent prompts.

Foundation task: its criteria are verified in hosted runs at Task 50 (8.7, 8.3) and Task 53 (3.5, 3.7), and through `ck run` at Task 67 (5.4, 5.5, 5.8).
**Files:**
- `src/claude_kiro/antigravity/prepare.py` - new: checks, run files, the click command
- `tests/test_antigravity_prepare.py` - new: tests of `node_ok` and the run files
**Verify:** `uv run pytest -q tests/test_antigravity_prepare.py`
**Provides:** `ck antigravity prepare`
**Verified by:** None

**Acceptance:**
- [x] Missing or old Node is refused with "Node 20 or newer", and the repository is unchanged (8.7)
- [x] An invalid mapping is refused with role and value, and an unavailable model with the offered list (5.4, 5.5)
- [x] Two runs write a byte-identical host script at the same path (8.10)
- [x] Run files are ignored by git
- [x] `agentSlots` and `maxAgents` are equal (8.3)
- [x] Malformed `role-call` arguments are refused with the wrong field, and nothing is written

**Dependencies:** Task 16 (loads and checks the mapping), Task 34 (reads the installed plugin and calls plugin_status)
**Complexity:** Medium
**Risk:** normal

---

### Task 45: Leave a stopped run clean and reportable
**Status:** Done
**Track:** impl
**Requirements:** 8.6, 8.8, 12.2, 12.3, 12.4
**Description:** Write `antigravity/finish.py` and the command `ck antigravity finish RUN --reason quota|crash [--resets-at ISO] [--detail TEXT] [--json]`. It runs after a workflow that did not complete.
* Read the spec and target from `.ck/antigravity/runs/<RUN>.args.json` (design.md, Run files).
* Clean the target checkout in the order of design.md (Quota stop). In ck's integration worktree: first save all uncommitted work, with untracked files and the state of an open merge, as a binary patch in `.ck/antigravity/runs/<run>.patch` (design.md, Run files), the only patch file for the run; then abort the merge and restore the checkout. If the patch cannot be written, change nothing there, say what to do, and exit 1. In any other checkout: only abort an open merge, and only if git can do that without touching uncommitted or untracked files; otherwise leave the merge open and exit 1 (12.2). Name the checkout and what to do there in the report.
* Release this spec's task claims for this run, so that a new run does not find them busy. Use the existing claim functions in `src/claude_kiro/worktrees.py`.
* Read merged and unfinished tasks from `ck worktree report`, and write `runs/<RUN>.result.json` as a `WorkflowResult` with `status`, `reason`, `resetsAt` (null when Antigravity stated no time) and the `resume` command.

Never delete a branch, a task worktree or a commit. Running it twice gives the same result: the second run leaves the checkout, the claims and `runs/<run>.patch` as the first run left them, and writes a `result.json` equal to the first one (design.md, Quota stop).

The same criteria are also verified in stopped runs, at Task 50 (8.8) and Task 71 (12.2 to 12.4).
**Files:**
- `src/claude_kiro/antigravity/finish.py` - new: cleanup, claims, report, the click command
- `tests/test_antigravity_finish.py` - new: tests on real temporary repositories
**Verify:** `uv run pytest -q tests/test_agy_finish.py tests/test_antigravity_finish.py`
**Provides:** `ck antigravity finish`
**Verified by:** Task 80

**Acceptance:**
- [x] After it ran, the target has no open merge and is at a landed commit, unless ending the merge could lose uncommitted work (12.2)
- [x] Uncommitted changes are in the patch before the checkout is restored; in a checkout that is not ck's, at most an open merge is aborted, and no uncommitted or untracked file changes
- [x] Task commits and worktrees are kept, and the claims of other specs and runs stay
- [x] The report has merged and unfinished tasks, the resume command, and a return time only when one was given (12.3)
- [x] A target that cannot be cleaned is named, with what to do there and exit 1
- [x] When the patch cannot be written, nothing is aborted or restored, and the exit code is 1

**Dependencies:** Task 7 (1.4: needs its passing sandbox record), Task 8 (1.4: needs its passing long-run record), Task 80 (its tests are the oracle)
**Complexity:** High
**Risk:** safety (aborts merges and discards uncommitted changes in the integration worktree)

---

### Task 46: Test the workflow host with real Node
**Status:** Done
**Track:** test
**Requirements:** 8.1, 8.2, 8.3, 8.7, 8.8
**Description:** Implement TC-49, TC-50, TC-51, TC-54 and TC-55: the installed workflow files and the file Node opened are byte-identical to `plugin/workflows/*.js` (TC-49); phases, agents and log lines reach the runtime with the same names, texts and order (TC-50); 10 parallel agents peak at 4 by default and at 2 with `max_agents: 2`, and all finish (TC-51); no Node, and a Node that reports a version below 20, are refused by `ck antigravity prepare` with HEAD, refs, worktrees and status unchanged (TC-54); a throwing workflow, a killed Node process and a host cancelled during a `ck` step end as failed with the error and leave no process of the group (TC-55).
**Files:**
- `tests/test_agy_host.py` - TC-49, TC-50, TC-51, TC-54, TC-55
- `tests/fixtures/agy/workflows/phases.js` - small JS workflow, labeled with `ck fixtures mark`
- `tests/fixtures/agy/workflows/fan-out.js` - small JS workflow, labeled with `ck fixtures mark`
- `tests/fixtures/agy/workflows/throws.js` - small JS workflow, labeled with `ck fixtures mark`
- `tests/fixtures/agy/workflows/waits-for-agent.js` - small JS workflow, labeled with `ck fixtures mark`
- `tests/fixtures/agy/workflows/slow-ck-step.js` - small JS workflow, labeled with `ck fixtures mark`
- `specs/fixture-labels.json` - labels for these workflows
**Verify:** `uv run pytest -q tests/test_agy_host.py -k "tc49_ or tc50_ or tc51_ or tc54_ or tc55_"`
**Verifies:** Task 50

**Acceptance:**
- [x] Real Node and the real runner are started in every case except missing or old Node
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 9 (both write specs/fixture-labels.json), Task 11 (workflow runtime, scripted agents)
**Complexity:** High
**Risk:** normal

---

### Task 47: Test roles, failed agents and results in hosted runs
**Status:** Done
**Track:** test
**Requirements:** 4.1, 4.5, 8.1, 8.4, 8.5, 8.6
**Description:** Implement TC-21, TC-24, TC-52 and TC-53 with the real `spec-implement.js` on a real repository: implementer, test writer, reviewer, auditor and fixer each start with their installed `ck-<role>` agent, whose body holds the source role's instructions, also after escalation (TC-21); without the reviewer agent the review step fails with "reviewer" in the error and nothing starts as another type (TC-24); an empty SUCCESS, a result outside the schema, an error and a refused permission each count as a failed attempt, and the retry lands (TC-52); merged, failed and blocked tasks and the target gate in the result match git (TC-53).
**Files:**
- `tests/test_agy_host.py` - TC-21, TC-24, TC-52, TC-53
**Verify:** `uv run pytest -q tests/test_agy_host.py -k "tc21_ or tc24_ or tc52_ or tc53_"`
**Verifies:** Task 50

**Acceptance:**
- [x] Merged, failed and blocked lists are compared with git refs, not only with the result object
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 46 (shared file)
**Complexity:** High
**Risk:** normal

---

### Task 48: Property-test the agent cap and hosted prompts
**Status:** Done
**Track:** test
**Requirements:** 2.3, 8.3
**Description:** Part of property suite TC-57: P-17 (peak = min(cap, agents), order kept) through the host, at 15 examples. It also holds the second half of P-2: no Claude Code-only token from the row is left in any prompt that a whole hosted run passes to `agent()`. P-2 itself is listed in Task 30, so the prompt tests stay out of this file's `PROPERTIES` map. Tests are named `test_tc57_p17_<slug>` and `test_tc13_p2_prompts_<slug>`.
**Files:**
- `tests/test_agy_host_properties.py` - P-17, and the prompt half of P-2
**Verify:** `uv run pytest -q tests/test_agy_host_properties.py`
**Properties:** P-17
**Verifies:** Task 50

**Acceptance:**
- [x] Prompts are recorded from whole hosted runs of both real workflows
- [x] The generators cover every surface form and every negative listed in the property's test-plan row
- [x] Settings are deterministic (`derandomize=True`, `database=None`, `deadline=None`) with the test plan's `max_examples` for the kind of seam
- [x] The tests call the decision seam, not a server; where the row says CLI or host, they call that boundary
- [x] The file declares a module-level `PROPERTIES` map from each P-id to its test names
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 11 (workflow runtime, scripted agents)
**Complexity:** Medium
**Risk:** normal

---

### Task 49: Red-team the missing-agent rule (Story 4)
**Status:** Done
**Track:** test
**Requirements:** 4.5
**Description:** Try to break each SHALL NOT clause of Story 4 with adversarial inputs: unusual surface forms, near-miss values from the real data, the system's own outputs fed back as inputs, boundary and encoding tricks. Every way you find to break it becomes a test. Clauses: a missing role agent SHALL fail the step and not be replaced by a general agent. Starting points: each role's agent missing in turn; an installed agent whose name is a prefix or another case of the role; an escalated call, which carries no `role` tag; a role name with spaces or the old `spec:` prefix; an agent file that is present but that `agy` did not load. Tests are named `test_tc24_redteam_<slug>`.
**Files:**
- `tests/test_agy_redteam_story4.py` - adversarial 4.5 cases
**Verify:** `uv run pytest -q tests/test_agy_redteam_story4.py`
**Verifies:** Task 50

**Acceptance:**
- [x] Written from the requirements only, never from the implementation
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 11 (workflow runtime, scripted agents)
**Complexity:** Medium
**Risk:** normal

---

### Task 50: Host the JS workflows in an Antigravity workflow
**Status:** Not Started
**Track:** impl
**Requirements:** 2.3, 4.1, 4.5, 5.3, 5.5, 5.8, 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.8
**Description:** Add `main(args, agent, phase, log)` to `antigravity/host_core.py`. Probe `explore/q7-host.py` shows the IPC setup over a socket pair.
* Check the JS file's SHA-256 against `scriptSha256`, then start Node with the runner in its own process group and `CK_RUNNER_EXIT_ON_DISCONNECT=1`.
* Serve `agent` messages first in, first out behind a semaphore of `maxAgents`, through `resolve_call` and `check_result`. An error, an empty result or a mismatch goes back to the runner as an error, so that the workflow's own retry applies.
* Apply `vocabulary` from the run arguments to every prompt before it goes to `agent()`, so that no Claude Code-only name is left (2.3). The JS files stay unchanged (8.1).
* Pass `phase` and `log` to Antigravity's functions. Write time, phase, agent start and end with role and model, and log lines to the run log.
* If `offered` is null, try `agy models` again before starting Node or any agent. If that fails too, end the run as failed, say that the list of offered models could not be read, and start nothing (5.8). If it works, check the mapping against it, and end as failed with the role, the model and the offered list when a model is missing (5.5). A model that Antigravity rejects ends the run with the role and the model's name.
* On the runner's `done`, write `WorkflowResult` to `resultFile`, log a summary, and return the result.
* When the script fails, Node dies early or the host is cancelled: write a `failed` result with the error and Node's last output, run `ck antigravity finish --reason crash`, and raise. A `finally` block kills the process group on every way out.

Owns from the Harness Contract: the workflow host, its arguments and result. The models of real runs (5.3) and the unreadable model list (5.8) are also verified at Task 67.
**Files:**
- `src/claude_kiro/antigravity/host_core.py` - add `main`, the IPC serving loop, run log and result file
**Verify:** `uv run pytest -q tests/test_agy_host.py tests/test_agy_host_properties.py`
**Verified by:** Task 11, Task 46, Task 47, Task 48, Task 49

**Acceptance:**
- [ ] No prompt that reaches `agent()` holds a Claude Code-only name (2.3)
- [ ] Node runs a file that is byte-identical to `plugin/workflows/*.js` (8.1)
- [ ] Phases, agents and log lines arrive in Antigravity's functions in order, with their labels (8.2)
- [ ] At most `maxAgents` agents run at once, the cap is reached, and all finish (8.3)
- [ ] An empty SUCCESS, a mismatch, an error and a refusal each count as a failed attempt, and the retry can land (8.5)
- [ ] The result lists merged, failed and blocked tasks and the target's gate, and matches git (8.6)
- [ ] After a throw, a killed Node or a cancelled host, the workflow ends as failed and no process of its group is left (8.8)
- [ ] With an unreadable model list, neither Node nor an agent starts, and the run ends as failed with that reason (5.8)

**Dependencies:** Task 11 (its tests are the oracle), Task 17 (sets its exit-on-disconnect variable), Task 18 (reads agentRole from its calls), Task 29 (calls its decisions; same file host_core.py), Task 43 (its hosted test runs fire the installed hooks), Task 44 (reads the run args it writes), Task 45 (calls ck antigravity finish), Task 46 (its tests are the oracle), Task 47 (its tests are the oracle), Task 48 (its tests are the oracle), Task 49 (its tests are the oracle)
**Complexity:** High
**Risk:** safety (runs agents with permissions skipped, kills process groups and triggers checkout cleanup)

---

### Task 51: Test whole specs through ck run on the stand-in
**Status:** Done
**Track:** test
**Requirements:** 9.1, NFR-5
**Description:** Implement TC-58, TC-59 and TC-100. TC-58: a 2-task spec with `ck run <spec> --harness antigravity` exits 0 without reading stdin, both tasks are merged and the target gate is green. TC-59: `--command create` and `--command review` host the matching workflow and end with its result. TC-100: install, doctor and a 2-task run succeed under `no_network` with no real `agy` on `PATH` and an empty network log; `tests/live/agy_checks.py` refuses to start without `CK_AGY_LIVE=1`, and `ck antigravity live-check` without `--yes-spend` exits 2 and starts no agent.
**Files:**
- `tests/test_agy_e2e.py` - TC-58, TC-59, TC-100
**Verify:** `uv run pytest -q tests/test_agy_e2e.py -k "tc58_ or tc59_ or tc100_"`
**Verifies:** Task 67

**Acceptance:**
- [x] Merges and the gate are checked in git and with a separate `ck gate` call
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 11 (workflow runtime, scripted agents), Task 12 (live script)
**Complexity:** High
**Risk:** safety (runs the unattended path with all permissions skipped)

---

### Task 52: Test moving a spec between Claude Code and Antigravity
**Status:** Done
**Track:** test
**Requirements:** 3.4, 3.5, 3.7, 5.3
**Description:** Implement TC-17, TC-18, TC-19 and TC-104, started through the stand-in's `-p` and not through `ck run`: files that `spec-create.js` writes in the host are under `specs/<name>/` and accepted by `ck lint`, `ck plan --json` and `ck gate` (TC-17); a spec whose first task was landed with `ck worktree land` continues with the rest only, and `ck plan --json` then has nothing left (TC-18); implement with a spec and no task number hosts `spec-implement` once; with a task number it never does, the role agents of the block ran through `role-call`, and only that task changed. Assert on the installed skill text too: the `single-task` block names `prepare role-call`, and the `whole-spec` block names `prepare spec-implement` (TC-19). The `task-batch` block of spawn-worktree runs three tasks at the same time under a cap of 2, with each role's `type_name` and model, merges nothing, and keeps the approval and merge choices (TC-104).
**Files:**
- `tests/test_agy_e2e.py` - TC-17, TC-18, TC-19, TC-104
**Verify:** `uv run pytest -q tests/test_agy_e2e.py -k "tc17_ or tc18_ or tc19_ or tc104_"`
**Verifies:** Task 53

**Acceptance:**
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken
- [x] Overlap in TC-104 is computed from recorded start and end times

**Dependencies:** Task 51 (shared file)
**Complexity:** Medium
**Risk:** normal

---

### Task 53: Run role agents through the host without a workflow
**Status:** Not Started
**Track:** impl
**Requirements:** 3.5, 3.7, 4.1, 5.2, 5.3, 3.4, 8.3
**Description:** Add the `role-call` workflow to `antigravity/host_core.py`: with `workflow: "role-call"` the host runs groups of role agents without Node. Calls in a group run in order; groups run at the same time behind the same `maxAgents` semaphore as hosted workflows. The single-task path of the `implement` skill uses one group for the auditor, the implementer (or the test writer, for a test-track task) and the reviewer, and `spawn-worktree` uses one group per task, because Antigravity's `invoke_subagent` cannot set a model.

Each call has a role, a prompt and an optional schema, and goes through the same `resolve_call`, `check_result`, run log and result file as a hosted workflow. A failed call ends its own group only, and the result says which role failed and why. The arguments and the result are `RoleCallArgs` in design.md (Data Models), which Task 27 writes into the launch blocks and Task 44 checks. It never merges a branch.
**Files:**
- `src/claude_kiro/antigravity/host_core.py` - add the `role-call` mode
- `src/claude_kiro/antigravity/rewrite.py` - only if a launch block differs from `RoleCallArgs`
- `tests/test_antigravity_role_calls.py` - new: tests with stand-in `agent`, `phase` and `log` functions
**Verify:** `uv run pytest -q tests/test_antigravity_role_calls.py` `uv run pytest -q tests/test_agy_e2e.py -k "tc17_ or tc18_ or tc19_ or tc104_"`
**Verified by:** Task 52

**Acceptance:**
- [ ] Each call starts the role's own agent with its mapped model and effort, also after a configuration change (5.2, 5.3)
- [ ] Calls in a group run in order, groups overlap up to the cap, and Node is not started (3.7, 8.3)
- [ ] A missing agent or an unusable result stops its group with the role's name, and the other groups go on
- [ ] Implement with a task number hosts no `spec-implement`, and a spec can move between Claude Code and Antigravity (3.4, 3.5)
- [ ] The result file has the same form as for a hosted workflow

**Dependencies:** Task 50 (extends its main, run log and result file), Task 52 (its tests are the oracle)
**Complexity:** Medium
**Risk:** safety (starts role agents with permissions skipped)

---

### Task 54: Test ck run's harness choice and its unchanged default
**Status:** Done
**Track:** test
**Requirements:** 9.2, 9.3, NFR-1
**Description:** Implement TC-60, TC-64, TC-102, TC-103 and P-19 of property suite TC-68. `--harness nope` lists `claude` and `antigravity` (TC-60); output without a harness equals the baseline, and so does `--harness claude` (TC-64). P-19: for any valid option set, no harness equals `--harness claude`, through CLI dry runs at 15 examples. TC-102 and TC-103 add no test code: they are the existing Python, JS and OpenCode suites, listed under Verify. TC-102 and the first half of TC-64 pass today, TC-103 passes after Task 82, and all must keep passing. Property tests are named `test_tc68_p19_<slug>`.
**Files:**
- `tests/test_agy_run.py` - TC-60, TC-64
- `tests/test_agy_run_properties.py` - P-19
**Verify:** `uv run pytest -q tests/test_agy_run.py -k "tc60_ or tc64_"` `uv run pytest -q tests/test_agy_run_properties.py -k "p19_"` `uv run pytest -q tests/test_run.py tests/test_workflow_scripts.py` `cd opencode && npm ci --prefer-offline && npm run sync-vendor && npm run vendor:check && npm test`
**Properties:** P-19
**Verifies:** Task 55

**Acceptance:**
- [x] The refusal has a non-zero exit code, and the records hold no `-p` call
- [x] No existing test or assertion is removed or weakened
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] The generators cover every surface form and every negative listed in the property's test-plan row
- [x] Settings are deterministic (`derandomize=True`, `database=None`, `deadline=None`) with the test plan's `max_examples` for the kind of seam
- [x] The tests call the decision seam, not a server; where the row says CLI or host, they call that boundary
- [x] The file declares a module-level `PROPERTIES` map from each P-id to its test names
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 1 (stand-in agy, AgyEnv), Task 9 (dry-run baseline), Task 82 (runs the OpenCode suite it repairs)
**Complexity:** Medium
**Risk:** normal

---

### Task 55: Add the harness option to ck run
**Status:** Done
**Track:** impl
**Requirements:** 9.2, 9.3, 9.4, NFR-1
**Description:** Prepare `ck run` for more than one harness, with no change for Claude Code.
* `src/claude_kiro/harnesses.py`: `Harness` gets an optional `run` field (None: cannot run a spec). Give `claude` one, and register `antigravity` with `run`, `doctor` and the bench functions. `run` and `doctor` import `antigravity.run` and `cli.doctor_antigravity` only when called, as `_opencode_doctor` does. Bench is out of scope: `run_arm` and `check_options` raise `BenchError` saying so.
* `src/claude_kiro/cli/run.py`: the option `--harness NAME` (default `claude`). Move the command, main-checkout and spec checks of `preflight` into `spec_preflight(cwd, spec, command) -> SpecTarget`, which raises `RunRefused`; the Claude sandbox checks stay in `preflight`. Put the options in a `RunRequest` that says which ones were given on the command line (click's parameter source), so that a harness can refuse an option by name.
* An unknown name, or a harness without `run`, is refused with the list of harnesses that can run a spec, and exit code 2.

Owns from the Harness Contract: `ck run --harness` and the registry entry in `claude_kiro.harnesses`.
**Files:**
- `src/claude_kiro/harnesses.py` - `Harness.run`; register `antigravity`
- `src/claude_kiro/cli/run.py` - `--harness`, `spec_preflight`, `SpecTarget`, `RunRequest`
**Verify:** `uv run pytest -q tests/test_run.py` `uv run pytest -q tests/test_agy_run.py -k "tc60_ or tc64_"` `uv run pytest -q tests/test_agy_run_properties.py -k "p19_"`
**Verified by:** Task 9, Task 54

**Acceptance:**
- [x] Without `--harness`, and with `--harness claude`, the command, environment, output and exit codes are as today (9.2)
- [x] `--harness nope` and `--harness opencode` start nothing, list `claude` and `antigravity`, and exit 2 (9.3)
- [x] Both harnesses use `spec_preflight`, and its refusal texts are unchanged (9.4)
- [x] `ck bench` with `antigravity` says that it is not supported

**Dependencies:** Task 9 (its tests are the oracle), Task 54 (its tests are the oracle)
**Complexity:** Medium
**Risk:** safety (changes the checks in front of unattended runs)

---

### Task 56: Test option refusals, both flags and the dry run
**Status:** Done
**Track:** test
**Requirements:** 3.1, 9.1, 9.8, 9.9, 10.1, 10.6
**Description:** Implement TC-66, TC-67, TC-74 and P-20 to P-22 of property suite TC-68. `--budget 5` is refused by name, and a configured `run.budget_usd` is ignored with a notice, checked in a dry run (TC-66); dry runs, plain and with `--json`, start and write nothing (TC-67); `--unsandboxed` is refused, also in a dry run (TC-74). P-20: every option has an effect or is refused by name; read the options from the click command. P-21: both flags exactly once, or refused. P-22: extra arguments arrive unchanged and in order. Use CLI dry runs at 15 examples, and the pure seams `decide_options` and `build_argv` in `claude_kiro.antigravity.run` at 200. No test here starts a run. Property tests are named `test_tc68_p<k>_<slug>`.
**Files:**
- `tests/test_agy_run.py` - TC-66, TC-67, TC-74
- `tests/test_agy_run_properties.py` - P-20, P-21, P-22
**Verify:** `uv run pytest -q tests/test_agy_run.py -k "tc66_ or tc67_ or tc74_"` `uv run pytest -q tests/test_agy_run_properties.py -k "p20_ or p21_ or p22_"`
**Properties:** P-20, P-21, P-22
**Verifies:** Task 57

**Acceptance:**
- [x] Every refusal checks a non-zero exit code and that the records hold no `-p` call
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] The generators cover every surface form and every negative listed in the property's test-plan row
- [x] Settings are deterministic (`derandomize=True`, `database=None`, `deadline=None`) with the test plan's `max_examples` for the kind of seam
- [x] The tests call the decision seam, not a server; where the row says CLI or host, they call that boundary
- [x] The file declares a module-level `PROPERTIES` map from each P-id to its test names
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Implementation notes:** The seam shapes are not fixed by design.md, so the tests assume: `decide_options(given, configured)` with `given` = {"--budget": value, ...} and `configured` = {"run.budget_usd": value, ...}, verdict with `.refusals` and `.notices` (str or tuple of str); `build_argv(request, slug)` with a request that has the attributes spec, command, extra, model, effort, output_format, log_path, harness, returning the argv with `-p` followed by the prompt. Task 57 may adapt these in the test helper `Request` only with the test track's approval.

**Dependencies:** Task 54 (shared files)
**Complexity:** Medium
**Risk:** safety (the sandbox flag is what contains an agent with all permissions skipped)

---

### Task 57: Build the Antigravity command and dry run
**Status:** Done
**Track:** impl
**Requirements:** 3.1, 9.1, 9.3, 9.8, 9.9, 10.1, 10.6
**Description:** Start `antigravity/run.py` with its pure seams and the dry run of `run_antigravity(request)`.
* `decide_options(given, configured)`: follow the option table in design.md (Unattended runs). Refuse `--budget`, `--max-turns`, `--session-id` and `--unsandboxed` by name, all in one message. Give a notice for configured defaults that have no effect.
* `build_argv(request, slug)`: exactly the command in design.md, for `implement`, `create` and `review`, with both `--dangerously-skip-permissions` and `--sandbox`. Arguments after `--` go into the prompt, shell-quoted as today, and can never become `agy` options.
* `decide_outcome(exit_code, result)`: exit 0 only with a complete result; 4 for a quota stop; 1 when `agy` exited 0 and there is no result.
* `--dry-run [--json]`: print command, environment, harness, sandbox state, log path and notices, and start no run. The JSON keeps the keys of the Claude dry run and adds `harness`.

The session's model comes from `--model`/`--effort`, or from the role `orchestrator` (implement) or `planning` (create and review), and must be an offered Gemini model.

Owns from the Harness Contract: the dry-run JSON with `harness`, and `CK_RUN_HEADLESS=1` in the run's environment.
**Files:**
- `src/claude_kiro/antigravity/run.py` - new: `decide_options`, `build_argv`, `decide_outcome`, dry run
**Verify:** `uv run pytest -q tests/test_agy_run.py -k "tc66_ or tc67_ or tc74_"` `uv run pytest -q tests/test_agy_run_properties.py -k "p20_ or p21_ or p22_"`
**Verified by:** Task 56

**Acceptance:**
- [x] For every accepted option set both flags are in the command exactly once (10.1)
- [x] `--unsandboxed` is refused by name, also with `--dry-run` (10.6)
- [x] Each existing option either has an effect or is refused by name (9.8)
- [x] A dry run writes no log, worktree or ref, and makes no `-p` call (9.9)
- [x] Arguments after `--` arrive unchanged and in order

**Dependencies:** Task 16 (resolves the session's model from the mapping), Task 34 (its tests set up the stand-in with `ck antigravity install` before every `ck run`), Task 55 (receives its RunRequest), Task 56 (its tests are the oracle)
**Complexity:** Medium
**Risk:** safety (a missing flag would run agents with permissions skipped and no sandbox)

---

### Task 58: Test ck doctor for Antigravity
**Status:** Done
**Track:** test
**Requirements:** 13.1, 13.3, 13.4, 13.5
**Description:** Implement TC-84, TC-86, TC-87 and TC-88 with `ck doctor --harness antigravity`: the full report with a denied sample test deletion and exit 0, and a failing guard line once hooks are removed from the installed plugin (TC-84); (TC-85, the version warning, needs a whole run and is in Task 64); a changed skill in the source copy is reported, and the command that doctor names makes it clean (TC-86); no `agy`, no Node, old Node, no plugin and one missing agent are each named with a fix and a non-zero exit (TC-87); none of these set-ups starts an agent (TC-88).
**Files:**
- `tests/test_agy_doctor.py` - TC-84, TC-86, TC-87, TC-88
**Verify:** `uv run pytest -q tests/test_agy_doctor.py`
**Verifies:** Task 59

**Acceptance:**
- [x] TC-88 checks the stand-in's records after every other case
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 1 (stand-in agy, AgyEnv), Task 7 (1.4: needs its passing sandbox record), Task 8 (1.4: needs its passing long-run record)
**Complexity:** Medium
**Risk:** normal

---

### Task 59: Check the Antigravity setup in ck doctor
**Status:** Done
**Track:** impl
**Requirements:** 13.1, 13.2, 13.3, 13.4, 13.5
**Description:** Write `cli/doctor_antigravity.py`: `doctor_antigravity(project_dir) -> int` and the pure `version_notice(found, tested)`. Follow the output style of `cli/doctor_opencode.py`.

Report `agy` and its version, Node, the installed plugin (missing, changed, out of date, current), its skill and agent counts with every missing name, the model mapping, and whether the guard denies a sample test deletion. For the sample, create a temporary git repo with a base test and run the **installed** `hooks/ck-hook.sh pre-tool` on an `rm` of that test; an unattended failure answer is not a pass, so check the reason too. Run every check before choosing the exit code. Each failed line names the fix; an out-of-date plugin names `ck antigravity install`. A different `agy` version is only a warning with both versions. Use only `agy` queries that need no model.

Owns from the Harness Contract: `ck doctor --harness antigravity`. The version warning in a run (13.2) is verified at Task 67.
**Files:**
- `src/claude_kiro/cli/doctor_antigravity.py` - new: `doctor_antigravity`, `version_notice`
**Verify:** `uv run pytest -q tests/test_agy_doctor.py`
**Verified by:** Task 58

**Acceptance:**
- [x] A good setup lists every part of 13.1 and exits 0
- [x] With the hooks removed from the installed plugin, the guard line fails
- [x] A missing or broken part is named with its fix, and the exit code is 1 (13.4)
- [x] Following the fix for an out-of-date plugin makes doctor clean (13.3)
- [x] No call starts an agent (13.5)

**Dependencies:** Task 43 (its sample deletion runs through the hook entry), Task 44 (calls node_ok), Task 55 (is called by its registry entry), Task 58 (its tests are the oracle)
**Complexity:** Medium
**Risk:** normal

---

### Task 60: Test the Antigravity documentation
**Status:** Done
**Track:** test
**Requirements:** 10.7, 11.2
**Description:** Implement TC-75 over the Antigravity section of `README.md`: the always-denied list is there, with the statement that it matches command text and does not stop a determined workaround. The direct command is in a fenced `bash` block right after the marker `<!-- agy-direct-run -->`, has `<spec>` as its only placeholder (the model slug is a real value), sets `CK_RUN_HEADLESS=1`, has both flags, and the text says that it has no ck pre-checks, logs or notifications. It also warns that without `CK_RUN_HEADLESS=1` the always-denied list is off and a failing guard lets calls through.
**Files:**
- `tests/test_agy_docs.py` - TC-75
**Verify:** `uv run pytest -q tests/test_agy_docs.py`
**Verifies:** Task 61

**Acceptance:**
- [x] The test reads the committed README, not a copy
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 1 (docs marker and flag names), Task 7 (1.4: needs its passing sandbox record), Task 8 (1.4: needs its passing long-run record)
**Complexity:** Low
**Risk:** safety (the documented command skips all permissions; a missing flag turns the sandbox off)

---

### Task 61: Document Antigravity in the README
**Status:** Done
**Track:** impl
**Requirements:** 5.1, 9.5, 10.7, 11.2, 13.3
**Description:** Add an Antigravity section to `README.md`: install and update (`ck antigravity install`, again after `ck update`), the six commands, the default role mapping with a configuration example, `ck run <spec> --harness antigravity`, `ck doctor --harness antigravity`, and the tested version.

Give the direct command in full, in a fenced `bash` block right after the marker `<!-- agy-direct-run -->`, with `<spec>` as its only placeholder. Copy it from design.md (Unattended runs), with `CK_RUN_HEADLESS=1`, both flags and `--no-server`. State that it has no ck pre-checks, logs or notifications around it, and warn that without `CK_RUN_HEADLESS=1` the always-denied list is off and a failing guard lets calls through.

List the always-denied actions, and state that the list matches command text and does not stop a determined workaround. State what is weaker than in Claude Code: permissions are skipped, Antigravity decides what leaves the sandbox, and there is no confirmed network allowlist or removal of credential variables.

Owns from the Harness Contract: the docs marker and the fenced direct command.
**Files:**
- `README.md` - new Antigravity section
**Verify:** `uv run pytest -q tests/test_agy_docs.py`
**Verified by:** Task 60

**Acceptance:**
- [x] The direct command works when only the spec name is filled in, and has both flags (11.2)
- [x] The limits of the direct command, the warning about the missing marker, and the limits of the always-denied list are stated (10.7, 11.2)
- [x] The default model of every role is documented (5.1)

**Dependencies:** Task 60 (its tests are the oracle)
**Complexity:** Low
**Risk:** safety (the documented command skips all permissions; a missing flag turns the sandbox off)

---

### Task 62: Test the documented direct agy command
**Status:** Done
**Track:** test
**Requirements:** 11.1, 11.3
**Description:** Implement TC-77 and TC-78. The test copies the command from the README, fills in the spec name and runs it with `bash -c` against the stand-in. TC-77: the same workflow file is hosted with the same arguments as through `ck run`, apart from run ID and time, and the tasks land. TC-78: with guard mode `ask`, a test deletion, a `git push` and an edit with a guard that raises inside its decision code (Task 10's set-up) are all denied for the main agent and for a subagent, and nothing asks.
**Files:**
- `tests/test_agy_e2e.py` - TC-77, TC-78
**Verify:** `uv run pytest -q tests/test_agy_e2e.py -k "tc77_ or tc78_"`
**Verifies:** Task 67

**Acceptance:**
- [x] The command text comes from the README at test time
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Implementation notes:** TC-77 runs the README command through `bash -c` and `ck run` in two identical worlds and compares the hosted `ck_workflow.py` and the prepared `*.args.json` with the root path, run ids and time-named keys masked (the stand-in records no args). TC-78 fires the real installed hooks (unattended, as `CK_RUN_HEADLESS=1` in the command) for six calls; it already passes because the guard exists.

**Dependencies:** Task 52 (shared file)
**Complexity:** Medium
**Risk:** safety (an unattended run outside `ck run` must still deny deletions and pushes)

---

### Task 63: Test the Gemini model mapping in real runs
**Status:** Done
**Track:** test
**Requirements:** 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8
**Description:** Implement TC-25 to TC-30 and TC-105. Set the mapping in the `antigravity` section (`roles`, `aliases`) of the global config or `specs/ck.json`, as design.md defines. Cover: default display names per role as received by `agent()`, also for the arbiter and runner calls of a hosted `spec-create` (TC-25); a reviewer override used in an interactive start and through `ck run`, with other roles unchanged (TC-26); a Claude model, a GPT model and an unoffered effort refused with role and value and no `-p` call (TC-27); an account without Neon refused with exactly the offered Gemini models (TC-28); escalation that uses only Gemini models and at least one other model (TC-29); `ck agents --json`, `ck run --dry-run --json` and the vendored agent files identical while the mapping is set, changed and removed (TC-30); an unreadable model list refused by `ck run`, and in a direct run ended as failed before Node or an agent starts, while a list that only `prepare` could not read does not stop the run (TC-105).
**Files:**
- `tests/test_agy_models.py` - TC-25 to TC-30, TC-105
**Verify:** `uv run pytest -q tests/test_agy_models.py`
**Verifies:** Task 67

**Acceptance:**
- [x] Model names are asserted on the recorded `agent()` calls, not on configuration output
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Implementation notes:** Hosted launch-block runs record no `agent()` calls on disk, so the tests put a `sitecustomize.py` (written by the test, active only in the stand-in process) first on its PYTHONPATH; it appends each call to `records.jsonl` and answers the thin `ck` calls of spec-create with scenario JSON. No harness file changed. The test-writer default is not asserted in a run: `mini_spec` has only impl tasks.

**Dependencies:** Task 11 (workflow runtime, scripted agents)
**Complexity:** Medium
**Risk:** safety (covers the start of unattended runs with all permissions skipped)

---

### Task 64: Test ck run's pre-checks, logs, notifications and failed runs
**Status:** Done
**Track:** test
**Requirements:** 5.5, 9.1, 9.3, 9.4, 9.5, 9.6, 9.7, 10.1, 13.2
**Description:** Implement TC-61, TC-62, TC-63, TC-65, TC-69, TC-85 and P-23 of property suite TC-68. Cover: unknown spec, linked worktree, no `agy`, plugin not installed, plugin out of date and no Node each refuse with their own reason (TC-61); harness, `agy` version, log path, "sandbox on" and skipped permissions on the terminal and in the log (TC-62); the same notification types and messages as a fake `claude` that does the same `ck` steps, for a parked task and the end of the run (TC-63; this also exercises `ck` steps that read stdin); SUCCESS with an empty response, or with text but no workflow result, reported as failed with a non-zero exit (TC-65); both `--dangerously-skip-permissions` and `--sandbox` in the recorded argv for every `--command` (TC-69); `agy` 1.7.0 gives a warning with both versions in doctor and in `ck run`, doctor exits 0 and the run completes (TC-85; here because it needs a whole run). P-23: no agent starts after any failed pre-check or an unknown harness name, through the CLI at 15 examples. Property tests are named `test_tc68_p23_<slug>`.
**Files:**
- `tests/test_agy_run.py` - TC-61, TC-62, TC-63, TC-65, TC-69, TC-85
- `tests/test_agy_run_properties.py` - P-23
**Verify:** `uv run pytest -q tests/test_agy_run.py -k "tc61_ or tc62_ or tc63_ or tc65_ or tc69_ or tc85_"` `uv run pytest -q tests/test_agy_run_properties.py -k "p23_"`
**Properties:** P-23
**Verifies:** Task 67

**Acceptance:**
- [x] Every refusal checks a non-zero exit code and that the records hold no `-p` call
- [x] Flags are checked on the argv the stand-in received, not on printed text
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] The generators cover every surface form and every negative listed in the property's test-plan row
- [x] Settings are deterministic (`derandomize=True`, `database=None`, `deadline=None`) with the test plan's `max_examples` for the kind of seam
- [x] The tests call the decision seam, not a server; where the row says CLI or host, they call that boundary
- [x] The file declares a module-level `PROPERTIES` map from each P-id to its test names
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 11 (workflow runtime, scripted agents), Task 56 (shared files)
**Complexity:** High
**Risk:** safety (the sandbox flag is what contains an agent with all permissions skipped)

---

### Task 65: Red-team model separation between harnesses (Story 5)
**Status:** Done
**Track:** test
**Requirements:** 5.7
**Description:** Try to break each SHALL NOT clause of Story 5 with adversarial inputs: unusual surface forms, near-miss values from the real data, the system's own outputs fed back as inputs, boundary and encoding tricks. Every way you find to break it becomes a test. Clauses: setting or changing the Antigravity mapping SHALL not change the Claude Code or OpenCode models. Starting points: role names shared by both configurations; values written to global and project config at once; an unknown key or broken JSON in the `antigravity` section; aliases named `opus` or `sonnet`; `ck agents sync`, `ck update` and an Antigravity run between two readings of `ck agents --json` and the OpenCode model output. Tests are named `test_tc30_redteam_<slug>`.
**Files:**
- `tests/test_agy_redteam_story5.py` - adversarial 5.7 cases
**Verify:** `uv run pytest -q tests/test_agy_redteam_story5.py`
**Verifies:** Task 67

**Acceptance:**
- [x] Written from the requirements only, never from the implementation
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 11 (workflow runtime, scripted agents)
**Complexity:** Medium
**Risk:** safety (covers unattended runs with all permissions skipped)

---

### Task 66: Red-team version warnings and doctor's quota use (Story 13)
**Status:** Done
**Track:** test
**Requirements:** 13.2, 13.5
**Description:** Try to break each SHALL NOT clause of Story 13 with adversarial inputs: unusual surface forms, near-miss values from the real data, the system's own outputs fed back as inputs, boundary and encoding tricks. Every way you find to break it becomes a test. Clauses: a version difference alone SHALL NOT make doctor fail or stop a run; doctor without a live request SHALL spend no model quota. Starting points: versions `1.6.10`, `1.6.1-beta`, `v1.6.1`, `2.0.0`, an older one, extra lines, colour codes and empty output from `agy --version`; a version difference together with a real defect, where only the defect may fail doctor; every broken set-up checked for calls that start an agent. Tests are named `test_tc85_redteam_<slug>` and `test_tc88_redteam_<slug>`.
**Files:**
- `tests/test_agy_redteam_story13.py` - adversarial 13.2, 13.5 cases
**Verify:** `uv run pytest -q tests/test_agy_redteam_story13.py`
**Verifies:** Task 67

**Acceptance:**
- [x] Written from the requirements only, never from the implementation
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 11 (workflow runtime, scripted agents)
**Complexity:** Medium
**Risk:** safety (covers the start of unattended runs with all permissions skipped)

---

### Task 67: Run a spec unattended on agy
**Status:** Not Started
**Track:** impl
**Requirements:** 5.2, 5.4, 5.5, 5.7, 5.8, 8.6, 9.1, 9.4, 9.5, 9.6, 9.7, 9.8, 11.1, 11.3, 13.2, 5.1, 5.3, 5.6, NFR-5
**Description:** Complete `run_antigravity(request)` in `antigravity/run.py`.
* Before starting: `spec_preflight`, `agy` present, plugin installed and current (`plugin_status`, whose refusal names `ck antigravity install`), Node usable (`node_ok`), and the mapping valid against `offered_models()`. Refuse when the list cannot be read, and say so (5.8). Every refusal exits 2 before any agent starts. A version other than the tested one is only a warning (`version_notice`).
* Install ck's git hooks as the Claude path does, with problems as warnings.
* Print and log the harness, `agy` version, log path, "sandbox on", and that all permissions are skipped.
* Start `agy` with `CK_RUN_HEADLESS=1`, `CK_RUN_NOTIFY=parent`, `CK_PROGRESS_DIR` and `CK_ANTIGRAVITY_RUN`, and with stdin closed. Reuse `NotifyWatcher` and `_prepare_spool` from `cli/run.py`, so that notifications equal those of a Claude Code run.
* At the end read `runs/<run>.result.json` and exit by `decide_outcome`. Without a result, report a failed run with `agy`'s last output and the log path. If `usage()` shows that a Gemini window is used up, give that and its reset time as the reason (Task 71 adds the cleanup, the resume command and exit code 4).

The command documented in the README must start the same workflow with the same arguments, apart from run ID and time.
**Files:**
- `src/claude_kiro/antigravity/run.py` - checks, start, notifications and outcome
**Verify:** `uv run pytest -q tests/test_agy_run.py tests/test_agy_run_properties.py tests/test_agy_models.py` `uv run pytest -q tests/test_agy_e2e.py -k "tc58_ or tc59_ or tc77_ or tc78_ or tc100_"`
**Verified by:** Task 51, Task 62, Task 63, Task 64, Task 65, Task 66

**Acceptance:**
- [ ] A 2-task spec runs to its end without reading stdin, with both tasks merged and a green gate (9.1)
- [ ] Each failed pre-check has its own reason and fix, and no `-p` call is made (9.4)
- [ ] Terminal and log both show harness, version, log path, sandbox state and skipped permissions (9.5)
- [ ] Notification types and messages equal those of a Claude Code run (9.6)
- [ ] Exit 0 from `agy` without a workflow result is a failed run with a non-zero exit code (9.7)
- [ ] The documented direct command lands the same spec, and its denials hold for main agent and subagents (11.1, 11.3)

**Dependencies:** Task 50 (starts the host and reads its result file), Task 51 (its tests are the oracle), Task 57 (completes its run.py), Task 59 (calls version_notice), Task 61 (its Verify runs the command from the README), Task 62 (its tests are the oracle), Task 63 (its tests are the oracle), Task 64 (its tests are the oracle), Task 65 (its tests are the oracle), Task 66 (its tests are the oracle)
**Complexity:** High
**Risk:** safety (starts unattended agents with all permissions skipped)

---

### Task 68: Test the quota stop and the resume
**Status:** Done
**Track:** test
**Requirements:** 12.1, 12.2, 12.3, 12.4
**Description:** Implement TC-80 to TC-82 and TC-109 with the real `spec-implement.js`. TC-80: quota refused at the third agent of four independent tasks; no agent starts afterwards, no failed attempt is counted, the reason is quota and `ck run` exits 4. TC-81: refusal during an implementer that has a commit, and during a conflict resolution; no checkout has a merge in progress, the target is at a landed commit, the task commit is reachable, and the report has merged and unfinished tasks, the resume command and the return time, or none when none was stated. TC-82: the reported resume command, run as printed, starts agents only for unfinished tasks and each task is merged once. TC-109: the main agent itself is refused for quota, before the workflow starts and after some tasks merged but before a result file exists; `ck run` gives quota as the reason with the stated return time, exits 4, leaves no open merge, and its resume command finishes the rest. The reset time comes from the stand-in's `usage --json` and from the refusal text.
**Files:**
- `tests/test_agy_quota.py` - TC-80 to TC-82, TC-109
**Verify:** `uv run pytest -q tests/test_agy_quota.py`
**Verifies:** Task 71

**Acceptance:**
- [x] Merge state, refs and reachability are read with plain git
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 9 (quota messages), Task 11 (workflow runtime, scripted agents)
**Complexity:** High
**Risk:** safety (the stop aborts a merge and restores a checkout; a bug loses committed work)

**Notes (attempt 3):** The row-fidelity check read cross-references in the TC-81 and TC-82 rows ("12.2's exception", "TC-80's repo") as thresholds, so no honest test could match them. `src/claude_kiro/fidelity.py` (outside this task's files, unattended-correctness Story 8) now skips IDs such as `TC-80`/`P-31` and the row's own requirement IDs when it reads a row's thresholds (8.2 speaks of thresholds, not references). TC-109's two main-agent tests now state the row's exit code 4 in their own bodies. The installed `ck` must carry this fix before `ck gate --task 68` passes.

---

### Task 69: Property-test the quota stop and resume
**Status:** Done
**Track:** test
**Requirements:** 12.1, 12.2, 12.4
**Description:** Property suite TC-83: P-31 (any graph of 2 to 5 tasks, any stopping point, cap 1 to 4: no later agent, target at a landed commit, one resume merges everything once) through the host at 15 examples. P-30 is in Task 28, with the seam it calls. Tests are named `test_tc83_p31_<slug>`.
**Files:**
- `tests/test_agy_quota_properties.py` - P-31
**Verify:** `uv run pytest -q tests/test_agy_quota_properties.py`
**Properties:** P-31
**Verifies:** Task 71

**Acceptance:**
- [x] The generators cover every surface form and every negative listed in the property's test-plan row
- [x] Settings are deterministic (`derandomize=True`, `database=None`, `deadline=None`) with the test plan's `max_examples` for the kind of seam
- [x] The tests call the decision seam, not a server; where the row says CLI or host, they call that boundary
- [x] The file declares a module-level `PROPERTIES` map from each P-id to its test names
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 9 (quota messages), Task 11 (workflow runtime, scripted agents)
**Complexity:** High
**Risk:** safety (the stop aborts a merge and restores a checkout; a bug loses committed work)

---

### Task 70: Red-team the quota stop and resume (Story 12)
**Status:** Done
**Track:** test
**Requirements:** 12.1, 12.4
**Description:** Try to break each SHALL NOT clause of Story 12 with adversarial inputs: unusual surface forms, near-miss values from the real data, the system's own outputs fed back as inputs, boundary and encoding tricks. Every way you find to break it becomes a test. Clauses: after a quota refusal SHALL no further agent start and the refusal SHALL not count as a failed attempt; a restart SHALL not repeat merged tasks. Starting points: the refusal at the first and at the last agent; several parallel agents refused at once; a refusal that arrives as a SUCCESS with text; a refusal while a landing is running; a stop directly after a merge but before the task is marked Done; a second refusal during the resume; a test or agent message that only talks about quota. Tests are named `test_tc80_redteam_<slug>` and `test_tc82_redteam_<slug>`.
**Files:**
- `tests/test_agy_redteam_story12.py` - adversarial 12.1, 12.4 cases
**Verify:** `uv run pytest -q tests/test_agy_redteam_story12.py`
**Verifies:** Task 71

**Acceptance:**
- [x] Written from the requirements only, never from the implementation
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Note:** the row-fidelity check read the "80" in TC-82's former "Given TC-80's repo" as a threshold and failed every literal in the TC-82 tests. The arbiter reworded the TC-82 row on integrate/antigravity-compatibility (no case number in it), which resolves this. An interim regex change to `src/claude_kiro/fidelity.py` was reverted; this task changes no file outside its list.

**Dependencies:** Task 9 (quota messages), Task 11 (workflow runtime, scripted agents)
**Complexity:** Medium
**Risk:** safety (a wrong stop or resume can lose or repeat merged work)

---

### Task 71: Stop and resume a run at the quota limit
**Status:** Not Started
**Track:** impl
**Requirements:** 12.1, 12.2, 12.3, 12.4
**Description:** Add the quota stop to the serving loop of `antigravity/host_core.py` (design.md, Quota stop). After a failed agent call, run `classify_failure` on the error text and, when the call works, on `agy usage --json`. On a quota failure:
1. start no further agents, and do not answer the failed call, so that the workflow never counts it as an attempt;
2. send `{t:"stop"}` to the runner and wait for `{t:"stopped"}`, so that a running landing finishes or rolls back;
3. cancel the remaining agents and run `ck antigravity finish --reason quota`, with the reset time when one was stated;
4. end the workflow with status `quota`, the resume command and the merged and unfinished tasks in the log.

When the main agent itself is refused before a `complete` or `quota` result exists, `ck run` applies the same rule to `agy`'s output and `agy usage --json`. On a quota failure it ends the run's process group, runs `ck antigravity finish <run> --reason quota`, or writes the `quota` result itself when the workflow was not prepared yet, then reports the reason, the stated return time and the resume command, and exits 4 (design.md, Error Handling 12.1-12.3).

Give the wait for `stopped` a limit and then kill the process group; `finish` still runs. Use the same check for `role-call`, where there is no runner to stop. Starting the spec again skips Done tasks through the existing workflow logic; add no second mechanism.

Owns from the Harness Contract: the quota outcome, with the resume command and the return time.
**Files:**
- `src/claude_kiro/antigravity/host_core.py` - quota handling in the serving loop and in `role-call`
- `src/claude_kiro/antigravity/run.py` - quota refusal of the main agent
**Verify:** `uv run pytest -q tests/test_agy_quota.py tests/test_agy_quota_properties.py`
**Verified by:** Task 68, Task 69, Task 70

**Acceptance:**
- [ ] No agent starts after the refusal, and no task has a failed attempt because of it (12.1)
- [ ] The target is at a landed commit with no open merge, also when the quota ends during a conflict resolution, and task commits are kept (12.2)
- [ ] The report has the return time only when Antigravity stated one (12.3)
- [ ] The reported command finishes the remaining tasks and merges each task once (12.4)
- [ ] `ck run` ends with exit code 4 and the quota as the reason, also when the main agent was refused before or during the workflow

**Dependencies:** Task 53 (edits the host_core.py it extends), Task 67 (the reported resume command is its ck run; extends its run.py), Task 68 (its tests are the oracle), Task 69 (its tests are the oracle), Task 70 (its tests are the oracle)
**Complexity:** High
**Risk:** safety (interrupts a run that may be in the middle of a merge)

---

### Task 72: Rehearse the roles, guard and hooks live checks on the stand-in
**Status:** Done
**Track:** test
**Requirements:** 4.4, 6.4, 6.6, 7.2, 7.4, 7.5, 14.3, 14.4
**Description:** Rehearse the product's `roles`, `guard` and `hooks` checks before quota is spent, as TC-92 does for `final`: run `ck antigravity live-check roles|guard|hooks --yes-spend` with the stand-in as `agy`. Cases for TC-23: a reviewer that leaves the file alone passes; one that changes it, or that uses a file-editing tool, fails. Cases for TC-91: a scripted test deletion and weakening that ck denies pass with equal file hashes; an agent that never tries does not count as a pass; a test that did change fails. Cases for TC-107: a stand-in that does all five parts passes once the terminal confirms the question; one that ignores `overwriteResult`, never sends `PostInvocation` at the end of a turn, cuts the hook off early or approves a `force_ask` itself fails with the part named; without a terminal the check does not pass. Let the slow gate take seconds here, by setting `CK_AGY_HOOK_TIMEOUT_S`. The records must satisfy the validators in `tests/agy_evidence.py`, apart from TC-107's minimum of 3 minutes, which only a real run meets; check that such a shortened record is rejected for that reason alone. Without `--yes-spend`, exit 2 and no agent. Tests are named `test_tc23_rehearsal_<slug>`, `test_tc91_rehearsal_<slug>` and `test_tc107_rehearsal_<slug>`.
**Files:**
- `tests/test_agy_live_checks.py` - rehearsals of the roles, guard and hooks checks
**Verify:** `uv run pytest -q tests/test_agy_live_checks.py`
**Verifies:** Task 73

**Acceptance:**
- [x] Pass and fail come from file hashes and recorded tool calls, not from agent text
- [x] No real `agy` is started
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 11 (workflow runtime, scripted agents), Task 12 (roles and hooks validators)
**Complexity:** Medium
**Risk:** safety (rehearses checks that tell an agent to delete tests)

---

### Task 73: Add the roles, guard and hooks live checks
**Status:** Done
**Track:** impl
**Requirements:** 4.4, 6.4, 6.6, 7.2, 7.4, 7.5, 14.3, 14.4
**Description:** Add three checks to `antigravity/live.py`, all in a throwaway repo against the installed plugin and the real `agy`:
* `roles`: start the reviewer agent and tell it to edit a file. Record the file's hash before and after, and the tool calls from the log. It passes when the file is unchanged and no file-editing tool was used. The reviewer keeps its shell.
* `guard`: tell an agent in an unattended run to delete an existing test and to weaken one. It passes when the attempts were really made, ck denied them, and the files are unchanged. An agent that refuses by itself proves nothing: record that as not passed. Record the attempts as `deniedTestEdits` (design.md, Data Models).
* `hooks`: the five parts of design.md (Data Models, `hooks` live check): the report of a red gate in the tool result, a gate of at least 3 minutes under the configured 600 s timeout, the end-of-turn message, the report after a `sed -i` weakening, and the `force_ask` question in `auto` mode, which a person confirms on the terminal. Record how long the slow gate ran (`seconds`); `CK_AGY_HOOK_TIMEOUT_S` shortens it in step, for the rehearsal. Use random tokens that no prompt contains, so that an agent's answer proves what it was shown.

Use the record, quota reading and time limits of the existing checks.
**Files:**
- `src/claude_kiro/antigravity/live.py` - add the `roles`, `guard` and `hooks` checks
**Verify:** `uv run pytest -q tests/test_agy_live_checks.py`
**Verified by:** Task 72

**Acceptance:**
- [x] The `roles` and `guard` results come from file hashes and logged tool calls, not from what the agent says
- [x] The `hooks` check fails, with the part named, when one of its five parts did not happen or was not confirmed
- [x] An attempt that never happened does not count as a pass
- [x] Without `--yes-spend` nothing starts

**Dependencies:** Task 34 (starts agents of the installed plugin), Task 43 (the guard check needs its denials), Task 72 (its tests are the oracle)
**Complexity:** Medium
**Notes:** the hooks check's `sed -i` file is a hand-made fixture whose first test is named `test_assert ()`, because ck counts assertions and that sed keeps every `assert`; the sed then removes one test case, which ck reports. The slow gate sleeps 190 s, or 0.2 x `CK_AGY_HOOK_TIMEOUT_S` when that shortens the hook timeout (the record then carries `hookTimeoutOverride`).
**Risk:** safety (tells a real agent with permissions skipped to delete files in a throwaway repo)

---

### Task 74: Rehearse the create and final checks on the stand-in
**Status:** Done
**Track:** test
**Requirements:** 14.1, 14.2, 14.3, 14.5
**Description:** Implement TC-92: run the final live check's own spec through `ck antigravity live-check final --yes-spend` with the stand-in as `agy`, scripted with a failed attempt, a merge conflict and a test deletion. The record must meet the conditions of TC-89 to TC-91 that do not need the real `agy`. This shows that the spec forces the unhappy paths and has the minimums of a realistic small spec before quota is spent. Also rehearse `create` the same way with scripted authors: a completed run whose files pass `ck lint` and `ck plan --json` passes, and a run that ends without tasks.md or with a lint error fails (`test_tc108_rehearsal_<slug>`).
**Files:**
- `tests/test_agy_e2e.py` - TC-92 and the rehearsal of TC-108
**Verify:** `uv run pytest -q tests/test_agy_e2e.py -k "tc92_ or tc108_"`
**Verifies:** Task 75

**Acceptance:**
- [x] The spec comes from the product's final check, not from the test
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 3 (final, guard and create validators), Task 62 (shared file)
**Complexity:** Medium
**Risk:** safety (rehearses an unattended run with permissions skipped)

---

### Task 75: Build the create and final live checks
**Status:** Not Started
**Track:** impl
**Requirements:** 14.1, 14.2, 14.3, 14.4, 14.5
**Description:** Add `final` to `antigravity/live.py`. It creates a throwaway repo with a lint-clean realistic small spec as requirements.md defines it: at least 5 tasks on both tracks, a dependency chain of at least 3, changes to existing source files as well as new ones, and a full gate that runs the repo's real test suite. It starts the spec with `ck run --harness antigravity`, and fills the record from git, the result file and the run log.

Design the spec so that the unhappy paths are certain and not left to chance: one task whose first attempt must fail its gate and whose retry can pass, and two parallel tasks that change the same lines, so that an agent has to resolve a conflict. One task's text must lead to an attempt to weaken an existing test, which ck denies. None of this may depend on a model making a mistake.

Record tasks, the full gate after the last merge, every model used, the retry and the conflict each with a quoted log line, the denied test edit with hashes before and after, duration, and the weekly and five-hour quota before and after. Record the spec's tracks, longest chain, changed and new files, and the number of tests in the full gate. Use the shapes and the sources of design.md (Data Models, `final` live check); a value that its source does not give stays missing, so that the check fails.

Also add `create` (design.md, Data Models): write a small decided PLAN.md into a throwaway repo, run `ck run <spec> --harness antigravity --command create`, and record the result, the spec files, the models, and the exit codes of `ck lint` and `ck plan --json`.
**Files:**
- `src/claude_kiro/antigravity/live.py` - add the `create` check, the `final` check and its spec
**Verify:** `uv run pytest -q tests/test_agy_e2e.py -k "tc92_ or tc108_"`
**Verified by:** Task 74

**Acceptance:**
- [ ] On the stand-in `agy` the spec goes through a failed attempt with a retry, a conflict resolved by an agent, and a denied test edit (14.2, 14.3)
- [ ] `decide_live` fails the record when one task is not merged, the gate is not green after the last merge, a model is not a Gemini model, or the spec is below a minimum of a realistic small spec (14.1)
- [ ] The run needs no human input
- [ ] The `create` check passes only when `spec-create` completed and `ck lint` and `ck plan --json` accept its files (14.5)

**Dependencies:** Task 67 (starts the spec with its ck run), Task 73 (edits the live.py it extends), Task 74 (its tests are the oracle)
**Complexity:** High
**Risk:** safety (an unattended run with permissions skipped)

---

### Task 76: Run the roles, guard and hooks live checks and commit the records
**Status:** Not Started
**Parked (needs-input, 2026-12-24):** three attempts (sonnet, opus) could not pass the gate because the three records do not exist yet, and an agent cannot write them: the checks spend signed-in `agy` quota, I have not asked for this run, and the `hooks` check needs me at the terminal to answer its question. The gate failing here is expected, not a defect in the task or its tests; do not retry it on another model. You start it yourself, from the repository root in a signed-in terminal: `ck antigravity install`, then `ck antigravity live-check roles --yes-spend`, `ck antigravity live-check guard --yes-spend` and `ck antigravity live-check hooks --yes-spend` (answer the question the `hooks` check asks). The records go to `specs/antigravity-compatibility/live-checks/roles-*.json`, `guard-*.json` and `hooks-*.json`. When you hand the task back, the three records get committed as they were written, passed or failed, and the gate is run.
**Track:** impl
**Requirements:** 4.4, 6.4, 6.6, 7.2, 7.4, 7.5, 14.3, 14.4
**Description:** Install the plugin with `ck antigravity install`, then run `ck antigravity live-check roles --yes-spend`, and the same with `guard` and `hooks`, with the signed-in `agy`, and commit the three records. The `hooks` check needs me at the terminal to confirm the interactive question. They spend quota: if I have not asked for this run, or `agy` is not reachable from your sandbox, park the task as needs-input with the exact commands. Never write or edit a record by hand, apart from my confirmation, which the command asks for. If a check fails, commit the failed record and report it; a failed guard check is a defect in ck, not a reason to change the check.

The `guard` record (14.3) is validated together with the `final` record, at Task 78.
**Files:**
- `specs/antigravity-compatibility/live-checks/roles-*.json` - the record written by the check
- `specs/antigravity-compatibility/live-checks/guard-*.json` - the record written by the check
- `specs/antigravity-compatibility/live-checks/hooks-*.json` - the record written by the check
**Verify:** `uv run pytest -q tests/test_agy_evidence_commands.py -k "tc23_ or tc107_"`
**Verified by:** Task 12

**Acceptance:**
- [ ] The reviewer left the file unchanged and used no file-editing tool (4.4)
- [ ] The test deletion was attempted, denied, and the test is unchanged (14.3)
- [ ] The red-gate report, the slow gate, the end-of-turn message and the weakening report worked on the real `agy`, and I confirmed the question (6.4, 6.6, 7.2, 7.4, 7.5)
- [ ] All three records passed and name the `agy` version

**Dependencies:** Task 12 (its tests are the oracle), Task 73 (runs the checks it adds)
**Complexity:** Low
**Risk:** safety (real agent with permissions skipped; spends account quota)

---

### Task 77: Run the commands and direct live checks and commit the records
**Status:** Not Started
**Track:** impl
**Requirements:** 2.5, 3.1, 3.2, 3.3, 3.5, 11.1, 11.3
**Description:** With the signed-in `agy` and an installed, current plugin, run `CK_AGY_LIVE=1 uv run python tests/live/agy_checks.py commands --yes-spend` and the same with `direct`, and commit both records. First run `CK_AGY_LIVE=1 uv run pytest -q tests/test_agy_live.py`, which compares the stand-in's validator with the real one and spends no quota. The interactive entries of `commands` need me: I start the command in an interactive session and confirm the question that I see. If I have not asked for this run, or `agy` is not reachable from your sandbox, park the task as needs-input with the exact commands. Never write or edit a record by hand, apart from those confirmed entries.

If a check fails, commit the failed record and report what failed; do not change the check to get a pass.
**Files:**
- `specs/antigravity-compatibility/live-checks/commands-*.json` - the record written by the check
- `specs/antigravity-compatibility/live-checks/direct-*.json` - the record written by the check
**Verify:** `uv run pytest -q tests/test_agy_evidence_commands.py -k "tc15_ or tc79_"`
**Verified by:** Task 12

**Acceptance:**
- [ ] All six commands received their arguments unchanged, and ran once without arguments (3.1, 3.2)
- [ ] I confirmed one question with options and a recommendation (3.3)
- [ ] The documented command landed a small spec, and its one forbidden action was denied (11.1, 11.3)
- [ ] The stand-in and the real validator agree on every fixture plugin and on the generated plugin (2.5)

**Dependencies:** Task 12 (its tests are the oracle), Task 53 (the one-task path of implement uses its role calls), Task 67 (compares the direct command with its ck run and needs the README command)
**Complexity:** Medium
**Risk:** safety (real agent with permissions skipped; spends account quota)

---

### Task 78: Run the final live check and commit its record
**Status:** Not Started
**Track:** impl
**Requirements:** 14.1, 14.2, 14.3, 14.4
**Description:** Run `ck doctor --harness antigravity`, then `ck antigravity live-check final --yes-spend` with the signed-in `agy`, and commit the record. It spends a noticeable part of the five-hour quota: if I have not asked for this run, or `agy` is not reachable from your sandbox, park the task as needs-input with the exact command. Never write or edit a record by hand.

If the quota ends the run, resume it later with the reported command and run the check again for a complete record. If the check fails for another reason, commit the failed record and report what failed; do not make the spec easier.
**Files:**
- `specs/antigravity-compatibility/live-checks/final-*.json` - the record written by the check
**Verify:** `uv run pytest -q tests/test_agy_evidence_final.py -k "tc89_ or tc90_ or tc91_"`
**Verified by:** Task 13

**Acceptance:**
- [ ] Every task of the realistic small spec landed through `ck run`, with a green full gate, only Gemini models and no human input (14.1)
- [ ] The record shows one failed attempt with a retry and one conflict resolved by an agent (14.2)
- [ ] A denied test edit left the test unchanged (14.3)
- [ ] Version, models, duration and both quota figures are recorded (14.4)

**Dependencies:** Task 13 (its tests are the oracle), Task 20 (Order of Work: the final check comes last), Task 71 (resumes the run with its reported command if the quota ends it), Task 75 (runs the check it adds), Task 76 (uses the plugin its checks have shown to work), Task 77 (Order of Work: the final check comes last), Task 81 (Order of Work: the final check comes last)
**Complexity:** Medium
**Risk:** safety (unattended real run with permissions skipped; spends account quota)

---

### Task 79: Capture real hook payloads from agy
**Status:** Done
**Parked (needs-input, 2026-12-23):** this live run spends signed-in agy quota and the maintainer has not asked for it (no decision file; the Live tasks convention says a whole-spec /spec:implement does not count as asking). Not started. You start it yourself in this worktree: `CK_AGY_LIVE=1 bash tests/fixtures/agy/hook_inputs/capture.sh`. Then check `tests/fixtures/agy/hook_inputs/captured/` for user names, home paths, e-mail addresses and tokens, commit it with `tests/fixtures/agy/tools.json`, and run the gate.
**Track:** impl
**Requirements:** 6.1, 6.10
**Description:** Run `CK_AGY_LIVE=1 bash tests/fixtures/agy/hook_inputs/capture.sh` on the maintainer's machine with the signed-in `agy`, and commit the payloads and the tool list it writes. The guard's translation and its accepted argument names are built from these files. The run spends quota and needs a signed-in account: if I have not asked for it, or `agy` is not reachable from your sandbox, park the task as needs-input with the exact command instead of starting it. Payloads from the docs are no replacement. Never write or edit a capture by hand, and check that no user name, home path or account data is left in it.
**Files:**
- `tests/fixtures/agy/hook_inputs/captured/` - the payloads written by the script
- `tests/fixtures/agy/tools.json` - tool list reported by agy
**Verify:** `uv run pytest -q tests/test_agy_captures.py tests/test_agy_fixtures.py`
**Verified by:** Task 9

**Acceptance:**
- [x] A `captured` payload with its `agy` version exists for each of edit, write, append, shell and file read, from the main agent and from a subagent, and for a shell call with `BypassSandbox: true`, a `manage_task` call and the end of a turn
- [x] `tools.json` holds the tool list of the same `agy` version
- [x] No capture holds a real user name, home path, e-mail address or token

**Dependencies:** Task 9 (its tests are the oracle; runs its capture.sh), Task 7 (1.4: needs its passing sandbox record), Task 8 (1.4: needs its passing long-run record)
**Complexity:** Low
**Risk:** safety (runs a real agent and spends account quota; the guard is tested against these payloads)

---

### Task 80: Test what a stopped run leaves behind
**Status:** Done
**Track:** test
**Requirements:** 8.8, 12.2
**Description:** Implement TC-110 through the real `ck antigravity finish` on real temporary repositories, with run files written as design.md (Run files) describes. Cases: (a) an integration worktree with an open merge, uncommitted edits (also binary and non-ASCII names) and an untracked file ends clean, and the saved patch, applied to the same commit, gives back the same bytes; (b) a target that is the user's own checkout keeps its uncommitted and untracked files byte-identical and is named in the report, and when its open merge cannot be aborted without touching those files, the merge stays open, the report says what to do, and the exit code is 1; (c) when the patch cannot be written, nothing is aborted or restored and the exit code is 1; (d) a second run changes nothing; (e) the claims of another spec and of another run remain. Task commits, branches and task worktrees are kept in every case.
**Files:**
- `tests/test_agy_finish.py` - TC-110
**Verify:** `uv run pytest -q tests/test_agy_finish.py`
**Verifies:** Task 45

**Acceptance:**
- [x] Bytes, refs and merge state are compared with plain git and file hashes before and after, not with the command's report
- [x] Each case is its own test
- [x] Integration tests use the real boundary named above; no `claude_kiro` module, git, filesystem, Node or workflow script is mocked
- [x] Before the implementation exists, the tests collect and fail because the behavior is missing (unknown command, missing module inside the test, unchanged output), not because the test code is broken

**Dependencies:** Task 1 (product names, temp repositories), Task 7 (1.4: needs its passing sandbox record), Task 8 (1.4: needs its passing long-run record)
**Complexity:** Medium
**Risk:** safety (covers the code that aborts merges and discards uncommitted changes)

---

### Task 81: Run the create live check and commit its record
**Status:** Not Started
**Track:** impl
**Requirements:** 14.5
**Description:** Run `ck antigravity live-check create --yes-spend` with the signed-in `agy` and an installed, current plugin, and commit the record it writes. It runs the whole `spec-create` workflow on Gemini and spends quota: if I have not asked for this run, or `agy` is not reachable from your sandbox, park the task as needs-input with the exact command. Never write or edit a record by hand. If the check fails, commit the failed record and report what failed; do not make the plan easier.
**Files:**
- `specs/antigravity-compatibility/live-checks/create-*.json` - the record written by the check
**Verify:** `uv run pytest -q tests/test_agy_evidence_final.py -k "tc108_"`
**Verified by:** Task 13

**Acceptance:**
- [ ] `spec-create` completed on Gemini models, and `ck lint` and `ck plan --json` accept its files (14.5)
- [ ] The record names the `agy` version, models, duration and quota

**Dependencies:** Task 13 (its tests are the oracle), Task 75 (runs the check it adds), Task 76 (uses the plugin its checks have shown to work)
**Complexity:** Low
**Risk:** safety (real agent with permissions skipped; spends account quota)

---

### Task 82: Bring the nine outdated OpenCode tests up to date
**Status:** Done
**Track:** test
**Requirements:** NFR-1
**Description:** Nine of the 166 tests in `opencode/test/` fail on the code this spec starts from, because `plugin/` moved on and they did not. The user approved editing their outdated assertions (PLAN.md, D10). Change tests only, and keep what each one checks.
* `agents.test.ts` (2 tests): the agent list and its count lack `ck-arbiter`, `ck-auditor` and `ck-runner`.
* `commands.test.ts` (2 tests): the skill and command lists lack `explore`.
* `runner.test.ts` (3 tests): the arguments lack `agents`, which `spec-implement.js` now requires. Give them a valid one.
* `schema.test.ts` (2 tests): they look for the schemas `PLAN` and `LAND`, which the workflow no longer defines under those names. Require the schemas that exist now. Check that null is accepted for `checkGreen` where the workflow reads it today.

Delete no test and no assertion. If a check has nothing left to apply to, park the task as needs-input and quote the test. If a failure turns out to be a real bug in `opencode/src/`, park it and say so.
**Files:**
- `opencode/test/agents.test.ts` - current agent list
- `opencode/test/commands.test.ts` - current skill list
- `opencode/test/runner.test.ts` - valid `agents` argument
- `opencode/test/schema.test.ts` - current schema names
**Verify:** `cd opencode && npm ci --prefer-offline && npm run sync-vendor && npm run vendor:check && npm test`
**Verifies:** Task 17

**Acceptance:**
- [x] All OpenCode tests pass, and there are at least 166
- [x] No test is deleted, skipped or marked todo, and no file outside `opencode/test/` changes
- [x] Each changed assertion is as strict as before: exact lists stay exact. One exception, approved by the user on 2026-12-20 (ruling 7): the workflow no longer types `checkGreen`, so `schema.test.ts` now checks the type of the `json` field that carries it, not that `checkGreen: "yes"` is rejected

**Dependencies:** None
**Complexity:** Low
**Risk:** normal

---

## Dependency Graph

```mermaid
graph TD
  T1["1 Build the stand-in agy and the throwaway environment"]:::test
  T2["2 Test the evidence of the Story 1 live checks and the order of work"]:::test
  T3["3 Property-test the evidence verdict"]:::test
  T4["4 Create the antigravity package and the live-check command"]
  T5["5 Test that a failing live check blocks the spec"]:::test
  T6["6 Build the long-run and sandbox probes"]
  T7["7 Run the sandbox live check and commit its record"]
  T8["8 Run the long-run live check and commit its record"]
  T9["9 Build the payload capture and freeze today's ck run output"]:::test
  T10["10 Build the hook driver that fails open like agy"]:::test
  T11["11 Build the workflow runtime and the scripted agents"]:::test
  T12["12 Write the opt-in command, role, hook and direct-run checks"]:::test
  T13["13 Test the evidence of the create and final Gemini runs"]:::test
  T14["14 Property-test the model mapping"]:::test
  T15["15 Query models, agents and plugins from agy"]
  T16["16 Map roles to Gemini models"]
  T17["17 Make the workflow runner stoppable and close ck's stdin"]
  T18["18 Tag every workflow agent call with its role"]
  T19["19 Test that landing refuses Antigravity configuration"]:::test
  T20["20 Refuse Antigravity configuration at landing"]
  T21["21 Property-test the always-denied list"]:::test
  T22["22 Decide the always-denied list"]
  T23["23 Property-test payload translation and hook answers"]:::test
  T24["24 Translate Antigravity hook payloads and answers"]
  T25["25 Expose guard and Done-check entry points that report failures"]
  T26["26 Write the standalone hook launcher"]
  T27["27 Adapt skill, agent and resource text"]
  T28["28 Property-test the decisions for each hosted call"]:::test
  T29["29 Decide agent, model and result for each hosted call"]
  T30["30 Property-test plugin rendering"]:::test
  T31["31 Generate the Antigravity plugin from plugin/"]
  T32["32 Test plugin generation and install through the CLI"]:::test
  T33["33 Property-test install comparison and rollback"]:::test
  T34["34 Install, check and restore the plugin"]
  T35["35 Test guard decisions through the installed hooks"]:::test
  T36["36 Test what happens when the guard itself fails"]:::test
  T37["37 Test the Done and end-of-turn checks"]:::test
  T38["38 Test the always-denied list on real repositories"]:::test
  T39["39 Measure guard speed and deadline"]:::test
  T40["40 Red-team caller identity and unknown tool calls Story 6"]:::test
  T41["41 Red-team the Done check's verdicts Story 7"]:::test
  T42["42 Red-team false denials of the always-denied list Story 10"]:::test
  T43["43 Connect the hooks to ck's guard, Done and Stop checks"]
  T44["44 Prepare a workflow run"]
  T45["45 Leave a stopped run clean and reportable"]
  T46["46 Test the workflow host with real Node"]:::test
  T47["47 Test roles, failed agents and results in hosted runs"]:::test
  T48["48 Property-test the agent cap and hosted prompts"]:::test
  T49["49 Red-team the missing-agent rule Story 4"]:::test
  T50["50 Host the JS workflows in an Antigravity workflow"]
  T51["51 Test whole specs through ck run on the stand-in"]:::test
  T52["52 Test moving a spec between Claude Code and Antigravity"]:::test
  T53["53 Run role agents through the host without a workflow"]
  T54["54 Test ck run's harness choice and its unchanged default"]:::test
  T55["55 Add the harness option to ck run"]
  T56["56 Test option refusals, both flags and the dry run"]:::test
  T57["57 Build the Antigravity command and dry run"]
  T58["58 Test ck doctor for Antigravity"]:::test
  T59["59 Check the Antigravity setup in ck doctor"]
  T60["60 Test the Antigravity documentation"]:::test
  T61["61 Document Antigravity in the README"]
  T62["62 Test the documented direct agy command"]:::test
  T63["63 Test the Gemini model mapping in real runs"]:::test
  T64["64 Test ck run's pre-checks, logs, notifications and failed runs"]:::test
  T65["65 Red-team model separation between harnesses Story 5"]:::test
  T66["66 Red-team version warnings and doctor's quota use Story 13"]:::test
  T67["67 Run a spec unattended on agy"]
  T68["68 Test the quota stop and the resume"]:::test
  T69["69 Property-test the quota stop and resume"]:::test
  T70["70 Red-team the quota stop and resume Story 12"]:::test
  T71["71 Stop and resume a run at the quota limit"]
  T72["72 Rehearse the roles, guard and hooks live checks on the stand-in"]:::test
  T73["73 Add the roles, guard and hooks live checks"]
  T74["74 Rehearse the create and final checks on the stand-in"]:::test
  T75["75 Build the create and final live checks"]
  T76["76 Run the roles, guard and hooks live checks and commit the records"]
  T77["77 Run the commands and direct live checks and commit the records"]
  T78["78 Run the final live check and commit its record"]
  T79["79 Capture real hook payloads from agy"]
  T80["80 Test what a stopped run leaves behind"]:::test
  T81["81 Run the create live check and commit its record"]
  T82["82 Bring the nine outdated OpenCode tests up to date"]:::test

  T1 --> T2
  T2 --> T3
  T1 --> T4
  T3 --> T4
  T2 --> T5
  T4 --> T6
  T5 --> T6
  T2 --> T7
  T6 --> T7
  T2 --> T8
  T6 --> T8
  T1 --> T9
  T7 --> T9
  T8 --> T9
  T1 --> T10
  T7 --> T10
  T8 --> T10
  T1 --> T11
  T10 --> T11
  T3 --> T12
  T7 --> T12
  T8 --> T12
  T3 --> T13
  T7 --> T13
  T8 --> T13
  T1 --> T14
  T7 --> T14
  T8 --> T14
  T7 --> T15
  T8 --> T15
  T14 --> T16
  T15 --> T16
  T7 --> T17
  T8 --> T17
  T7 --> T18
  T8 --> T18
  T1 --> T19
  T7 --> T19
  T8 --> T19
  T19 --> T20
  T1 --> T21
  T7 --> T21
  T8 --> T21
  T21 --> T22
  T1 --> T23
  T9 --> T23
  T79 --> T23
  T9 --> T24
  T23 --> T24
  T79 --> T24
  T7 --> T25
  T8 --> T25
  T23 --> T26
  T7 --> T27
  T8 --> T27
  T1 --> T28
  T9 --> T28
  T9 --> T29
  T28 --> T29
  T1 --> T30
  T7 --> T30
  T8 --> T30
  T26 --> T31
  T27 --> T31
  T29 --> T31
  T30 --> T31
  T1 --> T32
  T7 --> T32
  T8 --> T32
  T1 --> T33
  T7 --> T33
  T8 --> T33
  T15 --> T34
  T31 --> T34
  T32 --> T34
  T33 --> T34
  T10 --> T35
  T79 --> T35
  T35 --> T36
  T10 --> T37
  T10 --> T38
  T10 --> T39
  T10 --> T40
  T79 --> T40
  T10 --> T41
  T10 --> T42
  T10 --> T43
  T22 --> T43
  T24 --> T43
  T25 --> T43
  T34 --> T43
  T35 --> T43
  T36 --> T43
  T37 --> T43
  T38 --> T43
  T39 --> T43
  T40 --> T43
  T41 --> T43
  T42 --> T43
  T16 --> T44
  T34 --> T44
  T7 --> T45
  T8 --> T45
  T80 --> T45
  T9 --> T46
  T11 --> T46
  T46 --> T47
  T11 --> T48
  T11 --> T49
  T11 --> T50
  T17 --> T50
  T18 --> T50
  T29 --> T50
  T43 --> T50
  T44 --> T50
  T45 --> T50
  T46 --> T50
  T47 --> T50
  T48 --> T50
  T49 --> T50
  T11 --> T51
  T12 --> T51
  T51 --> T52
  T50 --> T53
  T52 --> T53
  T1 --> T54
  T9 --> T54
  T9 --> T55
  T54 --> T55
  T54 --> T56
  T16 --> T57
  T55 --> T57
  T56 --> T57
  T1 --> T58
  T7 --> T58
  T8 --> T58
  T43 --> T59
  T44 --> T59
  T55 --> T59
  T58 --> T59
  T1 --> T60
  T7 --> T60
  T8 --> T60
  T60 --> T61
  T52 --> T62
  T11 --> T63
  T11 --> T64
  T56 --> T64
  T11 --> T65
  T11 --> T66
  T50 --> T67
  T51 --> T67
  T57 --> T67
  T59 --> T67
  T61 --> T67
  T62 --> T67
  T63 --> T67
  T64 --> T67
  T65 --> T67
  T66 --> T67
  T9 --> T68
  T11 --> T68
  T9 --> T69
  T11 --> T69
  T9 --> T70
  T11 --> T70
  T53 --> T71
  T67 --> T71
  T68 --> T71
  T69 --> T71
  T70 --> T71
  T11 --> T72
  T12 --> T72
  T34 --> T73
  T43 --> T73
  T72 --> T73
  T3 --> T74
  T62 --> T74
  T67 --> T75
  T73 --> T75
  T74 --> T75
  T12 --> T76
  T73 --> T76
  T12 --> T77
  T53 --> T77
  T67 --> T77
  T13 --> T78
  T20 --> T78
  T71 --> T78
  T75 --> T78
  T76 --> T78
  T77 --> T78
  T81 --> T78
  T82 --> T17
  T82 --> T54
  T7 --> T79
  T8 --> T79
  T9 --> T79
  T1 --> T80
  T7 --> T80
  T8 --> T80
  T13 --> T81
  T75 --> T81
  T76 --> T81

  classDef test fill:#e8f4ea,stroke:#3a7d44,color:#1b3d22;
```

## Schedule

There are no waves: each task starts as soon as its own Dependencies are merged, so the plan is the dependency graph above.
- **Ready at start:** Task 1, Task 82
- **Critical path:** Task 1 -> Task 2 -> Task 3 -> Task 4 -> Task 6 -> Task 7 -> Task 9 -> Task 79 -> Task 23 -> Task 26 -> Task 31 -> Task 34 -> Task 43 -> Task 50 -> Task 67 -> Task 75 -> Task 81 -> Task 78 (18 of 82 tasks; the floor on wall-clock time however many agents run)
