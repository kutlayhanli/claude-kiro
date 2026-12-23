---
description: Answer a plan's research questions from sources, each answer checked by a verifier, and write the findings to RESEARCH.md
argument-hint: <spec> [R<n> ...]
allowed-tools: Read, Edit, Write, Grep, Glob, AskUserQuestion, Workflow, Agent, Bash(ck principles check:*), Bash(ck plan --research:*), Bash(ck agents --json:*), Bash(ck progress begin:*), Bash(ck progress end:*), Bash(ck stats begin:*), Bash(ck gate:*)
---

Research: $ARGUMENTS

# Spec-Research: Answer What the Plan Depends On

The route is plan -> research -> (back to plan | create). `/spec:plan` records the questions we cannot decide yet in PLAN.md's `## Research` section. This command turns them into a task list, runs one researcher per question with a verifier re-checking every claim, and writes what held up to `specs/[spec]/RESEARCH.md`.

Research runs in-session only, not under `ck run`: an unattended run denies `WebFetch`. To keep a long run from stopping on per-domain prompts, add `"WebFetch"` and `"WebSearch"` to `permissions.allow` in your Claude Code settings (documented in the README; `ck init` does not write it). If those tools are not allowed, say so now.

`/spec:research <spec>` runs every task. `/spec:research <spec> R2` re-runs only the tasks I name.

## Step 1: Check the plan is ready

Run `ck principles check <spec> --research --json` (`<spec>` is the first word of `$ARGUMENTS`). On `ok: false`, stop and relay its `reason` to me, then point me to `/spec:plan`.

- If PLAN.md is missing, stop: there is nothing to research. Point me to `/spec:plan`.
- If PLAN.md's Status is neither `Research planned` nor `Decided`, stop and point me to `/spec:plan` to finish the decisions first.
- If PLAN.md has no `## Research` section, or its section lacks a question with an `Informs` line, stop and point me to `/spec:plan`.

## Step 2: Keep or regenerate

Look for `specs/[spec]/research-tasks.md`. If it already exists, ask me with AskUserQuestion whether to keep it (resume that research) or regenerate it. Do nothing to it until I answer, and never overwrite it without my answer. On "regenerate", run `ck plan --research <spec> --archive --json` first: it moves the earlier research files (`research/R<n>.md`, `research/ledger/*.jsonl`, `RESEARCH.md`, `RESEARCH.rejected.md` and `research-tasks.md`) into a fresh `research/archive/<run>/` and overwrites nothing. On a nonzero exit, stop and report its message to me; write nothing in step 3. On "keep", move nothing: every file stays where it is. If it does not exist, go straight to step 3.

## Step 3: The task list

Write `specs/[spec]/research-tasks.md` from PLAN.md's `## Research` section, in the format of the `research-tasks.md` section of the spec's design: `# Research Tasks: <spec>`, a `**Plan:**` line, the run `**Spend cap:**` and `**Run call cap:**`, then one `### R<n>: title` per question (`Q<n>` becomes `R<n>`), each with `**Status:** Not Started`, `**Informs:**`, `**Dependencies:**`, `**Depth:**`, `**Cap:**`, `**Scope:**` and `**Question:**`. A missing field takes its default: depth `standard`; cap by depth (brief 30, standard 80, deep 160); spend cap $25; run call cap the sum of the task caps. When I chose the answer "keep", leave the file as it is.

Run `ck plan --research <spec>`. On `cycles` or `unknownDeps`, fix the file with me first: show me the problem, edit research-tasks.md with my agreement, and run the plan again until it is clean.

Show me the task list: each task with its question, what it informs, its dependencies, depth and cap, the run spend cap and the run call cap, marking every value that was defaulted (for example "cap 80 (default for standard)"; the run call cap is defaulted whenever PLAN.md set none, as the sum of the task caps), so a default is never silent.

If the Workflow tool is not among your tools (step 5), say so in that message too, and say whether this harness leaves readable transcripts. Without them spend is unknown once the first agent has run, and no later task will start. Tell me now, while I can still decide.

Wait for me. Do not call the Workflow tool, begin a run or start an agent until I approve the task list.

If I ask for changes, revise research-tasks.md, run `ck plan --research <spec>` again, and show it again, until I approve.

With task names (`/spec:research <spec> R2`) this is a re-run: research-tasks.md must already exist (if it does not, stop and point me to a full run), it stays as it is, and the question in step 2 is not asked. Show the list with only the named tasks marked to run, get my approval as above, and pass the names as `rerun` in step 5. Named tasks run again even if they were answered.

## Step 4: Begin the run

Only after I approved the task list:

1. Run `ck agents --json` and keep the `researcher`, `verifier` and `orchestrator` roles (`model`, `effort`) and `runtime.agentSlots`.
2. Run `ck progress begin <spec> --kind research --json` and keep its `run` key, `etaLine` and each task's ticket paths. Refuse to launch when its `research.error` is set: relay the error to me and stop. The run was not begun, so there is nothing to end.

## Step 5: Launch

Call the **Workflow** tool, with `args` as a JSON object (not a string):

- The script, picked by the project's mode first: if `.claude/ck-manifest.json` records `"mode": "vendor"`, set `scriptPath` to the absolute path of `.claude/workflows/spec-research.js`, without trying the plugin's name. Otherwise `name: "spec:spec-research"`; only if no workflow by that name is found, fall back to that `scriptPath`. If the file is missing too, tell me to run `ck setup` and go to step 6.
- `args`:

```json
{
  "feature": "[spec]", "projectRoot": "[absolute project root]", "specDir": "[absolute path to specs/spec]",
  "planPath": "[absolute path to PLAN.md]", "date": "[today, YYYY-MM-DD]",
  "progressRun": "[run from ck progress begin]", "etaLine": "[etaLine from ck progress begin]",
  "tickets": { "R1": { "researcher": "[ticket path]", "verifier": "[ticket path]" } },
  "rerun": [],
  "agents": { "researcher": {}, "verifier": {}, "orchestrator": {} },
  "researcherAgent": "spec:researcher", "verifierAgent": "spec:verifier",
  "runnerAgent": "spec:runner", "agentSlots": null
}
```

`tickets` comes from the `ck progress begin` JSON, `rerun` from the task names I gave (empty for a full run), `agents` and `agentSlots` from `ck agents --json`. In vendor mode use `ck-runner` for `runnerAgent` (null if `.claude/agents/ck-runner.md` is missing) and the project's `ck-researcher` and `ck-verifier` agent types.

Tell me it is running, with the `etaLine`; I can watch it with `/workflows`. Then wait for the Workflow's result: telling me it is running does not end this step.

**Without the Workflow tool** (it is not among your tools, or calling it is refused or blocked): follow the research section of `${CLAUDE_PLUGIN_ROOT}/resources/without-workflow-tool.md` by hand, with researcher and verifier subagents from the Agent tool, and run `ck stats begin --kind research --spec <spec> --json` first. Tell me once that you are doing so. The run key and tickets are the ones from step 4.

## Step 6: End the run

Only after the Workflow returns its result (or the launch failed or was refused, or the no-Workflow path has ended), run `ck progress end <spec> --outcome <outcome> --json`, with `completed`, `stopped-spend-cap` or `failed`, also after a failure or when the launch did not happen. It deactivates the hook ledger, so running it while the Workflow still runs would stop binding, recording and capping mid-run. Launching the Workflow does not end step 5.

## Step 7: Summary and next step

When the synthesis result says `gateOk` is false and `rejectedTo` is null, the gate gave no answer: run `ck gate <spec> --research --synthesis --reject --json` first, so an unchecked file is not left as RESEARCH.md.

Print the run summary in one message: the answered tasks, and which of them are unverified-heavy (half or more of their claims unverified); the failed tasks, each with its reason; the unstarted tasks, each with its reason (depends on a failed task, spend cap reached, spend unknown, not named in this re-run); whether the run stopped at the spend cap; ledger write errors; and any failed synthesis checks, saying RESEARCH.md must not be relied on until they pass, with the rejected file's name (`RESEARCH.rejected.md`).

Then ask me with AskUserQuestion: back to /spec:plan (the findings change or settle decisions; failed tasks can be re-run by name first), or on to /spec:create (the plan is decided and the findings back it). Recommend one. Do not change PLAN.md's Decisions yourself; that stays in `/spec:plan` with me.

---

**Output:** `specs/[spec]/research-tasks.md`, `specs/[spec]/research/R<n>.md`, `specs/[spec]/RESEARCH.md`
