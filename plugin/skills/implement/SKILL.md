---
description: Implement a spec task, or a whole spec as a workflow (each task starts when its dependencies merge)
argument-hint: [spec-name | task-number] [--model M] [--effort E] [--test-model M] [--review-model M] [--no-review] [--escalate M,M] [--no-workflow]
allowed-tools: Read, Write, Edit, Grep, Glob, Bash, TodoWrite, Workflow, Agent, SendMessage, AskUserQuestion, TaskCreate, TaskUpdate
---

Implement: $ARGUMENTS

# Two Modes

- **A task number** (for example `/spec:implement 3` or `/spec:implement auth 3`): implement that one task yourself, following the Implementation Guidelines below. First run `ck lint <spec> --json`; if a `verify-file` entry has `task == X` (the task you were asked for, `/spec:implement <spec> X`), refuse to start this single-task run and quote that entry's message: the task's **Verify:** names a file that none of its Verified-by test tasks lists, and the fix is in tasks.md, not in the run. A `verify-scope` entry with `task == X` refuses the same way (12.12): quote its message, and say the finding names this task, so the run stops until the arbiter settles it or the spec is fixed. Then, before the first attempt, run the read-only audit (see "Audit before the first attempt" below).
- **A spec with no task number** (for example `/spec:implement auth`, `/spec:implement auth all`, `/spec:implement auth in parallel`): run the whole spec as the `spec-implement` workflow. Tasks start as soon as their dependencies merge. That's the default for a spec. Running this command for a whole spec is my opt-in to the multi-agent workflow; don't ask me before each task.

## Step 0: Hand-off check (whole spec)

Before anything else, and before choosing between the Workflow tool and agent mode, run `ck handoff implement $ARGUMENTS --json` (from where you are now). Only a whole-spec run hands off: the single-task path has no hand-off, so for `/spec:implement 3` or `/spec:implement auth 3` the answer is `handoff: false`. It decides whether this run belongs in the main checkout instead of this isolated session, and answers with one JSON object:
- `handoff: false`: nothing to hand off. Continue with the steps below. Its `interactive` field says whether I am at the session (true) or this is an unattended run (false).
- `handoff: false` and `exitIsolation: true`: this session is isolated in a `.claude/worktrees/` worktree, where Claude Code refuses the run's git and worktree commands. Leave the isolation and run the workflow here, from the main checkout, so I can watch it: call ExitWorktree with `action: "keep"` (nothing is removed), then run every later command from `mainCheckout` (`runBranch`, when set, is the branch ck checked out there so the spec is present). Continue with the steps below. If ExitWorktree is unavailable or reports that no worktree session is active (this session can't leave), run `ck handoff implement $ARGUMENTS --json --force-handoff` instead and follow the hand-off rules below; when you have a Monitor tool, also watch the `follow` command so the run's progress shows here.
- `handoff: true` and `launched: true`: the run now continues in the main checkout under `ck run`. Print `command`, `mainCheckout`, `runBranch`, `follow` (how to watch the log) and `report` to me, then stop. Do nothing else.
- `handoff: true` and `launched: false`, or the command exits non-zero or fails to run: print its `error` and the `manualCommand` it gives, then stop. Never start the run from this session after a failed hand-off.

**Without the Workflow tool.** If the Workflow tool isn't among your tools, or calling it is refused or blocked (some organizations disable it), or I pass `--no-workflow`: run the same steps yourself with the Agent tool and a task list, as `${CLAUDE_PLUGIN_ROOT}/resources/without-workflow-tool.md` describes. Everything else here still applies (agents and their models, lint, plan, merge target, report); only the launch differs. Tell me once that you're running without workflows. Don't ask whether to.

**Audit before the first attempt (single task).** Before the first attempt of a single-task run, and before any attempt on the manual path, we run the read-only audit: a foreground `spec:auditor` agent (`ck-auditor` in vendor mode) reads the tests the task's gate selects against the spec and changes no file. A clean audit lets the task start. An audit problem is a claim, and a claim in this run is a needs-input entry for me: a single-task run has no `ck arbiter` loop, no guard ladder and no confirmation agent. So you quote the problem and the test to me, and wait for my answer before the first attempt. If the audit fails or returns nothing valid, start the task anyway and tell me the audit was missed. The same holds for a guard stop or a test conflict in this run: it is a needs-input entry for me (quote the test and the requirement), never a climb up the guard ladder and never a confirmation agent.

## Agents: Models, Effort, and Review

Each role has a model and effort, resolved by `ck agents --json` (run it first). Defaults: **implementer** Sonnet, medium effort, for impl-track tasks; **test_writer** follows the implementer unless set; **reviewer** Opus, high effort, reviews every task's diff against the spec before it merges, with up to 1 revision round; **fixer** Opus, medium effort, repairs a red target branch; **orchestrator** Sonnet, low effort, runs the mechanical steps (plan, conflict-free merges, gates, re-checks); **resolver** Opus, high effort, resolves merge conflicts. **Escalation** is off by default: `implementer.escalate` (test_writer and fixer follow it unless set; models not above a role's own are skipped) lists bigger models to try, in order, once a task's own budget runs out on its role's model: one extra retry per model after its gate keeps failing, one extra revision per model after blocking review findings survive the rounds, one extra fix per model after a red branch survives the fix. Each escalated attempt keeps the role's effort and starts by reading the previous attempt's `HANDOFF.md` in the task worktree. **Risk routing:** a task tagged `**Risk:** safety` in tasks.md, or whose files match `risk_paths` in `specs/ck.json` (`ck plan`'s `risk` map), starts at `implementer.risky_model` (unset: the top of `escalate`, else the role's model) and is always reviewed at `reviewer.risky_model`/`risky_effort` (Opus, high), whatever `reviewer.model` says; so `reviewer.model` can be cheaper (e.g. Sonnet) for normal tasks. With `implementer.complexity_routing` true, a **Complexity:** High task starts at the first `escalate` model, skipping the cheap one. Escalation then climbs only through models above the starting one; a one-run `--model` overrides the starting tier. My preferences (`ck agents set ...`, global or `--project`) override the defaults; `ck agents` shows the effective values and where each comes from. **Test contracts:** the reviewer of a test-track task also checks every request field, response field and status value the new tests use against design.md's Data Models and API tables, starting from `ck lint <spec> --contracts --task N`; a mismatch blocks. With `reviewer.cross_test` (on by default; `false` turns it off), once every test task of a wave has finished, one more read-only check (at the risky reviewer's settings) compares the merged test files with each other and with design.md. Its blocking findings block: the impl tasks those tests verify are held, and the findings go to a test-fixer; all findings are in the result's `crossTests`.

For this run only, turn what I ask into `--override` arguments to `ck agents --json`:
- `--model X` / `--effort Y` (or in words, "with haiku at low effort"): `implementer.model=X`, `implementer.effort=Y`
- `--test-model` / `--test-effort`: `test_writer.model=…`, `test_writer.effort=…`
- `--review-model` / `--review-effort`: `reviewer.model=…`, `reviewer.effort=…`; `--no-review`: `reviewer.enabled=false`
- `--escalate sonnet,opus` (or in words, "escalate to opus on failure"): `implementer.escalate=sonnet,opus`; `--no-escalate`: `implementer.escalate=none`
- any `role.key=value` I give: pass it through as is.

Models: `sonnet`, `opus`, `haiku`, `fable` (each means the newest model of that family; pass a full ID such as `claude-sonnet-5` only if I name a specific older version) or `inherit` (this session's model). Efforts: `low`, `medium`, `high`, `xhigh`, `max`, or `inherit`. `ck agents` refuses anything else; if it does, ask me rather than guess.

How each mode applies them:
- **Whole spec:** pass the `roles` object from `ck agents --json` as `agents` in the workflow args (step 6).
- **One task:** you can't change your own model mid-session. If the implementer (or the test_writer, for a test-track task) is `inherit` for both model and effort, implement the task yourself as usual. Otherwise launch the Workflow tool with an inline script that runs one `agent()` with that role's `{ model, effort }` (omit any that are `inherit`) and a prompt to implement task N of the spec in the current checkout, following `${CLAUDE_PLUGIN_ROOT}/skills/implement/SKILL.md` from "Implementation Guidelines" on. If the reviewer is enabled and the task's gate passed, the same script then runs a reviewer `agent()` with the reviewer's `{ model, effort }`: it reads the task's changes (`git diff` against where the task started) and the spec, does not edit, and returns approve or blocking findings; on findings, one implementer `agent()` revises them (up to the reviewer's `rounds`) and the reviewer looks again. Apply risk routing the same way: if `ck plan <spec> --json` lists the task as `safety` in `risk` (or complexity routing applies), use the starting model described above for the implementer `agent()`, and the reviewer's `risky_model`/`risky_effort` for the review. Relay the implementation Output and the review verdict to me. Without the Workflow tool, use the Agent tool with the `spec:implementer` / `spec:test-writer` / `spec:reviewer` agent types instead, passing each role's `model` and `effort` on the call (see `${CLAUDE_PLUGIN_ROOT}/resources/without-workflow-tool.md`).

## Whole Spec: The Workflow

1. **Resolve the spec** in `specs/`. If it only exists in `.claude/specs/`, tell me to run `ck migrate` and stop.
2. **Check the setup.** Run `ck --version`; if `ck` is missing, show me its install instructions and stop. Read `specs/ck.json`; if `"verify"` is empty, tell me, since the gate needs it.
3. **Lint the plan:** `ck lint <spec>`.
   - **A dependency cycle or verify-order cycle:** don't launch. Show me the cycle and the suggested relink (for a verify-order cycle: make the task a foundation task with a smoke Verify, and have the test task verify the later task that its tests need). Offer to apply the relink in tasks.md; if I agree, apply it, re-run `ck lint`, and continue. A spec bug like this would otherwise halt the run hours in.
   - **A `verify-file` error** (a task's **Verify:** command names a test file that no task lists in its **Files:**, so its gate could never pass): don't launch. Show me each entry's message and the fix (list the file under the **Files:** of the task that owns it, or correct the **Verify:** command in tasks.md), then stop until it is fixed and `ck lint <spec>` is clean. A single-task run (`/spec:implement <spec> X`) refuses the same way when the entry's task is X.
   - **A `verify-scope` entry** (12.5): `ck lint` simulates a task's gate and finds a suite it would run that cannot pass at that point, so the launch is blocked until it is settled. A whole-spec run does not stop here: the workflow sends each such problem to the arbiter as one claim, re-lints after each fix, and refuses the launch itself while a finding remains (its proposals come back in the result). Quote each entry's message as a `verify-file` entry is quoted. A single-task run refuses when the entry's task is X, as step 1 says.
   - **Dependencies without a stated reason:** list them. Each one serializes the run. Ask whether to drop the ones with no code, data, test, or shared-file reason before launching.
   - **The critical path:** report it, with the number of open tasks. It is the floor on wall-clock time however many agents run.
4. **Plan.** Run `ck plan <spec> --json` and show me a short summary: the tasks remaining, how many are already Done (skipped), how many can start right away, and the critical-path length.
5. **Choose the merge target:**
   - **Default: an integration branch.** Run `ck worktree integration <spec>`. It creates or reuses `<worktree dir>/<spec>-integration` on branch `integrate/<spec>`, branched from the main checkout's current branch, and prints its path. Then set `into` = `integrate/<spec>` and `targetDir` = the absolute path of that worktree (`<worktreeDir from ck plan>/<spec>-integration`). Task worktrees branch from it and every task merges into it, so the main branch is never touched mid-run. I fast-forward main at the end.
   - **If I asked to merge directly:** set `into` = the main checkout's current branch and `targetDir` = the main checkout. The main checkout must have no uncommitted changes to tracked files; if it has some, stop and tell me.
   - **Principles file:** once `targetDir` is set, run `ck -C <targetDir> principles init --commit --json` on the target checkout, so the file the arbiter cites is on the branch the run merges into. If it created the file, tell me so in one line (I can edit it); if the file was already there, say nothing.
6. **Launch.** Without the Workflow tool: follow `${CLAUDE_PLUGIN_ROOT}/resources/without-workflow-tool.md` with the values below (it runs the progress commands itself, with `--mode agents`), tell me it's running and that progress is in the task list, and report as in step 9 when it finishes. Otherwise, first run `ck progress begin <spec> --kind implement --mode workflow --json` and keep its `run` and `etaLine` (a failure prints `run: null`; carry on without them, the run is never held up by progress). Then launch the Workflow tool (a fresh run, not `resumeFromRunId`) with `args` as a JSON object, picking the script by the project's mode first: if `.claude/ck-manifest.json` records `"mode": "vendor"` (copies made by `ck vendor`; the plugin is off there), use `scriptPath` set to the absolute path of `.claude/workflows/spec-implement.js` and don't try the plugin's name. Otherwise use `name: "spec:spec-implement"` (the workflow this plugin ships); only if no workflow by that name is found, fall back to that `scriptPath`, same args.
   ```json
   {
     "spec": "<spec>",
     "brief": "${CLAUDE_PLUGIN_ROOT}/resources/spec-implement-brief.md",
     "root": "<absolute main checkout>",
     "worktreeDir": "<worktreeDir from ck plan>",
     "into": "<target branch>",
     "targetDir": "<absolute checkout that has the target branch>",
     "wave": "<wave from ck plan>",
     "titles": "<titles from ck plan>",
     "tracks": "<tracks from ck plan>",
     "risk": "<risk from ck plan>",
     "complexity": "<complexity from ck plan>",
     "deps": "<deps from ck plan --json>",
     "remaining": "<remaining from ck plan --json>",
     "agentSlots": "<runtime.agentSlots from ck agents --json>",
     "finishFirst": "<run.finish_first from ck agents --json>",
     "interactive": false,
     "maxRetries": 1,
     "onFailure": "continue",
     "maxConcurrent": "<run.max_concurrent from ck agents --json>",
     "fullGateEvery": 10,
     "mergeBatch": 4,
     "agents": "<the roles object from ck agents --json>",
     "arbiterAgent": "spec:arbiter",
     "auditorAgent": "spec:auditor",
     "verifiedBy": "<verifiedBy from ck plan --json>",
     "runnerAgent": "spec:runner",
     "gateWaitMs": "<runtime.bashTimeoutMs from ck agents --json>",
     "progressRun": "<run from ck progress begin>", "etaLine": "<etaLine from ck progress begin>"
   }
   ```
   - **worktreeDir:** copy it from `ck plan` as is. It is where `ck worktree` puts this spec's task worktrees (`specs/ck.json` `worktree_dir`, default `.ck/worktrees`; outside `.claude/`, which Claude Code's Bash sandbox keeps read-only).
   - **runnerAgent:** the lean agent type that runs the thin `ck` calls (plan, land, gate, re-checks): `spec:runner` in plugin mode, `ck-runner` in vendor mode. In vendor mode, if `.claude/agents/ck-runner.md` is missing (run `ck agents sync` or `ck vendor` to restore it), pass `null` and tell me that thin calls will run as default subagents, at a higher cost.
   - **gateWaitMs:** `runtime.bashTimeoutMs` from `ck agents --json`, as a number: the longest timeout this session's Bash tool accepts. The runner holds each full gate in one foreground command of that length. If it is 600000 (Claude Code's 10-minute default) and the spec's full gate takes longer than about 40 minutes, tell me the full gates may end as "could not run", and that setting `BASH_MAX_TIMEOUT_MS` (for example in the `env` block of `.claude/settings.local.json`, then a new session) or launching with `ck run` (which sets it) fixes that.
   - **agents:** see Agents above. Report the roles you passed (implementer, test_writer, reviewer) and the concurrency cap when you tell me it's running.
   - **arbiterAgent / auditorAgent / verifiedBy / agents.arbiter:** `arbiterAgent` is the agent type that rules on claims (a guard stop, a test conflict, a review deadlock, a verify-scope finding), `spec:arbiter` in plugin mode and `ck-arbiter` in vendor mode. `auditorAgent` is the read-only reader of a task's selected tests, `spec:auditor` in plugin mode and `ck-auditor` in vendor mode. `verifiedBy` is the map from each impl task to the test tasks that verify it, copied from `ck plan <spec> --json` as it is. The arbiter's role is `agents.arbiter` from `ck agents --json`, and it travels inside `agents`. In vendor mode, if `.claude/agents/ck-arbiter.md` or `.claude/agents/ck-auditor.md` is missing (run `ck agents sync` or `ck vendor`), pass `null` for that one and tell me its steps will be lost.
   - **risk / complexity:** copy them from `ck plan` as they are. Tell me how many tasks are safety (and which), since they run on the strong model and the risky reviewer. If `ck lint` warned about a task touching a risk path without `**Risk:** safety`, mention it: it is routed as safety anyway, but the tag belongs in tasks.md.
   - **deps / remaining:** copy them from `ck plan <spec> --json` as they are. With `deps` the script decides which tasks are ready itself, instead of asking a planning agent after every task.
   - **agentSlots / finishFirst:** `runtime.agentSlots` and `run.finish_first` from `ck agents --json`. While a review, revision or landing waits for a runtime slot, no new task starts (`finishFirst`); `agentSlots` is how many agents the runtime runs at once.
   - **interactive:** the `interactive` field of the step 0 `ck handoff` answer, passed as the JSON boolean `true` or `false`, not a string: true when I am at the session, false for an unattended run. It decides whether a task still guard-stopped after fable is parked (false) or put to me (true).
   - **onFailure:** by default a failed task doesn't stop the run. Tasks that don't depend on it keep starting, its dependents never start and are reported, and a red target branch always halts. Use `"onFailure": "halt"` if I asked to stop at the first failure.
   - **progressRun / etaLine:** the `run` and `etaLine` fields of `ck progress begin`, as they are (`null` when it printed none). With `progressRun` the workflow's claim, land and plan steps record the run's progress, and the run logs `etaLine` at the start and one ETA line per landing (`ETA unavailable` when there is none). Show me the `etaLine` when you tell me it's running.
   - **mergeBatch:** the most finished tasks landed together in one step (default 4). Pass 1 if I asked for one merge at a time, or if the target's gate is often red (each red batch costs extra gates to find the culprit).
   - **maxConcurrent:** how many tasks may have an implementing agent at work at once; review and the merge queue don't hold a slot. Pass `run.max_concurrent` from `ck agents --json` (null means no cap). If I said the test suite is memory-heavy or asked to go easy on usage, pass a lower number (for example 4) for this run, and mention `ck agents set run.max_concurrent N` to make it stick.
7. **Tell me it's running:**
   - Each task starts as soon as its own dependencies are merged; waves only group the progress display.
   - The plan is re-read from tasks.md on the target at the start, after each landing, and idle-only when nothing is ready and a slot is free (no re-read after every freed slot when deterministic ready exists: the script already knows the dependency graph). If we fix tasks.md mid-run (for example, removing a spurious dependency, committed to the target branch), it takes effect at the next re-read, with no restart.
   - Reviews are wave-batched: each merged wave gets one `review-wave <wave> tasks <ids>` agent over the combined diff for its non-risky tasks, while risky/safety tasks always get an individual `review N` agent (a risky-only wave gets no combined review).
   - Each task agent creates its own worktree (`ck worktree create`) and claims it; a worktree another agent holds is reported as `worktree busy`, never touched.
   - Finished tasks land in batches: when a landing ends, every task waiting to merge (up to `mergeBatch`) lands in one `ck worktree land` step. It prechecks each branch with `git merge-tree` (a conflict never touches the target and goes to the resolver), merges the batch, and runs the task gates of the whole batch once. A red batch is bisected by halving until the culprit is found; the culprit stays off the target and goes to the fixer, the rest merge. The batch size halves after a red batch and grows by one after a green one. The full `ck gate <spec>` runs every `fullGateEvery` merges and once at the end.
   - I can watch with `/workflows`.
8. **Questions while it runs** are for you, the orchestrator. Task agents are told to ignore chat messages and stick to their task.
9. **When it returns,** read `${CLAUDE_PLUGIN_ROOT}/resources/asking-me.md`. If the run needs anything from me, start with the decision brief it describes, before the report below; if the report is long, ask again in one line at the end. Then report:
   - tasks merged, failed (with reasons and blockers), and not started (and why). Take these lists from the result as they are: with `reportSource: "git"` they come from `ck worktree report` (merge commits on the target plus tasks.md there), not from agent claims, so a task is never both merged and failed. With `reportSource: "agents"` the git report was unavailable; say so, and suggest `ck worktree report <spec> --into <branch>` to check;
   - the rulings this run made (the result's `rulings`, listed only when there are any: this run's, never an earlier run's), each with its claim, its ruling number and its outcome, and the `proposedCuts` the run named (each with its story, its weakness and what it saves), which wait for my approval;
   - the `outcome`: `complete`, `blocked` (nothing left could start; `reason` and `blockedOn` say which tasks everything waits on and why, which is a clean stop, not a failure), or `halted`;
   - tests agents believe are wrong, and files touched outside their task;
   - the needs-input tasks and the notification status (see below);
   - the gates (`gates`: every landing, periodic and final gate, attributed per task), the test fixes (`testFixes`: which tests a test-fixer changed, with its proof and review), the run start (`runStart`: claims released and hook problems), the run-end audit (`audit`: unapproved protected-file changes, hook problems and fixture drift; anything but `clean: true` comes first in the report), the live edges added for missing commands (`liveEdges`, to make lasting with `ck relink <spec> --commands --apply`) and the write-set holds (`writeSetHolds`: tasks held because their files overlap a running task);
   - any `crossTests` findings (test files that disagree with each other or with design.md), blocking ones first: they need a test fix before the impl tasks they verify can pass;
   - the timing: total wall-clock, minutes per wave group (dependency levels, a display label only), and the slowest tasks;
   - the landings: how many, their batch sizes and minutes, and which were bisected (and the culprits);
   - if it halted or refused, the reason;
   - the spend: run `ck cost --run <the run's wf_ id>` and quote it. Never estimate spend from the workflow's token counts: they report each agent's final context size and run 7-14x low. If the command is refused or can't read the transcripts (a sandboxed shell can't see ~/.claude), say so; under `ck run`, the run's log ends with the spend once the session exits.
   - run `ck stats collect --run <wf_id> --auto` outside the sandbox and quote the line it prints (where the record went, or why it was skipped; if it failed, quote the retry command it gives). Never let its result change what you report about the run. In agent mode (no `wf_id`, the run was started with `ck stats begin`), run `ck stats collect --agents <run_id> --auto` instead, outside the sandbox, and quote its line the same way.
   - then close the progress run: `ck progress end <spec> --outcome <outcome> [--record <id>] --json` (`outcome` is the result's `outcome`, or `failed` if the workflow errored; `--record` is the record id `ck stats collect` printed, when it printed one). Quote the line it prints and every warning line (`⚠ progress: ...`, `⚠ notification failed: ...`). Never let its result change what you report about the run.

   **Protected landings.** A task whose landing changes protected files is parked, never merged by an agent. Tell me to approve it myself, in my own terminal: `ck worktree approve <spec> <task>` (it shows the files and asks me to type a code), then to resume with `/spec:implement <spec>` and the same `runId`, which the result gives. That approval is the intended path, not a hand repair.

   **Guard stops and parked tasks.** A task whose agent was denied a change to a test or requirement climbs sonnet, opus and fable once each (independent of `implementer.escalate`). If it is still stopped after the top, an unattended run parks it with `ck worktree park`; because I pass `interactive`, a run with me at the session lists it in `needsInput` with `action: 'ask'` instead and parks nothing. A parked or asked task is neither failed nor merged, its dependents do not start, and the independent tasks carry on.
   - Report `needsInput` in its own list, apart from merged, failed and blocked: for each entry the test and the requirement, quoted, the models it escalated through (the entries of `escalated`), and how to resolve it.
   - Report the notification status from `notifications`: how many were sent, each failure with its detail, and when `notConfigured` is true the `hint` (set it once per machine with `ck agents set run.notify_command "<command>"`).
   - For each `needsInput` entry with `action: 'ask'`: if what we discussed earlier settles that the test is right, pick "keep the test and let the agent change the code" yourself and tell me where we settled it. Otherwise ask me, as `${CLAUDE_PLUGIN_ROOT}/resources/asking-me.md` says, with AskUserQuestion (wrap each question: `ck progress event <spec> approval-start --reason question` just before it, `ck progress event <spec> approval-end` as soon as I answer, so my thinking time is not counted as run time), saying in plain words what the test and the requirement each expect, then quoting both from the entry, with the options: keep the test and let the agent change the code, the test is wrong, the requirement is wrong. Record each answer with `ck worktree resolve <spec> <N> --json` and `{"answer": "<my answer>"}` on stdin (for one you picked, the answer says so and where we settled it). If my answer is that the test or requirement is wrong, tell me to change the test or requirement myself from my main session (an agent cannot, the guard stops it), and wait for me to confirm the change before going on. Once every entry is answered, re-run the workflow once (a fresh run: Done tasks are skipped, and every attempt reads the decision note first). Do not re-run more than once; anything still unresolved goes in the report.
   - For `action: 'park'` entries (the run was unattended), tell me how to resolve them: `ck worktree resolve <spec> <N>` with my answer, then `/spec:implement <spec>` again.
   
   Then give me the next step: fix the blockers (or answer the wrong-test questions), then run `/spec:implement <spec>` again. That is a fresh run: Done tasks are skipped and worktrees and the integration branch are reused. Don't use `resumeFromRunId`, because its cached planning steps would be stale.
10. **Landing the integration branch:** once I'm happy (ideally once every task is Done and `ck gate <spec>` passes in the integration worktree), tell me the command to land it: `git merge --ff-only integrate/<spec>` from the main checkout. If main moved in the meantime, use `git merge integrate/<spec>` instead. Afterwards: `git worktree remove <worktree dir>/<spec>-integration && git branch -d integrate/<spec>`. Don't run these yourself unless I ask.

The rest of this file is the single-task guide, which every task agent in the workflow also follows (through `${CLAUDE_PLUGIN_ROOT}/resources/spec-implement-brief.md`).

# Implementation Guidelines

Every task in `tasks.md` has a **Track**:

- **test**: write the tests from `test-plan.md`. They are the oracle for the impl tasks listed under **Verifies:**.
- **impl**: write the code that makes the tests listed under **Verified by:** pass.

"Done" is checked by a machine, not by you. `ck gate` runs the task's verification, and marking a task Done in tasks.md runs it automatically: a failure comes straight back to you. Fix it, or set the task back to In Progress.

## Before Starting

1. **Load the spec context** from `specs/[spec-name]/`:
   - `requirements.md`: the "why", and the numbered criteria your task covers
   - `design.md`: the "how", especially Public Interfaces
   - `test-plan.md`: test levels, infrastructure, and the test cases (TC IDs)
   - `tasks.md`: your task block, its dependencies, and current status

2. **Check prerequisites:** every task under **Dependencies:** is Done. For an impl task this includes its verifying test tasks: their tests must exist before you start.

3. **Mark the task In Progress** in tasks.md (`**Status:** In Progress`), mark it in TodoWrite, and commit: `git commit -m "task [N]: mark in progress"`.

## Test Track Tasks

1. Build what the test plan's **Test Infrastructure** calls for if your task owns it: fixtures, temp databases or containers, a server or CLI harness, factories.
2. Write the test cases listed in your task (TC IDs) **against real boundaries**: the real CLI entry point, a real HTTP test client, a real database (in-memory or temp), real temp directories, real subprocesses. Mock only things the project doesn't own (third-party APIs, clocks, randomness). Never mock the project's own modules, database, or filesystem in an integration test.
3. Target public interfaces from `design.md` and the requirements, not private helpers, so the tests survive refactoring.
   - **Property tests** (your task lists **Properties:** P-n): write each P-n row of `test-plan.md`'s ## Properties section with the library and deterministic settings it names (derandomized or seeded, bounded examples, no example database). Generators cover every surface form and every negative the row lists. Call the decision seam the test plan names, not a server. Declare a module-level `PROPERTIES = {"P-3": "test_name", ...}` map in the test file (JS/TS: `export const PROPERTIES = {...}`); `ck gate` checks every P-n appears in one.
   - **Red-team tasks:** from the requirements only, try to break each SHALL NOT clause with adversarial inputs (unusual surface forms, near-miss values from the real data, the system's own output fed back in). Every break you find becomes a test.
4. Run your **Verify:** command. Before the implementation exists, the tests should **fail for the right reason** (missing behavior, a missing command or endpoint), not because of a syntax error, a broken fixture, or a typo. Fix the test code until that's true.
5. Mark Done. The gate checks that your test files exist and contain test cases. It requires them to pass only once the impl tasks they verify are Done.

## Impl Track Tasks

1. Implement as specified in `design.md`: file paths, interfaces, error handling.
2. Run the verifying tests (the **Verify:** commands of the tasks under **Verified by:**) and your own **Verify:** command. Iterate until they pass.
3. Add unit tests only for pure logic you introduce, if useful. The integration tests from the test track are the real check.
4. **Property failures.** When a property test fails, the library prints a shrunk (minimal) counterexample. Fix the code if the counterexample shows a real bug, which is the usual case. If you believe the property itself or the spec is wrong, stop and report: the property ID, the shrunk counterexample verbatim, what the code decides for it, and your question for me: fix the code, the spec, or the property? **Never silently edit a property**: changing its generators, narrowing its domain, lowering its example count, or dropping it from a PROPERTIES map is weakening a test.
5. **Tests and requirements are not yours to change.** A guard asks me before any edit that deletes tests, removes assertions, adds skip/xfail/only markers, drops a property from a PROPERTIES map, lowers a property example count, or changes existing text in `requirements.md` or `test-plan.md` mid-implementation. If a test seems wrong or contradicts the spec, **stop and tell me**: quote the test, the requirement, and what you think is wrong. Don't edit the test to get a pass, and don't change the code to match a wrong test.

## Granular Commits

Commit after each meaningful milestone, prefixed with `task [N]:` so commits stay attributable when tasks run in parallel:

1. Task marked in progress (tasks.md update)
2. Tests written (test track) or first passing verification (impl track)
3. Core work complete
4. Edge cases and error handling added
5. Task marked Done (tasks.md update)

## Finishing: The Gate

1. Check every acceptance box in your task block that you actually satisfied.
2. Run the gate yourself:
   ```bash
   ck gate [spec-name] --task [N]
   ```
   It checks your acceptance boxes, runs the project verify commands (`specs/ck.json`), your task's **Verify:** commands, and (for impl tasks) the verifying test tasks' commands. It also confirms no existing test was deleted or weakened on this branch, and that the properties your task lists (and, for the whole spec, every P-n in `test-plan.md`) appear in a test file's PROPERTIES map: a warning, or a failure when `specs/ck.json` sets `"properties": "required"`.
3. **Pass:** set `**Status:** Done`, update TodoWrite, and commit: `git commit -m "task [N]: complete - <summary>"`.
4. **Fail:** fix the cause and re-run. If you can't make it pass without weakening a test or changing a requirement, leave the task In Progress and tell me what's blocking it. Stopping with a task In Progress is always fine; claiming Done on a red gate is not.

If `ck gate` reports that no verify commands are configured, tell me, and suggest the right command for `specs/ck.json` (for example `uv run pytest -q`, `npm test --silent`, `go test ./...`).

## Parallel Safety

When running as a subagent via `/spec:spawn-worktree`:
- You have your own copy of tasks.md in your worktree. Only update YOUR task's section.
- Run `ck gate` in your worktree before marking Done; hooks may not be active there.
- An impl task's verifying tests come from test tasks in your Dependencies and are already merged into your branch. If they're missing, stop and report it.

## Spec Sync

If the implementation must deviate from `design.md`:
- Document the deviation and the reason in your task section of tasks.md.
- Update `design.md` if the deviation is intentional.
- Never "sync" by editing `requirements.md` or weakening tests; that needs my decision.

## Output

Provide:
1. Summary of what was implemented
2. Files changed/created, with commit hashes
3. Gate result (paste the `ck gate` output)
4. Any deviations from the spec, and any tests you believe are wrong (with reasoning)
5. Next recommended task: the first of `ck plan <spec> --json`'s `ready` list
