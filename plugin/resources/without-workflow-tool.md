# Running the spec workflows without the Workflow tool

`/spec:create`, `/spec:review`, `/spec:implement` and `/spec:spawn-worktree` normally hand their multi-agent work to the Workflow tool. Some accounts don't have it: it's missing from your tools, or calling it is refused or blocked by policy. Then you run the same steps yourself, as the orchestrator, with the **Agent** tool and a **task list**. Use this file only in that case, or when I pass `--no-workflow`. Don't call the Workflow tool to find out: if it isn't in your tool list, it's unavailable.

<plugin-root> below is the claude-kiro plugin directory: the parent of the `resources/` directory this file is in. <!-- plugin-only -->
The workflow scripts in `<plugin-root>/workflows/` stay the source of truth for what each agent is told. Read the script, build each prompt the way the script would (substituting its args), and send it with the Agent tool. Keep your own context small: act on each agent's report, and don't read agent transcripts.

## Agent types: model and effort per role

Each role has an agent type, and each Agent call carries the role's `model` and `effort` from `ck agents --json` (with the run's `--override`s, as in /spec:implement; leave out any that are `inherit`). The `orchestrator` role has no agent type: here you do its steps yourself. The reviewer type has no edit tools. Use them as `subagent_type`:

| Work | `subagent_type` |
|---|---|
| impl-track task, its retry, its revision after review | `spec:implementer` |
| test-track task, its retry, its revision | `spec:test-writer` |
| red target branch | `spec:fixer` |
| merge conflict | `spec:resolver` |
| review of a task's diff | `spec:reviewer` |
| spec-create agents (requirements, design, reviewers, refuters) | `general-purpose` (the session's model, as in the workflow) |

Two more types exist for the Workflow path: `spec:arbiter` (rules on claims) and `spec:auditor` (the read-only audit before a task's first attempt). On this path there is no arbiter loop, so you never start a `spec:arbiter`; you start a `spec:auditor` only for the audit described below.

If these types are unknown to this session, use `general-purpose` with the same `model` and `effort`, and tell me once.

## Run id and Agent descriptions

Agent-mode analytics groups a run's agents by a run id that goes into each Agent call's `description`. Before the first Agent call of a run, run `ck stats begin --kind <kind> --spec <spec> --into <into> --json` outside the sandbox. `<kind>` is `implement` for /spec:implement and /spec:spawn-worktree, `create` for /spec:create and `review` for /spec:review. `<into>` is the target branch (leave `--into` out when there is none). The JSON object's `run_id` is the id that replaces `<run_id>` below.

Write each description exactly as one of these templates, with only `<run_id>`, `<N>` (a task number) and `<k>` (a positive number) filled in:

| Agent type | Description | Used for |
|---|---|---|
| `spec:implementer` or `spec:test-writer` | `[ck:<run_id>] implement task <N>` | first attempt at a task |
| same | `[ck:<run_id>] implement task <N> retry <k>` | retry or escalation number `k` (attempt `k + 1`) |
| same | `[ck:<run_id>] revise task <N> round <k>` | revision after review round `k` |
| `spec:reviewer` | `[ck:<run_id>] review task <N> round <k>` | review of a task's diff |
| `spec:resolver` | `[ck:<run_id>] resolve task <N>` or `[ck:<run_id>] resolve task <N> round <k>` | merge conflict |
| `spec:fixer` | `[ck:<run_id>] fix <k>` | red target branch, attempt `k` |
| `spec:fixer` | `[ck:<run_id>] fix task <N> attempt <k>` | task red on landing, attempt `k` |
| `general-purpose` | one of the create templates below | spec-create and spec-review agents |

The create templates, one per step of the spec-create workflow (use the step literal after the marker):

- `[ck:<run_id>] create requirements`
- `[ck:<run_id>] create design`
- `[ck:<run_id>] create test-plan`
- `[ck:<run_id>] create impl-track`
- `[ck:<run_id>] create test-track`
- `[ck:<run_id>] create link`
- `[ck:<run_id>] create review fidelity`
- `[ck:<run_id>] create review grounding`
- `[ck:<run_id>] create review implementability`
- `[ck:<run_id>] create review verification`
- `[ck:<run_id>] create refute fidelity`
- `[ck:<run_id>] create refute grounding`
- `[ck:<run_id>] create refute implementability`
- `[ck:<run_id>] create refute verification`
- `[ck:<run_id>] create snapshot`
- `[ck:<run_id>] create revise`
- `[ck:<run_id>] create consistency 1`
- `[ck:<run_id>] create consistency 2`
- `[ck:<run_id>] create cleanup`

If `begin` failed or printed no id, use the same descriptions without the `[ck:<run_id>] ` prefix (for example `implement task <N>`) and never stop or retry the run because of it. Such agents carry no marker, so ck never collects that run. Backfill does not cover it either: backfill reads only runs from before agent-mode analytics existed.

When the report is composed, the last step of the run is the collect, outside the sandbox: run `ck stats collect --agents <run_id> --auto` and quote the line it prints (where the record went, or why it was skipped; if it failed, quote the retry command it gives). Never let its result change what you report about the run. If `begin` failed, there is no collect: end the report with this line in place of the collect step: `⚠ ck stats begin failed: this run is not recorded in ck stats`

No readable transcripts (this harness): the Agent tool here leaves no transcript home for `ck` to scan, so a plain `--agents` collect finds nothing. Supply the rows yourself: write a JSON list to a file, one object per agent — `label` (with the `[ck:<run_id>]` marker exactly as the description template above), plus `model`, `tokens`, `startedMs`, `ms`, `state`, `agentType` when known, and run `ck stats collect --agents <run_id> --from-json <file> --auto`. Unknown figures stay unknown (omit the key); the record is partial, with `transcripts-supplied` in its missing list and cost from estimates where model and tokens are known.
## Progress and ETA

Run the progress commands yourself, with the same events and fields the Workflow scripts' prompts carry (`<spec>` is the spec or feature name, `<key>` the run key). Progress never holds the run up: a command that fails or prints no JSON is ignored, and a missing `eta` shows as `ETA unavailable`.

1. **Begin**, right after `ck stats begin` and before the first Agent call: `ck progress begin <spec> --kind <kind> --mode agents --json`. Keep its `run` as `<key>` and show me its `etaLine` first, as the Workflow's `etaLine` start line (`ETA unavailable` when there is none).
2. **Claims.** Every task, retry, revision, land-fix and resolve prompt claims with `ck -C <worktree> worktree claim <spec> <N> [--takeover] --progress-run <key> --progress-event <kind> --progress-model <model or inherit> --attempt <k>`. `<kind>` is `task-start` for the first attempt (`--attempt 1`), then `retry`, `revision`, `landfix` or `resolve` for that kind of prompt, and `escalation` instead when the attempt runs on a model from the role's ladder; `--attempt` is the attempt number and `--progress-model` the Agent call's `model`.
3. **Landing.** Land with `ck worktree land <spec> <N...> --into <into> --gate --install --release --progress-run <key> --json`. After each landing show me the `eta` field of its JSON as one line (`ETA unavailable` when it is missing or not a string).
4. **Plan.** When tasks have failed, plan with `ck plan <spec> --json --exclude <ids> --progress-run <key> --failed <ids>`, the failed task numbers.
5. **Failures and waits.** When a task fails, run `ck progress event <spec> task-failed --run <key> --task <N>`. Around every question you put to me with AskUserQuestion run `ck progress event <spec> approval-start --run <key> --reason question` before it and `ck progress event <spec> approval-end --run <key>` after my answer.
6. **/spec:create and /spec:review phases.** At the start of each phase of the spec-create script (each agent of that phase), run `ck progress event <spec> phase-start --phase "<title>" --run <key>`, and as the last step of each such agent `ck progress event <spec> step-end --phase "<title>" --run <key> --json`; copy the `eta` of that JSON into the agent's answer and show it to me when the phase's last agent returns.
7. **End**, after the report is composed and `ck stats collect --agents <run_id> --auto` has run: `ck progress end <spec> --outcome <outcome> [--record <id>] --json`. Quote the line it prints and every warning line it prints.

## Lint errors that stop the run

Before a whole-spec run, run `ck lint <spec> --json`. A `verify-file` entry (a task's **Verify:** command names a test file that no task lists in its **Files:**) means its gate could never pass: refuse to start the run, show me each entry's message and tell me to fix tasks.md, as the command's step 3 says. A single-task run (`/spec:implement <spec> X`) refuses to start the same way when a `verify-file` entry has `task == X`: quote that entry's message and do not launch the task.

A `verify-scope` entry (12.5) blocks a launch too. We have no `ck arbiter` loop on this path, so a manual launch with a `verify-scope` finding stops and shows me the findings, each with its message and task, quoted as a `verify-file` entry is. A single-task run refuses when the finding's task is X, the same way.

## Test writers and fixtures

When a test-track task writes a fixture by hand rather than capturing it from a real system, its agent labels it with `ck fixtures mark <path> --handcrafted "<why>"`. Tell every test writer this in its prompt: a recorded fixture with no capture metadata and no label is a blocking finding in the task's review (`ck fixtures status <spec> --task <N> --json` lists the unlabeled ones; put each in the review prompt as a blocking finding).

## Translating a script

| In the script | With the Agent tool |
|---|---|
| `agent(prompt, { schema })` | One Agent call with that prompt. Append: "End your answer with one JSON object with these fields: …", listing the schema's fields. Read the JSON from the report. |
| `parallel([...])` | All the Agent calls in **one message**, so they run at the same time. Wait for all of them. |
| `pipeline(items, a, b)` | Run stage `a` for every item in one message; start each item's stage `b` as soon as its own `a` returns. |
| `agent()` returned `null` (the agent died) | Treat it as the script does (usually: report it as lost). Don't redo the agent's work yourself. |
| `log(...)` | A one-line status update to me. |
| `phase(...)` | A task-list item (TaskCreate/TaskUpdate, or TodoWrite). |

Long-running agents (task agents, gates) go in the background (`run_in_background: true`); you're notified as each one finishes. Short steps you need right away (a planning call, a refuter) can run in the foreground.

## /spec:create and /spec:review

Follow `<plugin-root>/workflows/spec-create.js` from top to bottom with the args the command gave you (`mode` is `create` or `review`). In order: requirements; design and test plan in parallel; the two task tracks in parallel; the link step; the four review lenses in parallel, each lens's refuter as soon as that lens returns; the snapshot of the spec files into `<specDir>/.pre-revision/`; the revision; the consistency check (a second pass only if the first fixed something); removing the snapshot. Copy each prompt from the script verbatim, apart from the substitutions; they hold the rules that make the spec work (the test plan never sees the design, refuters default to refuting, and so on). **/spec:review on a started spec.** Give the revise agent the script's `FROZEN_RULE` text. When any task in `tasks.md` is not Not Started, implementation has started and `requirements.md` and `test-plan.md` are its contract: a fix that changes or removes existing text in either file is one the reviser does not apply (do not apply it, whatever the finding says). It returns the fix under `escalated`, with the proposed text as one option and "leave the spec as is" as another, so it lands in `review.md` under "Needs Your Decision". Add-only fixes (a new requirement, test case, property or task) are applied as usual.

Then return to the command's "close the loop" step with the result the script would have returned. Start the run with `ck stats begin --kind create` (`--kind review` for /spec:review) and give each agent the create description of its step (see Run id and Agent descriptions).

## /spec:research (no Workflow tool)

/spec:research runs in-session only, on the route plan -> research -> (back to plan | create). These steps start only after I have approved the task list `/spec:research` showed me (step 3 there); this restates that condition and does not ask again. Run `ck stats begin --kind research --spec <spec> --json` for the analytics run id, then `ck progress begin <spec> --kind research --json`. Take the run key and each task's ticket path from the `ck progress begin` JSON (not the stats JSON), and refuse to launch if its `research.error` is set. Then drive the same steps yourself. For each ready task:

1. Run `ck cost --run <run key> --json`. At the spend cap, start nothing more; if that task's spend is unknown, don't start it either.
2. Start one `spec:researcher` Agent-tool subagent, with its role's `model` and `effort` from `ck agents --json`, and tell it to Read its ticket path first.
3. When it returns, start a `spec:verifier` the same way, again told to Read its ticket first.

Then run `ck gate --research`, and write the synthesis at the end. Run `ck progress end <spec> --outcome <outcome> --json` at the end, also after a failure. A fetch the main session makes itself is unattributed and proves nothing: only fetches an agent made count. Where this harness leaves no readable transcripts, spend is unknown once an agent has run, so no task starts after the first one has started.

## /spec:implement (whole spec)

You are the scheduler that `<plugin-root>/workflows/spec-implement.js` would be. The task prompts are `taskPrompt`, `retryPrompt`, `reviewPrompt`, `revisePrompt`, `resolvePrompt`, `landFixPrompt` and `fixPrompt` in that script; build them with the same values (`spec`, `root`, `into`, `targetDir`, the worktree `<worktreeDir>/<spec>-task-<N>` on branch (`worktreeDir` from `ck plan <spec> --json`; default `<root>/.ck/worktrees`) `feat/<spec>-task-<N>`, the brief `<plugin-root>/resources/spec-implement-brief.md`). Run the landings and gates yourself instead of through orchestrator agents.

1. **Task list.** One item per remaining task: `Task N: <title> [track]`. Mark each as it moves: running, reviewing, merging, merged, or failed (with the reason).
2. **Launch.** Before the first launch, run `ck stats begin --kind implement --spec <spec> --into <into> --json` (see Run id and Agent descriptions). `ck plan <spec> --json --exclude <running and failed tasks>`. Take its `ready` tasks, keeping at most `run.max_concurrent` from `ck agents --json` (null means no cap) tasks with an implementing agent at work (fewer if I said the tests are memory-heavy). A task in review or waiting to merge doesn't count, so start the next ready task as soon as one moves on to review or the merge queue. From the main checkout: `ck worktree create <spec> <ready…> --install --base <into> --json`. For each CREATED or EXISTS entry, start a background Agent with the track's type (`spec:test-writer` or `spec:implementer`), description `[ck:<run_id>] implement task <N>`, and the task prompt. Route by `ck plan`'s `risk` and `complexity` as the script's `codeOpts` does: a `safety` task starts at the implementer's `risky_model` (unset: the last model of its `escalate` list), and with `complexity_routing` a `high` task starts at the first `escalate` model; pass that as the Agent call's `model`, never one below the role's own. Its escalation then uses only the `escalate` models above that start. Start them all in one message. Before each task's first attempt, run the read-only audit as a single-task run does (see "/spec:implement (one task)" below). BUSY and ERROR entries: report them, don't spawn into them. `create` has already released stale claims (idle past `claim_stale_minutes`), so a BUSY claim is a live agent's; don't judge one by the process ID it names.
3. **When a task agent finishes,** read its JSON report.
   - A report with `guardStop`: not a failure and not a retry; follow Guard stops below.
   - A report with `testConflicts` (one entry per test; a single `testConflict` counts as a list of one; the agent says these tests can never pass with code that meets the spec): no ordinary retries, and no confirmation agent on this path. The claim goes to me as a needs-input entry, listing every test with its file, criterion, reason and fix, as Guard stops below describes for a guard stop. The task is neither failed nor merged; its dependents wait, independent tasks go on, and the run is never stopped by it, even with `"onFailure": "halt"`. Where a test conflict reaches the arbiter (a Workflow run of this spec), the arbiter rules on it instead; this path has none.
   - Not `done` with `gatePassed: true` and no `guardStop` or `testConflicts`: start one retry (retry prompt, same type, `--takeover`; the prompt carries the previous report's `failures`, the first 50 in order and per-file counts of the rest, as JSON). If the retry fails too and the role has an `escalate` list (from `ck agents --json`), start one more retry per model in it, in order, passing that model as the Agent call's `model` (same type and effort). If those fail too, the task fails. Its dependents never start. With `"onFailure": "halt"` (I asked to stop at the first failure), stop launching.
   - Done and the reviewer is enabled: start `spec:reviewer` in the background with the review prompt. For a task `ck plan` lists as `safety` in `risk`, pass the reviewer's `risky_model` as the Agent call's `model` and its `risky_effort` as the `effort`. On `changes`, send the revise prompt to the same implementer with SendMessage (it keeps its context), or start a new agent of its type with the revise prompt if SendMessage isn't available. Then review again, up to the reviewer's `rounds`, then one more revision per `escalate` model (a new agent of its type with the Agent call's `model` set to it). If blocking findings remain, the task fails: "review: blocking findings remain after N revision(s)".
4. **Land in batches, one landing at a time.** Only one landing runs at any moment. When it ends, take every task waiting to merge, up to the batch window (start at `mergeBatch`, default 4; halve it after a red or bisected landing, minimum 1; add 1 after a green one, up to `mergeBatch`), and land them with one command from the main checkout, **in the background** (Bash `run_in_background`), waiting for its exit code (a slow gate is not a red gate):
   `ck worktree land <spec> <N…> --into <into> --gate --install --release --progress-run <key> --json`
   It prechecks each branch with `git merge-tree` (nothing touches the target on a conflict), merges the clean ones, refreshes dependencies, gates the batch once, and bisects a red batch by itself. Per task in its JSON:
   - MERGED: done.
   - DEFERRED: it conflicts only with an earlier task of this batch; put it first in the next landing.
   - CONFLICT: start `spec:resolver` with `resolvePrompt` (resolve in the task worktree, keep both sides' tests, gate passes there; it does not merge). Then queue the task to land again.
   - RED: the task makes the target's gate fail; it was not merged and the target stays green. Start `spec:fixer` with `landFixPrompt` (fix in the task worktree), then queue it to land again. Red again and the fixer has an `escalate` list: one more `spec:fixer` per model, with the Agent call's `model` set to it. Still red: the task fails (its dependents never start).
   - PROTECTED: the branch changes files Claude Code, git or the shell run on their own (`.claude/**`, `.mcp.json`, git hook directories, `specs/ck.json`); it was not merged. The task fails as needing a human (list the files); don't merge it yourself.
   - SKIP: the task made no commits; it fails. MISSING, BUSY or ERROR: it fails with the detail.
   - Every `fullGateEvery` merges (after the landing that crosses each multiple), run the full `ck gate <spec>` in `targetDir` the same way. Red: start `spec:fixer` with the fix prompt, re-run the gate, escalate as above; still red: stop launching, let running agents finish without landing them, and report. A red target branch always halts.
5. **After every merge or failure,** go back to step 2. Re-planning re-reads tasks.md, so fixes we commit to the target mid-run take effect.
6. **Finish** when nothing is running, queued or ready: run the full `ck gate <spec>` once more, then `ck worktree report <spec> --into <into> --json` from the main checkout. Take merged, failed, blocked and not started from that git report, never from agent reports (a task git shows merged is merged, whatever an agent said); agents' reasons only annotate it. If every remaining task is blocked, that's a clean stop: say which tasks everything waits on and why. Parked tasks and tasks waiting for my answer are not failed: list them as needs input (see Guard stops). Then report as the command says (wrong tests, files outside tasks, timing from each report's `startedAt` and `finishedAt`).

You orchestrate; you don't implement. Don't edit task code yourself, and don't merge a task whose gate or review didn't pass.

## Guard stops: the ladder, parking and my decisions

A task report with `guardStop` (`{file, kind, test, requirement}`) means a guard hook denied the agent a change to a test or to a frozen requirement, or the post-check caught one, and the agent stopped with the test and the requirement quoted. It is not a failure and spends no retry or `escalate` step.

1. **No ladder on this path.** A guard stop is a claim, and on this path a claim is a needs-input entry for me (6.2, 6.12). We have no `ck arbiter` loop here, so nothing rules on it, and the run does not climb the guard ladder: no attempt on a bigger model, no ladder lookup, and no confirmation agent. Quote the test and the requirement to me and wait for my answer (step 4 or step 3).
2. **The decision note.** Every attempt prompt (first attempt, retry, revision) begins with: "Before anything else, read `<worktreeDir>/<spec>-task-<N>.decision.md` if it exists: my decision on this task's guard conflict. Follow it." The note is how my answer reaches the next attempt. Once I have answered, the task's next attempt is an ordinary retry: the retry prompt, claiming with `--takeover`, so the agent reads the previous agent's handoff note.
3. **Unattended: park it.** If the run is unattended (`interactive` is false: `ck run` or `claude -p`) and the guard stop is still unresolved, park the task: run `ck worktree park <spec> <N> --json` with `{"file", "kind", "test", "requirement", "decision"}` as JSON on stdin, quoting the test and the requirement exactly. It writes the park note and sends one notification, which names the spec and task only. A parked task is neither failed nor merged: add it to the `--exclude` list of `ck plan`, let the independent tasks carry on, and its dependents never start. Parking never triggers `onFailure: halt`.
4. **Interactive: ask me.** When I am at the session (`interactive` from `ck handoff`), don't park. Ask me with AskUserQuestion, quoting the test and the requirement, and offer: keep the test and let the agent change the code, the test is wrong, the requirement is wrong. Record my answer with `ck worktree resolve <spec> <N> --json` and `{"answer": "<my answer>"}` on stdin. If my answer is that the test or requirement is wrong, tell me to change it from my main session before the task's next attempt (an agent cannot, the guard stops it), and wait for me to confirm the change. Then start the attempt, reading the decision note first.
5. **The report.** List the needs-input tasks in their own list, apart from merged, failed and blocked (a parked task is in none of those). We have no arbiter on this path, so each entry is a claim for me to decide. For each: the test and the requirement, quoted; the attempts it took; the notification status (sent, failed with its detail, or not configured, in which case say that `ck agents set run.notify_command "<command>"` sets it once per machine); and how to resolve it: `ck worktree resolve <spec> <N>` with my answer, then run `/spec:implement <spec>` again.

## /spec:implement (one task) and /spec:spawn-worktree

- **Audit before the first attempt:** before the task's first attempt, we run the read-only audit: a foreground `spec:auditor` agent (`ck-auditor` in vendor mode) reads the tests the task's gate selects against the spec and changes no file (13.1, 13.4). A clean audit lets the task start. An audit problem is a claim: a needs-input entry for me, quoting the test, and the task waits for my answer before its first attempt (13.3, 6.12). If the audit fails or returns nothing valid, start the task anyway and tell me the audit was missed (13.5). Every claim on this path (an audit problem, a guard stop, a test conflict) is a needs-input entry with no guard ladder, no confirmation agent and no `ck arbiter` loop.
- **One task, with a role that isn't `inherit`:** a foreground Agent of the track's type, working in the current checkout, with the prompt the command describes. If the reviewer is enabled and the gate passed, a foreground `spec:reviewer` reads `git diff` from where the task started; revisions go back to the implementer with SendMessage, up to `rounds`.
- **/spec:spawn-worktree:** the Agent calls the command already shows, with `subagent_type` set to the track's type instead of `general-purpose`, and a `spec:reviewer` for each task whose gate passed, before the merge phase.
