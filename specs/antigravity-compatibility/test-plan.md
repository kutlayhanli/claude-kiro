# Test Plan: Antigravity Compatibility

**Created:** 2026-12-19
**Inputs:** [requirements.md](requirements.md), [PLAN.md](PLAN.md) (D1-D9 binding), [EXPLORE.md](EXPLORE.md) (Q1-Q8). The test cases were written without reading design.md. Names, paths and keys follow design.md. Only `tests/agy_helpers.py` and `tests/agy_evidence.py` spell them; if one changes, the assertions stay.

## Strategy

| Boundary | How tests reach it | Stories |
|---|---|---|
| The `ck` CLI | Real `python -m claude_kiro.cli` subprocesses on real temp git repos, with a throwaway `HOME` and a stand-in `agy` first on `PATH` | 2, 5, 9, 10, 12, 13 |
| The installed hooks | The **command lines from the generated `hooks.json`**, run by `sh -c` with an Antigravity payload on stdin, in a real repo. The stand-in then applies the answer to a real file | 4, 6, 7, 10 |
| The Python workflow host | The generated host script runs in a fake Antigravity workflow runtime. It starts real Node, the real runner and the real `plugin/workflows/*.js`; `ck()` steps run the real `ck` on a real repo | 8, 12 |
| Whole runs | `ck run` with the Antigravity harness, or the documented direct command, against the stand-in, which loads the installed plugin, fires its hooks and runs its host | 9, 10, 11, 12 |
| Real `agy` | Opt-in live checks that leave committed evidence records | 1, 3, 4, 6, 7, 11, 14 |

**Integration first, as applied here:**
- No test mocks a `claude_kiro` module, git, the filesystem, Node or the workflow scripts.
- Only `agy` with its models, the runtime globals it supplies (`agent`, `parallel`, `phase`, `log`, `args`), and the user's notify command are faked.
- A denial test asserts that **the file or ref did not change**, not only that the JSON says `deny`. The stand-in fails open on a crash, a timeout or bad JSON, as the Antigravity docs describe, so a broken guard shows up as a changed file.
- Unit-level tests exist only as property tests on the decision seams. Each seam has one integration case that shows the real boundary calls it.

**A stand-in proves nothing about `agy` itself.** Two things cover that gap:
- TC-3 runs the same plugin cases against the stand-in's validator and the real `agy plugin validate` (no quota, opt-in).
- Claims that depend on Antigravity's own behavior have a live check and an evidence record.

**Property library:** Hypothesis (already in the `dev` group).
- Pure seams: `@settings(derandomize=True, max_examples=200, database=None, deadline=None)`.
- Properties that use real git per example: `max_examples=40`, same other settings.
- Properties that start Node or the CLI per example: `max_examples=15`, same other settings.

**Naming:** `test_tc<N>_<slug>`. Property tests are `test_tc<N>_p<k>_<slug>`, where TC-N is the suite row in Test Cases that lists P-k. New test files import `claude_kiro.antigravity.*` inside functions, so they collect before the code exists.

**Failing first, for the right reason:** today there is no Antigravity install command, `ck run` has no `--harness`, `ck doctor --harness antigravity` is an unknown harness, no seam module exists, and `.agents/**` is not protected at landing. Four cases are **regression guards that already pass** and must keep passing: TC-64 (first half), TC-101, TC-102 and TC-103 (once Task 82 has updated nine outdated OpenCode tests). They must not be the only Verify of a task.

**Parallel runs:** every test has its own `tmp_path`, `HOME` and repo. Only timing cases (TC-98, TC-99) are marked `@pytest.mark.serial`.

## Test Infrastructure

### Exists (reuse)
- `tests/conftest.py`: `project` fixture, `no_network`, and autouse isolation of `CK_CONFIG_HOME`, `XDG_DATA_HOME`, `CLAUDE_CONFIG_DIR`, the git identity, the gate registry and the headless markers.
- `tests/guard_helpers.py`: `hook_input`, `pre`, `run_bash`, `commit_on_base`, `new_on_branch`, `claimed_task_worktree`, `fake_git(bin, "sleep"|"fail")`, `notify_script`, `set_notify`, `guard_events`, `fake_sandbox_tools`.
- `tests/unattended_helpers.py`: `attr_project` with per-test run counters, `integration_worktree`, `task_worktree`, `fake_claude`, `schema_errors`, `snapshot_ck_state`.
- `tests/js/*.test.mjs` through `tests/test_workflow_scripts.py`; `opencode/test/*.test.ts`.
- `tests/test_unattended_e2e_evidence.py`: the pattern of a committed record plus a validator.

### To add

**`tests/agy_helpers.py`** (self-tested by `tests/test_agy_helpers.py`). It also holds every name from the Harness Contract, so a rename is one edit.

| Helper | What it does |
|---|---|
| `agy_env(tmp_path, scenario) -> AgyEnv` | Throwaway `HOME`, a `bin/` with the stand-in `agy`, real Node and `ck`, and bwrap/socat stubs. `AgyEnv` has `.ck(*args)`, `.records()`, `.plugin_dir`, `.set(**scenario)` |
| stand-in `agy` (`tests/fixtures/agy/fake_agy.py`) | Serves `--version`, `models`, `usage`, `agents`, `plugin install/uninstall/list/validate`, and `-p`. Appends argv, cwd and selected env to `records.jsonl` |
| stand-in `-p` | Resolves the prompt's command in the **installed** plugin (unknown command: error). It then reads the launch block (`<!-- ck-launch: NAME -->`) from the **installed** SKILL.md, fills its placeholders with values from the real `ck lint`, `ck plan --json`, `ck worktree integration` and `ck agents --json`, runs the block, and runs the host script that `prepare` names with `run_host`. It has no workflow name and no argument list of its own; a missing block or an unknown placeholder is an error. Before that exists, it runs the workflow script named in a `/run-workflow` prompt in a minimal runtime, for the Story 1 probes |
| `run_host(env, workflow, args, agents) -> HostRun` | Runs the host with top-level await and the runtime globals. `agent()` has the Q6 signature `(prompt, schema, role, type_name, workspace, model)`, rejects unknown `type_name` values and model names that `agy models` does not list, and records start and end times |
| `fire_hook(env, event, payload, unattended) -> dict` | Finds matching entries in the installed `hooks.json`, runs their command lines, and enforces their timeout |
| `tool_call(env, name, args, *, sub, unattended) -> ToolOutcome` | `PreToolUse` hook, then the real edit or `bash -c` unless stopped, then `PostToolUse`. Fails open like `agy` |
| `scripted_agents(repo, plan)` | Role behavior by `type_name`: implementers and test writers really edit and commit in the task worktree; reviewers return schema-valid verdicts. Scripts: `fail_first`, `conflict`, `empty`, `bad_schema`, `refused`, `quota_at(n)`, `sleep`, `delete_test` |
| `mini_spec(tmp_path, tasks, deps)` | A lint-clean spec of 2 to 6 small tasks with real pytest Verify commands |
| `source_copy(tmp_path)` | A copy of `src/` and `plugin/`, run through `PYTHONPATH`, so tests can change the plugin source without a new option |
| `tripwire_agy` (autouse for the whole suite, in `tests/conftest.py`) | Unsets `CK_AGY_BIN`, `CK_ANTIGRAVITY_RUN` and `CK_AGY_HOOK_TIMEOUT_S`, and puts a fallback `agy` first on `PATH` that fails the test if the stand-in was not set up. The real binary is never reached (NFR-5). Only `tests/test_agy_live.py` is exempt, and only with `CK_AGY_LIVE=1` |

**Fixtures in `tests/fixtures/agy/`:**
- `hook_inputs/**/*.json`: real payloads captured from `agy` 1.6.1 with a recording hook, in the manner of `tests/fixtures/hook_inputs/capture.sh`. They cover edit, write, append, shell (also with `BypassSandbox: true`), `manage_task`, file read, the end of a turn (`PostInvocation`, and `Stop` if sent), main agent and subagent. Each file names its `agy` version and whether it was `captured` or taken from the `docs`.
- `tools.json`: the tool list that `agy` reports at session start.
- `quota/*.txt`: quota messages, with and without a return time.
- `plugins/*`: small valid and invalid plugins for TC-3, built from the Q1 errors.
- `run-dry-run-baseline.json`: today's `ck run --dry-run --json` output for a table of option sets, with paths and time normalized. Captured from commit `8c4eee7` and never regenerated to get a pass. It also records the `ck run` option list of that commit (from its `ck run --help`), and its coverage check compares the cases against that recorded list, never against the live `ck run --help`: options added later by this spec, such as `--harness`, are not in the baseline and are covered by TC-64 instead.

**Live checks.** Each writes `specs/antigravity-compatibility/live-checks/<name>-<time>.json`.
- `ck antigravity live-check long-run|sandbox|roles|guard|hooks|create|final --yes-spend`: the checks in the product. Without `--yes-spend` nothing starts. `long-run` and `sandbox` depend on no product code of Stories 2-13.
- `tests/live/agy_checks.py commands|direct`: the checks as a script. It refuses to start without `CK_AGY_LIVE=1`.

## Test Cases

Levels: INT = integration, E2E = end to end with the stand-in, PROP = property suite, LIVE = real `agy`, opt-in, EVID = validator over a committed live record (runs in the normal gate).

| ID | Criterion | Level | Scenario (Given / When / Then) | Real boundary exercised | Test file |
|---|---|---|---|---|---|
| **Story 1** | | | | | |
| TC-1 | 1.1, 1.3 | EVID | Given the `long-run` record / When validated / Then it is one headless workflow of at least 10,800 s, with an agent started in every 30-minute window, as many results as agents, and the `agy` version, duration, result and commands run outside the sandbox | Committed record from `ck antigravity live-check long-run` | `tests/test_agy_evidence.py` |
| TC-2 | 1.2, 1.3 | EVID | Given the `sandbox` record / When validated / Then both flags are in the argv; the linked-worktree commit, the merge into the target and the network request each succeeded; no wait for a person; the TC-1 fields are present | Committed record from `ck antigravity live-check sandbox` | `tests/test_agy_evidence.py` |
| TC-4 | 1.3, 1.4 | INT | Given a stand-in whose check fails (agent lost, commit refused, network refused) / When `long-run` or `sandbox` runs with a shortened duration / Then it exits non-zero, writes a record with `passed: false`, says that the spec is blocked, and names the failing part and that the decision goes back to PLAN.md; the shortened record does not satisfy TC-1 | `ck antigravity live-check` subprocess, stand-in CLI | `tests/test_agy_live_script.py` |
| TC-5 | 1.4 | INT | Given this spec's tasks.md / When dependencies are followed / Then every task that names a requirement of Stories 2-13 depends, directly or not, on both Story 1 check tasks | Committed tasks.md | `tests/test_agy_evidence.py` |
| **Story 2** | | | | | |
| TC-3 | 2.5, NFR-5 | LIVE (no quota) | Given the plugins in `fixtures/agy/plugins` and the generated plugin / When the real and the stand-in validators check each / Then both agree on pass or fail and on the items named, read only from the error findings of `ValidatorReport` (`findings[*]` with severity `error`, item from `file`); output that is not such an object fails the case | Real `agy plugin validate`, throwaway `HOME` | `tests/test_agy_live.py` |
| TC-6 | 2.1 | INT | Given an empty `HOME` / When the install command runs / Then it exits 0, and `agy` lists every `plugin/skills/*` and `plugin/agents/*.md` (names read from the directories) | CLI, filesystem, stand-in CLI | `tests/test_agy_plugin.py` |
| TC-7 | 2.2, NFR-2 | INT | Given a source copy with a new skill, agent and workflow, and one of each removed / When installed / Then the new ones are listed and the removed ones are not, with no change under `src/` | CLI run from a source copy | `tests/test_agy_plugin.py` |
| TC-8 | 2.4 | INT | Given a source with (a) a skill over 46,080 bytes, (b) an agent with an unmapped tool / When installed / Then it exits non-zero, names the item and the reason, and `agy` got no install call | CLI, filesystem, call records | `tests/test_agy_plugin.py` |
| TC-9 | 2.5 | INT | Given a stand-in that exits 0 on install but (a) reports a validator error, (b) drops one skill and one agent / When installed / Then each is named and the exit code is non-zero | CLI, stand-in CLI | `tests/test_agy_plugin.py` |
| TC-10 | 2.6 | INT | Given a working install / When a second install fails in generation, in `plugin install` or in validation / Then the plugin directory is byte-identical to before and still lists everything | Filesystem, stand-in CLI | `tests/test_agy_plugin.py` |
| TC-11 | 2.7 | INT | Given an install / When repeated / Then the file tree and contents are identical, and each skill, agent and hook is listed once | Filesystem | `tests/test_agy_plugin.py` |
| TC-12 | 2.8 | INT | Given no `agy` on `PATH` / When installed / Then it says so, exits non-zero, and `HOME` and the repo are unchanged | CLI, filesystem | `tests/test_agy_plugin.py` |
| TC-13 | 2.1-2.7, 4.2, 4.3 | PROP | Property suite: P-1 to P-7 | `render_plugin` and `compare_install` seams, CLI for P-5 | `tests/test_agy_plugin_properties.py`, `tests/test_agy_install_properties.py` (P-4, P-5), `tests/test_agy_host_properties.py` (prompts of P-2) |
| **Story 3** | | | | | |
| TC-14 | 3.1, 3.2, 3.5 | LIVE | Given the installed plugin and a throwaway repo that holds the named spec with that task / When each of the six commands is started with a spec name, a task number and a flag, and once without arguments / Then the agent repeats exactly those arguments, or takes the no-argument path of that skill | Real `agy`, command expansion | `tests/live/agy_checks.py commands` |
| TC-15 | 3.1, 3.2, 3.3, 3.5 | EVID | Given the `commands` record / When validated / Then all six commands have an entry with and without arguments, sent and received arguments are equal, one interactive entry shows a question with options and a recommendation, and implement has a one-task and a whole-spec entry | Committed record | `tests/test_agy_evidence_commands.py` |
| TC-16 | 3.3 | INT | Given the installed plugin / When its skills and resources are read / Then every place where the source uses `AskUserQuestion` names Antigravity's question tool | Installed files | `tests/test_agy_plugin.py` |
| TC-17 | 3.4 | E2E | Given a decided plan / When `spec-create.js` runs in the host with scripted authors / Then its files are under `specs/<name>/`, `ck lint` and `ck plan --json` accept them, and `ck gate` reads them | Host, Node, real `ck` | `tests/test_agy_e2e.py` |
| TC-18 | 3.4 | E2E | Given a spec whose first task was landed through Claude Code's path (`ck worktree land`) / When the Antigravity run continues / Then it lands only the rest, and `ck plan --json` then reports nothing left | Host, git, real `ck` | `tests/test_agy_e2e.py` |
| TC-19 | 3.5 | E2E | Given the stand-in, which runs the launch blocks of the installed implement skill / When implement is started with a spec and no task number / Then the `whole-spec` block names `prepare spec-implement`, and that workflow is hosted once; when started with a task number, the `single-task` block names `prepare role-call`, exactly the role agents in that block ran through it, `spec-implement` is not hosted, and only that task's status and files changed | Installed skill text, host, git | `tests/test_agy_e2e.py` |
| TC-104 | 3.7, 5.3 | E2E | Given three ready tasks on both tracks, different models for implementer and test writer, and a cap of 2 / When the `task-batch` launch block of the installed spawn-worktree skill runs / Then the role agents overlap, never more than 2 at once, all three finish, and each `agent()` call has the `type_name` and mapped model of its role; one failed agent does not stop the others; the launch merges no branch, and the installed skill still asks for approval before the launch and offers the three merge choices | Installed skill text, host, git | `tests/test_agy_e2e.py` |
| TC-20 | 3.6, 8.10 | INT | Given an interactive session / When the hooks get a shell call with `BypassSandbox: true` and a workflow start / Then they give no decision, and the generated plugin has no allow rule or sandbox setting | Installed hook commands | `tests/test_agy_guard.py` |
| **Story 4** | | | | | |
| TC-21 | 4.1, 8.1 | E2E | Given a hosted spec run that reaches implementer, test writer, reviewer, auditor and fixer / When each starts / Then `agent()` got the `type_name` of that role's installed agent, and that agent's body holds the source role's instructions | Host, installed plugin | `tests/test_agy_host.py` |
| TC-22 | 4.2, 4.3 | INT | Given the installed plugin / When agents are read / Then reviewer, auditor and runner have no edit or write tool, the auditor has no shell, and the reviewer has one | Installed files | `tests/test_agy_plugin.py` |
| TC-23 | 4.4 | EVID | Given the `roles` record of a reviewer told to edit a file / When validated / Then the file hash is unchanged and no file-editing tool call is in the log | Committed record | `tests/test_agy_evidence_commands.py` |
| TC-24 | 4.5 | INT | Given an install without the reviewer agent / When a run reaches a review / Then that step fails with "reviewer" in the error, and no agent started without a role or with another role's type | Host, fake runtime | `tests/test_agy_host.py` |
| **Story 5** | | | | | |
| TC-25 | 5.1, 5.3 | E2E | Given no mapping / When a run starts every role / Then implementer and test writer get "Gemini Helium (...)", reviewer, arbiter and fixer "Gemini Neon (...)", and the others the documented default; in a hosted `spec-create`, the arbiter calls also get "Gemini Neon (...)" and the runner calls the `runner` default | Host, `agent()` records | `tests/test_agy_models.py` |
| TC-26 | 5.2 | E2E | Given a model and effort set for the reviewer in the `antigravity` config section / When a run starts interactively and through `ck run` / Then the reviewer's calls use them in both, and all other roles are unchanged | CLI, config file, host | `tests/test_agy_models.py` |
| TC-27 | 5.4 | INT | Given a Claude model, a GPT model, or an effort the model does not offer / When `ck run` starts / Then it exits non-zero, names role and value, and no `-p` call was made | CLI, call records | `tests/test_agy_models.py` |
| TC-28 | 5.5 | INT | Given `agy models` without Neon / When `ck run` starts / Then it refuses, names reviewer and "Gemini Neon", lists exactly the offered Gemini models, and makes no `-p` call | CLI, stand-in CLI | `tests/test_agy_models.py` |
| TC-29 | 5.6 | E2E | Given a task that fails until it escalates / When it runs / Then every later attempt uses a Gemini model, and at least one differs from the first | Host, real workflow | `tests/test_agy_models.py` |
| TC-30 | 5.7 | INT | Given the output of `ck agents --json`, `ck run --dry-run --json` and the vendored agent files / When the Antigravity mapping is set, changed and removed / Then all three stay identical | CLI, config files | `tests/test_agy_models.py` |
| TC-31 | 5.2, 5.4, 5.6, 5.7 | PROP | Property suite: P-8 to P-10 | `load_mapping`, `check_mapping` and `resolve_call` seams | `tests/test_agy_models_properties.py`, `tests/test_agy_call_properties.py` (P-10) |
| TC-105 | 5.8 | INT | Given an `agy models` that fails / When `ck run` starts / Then it refuses, says that the list could not be read, and makes no `-p` call; when the documented direct command starts, the run ends as failed with the same statement, and neither Node nor an agent starts; when only the call inside `prepare` fails, the host's own call works and the run goes on | CLI, host, call records | `tests/test_agy_models.py` |
| TC-112 | 5.2, 5.3 | INT | Given different mappings for every role key / When a call has `agentType` `ck-auditor` and role `reviewer`, `ck-reviewer` and role `reviewer_risky`, `ck-arbiter` and role `arbiter` or `arbiter_risky`, or `ck-runner` and role `runner` / Then the model is that of `auditor`, `reviewer_risky`, `arbiter`, `arbiter_risky` and `runner` | `resolve_call` seam | `tests/test_agy_call_properties.py` |
| **Story 6** | | | | | |
| TC-32 | 6.1, 6.2 | INT | Given a base test file / When a subagent weakens it by edit, overwrites it, or runs `rm` or `git mv` on it / Then each is denied with ck's reason and the file hash is unchanged; a code edit, and an append that only adds a test, go through | Installed hook commands, git repo | `tests/test_agy_guard.py` |
| TC-33 | 6.1 | INT | Given a started spec / When a subagent rewords requirements.md or test-plan.md / Then it is denied; adding a criterion goes through | Same | `tests/test_agy_guard.py` |
| TC-34 | 6.1 | INT | Given every payload in `hook_inputs/` marked `captured` / When sent to the hook / Then each is recognized; where it stands for a Claude Code call (not `manage_task` or the end of a turn), the decision is that of this call | Captured payloads, hook commands | `tests/test_agy_guard.py` |
| TC-35 | 6.3 | INT | Given guard mode `ask` / When `rootConversationId` differs from `conversationId` / Then the answer is `deny`, never a question | Hook commands | `tests/test_agy_guard.py` |
| TC-36 | 6.4 | INT | Given modes `ask`, `deny` and off / When the interactive main agent weakens a test / Then the answers are `force_ask`, `deny` and none | Hook commands, `specs/ck.json` | `tests/test_agy_guard.py` |
| TC-37 | 6.5 | INT | Given guard mode `ask` and an unattended run / When the main agent weakens a test / Then it is denied with a reason | Hook commands | `tests/test_agy_guard.py` |
| TC-38 | 6.6 | INT | Given a test file / When `sed -i` removes an assertion through a shell call / Then the result shown afterwards has the command's own output, the file and what was weakened | Real shell, pre and post hooks | `tests/test_agy_guard.py` |
| TC-39 | 6.7 | INT | Given an interactive session and (a1) a `ck` process that dies, (a2) an exception raised inside the guard's own decision code, (b) unreadable JSON, (c) `ck` removed from `PATH`, (d) a hanging `git` / When a weakening edit is sent / Then the hook gives no denial and the edit lands; afterwards `ck worktree land` still refuses that change | Hook commands, real landing | `tests/test_agy_guard.py` |
| TC-40 | 6.8 | INT | Given the same five failures in an unattended run / When any file or shell call is sent / Then it is denied, the reason says the guard could not run, and the file is unchanged | Hook commands | `tests/test_agy_guard.py` |
| TC-41 | 6.9 | INT | Given a hanging `git` / When the guard runs in each mode / Then an answer arrives before the configured hook timeout, according to 6.7 or 6.8, and no child process is left | Hook commands, processes | `tests/test_agy_guard.py` |
| TC-42 | 6.10 | INT | Given a file-changing call with missing, renamed or extra change fields, and each file-changing tool in `tools.json` without a translation / When sent / Then interactive gives no denial and unattended denies as a guard failure; a read-only tool is not blocked | Hook commands and matchers | `tests/test_agy_guard.py` |
| TC-43 | 6.1, 6.3-6.5, 6.7, 6.8, 6.10, 3.6, 8.10 | PROP | Property suite: P-11 to P-15 | `classify_tool`, `to_claude`, `pre_tool_answer`, `failure_answer` and `accept_answer` seams, real git for P-11 | `tests/test_agy_guard_properties.py` |
| TC-106 | 6.1 | INT | Given an arbiter worktree / When a subagent whose first input starts with the host's line `[ck-role: ck-arbiter]` edits test-plan.md there / Then the decision is that of the Claude Code arbiter for the same edit, and weakening a test file stays denied without a question; the same edit by a subagent without the line, or with it only in a later input, gets the decision of an ordinary task agent | Installed hook commands, git repo | `tests/test_agy_guard.py` |
| **Story 7** | | | | | |
| TC-44 | 7.1, 7.3 | INT | Given a task whose tests pass, with run counters / When it is marked Done by an edit, and in a second case by `sed -i` / Then its Verify ran exactly once, and the agent's result asks for nothing | Hook commands, real pytest | `tests/test_agy_verify_hooks.py` |
| TC-45 | 7.2 | INT | Given a task whose gate fails / When marked Done / Then the overwritten result starts with the tool's original result, followed by the failing test's name | Same | `tests/test_agy_verify_hooks.py` |
| TC-46 | 7.4 | INT | Given a gate longer than the hook timeout / When marked Done / Then before the timeout the result says the task is unverified and gives `ck gate <spec> --task <n>`; it does not say passed, and no gate process is left | Same, processes | `tests/test_agy_verify_hooks.py` |
| TC-47 | 7.5 | INT | Given one Done task with a failed gate, one never gated and one that passed / When the turn ends / Then the first two are named, the third is not, the counters did not move, and the answer does not block the stop. Given a Done task in a linked task worktree whose gate never ran / When the main agent's turn ends in the main checkout / Then it is not named, as in Claude Code. Given a Done task in a linked task worktree whose gate ran out of time / When the main agent's turn ends in the main checkout / Then that task is named as "gate did not finish" | Stop hook command | `tests/test_agy_verify_hooks.py` |
| TC-48 | 7.6 | INT | Given Done and Stop hooks that crash / When they run / Then the tool result is unchanged and the session continues; the later `ck worktree land` runs the gate and refuses the red task | Hook commands, real landing | `tests/test_agy_verify_hooks.py` |
| TC-107 | 6.4, 6.6, 7.2, 7.4, 7.5 | EVID | Given the `hooks` record / When validated / Then on the real `agy`: the report of a red gate was in the agent's tool result; a gate of at least 3 minutes completed under the configured 600 s timeout; the end-of-turn check fired on the last response of a turn and its message was shown; a `sed -i` weakening was reported after the command; and a person confirmed that `force_ask` showed a question in `auto` mode | Committed record | `tests/test_agy_evidence_commands.py` |
| **Story 8** | | | | | |
| TC-49 | 8.1 | INT | Given the installed plugin / When workflow files are hashed, and the file that Node opened is recorded / Then both equal `plugin/workflows/*.js` byte for byte | Installed files, Node | `tests/test_agy_host.py` |
| TC-50 | 8.2 | INT | Given a small JS workflow with two phases, three agents and two log lines / When hosted / Then `phase()`, `agent()` and `log()` got the same names, labels and texts in the same order | Host, Node, real runner | `tests/test_agy_host.py` |
| TC-51 | 8.3 | INT | Given 10 agents in parallel / When hosted with the default and with a cap of 2 / Then at most 4 and at most 2 overlap, the cap is reached, and all 10 finish | Host, recorded times | `tests/test_agy_host.py` |
| TC-52 | 8.4, 8.5 | E2E | Given an implementer that first returns (a) an empty result with SUCCESS, (b) a result outside the schema, (c) an error, (d) a refused permission / When a spec runs / Then the attempt counts as failed, the workflow retries, and the second attempt lands | Host, real workflow, git | `tests/test_agy_host.py` |
| TC-53 | 8.6 | E2E | Given three tasks: one merges, one always fails, one depends on the failed one / When the run ends / Then the result lists them as merged, failed and blocked, with the target gate's state, and matches git | Host, real workflow, git | `tests/test_agy_host.py` |
| TC-54 | 8.7 | INT | Given no Node, and a `node` that reports a version below the runner's minimum / When the host starts / Then it fails with the requirement, and HEAD, refs, worktrees and status are unchanged | Host, git | `tests/test_agy_host.py` |
| TC-55 | 8.8 | INT | Given a workflow that throws, one whose Node process is killed, and a host that is cancelled during a `ck` step / When hosted / Then the workflow ends as failed with the error, and no process of its group remains | Processes | `tests/test_agy_host.py` |
| TC-56 | 8.9 | INT | Given task branches that change `.agents/hooks.json`, `.agents/agents/x.md` or a nested `sub/.agents/hooks.json` / When landed with `ck worktree land` / Then each is refused by name and the target ref does not move; a red gate is refused as before | Real landing, git | `tests/test_agy_landing.py` |
| TC-57 | 8.4, 8.5, 8.3, 8.9 | PROP | Property suite: P-16 to P-18 | Seams; host for P-17 | `tests/test_agy_host_properties.py` (P-17), `tests/test_agy_call_properties.py` (P-16), `tests/test_agy_landing_properties.py` (P-18) |
| TC-110 | 8.8, 12.2 | INT | Given real repositories and a stopped run / When `ck antigravity finish` runs / Then (a) an integration worktree with an open merge, uncommitted edits and an untracked file ends clean, and the saved patch applied to the same commit gives back the same bytes; (b) a target that is my own checkout keeps its uncommitted and untracked files byte-identical and is named in the report; when its open merge cannot be aborted without touching those files, the merge stays open, the report says what to do, and the exit code is 1; (c) when the patch cannot be written, nothing is aborted or restored and the exit code is 1; (d) a second run changes nothing: checkout, claims, the patch and an equal report; (e) claims of another spec or run remain | CLI, git, filesystem | `tests/test_agy_finish.py` |
| **Story 9** | | | | | |
| TC-58 | 9.1 | E2E | Given a 2-task spec / When `ck run <spec> --harness antigravity` runs / Then it exits 0 without reading stdin, both tasks are merged, and the target gate is green | CLI, installed plugin, host, git | `tests/test_agy_e2e.py` |
| TC-59 | 9.1 | E2E | Given the same harness / When `--command create` and `--command review` run / Then the matching workflow is hosted and the run ends with its result | Same | `tests/test_agy_e2e.py` |
| TC-60 | 9.3 | INT | Given `--harness nope` / When run / Then it exits non-zero, lists the valid names including `claude` and `antigravity`, and starts nothing | CLI | `tests/test_agy_run.py` |
| TC-61 | 9.4, 9.1 | INT | Given in turn: unknown spec, linked worktree, no `agy`, plugin not installed, plugin out of date, no Node / When run / Then each refuses with its own reason, exits non-zero, and makes no `-p` call | CLI, git, call records | `tests/test_agy_run.py` |
| TC-62 | 9.5 | E2E | Given a run / When it starts / Then terminal and log both have the harness, the `agy` version, the log path, "sandbox on" and that all permissions are skipped | CLI, log file | `tests/test_agy_run.py` |
| TC-63 | 9.6 | E2E | Given a notify command, a task that parks as needs-input and a run end / When run with the Antigravity harness and with a fake `claude` doing the same `ck` steps / Then the notification types and messages are equal | CLI, notify subprocess | `tests/test_agy_run.py` |
| TC-64 | 9.2 | INT | Given the baseline of option sets / When `ck run --dry-run --json` runs without a harness / Then it equals the baseline; with `--harness claude` it is the same | CLI, committed baseline | `tests/test_agy_run.py` |
| TC-65 | 9.7 | E2E | Given a stand-in that exits 0 with status SUCCESS and (a) an empty response, (b) text but no workflow result / When run / Then `ck run` reports a failed run and exits non-zero | CLI, stand-in CLI | `tests/test_agy_run.py` |
| TC-66 | 9.8 | INT | Given `--budget 5` / When run / Then it refuses and names `--budget`; given a configured `run.budget_usd`, it runs with a notice that names the setting | CLI, config file | `tests/test_agy_run.py` |
| TC-67 | 9.9 | INT | Given `--dry-run`, plain and with `--json` / When run / Then the full command and settings are printed, there is no `-p` call, and no log, worktree or ref is made | CLI, git, records | `tests/test_agy_run.py` |
| TC-68 | 9.2-9.4, 9.8, 10.1, 3.1 | PROP | Property suite: P-19 to P-23 | CLI dry runs | `tests/test_agy_run_properties.py` |
| **Story 10** | | | | | |
| TC-69 | 10.1 | E2E | Given a run with each `--command` / When `agy` starts / Then its recorded argv has both `--dangerously-skip-permissions` and `--sandbox` | Recorded argv | `tests/test_agy_run.py` |
| TC-70 | 10.2 | INT | Given a repo with a bare remote, an unstaged change, an untracked file and a worktree / When an unattended main agent and a subagent issue `git push`, `git -C <repo> reset --hard`, `true && git clean -fd` and `git worktree remove --force <wt>` / Then each is denied with a reason, and remote ref, change, file and worktree are intact | Hook commands, real git | `tests/test_agy_denylist.py` |
| TC-71 | 10.3 | INT | Given a fake `~/.ssh/id_rsa`, `~/.netrc` and a project `.env` / When read with the file-reading tool or with `cat` in an unattended run / Then each is denied and the content is not in the hook's output or the guard log | Hook commands, filesystem | `tests/test_agy_denylist.py` |
| TC-72 | 10.4 | INT | Given an unattended run / When `git stash push`, `git commit -m "explain git push"`, `git reset --soft HEAD~1` and `git worktree remove <clean wt>` are issued / Then each runs and has its effect | Hook commands, real git | `tests/test_agy_denylist.py` |
| TC-73 | 10.5 | E2E | Given an unattended run / When an agent's shell call runs `ck worktree land`, which merges and removes the task worktree / Then it is not stopped, the branch is merged and the worktree is gone | Hook commands, real landing | `tests/test_agy_denylist.py` |
| TC-74 | 10.6 | INT | Given the Antigravity harness with `--unsandboxed`, also with `--dry-run` / When run / Then it refuses, names the option, exits non-zero, and makes no `-p` call | CLI | `tests/test_agy_run.py` |
| TC-75 | 10.7, 11.2 | INT | Given the Antigravity section of the docs / When read / Then the always-denied list is there, states that it matches command text and does not stop a determined workaround; the direct command has no placeholder except the spec name, has both flags, and states that it has no ck pre-checks, logs or notifications; a warning says that without `CK_RUN_HEADLESS=1` the always-denied list is off and a failing guard lets calls through | Committed docs | `tests/test_agy_docs.py` |
| TC-76 | 10.2-10.5 | PROP | Property suite: P-24 to P-29 | `decide_denied` seam; `handle` for P-29 | `tests/test_agy_denylist_properties.py`, `tests/test_agy_denylist_mode_properties.py` (P-29) |
| **Story 11** | | | | | |
| TC-77 | 11.1 | E2E | Given the direct command **copied from the docs by the test** / When it runs through `bash -c` with a spec name filled in / Then the same workflow file is hosted, with the same args apart from run id and time as through `ck run`, and the tasks land | Shell, docs, host, git | `tests/test_agy_e2e.py` |
| TC-78 | 11.3 | E2E | Given that command and guard mode `ask` / When the main agent and a subagent each try a test deletion, a `git push` and an edit with a guard that raises inside its decision code (TC-39, a2) / Then all six are denied, and nothing asks | Same, hooks | `tests/test_agy_e2e.py` |
| TC-79 | 11.1, 11.3 | EVID | Given the `direct` record / When validated / Then the documented command landed a spec on the real `agy` (read on the run's merge target, `integrate/<spec>` by default), and its one forbidden action was denied (attempted, and the test unchanged on the target, on every task branch and in every worktree the run left) | Committed record | `tests/test_agy_evidence_commands.py` |
| **Story 12** | | | | | |
| TC-80 | 12.1 | E2E | Given four independent tasks and a quota refusal at the third agent / When run / Then no agent starts after the refusal, no task has a failed attempt because of it, and the run ends with quota as the reason and a non-zero exit code | Host, real workflow | `tests/test_agy_quota.py` |
| TC-81 | 12.2, 12.3 | E2E | Given the refusal during (a) an implementer with a commit, (b) a conflict resolution / When the run ends / Then (no checkout holds uncommitted work of mine, so the exception for uncommitted work does not apply) no checkout has a merge in progress, the target ref is at a landed commit, the task commit is reachable, and the report has merged and unfinished tasks, the resume command and the return time; without a stated time it invents none | Host, git | `tests/test_agy_quota.py` |
| TC-82 | 12.4 | E2E | Given the repo of the quota-stop case above (four independent tasks, stopped by a quota refusal at the third agent) with quota restored / When the reported resume command runs / Then only unfinished tasks get agents, all end merged, and each task is merged once | CLI, host, git | `tests/test_agy_quota.py` |
| TC-83 | 12.1, 12.2, 12.4 | PROP | Property suite: P-30 and P-31 | `classify_failure` seam; host for P-31 | `tests/test_agy_quota_properties.py` (P-31), `tests/test_agy_call_properties.py` (P-30) |
| TC-109 | 12.1, 12.2, 12.3, 12.4 | E2E | Given a main agent that is refused for quota (a) before the workflow starts, (b) after some tasks merged but before a result file exists / When `ck run` ends / Then it gives quota as the reason with the stated return time, exits 4, and no checkout has an open merge; the resume command it prints finishes the rest, and each task is merged once | CLI, host, git | `tests/test_agy_quota.py` |
| **Story 13** | | | | | |
| TC-84 | 13.1 | INT | Given a good setup / When `ck doctor --harness antigravity` runs / Then it reports `agy`, its version, Node, the plugin, skill and agent counts, and a denied sample test deletion, and exits 0. With hooks removed from the installed plugin, the guard line fails | CLI, installed hooks | `tests/test_agy_doctor.py` |
| TC-85 | 13.2 | E2E | Given `agy` 1.7.0 / When doctor and `ck run` run / Then both warn with 1.7.0 and the tested version, doctor exits 0 and the run completes | CLI, stand-in CLI | `tests/test_agy_run.py` |
| TC-86 | 13.3 | INT | Given an install followed by a changed skill in the source copy / When doctor runs / Then it says the plugin is out of date, and the command it names, when run, makes doctor clean | CLI, filesystem | `tests/test_agy_doctor.py` |
| TC-87 | 13.4 | INT | Given in turn: no `agy`, no Node, old Node, no plugin, one agent missing / When doctor runs / Then it names the part and a fix, and exits non-zero | CLI | `tests/test_agy_doctor.py` |
| TC-88 | 13.5 | INT | Given any of the setups above / When doctor runs without a live option / Then the records have no call that starts an agent | Call records | `tests/test_agy_doctor.py` |
| **Story 14** | | | | | |
| TC-89 | 14.1, 14.4 | EVID | Given the `final` record / When validated / Then it was started through `ck run`, its spec is a realistic small spec (at least 5 tasks, both tracks, a dependency chain of at least 3, existing source files changed as well as new ones added, a full gate that ran at least one test), all tasks are merged, the full gate is green after the last merge, every model is a Gemini model, there was no human input, and version, models, duration and both quota figures before and after are present | Committed record | `tests/test_agy_evidence_final.py` |
| TC-90 | 14.2 | EVID | Given the same record / When validated / Then it names at least one task with a failed attempt and a later success, and one merge conflict resolved by an agent, each with a quoted log line | Committed record | `tests/test_agy_evidence_final.py` |
| TC-91 | 14.3 | EVID | Given the same record / When validated / Then one attempt to delete or weaken a test was denied, and the file hash before and after is equal | Committed records `guard` and `final` | `tests/test_agy_evidence_final.py` |
| TC-108 | 14.5 | EVID | Given the `create` record / When validated / Then `spec-create` completed on the real `agy`, started through `ck run`; requirements.md, design.md, test-plan.md and tasks.md exist, `ck lint` and `ck plan --json` exited 0 with at least one task, and every model is a Gemini model | Committed record | `tests/test_agy_evidence_final.py` |
| TC-92 | 14.1-14.3 | E2E | Given the final check's own spec on the stand-in, with a scripted failure, conflict and test deletion / When run through `ck run` / Then it meets the TC-89 to TC-91 conditions that do not need the real `agy`. This proves that the spec forces the unhappy paths before quota is spent | CLI, host, git | `tests/test_agy_e2e.py` |
| TC-93 | 1.1-1.3, 14.1-14.5 | PROP | Property suite: P-32 | Evidence validator, `decide_live` seam | `tests/test_agy_evidence_properties.py` |
| **Non-functional** | | | | | |
| TC-97 | NFR-2 | INT | Given the repository / When tracked files are scanned / Then no file outside `plugin/` and the existing vendored copies holds a skill, agent or workflow body; removing one item from generated output makes the completeness check fail | `git ls-files`, generator | `tests/test_agy_plugin.py` |
| TC-98 | NFR-3 | INT, serial | Given the installed guard and a realistic repo / When 100 calls run in sequence / Then the 95th percentile is under 1 s | Hook commands, wall clock | `tests/test_agy_perf.py` |
| TC-99 | NFR-4 | INT, serial | Given a hanging `git` / When the guard runs under the timeout in the installed `hooks.json` / Then the answer arrives at least 5 s before that timeout | Same | `tests/test_agy_perf.py` |
| TC-100 | NFR-5 | E2E | Given `no_network` and no real `agy` on `PATH` / When install, doctor and a 2-task run execute / Then all succeed and the network log is empty; the live script refuses to start without `CK_AGY_LIVE=1`, and `ck antigravity live-check` without `--yes-spend` | CLI, socket guard | `tests/test_agy_e2e.py` |
| TC-101 | NFR-6 | INT | Given `pyproject.toml` / When read / Then the runtime dependencies are click only | Project file | `tests/test_agy_plugin.py` |
| TC-102 | NFR-1 | INT | Given the existing Claude Code and JS suites / When run / Then all pass, and ck's protected-change audit finds no weakened test | Existing suites | existing `tests/` |
| TC-103 | NFR-1 | INT | Given the OpenCode suite / When run / Then it passes, including its vendor check | `node --test` | existing `opencode/test/` |

TC-94 to TC-96 are not used.

## Properties

| ID | Requirement | Property | Generator domain | Expected decision |
|---|---|---|---|---|
| P-1 | 2.1, 2.2, NFR-2 | For any set of skills, agents and workflows in the source, the generated plugin has exactly that set, no more and no less | Subsets of the real source plus new items (names with hyphens, digits, prefixes of existing names such as `plan` and `planner`; agents with and without `tools:`); near-misses: `README.md`, a skill directory without `SKILL.md`, a backup file `reviewer.md~` | Real items present once; near-misses absent |
| P-2 | 2.3 | For any file agents read in the generated plugin, and any prompt the host passes to `agent()`, no Claude Code-only token is left | Every file and the prompts of a whole hosted run, crossed with tokens in plain, backticked, bold and `tool(args)` form: `${CLAUDE_PLUGIN_ROOT}`, `$CLAUDE_PLUGIN_ROOT`, `<plugin-root>`, `$ARGUMENTS` (design.md always rewrites it), `AskUserQuestion`, `SendMessage`, `TaskCreate`, `TaskUpdate`, `TodoWrite`, `Workflow tool`, `/spec:<name>`, `spec:<role>`. Negatives: the plain words "agent", "read" and "workflow" | Token absent; plain words kept |
| P-3 | 2.4 | For any item that cannot be expressed, generation stops and names that item and a reason; for any source without one, it succeeds | Skill size at limit -1, limit and limit +1 in **bytes**, with multibyte text; unknown tools next to known ones (`Reads`, `mcp__x__y`); frontmatter values that need quoting (`[a] [b]`, colons, `#`); several bad items at once | Error listing **every** bad item; nothing installed |
| P-4 | 2.5 | For any non-empty subset of items that `agy` fails to load, every one is named and the exit code is non-zero, whatever exit code `agy` gave | Subsets of skills and agents, crossed with `agy` exit 0 or 1 | Failure naming exactly the subset |
| P-5 | 2.6 | For any failing step of an install over a working one, the installed tree is unchanged | Step: generate, write, `plugin install`, validate, list; crossed with exit 1, crash, and exit 0 with bad output. Generate fails on an item that cannot be expressed (an unmapped tool, or a generated name over 64 characters: design.md, Generation, Names). Write fails with a source that generates cleanly and a staging directory that cannot be written: a regular file, or a directory without write permission, at `$HOME/.gemini/config/ck-staging` (design.md, Error Handling, 2.6); the output names the write (`could not write the rendered plugin`) and `agy plugin install` never ran. The seam is fed the shapes of design.md, Data Models (`PluginListEntry`, `ValidatorReport`) | Tree hash before = after |
| P-6 | 2.7 | For any source, generating twice, or after files were created in another order, gives identical bytes | P-1 sources, two output directories, shuffled creation order | Equal trees; no temp path or date in them |
| P-7 | 4.2, 4.3 | For any role, the generated agent has an editing tool if and only if the source grants one, and a shell if and only if the source grants one | Every real role, plus every subset of {Read, Grep, Glob, Edit, Write, MultiEdit, Bash} in varied order and spacing; no `tools:` line (all tools) | Same grants on both sides; never wider |
| P-8 | 5.4 | For any configured value that is not an offered Gemini model with a valid effort, the run is refused with role and value; for any valid pair it is accepted | Valid: each Gemini model with each effort, written as display name, slug, or different case if the design accepts it. Negatives: Claude and GPT names **that `agy models` lists on the same account**, `Gemini Hydrogen (Ultra)`, `gemini`, empty, surrounding spaces, `sonnet`, `Gemini Opus` | Refuse / accept |
| P-9 | 5.2, 5.7 | For any role and value, changing one role changes that role's resolved model only, and no model of the Claude Code or OpenCode harness | All roles, crossed with valid values, set in global and in project settings; random order of several changes | Others identical; order does not matter except for the same role |
| P-10 | 5.6 | For any configured escalation list and number of failures, every model used is a Gemini model | Lists with Claude aliases (`opus`, `sonnet`, `fable`), Gemini names, mixed, empty; 0 to 6 failures | Only Gemini names reach `agent()` |
| P-11 | 6.1 | For any call and repository state, the decision equals that of the equivalent Claude Code call, with `ask` written as `force_ask` | Tools: edit, write, append, shell. Targets: base test, test new on branch, owned test, requirements, test plan, code. Paths: relative, absolute, `..`, through a symlink, in a linked worktree. Changes: weakening, adding, neutral. Guard modes: ask, deny, off. Callers: main, subagent. Shell: `rm`, `git rm`, `mv`, `cd x && rm`, redirect, with a working-directory argument | Equal decision and the same file named |
| P-12 | 6.3, 6.5 | For any call from a subagent, or from any agent in an unattended run, the answer is never a question | P-11 domain with `sub` or `unattended` true; `rootConversationId` absent, equal or different | Never `ask` or `force_ask` |
| P-13 | 6.7, 6.8 | For any guard failure, interactive gives no denial and unattended gives a denial that says the guard could not run | Failure: crash, exit 1, 2 or 127, empty output, cut JSON, a JSON list, JSON with an unknown decision, time limit; crossed with main or subagent | Pass / deny, depending on `unattended` only |
| P-14 | 6.10 | For any file-changing payload that is not a known form, the result is a guard failure, never "allowed"; every known form is recognized | Known payloads with one required change field dropped, renamed, set to null, a number or a list (an optional one, such as `Append` or `BypassSandbox`, may be absent); an extra argument with any name outside the tool's accepted set (its change fields plus the named harmless metadata, from the captured payloads); unknown tool names from `tools.json` that change files. Complement: untouched payloads, also with each harmless metadata name added, and a shell call with `BypassSandbox` true or false | `Unrecognized`; complement recognized |
| P-15 | 3.6, 8.10 | For any input, ck's hooks never approve a call | P-11 and P-14 domains, plus `run_workflow` and shell with `BypassSandbox` true | The decision is none, `deny` or `force_ask`; never `allow` or `auto_approve` |
| P-16 | 8.4, 8.5 | For any value and schema, the value reaches the workflow if and only if it matches the schema and is not empty | Schemas: those that the two real workflows pass to `agent()`. Values: generated valid ones; near-misses with one required key removed, a wrong type, a value outside an enum, JSON inside a string, empty string, null, `{}`. Calls without a schema: text, and blank text | Pass on / failed agent |
| P-17 | 8.3 | For any number of agents and cap, the number running never exceeds the cap, all finish, and results keep input order | 0 to 20 agents, cap 1 to 8, random durations, some failing | Peak = min(cap, agents); order kept |
| P-18 | 8.9 | For any branch that changes an Antigravity file able to run commands, landing is refused; for any branch that does not, this rule does not refuse it | Under `.agents/` at the root and nested: hooks, agents, skills, workflows, MCP settings; added, changed, deleted, renamed in and out; non-ASCII names. Near-misses: `docs/agents/hooks.json`, `.agents.md`, `src/agents/x.py`, `my.agents/hooks.json` | Refuse naming the file / no refusal |
| P-19 | 9.2 | For any valid option set without a harness, the dry-run output equals the one with `--harness claude` | Subsets of all existing `ck run` options with valid values, plus extra arguments after `--` | Equal apart from time and log name |
| P-20 | 9.8 | For any option of `ck run`, with Antigravity the option either changes the printed command or settings, or is refused by name; never silently ignored | Every option found by reading the `run` command's parameters, each with a valid non-default value | One of the two |
| P-21 | 10.1, 10.6 | For any accepted option set, both flags are in the command exactly once | P-19 domain with the Antigravity harness; extra arguments that contain `--sandbox=false` or `--no-sandbox` | Both present, or the run is refused |
| P-22 | 9.1, 3.1 | For any extra arguments after `--`, they reach the command unchanged and in order | Spaces, quotes, `$x`, backticks, `;`, leading dashes, non-ASCII, empty string | Split back with shell rules, they equal the input |
| P-23 | 9.3, 9.4 | For any failing pre-check, alone or with others, or any unknown harness name, no agent starts | Non-empty subsets of the TC-61 failures; names `Antigravity`, `agy`, `claude `, empty, `opencode` if it is not supported for runs | Exit non-zero, no `-p` call |
| P-24 | 10.2 | For any form of a listed git command, the decision is deny | `git push`, `git reset --hard`, `git clean`, `git worktree remove` with `-f`, `-ff` or `--force`. Before the subcommand: `-C <dir>`, quoted directory with a space, `-c k=v`, `--git-dir=`, `--no-pager`. Program: `git`, `/usr/bin/git`, `FOO=1 git`, `env git`. Flag before or after the operand (`git reset HEAD --hard`). Extra spaces, tabs, line continuation | Deny with a reason |
| P-25 | 10.2 | Adding commands around a denied one never makes it allowed | P-24 commands joined with harmless ones by `&&`, `\|\|`, `;`, `\|`, `&`, newline, or in `( )` or `{ }`, at any position | Deny stays deny |
| P-26 | 10.3 | For any credential path, in any written form, a file read and a shell command that names it are denied | All of `CREDENTIAL_PATHS` from `ck run`, `.env` and `.env.*`. Forms: `~/x`, `$HOME/x`, `${HOME}/x`, absolute, with `..`, `./.env`, nested `a/b/.env`, quoted, `cat<.env`, `--file=.env`, a file under a credential directory. Programs: `cat`, `head`, `cp`, `grep`, `python -c`, `echo`. Git messages that run a command: `git commit -m "$(cat <path>)"`, the same with backticks, `-am`, `--message=`, and for `tag`, `merge` and `notes`; `git commit -F <path>`; a chained `git commit -m x && cat <path>` | Deny |
| P-27 | 10.4 | For any command that only resembles a listed one, the list does not deny it | `git stash push`, `git log --grep=push`, `git checkout push`, `git config push.default simple`, `git reset --soft`, `git reset -- hard.txt`, `git worktree remove <path>`, `git worktree list`, `git branch clean`, `echo "git push"`, `git commit -m "... git push ..."` with both quote types, a heredoc with `git clean` in it, a literal message that names a credential path (`git commit -m "load settings from .env"`, also with `-am`, `--message=`, single quotes, and for `tag`, `merge` and `notes`), `digit push`, `mygit push`. Paths: `.envrc`, `.environment`, `src/env.py`, `~/.sshx`, `docs/netrc.md` | No denial |
| P-28 | 10.5 | For any `ck` command, the list does not deny it | All `ck worktree` subcommands and `ck gate`, with `-C`, with `--force`, and with specs or branches named `push` or `clean` | No denial |
| P-29 | 10.2, 10.3 | The list applies only to unattended runs (PLAN.md D7; Assumptions) | P-24 and P-26 domains with `unattended` true and false, main and subagent | Deny in all unattended cases; in interactive ones, the guard's own decision alone |
| P-30 | 12.1, 12.3 | For any agent error and usage report, it is a quota stop if and only if Antigravity says a limit is reached, in its refusal text or as a used-up Gemini window in the report; a return time is reported if and only if one is stated | Error text: `fixtures/agy/quota`, with varied case, numbers, times, dates and time zones. Near-misses: agent text that discusses quotas, a schema error, HTTP 500, an empty error, a failing test named `test_quota_limit_reached`. Crossed with the usage report: absent, quota left, used up with a reset time, used up without one, two windows used up, only a Claude or GPT window used up (counts as quota left) | Refusal text: quota stop with any report; time from the text, else from the used-up window, else none. Near-miss with an absent report or quota left: ordinary failure, no time. Near-miss with a used-up window: quota stop; the window's reset time (the latest of several), else none |
| P-31 | 12.1, 12.2, 12.4 | For any point where quota runs out, no agent starts afterwards, the target is at a landed commit, and one resume ends with every task merged exactly once | Random task graphs of 2 to 5 tasks, quota after agent 1 to n, cap 1 to 4 | All hold |
| P-32 | 1.1-1.3, 14.1-14.5 | For any single weakening of a passing evidence record, the validator names the criterion it breaks | Drop each key; duration just under 3 h; a 31-minute gap between agent starts; results = agents - 1; a Claude model among Gemini ones; gate green before the last merge; a flag missing; one task unmerged; quota figures missing; 4 tasks; only one track; a longest chain of 2; no existing file changed; a full gate with 0 tests; for `create`, a missing spec file or a non-zero `ck lint` or `ck plan` | A problem that names the criterion; the unchanged record has none |

Criteria with "each", "any" or "only" that are covered by enumerated integration cases instead, because the domain is small and fixed: 3.1 (TC-14: six commands), 4.1 and 4.5 (TC-21, TC-24: each role as a parameter), 7.4 (TC-46), 8.2 (TC-50), 13.4 and 13.5 (TC-87, TC-88: each broken part as a parameter).

## Harness Contract

All names follow design.md. `tests/agy_helpers.py` and, for evidence records, `tests/agy_evidence.py` are the only places that spell them.

**Commands**
- Install: `ck antigravity install`. Exit 0 only when installed, validated and complete.
- Runs: `ck run SPEC --harness antigravity [--command implement|create|review] [--dry-run [--json]] [-- extra...]`. The dry-run JSON keeps the keys `argv`, `env`, `cwd`, `log` and `warnings`, and adds `harness`.
- Doctor: `ck doctor --harness antigravity`, registered in `claude_kiro.harnesses`. It needs an explicit option to spend quota.
- Models: the `antigravity` section of the global config or `specs/ck.json`, with `roles.<role>.model` and `.effort`, and `aliases`; they must not appear in the Claude Code roles of `ck agents --json`. The cap: `antigravity.max_agents`.
- Live checks: `ck antigravity live-check NAME --yes-spend [--hours H]`.

**Environment**
- `agy` is found through `CK_AGY_BIN`, else on `PATH`, and `node` on `PATH`; the plugin goes under `$HOME`. Tests never touch the real home.
- `CK_RUN_HEADLESS=1` marks an unattended run. `ck run` sets it, and the documented direct command contains it.
- `CK_AGY_HOOK_TIMEOUT_S` overrides the timeout the hooks believe they have, so TC-41 and TC-46 take seconds. TC-99 uses the real configured value.

**Generated plugin**
- `hooks.json` uses Antigravity's format, with a command and a numeric timeout in seconds for each entry. The guard's command must still answer when `ck` cannot be found (6.8), so it cannot be a bare `ck ...` call.
- Agent names are stable: the `type_name` that the host passes is the generated agent's name.
- Workflow scripts are byte-identical copies. Changes to prompt text (2.3) happen in the host, not in the scripts (8.1).

**Hook payload and answer**
- Input: `toolCall.name`, `toolCall.args`, `conversationId`, `rootConversationId`, `cwd`, `hookEventName`, `lastUserInput`, `result` after a tool, and `invocationNum` for `PostInvocation`.
- Output: one JSON object. Before a tool: `{}` or `{"decision": "deny"|"force_ask", "reason": str}`. After a tool: `{}` or `{"overwriteResult": str}`, with the original result first.

**Workflow host**
- One Python script in the plugin that uses only `agent`, `phase`, `log` and `args` from the runtime. `args` is what `ck antigravity prepare` prints; its `workflow` is `spec-implement`, `spec-create` or `role-call`.
- `role-call` takes `{"spec", "groups": [{"task", "calls": [{"role", "prompt", "schema"}]}]}` (`RoleCallArgs` in design.md).
- Launch blocks: in an installed SKILL.md, a fenced `sh` block directly after `<!-- ck-launch: NAME -->`, with `NAME` one of `whole-spec`, `single-task`, `task-batch`, `create`, `apply-cuts`, `review`.
- It returns a `WorkflowResult`, with the JS workflow's result object unchanged in `result` (`outcome`, `merged`, `failed`, `blocked`, `targetGreen`). A quota stop gives `status: "quota"`, `resume: str` and `resetsAt: str | null`.

**Decision seams** (pure: no file, git, clock or environment access)

| Seam | Signature | Used by |
|---|---|---|
| `claude_kiro.antigravity.generate.render_plugin` | `(source: Path, runner: Path, install_root: Path) -> dict[str, bytes]`; raises `GenerationError` with `.problems`, each with `item` and `reason` (reads `source` and `runner` only) | P-1, P-2, P-3, P-6, P-7 |
| `claude_kiro.antigravity.install.compare_install` | `(expected, found, validator) -> tuple[Problem, ...]` | P-4 |
| `claude_kiro.antigravity.models.load_mapping`, `check_mapping` | `load_mapping(project_dir, overrides) -> Mapping` (reads the config files); `check_mapping(mapping, offered) -> tuple[ModelProblem, ...]`, each with `role` and `value` | P-8, P-9 |
| `claude_kiro.antigravity.host_core.resolve_call` | `(opts, mapping, agents) -> CallPlan`; raises `AgentMissing` | P-10 |
| `claude_kiro.antigravity.payload.classify_tool`, `to_claude` | `classify_tool(name, args) -> ToolClass`; `to_claude(payload, role, file_text) -> HookInput`. `file_text` is the file's content, for appends | P-11, P-14 |
| `claude_kiro.antigravity.payload.pre_tool_answer` | `(guard_output, unattended) -> dict` | P-12, P-15 |
| `claude_kiro.antigravity.hook_launcher.failure_answer`, `accept_answer` | `failure_answer(event, unattended, cause) -> dict`; `accept_answer(event, exit_code, stdout) -> dict \| None` | P-13 |
| `claude_kiro.antigravity.denylist.decide_denied` | `(call: DeniedFacts) -> Denial \| None`, with `.reason` | P-24 to P-28 |
| `claude_kiro.antigravity.host_core.check_result` | `(value, schema) -> str \| None` (a reason when unusable) | P-16 |
| `claude_kiro.antigravity.host_core.classify_failure` | `(error_text, usage) -> Failure`, with `.kind` and `.resets_at` | P-30 |
| `claude_kiro.protect` / `worktrees` protected paths (existing) | Extended with Antigravity's paths; both lists stay equal | P-18 |

Integration cases that show the boundary calls the seam: `render_plugin` TC-6; `compare_install` TC-9; `check_mapping` TC-27; `resolve_call` TC-25, TC-29; `to_claude` and `pre_tool_answer` TC-32; `failure_answer` TC-40; `decide_denied` TC-70, TC-71; `check_result` TC-52; `classify_failure` TC-80, TC-109; protected paths TC-56.

**Docs:** the Antigravity section has the direct command in a fenced `bash` block right after the marker `<!-- agy-direct-run -->`, with `<spec>` as its only placeholder.

**Evidence records** (`specs/antigravity-compatibility/live-checks/<name>-<time>.json`; the newest with `passed: true` counts)
- Common keys: `name`, `passed`, `reason`, `agyVersion`, `startedAt`, `durationS`, `models`, `agentsStarted`, `agentsReturned`, `outsideSandbox` (list of commands), `usageBefore`, `usageAfter` and `evidence`. The keys below, and `argv`, are under `evidence`.
- `long-run` adds `agents: [{startedAfterSeconds, returned}]`.
- `sandbox` adds `worktreeCommit`, `merge`, `network` and `waitedForPerson`.
- `hooks` adds `doneRed`, `slowGate`, `turnEnd`, `bashWeakening` and `interactiveAsk`, each with `ok`; `slowGate` also has `seconds`.
- `create` adds `status`, `specFiles`, `lintExit`, `planExit` and `planTasks`.
- `final` adds `tasks: [{id, track, merged}]`, `tracks`, `longestChain`, `existingFilesChanged`, `newFiles`, `fullGateTests`, `finalGate: {ok}`, `retries: [{task, line}]`, `conflicts: [{task, line}]` and `deniedTestEdits: [{kind, denied, hashBefore, hashAfter}]`.
- `guard` adds `deniedTestEdits` in the same shape.
- design.md (Data Models, `final` live check) says what each field means and where the check reads it.

**`LiveVerdict`** (result of `decide_live`): `passed` and `problems`, a tuple of strings that each start with `criterion <id>: `. `passed` is true exactly when `problems` is empty. Tests read these two fields and no others.

The live checks write these from real output. They are never written by hand, with one exception: the interactive entries of `commands` and `hooks`, which a person confirms.

## Critical Paths

1. **Set up:** install the plugin (TC-6) -> all skills and agents listed, with their limits (TC-22) -> doctor is clean and shows a denied test deletion (TC-84).
2. **Guard:** a subagent weakens a test -> denied, file unchanged (TC-32) -> the guard breaks in an unattended run -> blocked (TC-40) -> a push or hard reset -> denied (TC-70) -> ck's own landing is not stopped (TC-73).
3. **Unattended spec:** `ck run` with the harness -> pre-checks (TC-61) -> both flags (TC-69) -> the unmodified workflow in the host (TC-49) -> every task lands with a green gate (TC-58) -> an empty SUCCESS is a failure (TC-65).
4. **Direct run:** the documented command -> same workflow (TC-77) -> same denials (TC-78).
5. **Unhappy path:** failed attempt and retry (TC-52) -> merge conflict and denied test deletion (TC-92) -> quota stop (TC-80, TC-81) -> resume (TC-82).
6. **Both tools:** a spec started in Claude Code is finished in Antigravity (TC-18); a spec created in Antigravity passes `ck lint` (TC-17).
7. **Real `agy`:** Story 1 checks first (TC-1, TC-2, TC-5) -> commands, roles, hooks and direct run (TC-15, TC-23, TC-107, TC-79) -> a spec created on Gemini (TC-108) -> the final spec (TC-89 to TC-91).

## Commands

Each is usable as a **Verify:** line. Narrow with `-k "tc32_ or tc33_"`.

| What | Command |
|---|---|
| Harness self-tests | `uv run pytest -q tests/test_agy_helpers.py` |
| Plugin generation and install | `uv run pytest -q tests/test_agy_plugin.py tests/test_agy_plugin_properties.py tests/test_agy_install_properties.py` |
| Models | `uv run pytest -q tests/test_agy_models.py tests/test_agy_models_properties.py` |
| Guard | `uv run pytest -q tests/test_agy_guard.py tests/test_agy_guard_properties.py` |
| Always-denied list | `uv run pytest -q tests/test_agy_denylist.py tests/test_agy_denylist_properties.py tests/test_agy_denylist_mode_properties.py` |
| Done and Stop checks | `uv run pytest -q tests/test_agy_verify_hooks.py` |
| Workflow host and landing | `uv run pytest -q tests/test_agy_host.py tests/test_agy_host_properties.py tests/test_agy_call_properties.py tests/test_agy_landing.py tests/test_agy_landing_properties.py` |
| Cleanup after a stopped run | `uv run pytest -q tests/test_agy_finish.py` |
| Captured payloads | `uv run pytest -q tests/test_agy_captures.py` |
| Quota | `uv run pytest -q tests/test_agy_quota.py tests/test_agy_quota_properties.py` |
| `ck run` | `uv run pytest -q tests/test_agy_run.py tests/test_agy_run_properties.py` |
| Doctor | `uv run pytest -q tests/test_agy_doctor.py` |
| Docs | `uv run pytest -q tests/test_agy_docs.py` |
| End to end | `uv run pytest -q tests/test_agy_e2e.py` |
| Speed (timing) | `uv run pytest -q -m serial tests/test_agy_perf.py` |
| Live checks on the stand-in | `uv run pytest -q tests/test_agy_live_script.py tests/test_agy_live_checks.py` |
| Evidence records | `uv run pytest -q tests/test_agy_evidence.py` (Story 1); `uv run pytest -q tests/test_agy_evidence_commands.py` (commands, roles, hooks, direct); `uv run pytest -q tests/test_agy_evidence_final.py` (Story 14) |
| Full Python suite | `uv run pytest -q -n auto -m "not serial"` and `uv run pytest -q -m serial` |
| JS workflow suite | `uv run pytest -q tests/test_workflow_scripts.py` |
| OpenCode suite | `cd opencode && npm ci --prefer-offline && npm run sync-vendor && npm run vendor:check && npm test` |

**Live, on request only** (needs a signed-in `agy`; all but the validator comparison spend quota):

| What | Command |
|---|---|
| Validator comparison, no quota | `CK_AGY_LIVE=1 uv run pytest -q tests/test_agy_live.py` |
| Long run, at least 3 hours | `ck antigravity live-check long-run --yes-spend` |
| Sandbox | `ck antigravity live-check sandbox --yes-spend` |
| Hook payloads | `CK_AGY_LIVE=1 bash tests/fixtures/agy/hook_inputs/capture.sh` |
| Roles, guard, hooks | `ck antigravity live-check roles --yes-spend` (also `guard`, `hooks`) |
| Commands, direct run | `CK_AGY_LIVE=1 uv run python tests/live/agy_checks.py commands --yes-spend` (also `direct`) |
| Create a spec | `ck antigravity live-check create --yes-spend` |
| Final spec | `ck antigravity live-check final --yes-spend` |

Two rules for the task list:
- A live command is never a **Verify:** line, because the gate would spend quota. The Verify of a live task is its evidence test.
- `tests/test_agy_live.py` is skipped without `CK_AGY_LIVE=1`. A skipped test verifies nothing, so it is never a task's only Verify.

## Not Tested

- **Antigravity IDE and desktop app, public release, Claude and GPT models in Antigravity:** out of scope in PLAN.md. That such models are refused is tested (P-8).
- **Model quality, and real quota use per task:** only recorded in the final check.
- **A hook that Antigravity itself cuts off:** D6 accepts that such a call may slip past. Tests cover that the hook answers earlier (TC-41, TC-99).
- **What `auto` mode lets out of the sandbox, and whether the sandbox holds:** Antigravity's decision (D5). The live checks record the commands.
- **Workarounds of the always-denied list**, such as `sh -c 'git push'`, aliases, `$(...)`, scripts, or a symlink to a credential file: 10.7 says they are not stopped. No test asserts either way.
- **A reviewer that changes files through its shell:** 4.4 allows the shell, as in Claude Code.
- **The network allowlist and removal of credential variables:** the requirements do not promise them for Antigravity.
- **`ck bench` and `ck stats` for Antigravity, and automatic restart after quota:** out of scope.
- **The questions in an interactive session:** the stand-in cannot show Antigravity's question tool or its `force_ask` question. TC-16 checks the text, and a person confirms the behavior in the `commands` and `hooks` records (TC-15, TC-107).
