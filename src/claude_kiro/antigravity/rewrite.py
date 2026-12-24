"""Text adaptation of the plugin's skills, agents and resources for Antigravity (design.md, Generated plugin, Text).

Three steps, in this order:

1. ``ADAPTATIONS``: passages that describe Claude Code mechanics are replaced as a block. Each one names its item, its
   start text and its end text, and must match exactly once. Otherwise the result is a ``Problem``, never a silent skip.
2. ``VOCABULARY``: names (``AskUserQuestion`` to ``ask_question``, ``/spec:<x>`` to ``/spec-<x>``, ``spec:<role>`` to
   ``ck-<role>``, the plugin path variable to the install path), then ``$ARGUMENTS`` to ``<arguments>``.
3. ``leftovers(text)``: the Claude Code-only tokens that remain.

Items are named like the generated plugin's sources: ``skills/<name>``, ``agents/<name>`` and ``resources/<name>``.
Nothing here reads a file or the clock: the caller hands in the text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePath
from typing import Iterable, Mapping, Sequence

__all__ = [
    "ADAPTATIONS", "ARGUMENT_RULE", "Adaptation", "LAUNCH_BLOCKS", "Problem", "VOCABULARY", "apply_adaptations",
    "leftovers", "rewrite_text", "rewrite_tree",
]


@dataclass(frozen=True)
class Problem:
    item: str            # "skills/implement", "agents/verifier", "hooks/research-ledger"
    reason: str


@dataclass(frozen=True)
class Adaptation:
    item: str            # "skills/implement"
    start: str           # text where the replaced passage begins (included)
    end: str             # text where it ends (included); searched after `start`
    replacement: str

    @property
    def label(self) -> str:
        return self.start.strip().splitlines()[0][:60]


#: Launch block names of design.md (Workflow host, Launch blocks).
LAUNCH_BLOCKS = ("whole-spec", "single-task", "task-batch", "create", "apply-cuts", "review", "research")

ARGUMENT_RULE = ("`<arguments>` is everything typed after the command name, copied unchanged. It is empty when nothing "
                 "was typed.")


def _launch(name: str, command: str, template: str) -> str:
    """One launch block: the marker, then a fenced `sh` block with the whole `prepare` command."""
    return f"<!-- ck-launch: {name} -->\n```sh\n{command} <<'EOF'\n{template.strip()}\nEOF\n```"


_RUN = ("Then call `run_workflow` with the `scriptPath` and the `args` that `prepare` printed, unchanged. When it "
        "returns, read the result file it names. `prepare` exits 2 when it refuses to start: quote its message and "
        "stop.")

_WHOLE_SPEC = _launch("whole-spec", "ck antigravity prepare spec-implement --args -", """
{
  "spec": "<spec>",
  "brief": "${CLAUDE_PLUGIN_ROOT}/resources/spec-implement-brief.md",
  "root": "<root>",
  "worktreeDir": "<worktreeDir>",
  "into": "<into>",
  "targetDir": "<targetDir>",
  "wave": "<wave>",
  "titles": "<titles>",
  "tracks": "<tracks>",
  "risk": "<risk>",
  "complexity": "<complexity>",
  "deps": "<deps>",
  "remaining": "<remaining>",
  "agentSlots": "<agentSlots>",
  "finishFirst": "<finishFirst>",
  "interactive": "<interactive>",
  "maxRetries": 1,
  "onFailure": "continue",
  "maxConcurrent": "<maxConcurrent>",
  "fullGateEvery": 10,
  "mergeBatch": 4,
  "agents": "<agents>",
  "arbiterAgent": "spec:arbiter",
  "auditorAgent": "spec:auditor",
  "verifiedBy": "<verifiedBy>",
  "runnerAgent": "spec:runner",
  "progressRun": "<progressRun>",
  "etaLine": "<etaLine>"
}
""")

_SINGLE_TASK = _launch("single-task", "ck antigravity prepare role-call --args -", """
{
  "spec": "<spec>",
  "groups": [
    {"task": "<task>",
     "calls": [
       {"role": "auditor", "prompt": "<auditPrompt>", "schema": null},
       {"role": "<implementRole>", "prompt": "<implementPrompt>", "schema": null},
       {"role": "reviewer", "prompt": "<reviewPrompt>", "schema": null}
     ]}
  ]
}
""")

_TASK_BATCH = _launch("task-batch", "ck antigravity prepare role-call --args -", """
{
  "spec": "<spec>",
  "groups": [
    {"task": "<task>",
     "calls": [
       {"role": "<implementRole>", "prompt": "<implementPrompt>", "schema": null}
     ]}
  ]
}
""")

_CREATE_ARGS = """
  "feature": "<feature>",
  "projectRoot": "<projectRoot>",
  "specDir": "<specDir>",
  "arbiterAgent": "spec:arbiter",
  "runnerAgent": "spec:runner",
  "agents": {"arbiter": "<arbiterRole>"}"""

_CREATE = _launch("create", "ck antigravity prepare spec-create --args -", """
{
  "mode": "create",""" + _CREATE_ARGS + """,
  "description": "<description>",
  "planPath": "<planPath>",
  "evolvesFrom": "<evolvesFrom>",
  "context": "<context>",
  "date": "<date>",
  "progressRun": "<progressRun>",
  "etaLine": "<etaLine>"
}
""")

_APPLY_CUTS = _launch("apply-cuts", "ck antigravity prepare spec-create --args -", """
{
  "mode": "apply-cuts",""" + _CREATE_ARGS + """,
  "cuts": "<cuts>"
}
""")

_REVIEW = _launch("review", "ck antigravity prepare spec-create --args -", """
{
  "mode": "review",""" + _CREATE_ARGS + """,
  "description": "Review of an existing spec",
  "planPath": "<planPath>",
  "evolvesFrom": null,
  "context": "<context>",
  "date": "<date>"
}
""")

_RESEARCH = _launch("research", "ck antigravity prepare spec-research --args -", """
{
  "feature": "<spec>",
  "projectRoot": "<projectRoot>",
  "specDir": "<specDir>",
  "planPath": "<planPath>",
  "date": "<date>",
  "progressRun": "<progressRun>",
  "etaLine": "<etaLine>",
  "tickets": "<tickets>",
  "rerun": "<rerun>",
  "agents": "<roles>",
  "researcherAgent": "spec:researcher",
  "verifierAgent": "spec:verifier",
  "runnerAgent": "spec:runner",
  "agentSlots": "<agentSlots>"
}
""")

_REPORT_RESULT = ("The result file holds the workflow's result. Report from it what merged, what failed, what is "
                  "blocked, and the gate of the target branch.")

_MODEL_SWITCH = ("- **Switch (recommended)**: tell me to pick <min_model> with <min_effort> effort or higher in "
                 "Antigravity's model picker, then run this command again. Stop here.")

_SKILL_PATH = r"\$\{CLAUDE_PLUGIN_ROOT\}/skills/([a-z][a-z0-9-]*)/SKILL\.md"


def _a(item: str, start: str, end: str, replacement: str) -> Adaptation:
    return Adaptation(item, start, end, replacement)


ADAPTATIONS: tuple[Adaptation, ...] = (
    # ---- implement
    _a("skills/implement",
       "- `handoff: false` and `exitIsolation: true`:", "so the run's progress shows here.",
       "- `handoff: false` and `exitIsolation: true`: this session runs in a separate worktree. Run every later "
       "command from `mainCheckout` (`runBranch`, when set, is the branch ck checked out there so the spec is "
       "present), and continue with the steps below. If a command there fails because the session cannot leave its "
       "worktree, run `ck handoff implement $ARGUMENTS --json --force-handoff` instead and follow the hand-off rules "
       "below."),
    _a("skills/implement",
       "**Without the Workflow tool.** If the Workflow tool", "Don't ask whether to.",
       "**One way to launch.** A whole-spec run is always hosted through `run_workflow`; there is no mode without "
       "it. If I pass `--no-workflow`, tell me once that this harness has no such mode and carry on as usual."),
    _a("skills/implement",
       "Before the first attempt of a single-task run, and before any attempt on the manual path, we run the "
       "read-only audit: a foreground", "and wait for my answer before the first attempt.",
       "Before the first attempt of a single-task run, we run the read-only audit: the `auditor` role, the first "
       "call of the single-task launch below. It reads the tests the task's gate selects against the spec and changes "
       "no file. A clean audit lets the task go on. An audit problem is a claim, and a claim in this run is a "
       "needs-input entry for me: a single-task run has no `ck arbiter` loop, no guard ladder and no confirmation "
       "agent. So you quote the problem and the test to me. The audit is the first call of the launch, so the attempt "
       "after it has already begun when you see the problem: tell me that, and ask whether to keep the attempt."),
    _a("skills/implement",
       "Models: `sonnet`, `opus`, `haiku`, `fable`", "ask me rather than guess.",
       "Models: `sonnet`, `opus`, `haiku`, `fable` (each stands for the Gemini model that the project's mapping "
       "assigns to that family) or `inherit` (the model the role's mapping gives). Efforts: `low`, `medium`, `high`, "
       "`xhigh`, `max`, or `inherit`. `ck agents` refuses anything else; if it does, ask me rather than guess. Give "
       "`ck antigravity prepare` the same `--override` arguments that you gave `ck agents --json`."),
    _a("skills/implement",
       "- **One task:** you can't change your own model mid-session.",
       "(see `${CLAUDE_PLUGIN_ROOT}/resources/without-workflow-tool.md`).",
       "- **One task:** run the roles through one `role-call` launch, so that each role runs on its own model. The "
       "launch has one group for this task, and its calls run in order: the `auditor` (the audit above), the "
       "implementer (or the test_writer, for a test-track task), and, if the reviewer is enabled, the `reviewer`. A "
       "failed call ends the group.\n\n"
       + _SINGLE_TASK + "\n\n"
       "Fill the placeholders: `<spec>` is the spec name (`null` for a task without a spec), `<task>` the task "
       "number, `<implementRole>` is `implementer` or `test_writer` by the task's track, and the three prompts are "
       "yours to write. The audit prompt asks the auditor to read the tests the task's gate selects against the spec "
       "and to change no file. The implementer prompt asks it to implement task N of the spec in the current "
       "checkout, following `${CLAUDE_PLUGIN_ROOT}/skills/implement/SKILL.md` from \"Implementation Guidelines\" on. "
       "The review prompt asks the reviewer to read the task's changes (`git diff` against where the task started) "
       "and the spec, to edit nothing, and to return approve or blocking findings. Leave the reviewer call out when "
       "the reviewer is disabled. Apply risk routing in the same way as for a whole spec: pass the starting model "
       "and the risky reviewer as `--override` arguments. On blocking findings, launch the implementer again with "
       "the findings (up to the reviewer's `rounds`) and the reviewer after it. " + _RUN + " " + _REPORT_RESULT
       + " Relay the implementation output and the review verdict to me."),
    _a("skills/implement",
       "6. **Launch.** Without the Workflow tool:", "\"etaLine\": \"<etaLine from ck progress begin>\"\n   }\n   ```",
       "6. **Launch.** First run `ck progress begin <spec> --kind implement --mode workflow --json` and keep its "
       "`run` and `etaLine` (a failure prints `run: null`; carry on without them, the run is never held up by "
       "progress). Then prepare and start the workflow. `prepare` takes the same JSON arguments as the workflow "
       "script, on stdin (a fresh run, not a resumed one):\n\n"
       + _WHOLE_SPEC
       + "\n\nFill each `\"<name>\"` placeholder with a JSON value: `<spec>`, `<root>` (the absolute main "
       "checkout), `<into>` and `<targetDir>` (step 5), and `<wave>`, `<titles>`, `<tracks>`, `<risk>`, "
       "`<complexity>`, `<deps>`, `<remaining>`, `<verifiedBy>` and `<worktreeDir>` from `ck plan <spec> --json`. "
       "`<agentSlots>`, `<finishFirst>` and `<maxConcurrent>` come from `ck agents --json`, and `<agents>` is its "
       "`roles` object. `<interactive>` is the `interactive` field of the step 0 answer, as `true` or `false`, "
       "`<progressRun>` and `<etaLine>` come from `ck progress begin`. Then " + _RUN + " "
       "Report the result as in step 9."),
    _a("skills/implement",
       "   - **runnerAgent:** the lean agent type", "at a higher cost.",
       "   - **runnerAgent:** the lean agent that runs the thin `ck` calls (plan, land, gate, re-checks) is "
       "`spec:runner`. Pass it as it is."),
    _a("skills/implement",
       "   - **arbiterAgent / auditorAgent / verifiedBy / agents.arbiter:**", "tell me its steps will be lost.",
       "   - **arbiterAgent / auditorAgent / verifiedBy / agents.arbiter:** `arbiterAgent` is the agent that rules on "
       "claims (a guard stop, a test conflict, a review deadlock, a verify-scope finding), `spec:arbiter`. "
       "`auditorAgent` is the read-only reader of a task's selected tests, `spec:auditor`. `verifiedBy` is the map "
       "from each impl task to the test tasks that verify it, copied from `ck plan <spec> --json` as it is. The "
       "arbiter's role is `agents.arbiter` from `ck agents --json`, and it travels inside `agents`."),
    # ---- spawn-worktree
    _a("skills/spawn-worktree",
       "5. **Start the run record** (spec given, Agent path:", "instead of the collect step.",
       "5. **No run record.** This harness keeps no `ck stats` record for this command: skip `ck stats begin` and "
       "`ck stats collect`."),
    _a("skills/spawn-worktree",
       "### Phase 3: Spawn Parallel Agents",
       "Details: `${CLAUDE_PLUGIN_ROOT}/resources/without-workflow-tool.md`.",
       "### Phase 3: Start the Tasks\n\n"
       "Run `ck agents --json` (adding `--override` for anything I asked, as described in `/spec:implement` under "
       "Agents) and use its roles: the implementer for impl-track tasks, the test_writer for test-track tasks, the "
       "reviewer after each task. Values are a family alias (`sonnet`, `opus`, `haiku`, `fable`) or `inherit`, and "
       "an effort from `low` to `max` or `inherit`. Give `ck antigravity prepare` the same `--override` "
       "arguments.\n\n"
       "Start every task that starts now with one launch. `role-call` runs role agents, each on the model of its "
       "role, at the same time and never more than `maxAgents` at once, so the launch has one group per task. A "
       "failed call ends its own group only.\n\n"
       + _TASK_BATCH + "\n\n"
       "Repeat the group object for each task that starts now. `<spec>` is the spec name (`null` for ad-hoc "
       "tasks), `<task>` the task number or a short name, `<implementRole>` is `implementer` for an impl-track task "
       "and `test_writer` for a test-track task, and `<implementPrompt>` is:\n\n"
       "```\n"
       "Your task: Task <N> of spec <name>.\n"
       "Worktree: <worktreeDir from ck plan>/<name>-task-<N> (branch feat/<name>-task-<N>). Target branch for the "
       "final merge: <current branch>.\n"
       "Read your operating brief at ${CLAUDE_PLUGIN_ROOT}/resources/spec-implement-brief.md and follow it exactly: "
       "claim the worktree with `ck worktree claim <name> <N>`, implement per your track, get `ck gate <name> "
       "--task <N>` passing, merge the target into your branch before finishing, release the worktree.\n"
       "Report: status, gatePassed, summary, commits, gate output tail, blocker, deviations, wrong tests, files "
       "outside your task.\n"
       "```\n\n"
       + _RUN + " The launch merges nothing: the merge choices and the merge steps below are yours. "
       "Count the tasks whose agent is still running against the cap, across launches. If the reviewer is enabled, "
       "launch a later `role-call` with one group per task whose gate passed, whose call is the `reviewer` and whose "
       "prompt asks it to read `command git -C <worktree> diff <target>...<branch>` and the spec without editing; "
       "give blocking findings to a revising implementer call in a further launch (up to the reviewer's `rounds`) "
       "before the merge phase. Every launch is made with this approved plan: running this command is my opt-in."),
    _a("skills/spawn-worktree",
       "with the same agent type and effort as the task:", "(`k` counts from 1)",
       "with the same role as the task: a new `role-call` launch for that one task, with "
       "`--override <role>.model=<model>` on the `prepare` command and the retry prompt (claiming with "
       "`--takeover`, so the agent reads the previous agent's handoff note), numbering the attempt `guard <k>` "
       "(`k` counts from 1)"),
    _a("skills/spawn-worktree",
       "For a spec run on the Agent path, after the report:", "and they get no collect step.",
       "This harness keeps no run record for this command, so the report has no `ck stats` step."),
    # ---- create
    _a("skills/create",
       "- **Switch (recommended)**: tell me to run `/model`", "Stop here.", _MODEL_SWITCH),
    _a("skills/create",
       "   - Run `ck agents --json` and keep its `agents.arbiter` role.", "run as default subagents.",
       "   - Run `ck agents --json` and keep its `agents.arbiter` role. The arbiter is the agent that rules on "
       "refuted findings and proposed cuts. `arbiterAgent` is `spec:arbiter` and `runnerAgent` is `spec:runner` (it "
       "runs the thin `ck` calls)."),
    _a("skills/create",
       "2. Call the **Workflow** tool with:", "I can watch it with `/workflows`.",
       "2. First run `ck progress begin <spec> --kind create --mode workflow --json` (`<spec>` is the feature name) "
       "and keep its `run` and `etaLine` (a failure prints `run: null`; carry on without them). Then prepare the "
       "workflow, with `args` as a JSON object on stdin:\n\n"
       + _CREATE
       + "\n\nFill each `\"<name>\"` placeholder with a JSON value: `<feature>` (the feature name), "
       "`<projectRoot>`, `<specDir>` and `<planPath>` (absolute paths; `null` without a PLAN.md), `<description>` "
       "(" + "`<arguments>`, or the PLAN.md problem statement), `<evolvesFrom>` (the old spec's directory or "
       "`null`), `<context>` (your Step 2 summary, plus any answers I gave in Step 1), `<date>` (today, "
       "YYYY-MM-DD), `<arbiterRole>` (`agents.arbiter` from `ck agents --json`), and `<progressRun>` and "
       "`<etaLine>` from `ck progress begin`. " + _RUN + "\n"
       "3. Tell me it's running, with the `etaLine`: requirements, then design and test plan in parallel, then two "
       "task tracks in parallel and a link step, then adversarial review and revision."),
    _a("skills/create",
       "**Without the Workflow tool** (it isn't among", "The steps, prompts, and result are the same.",
       "The workflow always runs through `run_workflow`; this harness has no mode without it. If I pass "
       "`--no-workflow`, tell me once that it has no effect here."),
    _a("skills/create",
       "5. **Approved cuts:**", "and does the work. Report what it returns:",
       "5. **Approved cuts:** when I approve a cut, prepare the workflow again with the `apply-cuts` mode:\n\n"
       + _APPLY_CUTS
       + "\n\n   `<cuts>` is the approved entries of `review.proposedCuts` (id, story, title, weakness); the other "
       "placeholders are those of Step 3. " + _RUN + " You do not remove the story yourself: the `apply-cuts` mode "
       "decides from `ck arbiter context --approved-cut` and does the work. Report what it returns:"),
    # ---- review
    _a("skills/review",
       "**Without the Workflow tool** (it isn't among", "The steps, prompts, and result are the same.",
       "The workflow always runs through `run_workflow`; this harness has no mode without it. If I pass "
       "`--no-workflow`, tell me once that it has no effect here."),
    _a("skills/review",
       "Then run `ck agents --json` and keep its `agents.arbiter` role.", "\"date\": \"[today, YYYY-MM-DD]\"\n   }\n   ```",
       "Then run `ck agents --json` and keep its `agents.arbiter` role. `arbiterAgent` is `spec:arbiter` and "
       "`runnerAgent` is `spec:runner`. Then prepare the workflow, with `args` as a JSON object on stdin:\n\n"
       + _REVIEW
       + "\n\nFill each `\"<name>\"` placeholder with a JSON value: `<feature>` (the spec name), `<projectRoot>`, "
       "`<specDir>` and `<planPath>` (absolute paths; `null` without a PLAN.md), `<context>` (anything I said about "
       "why we're reviewing, plus recent changes you know of), `<date>` (today, YYYY-MM-DD) and `<arbiterRole>` "
       "(`agents.arbiter` from `ck agents --json`). " + _RUN),
    # ---- research
    _a("skills/research",
       "Research runs in-session only, not under `ck run`:", "If those tools are not allowed, say so now.",
       "Research runs in-session only, not under `ck run`. Researchers search with `search_web` and fetch pages "
       "with curl through `run_command`, in the one form their agent file gives; the research hook counts every "
       "fetch and search, and refuses any other way to reach the web while the run is active."),
    _a("skills/research",
       "If the Workflow tool is not among your tools (step 5),", "Tell me now, while I can still decide.\n\n", ""),
    _a("skills/research",
       "Wait for me. Do not call the Workflow tool,", "until I approve the task list.",
       "Wait for me. Do not prepare the workflow, begin a run or start an agent until I approve the task list."),
    _a("skills/research",
       "Call the **Workflow** tool, with `args` as a JSON object", "telling me it is running does not end this step.",
       "Prepare the workflow, with `args` as a JSON object on stdin:\n\n"
       + _RESEARCH
       + "\n\nFill each `\"<name>\"` placeholder with a JSON value: `<spec>` (the spec name), `<projectRoot>`, "
       "`<specDir>` and `<planPath>` (absolute paths), `<date>` (today, YYYY-MM-DD), `<progressRun>`, `<etaLine>` "
       "and `<tickets>` (the run key, ETA line and per-task ticket paths, as an object of task name to "
       "`{\"researcher\": path, \"verifier\": path}`, from `ck progress begin`), `<rerun>` (a list of the task names "
       "I gave; `[]` for a full run), `<roles>` (an object with the `researcher`, `verifier` and `orchestrator` roles "
       "from `ck agents --json`) and `<agentSlots>` (its `runtime.agentSlots`). " + _RUN + "\n\n"
       "Tell me it is running, with the `etaLine`. Then wait for `run_workflow` to return: telling me it is running "
       "does not end this step."),
    _a("skills/research",
       "**Without the Workflow tool** (it is not among your tools,", "The run key and tickets are the ones from step 4.",
       "The workflow always runs through `run_workflow`; this harness has no mode without it."),
    _a("skills/research",
       "Only after the Workflow returns its result (or the launch failed", "Launching the Workflow does not end step 5.",
       "Only after `run_workflow` returns (or `prepare` refused, or the launch failed), run `ck progress end <spec> "
       "--outcome <outcome> --json`, with `completed`, `stopped-spend-cap` or `failed`, also after a failure or when "
       "the launch did not happen. It deactivates the hook ledger, so running it while the workflow still runs would "
       "stop binding, recording and capping mid-run. Preparing or starting the workflow does not end step 5."),
    # ---- plan
    _a("skills/plan",
       "- **Switch (recommended)**: tell me to run `/model`", "Stop here.", _MODEL_SWITCH),
    # ---- resources
    _a("resources/without-workflow-tool",
       "# Running the spec workflows without the Workflow tool",
       "- **/spec:spawn-worktree:** the Agent calls the command already shows, with `subagent_type` set to the "
       "track's type instead of `general-purpose`, and a `spec:reviewer` for each task whose gate passed, before the "
       "merge phase.",
       "# Running the spec workflows without a workflow host\n\n"
       "Not used here. Under Antigravity every workflow runs through `run_workflow`, started by `ck antigravity "
       "prepare`, and the role agents of a single task or a batch run through the `role-call` workflow. There is no "
       "mode in which you play the scheduler yourself: use the launch blocks of the skill you were started from. Questions to me go through `ask_question`."),
)

# Phrases first, then names. Each entry is (regex, replacement); the replacement may use group references.
_PHRASES: tuple[tuple[str, str], ...] = (
    (r", and before choosing between the Workflow tool and agent mode,", ","),
    (r" and before choosing between the Workflow tool and agent mode,", ""),
    (r"\*\*Calling the Workflow tool here is intended\.\*\*", "**Running the workflow here is intended.**"),
    (r"`spec:auditor` agent \(`ck-auditor` in vendor mode\)", "`ck-auditor` agent"),
    (r"\(for example \"The exact model ID is claude-[a-z0-9-]+\"\)", "(if it states one)"),
    (r"mark it in TodoWrite, and commit", "mark it in your task list, and commit"),
    (r"update TodoWrite, and commit", "update your task list, and commit"),
    (r"; outside `\.claude/`, which Claude Code's Bash sandbox keeps read-only\)", ")"),
    (r"; not `\.claude/`, which Claude Code's Bash sandbox keeps read-only\)", ")"),
    (r"`ck run` or `claude -p`", "`ck run`"),
    (r"I can watch with `/workflows`\.", "I can follow the run in Antigravity's workflow view."),
    (r"\(with `isolation: \"worktree\"` when they touch code\)", "(each in its own git worktree when they touch "
                                                                 "code)"),
    (r"\bWorkflow runtime\b", "workflow runtime"),
)

_NAMES: tuple[tuple[str, str], ...] = (
    (_SKILL_PATH, r"${INSTALL}/skills/spec-\1/SKILL.md"),
    (r"\$\{CLAUDE_PLUGIN_ROOT\}", "${INSTALL}"),
    (r"\$CLAUDE_PLUGIN_ROOT\b", "${INSTALL}"),
    (r"<plugin-root>", "${INSTALL}"),
    (r"\bAskUserQuestion\b", "ask_question"),
    (r"(?<![\w-])/spec:([a-z][a-z0-9-]*)", r"/spec-\1"),
    (r"(?<![\w/-])spec:([a-z][a-z0-9-]*)", r"ck-\1"),
    (r"\bTodoWrite\b", "the task list"),
    (r"\$ARGUMENTS", "<arguments>"),
)

#: The vocabulary, in the order it is applied: phrases, then names. `${INSTALL}` stands for the install path.
VOCABULARY: tuple[tuple[str, str], ...] = _PHRASES + _NAMES

_LEFTOVER_PATTERNS: tuple[str, ...] = (
    r"\$\{?CLAUDE_PLUGIN_ROOT\}?",
    r"<plugin-root>",
    r"\$ARGUMENTS",
    r"\bAskUserQuestion\b",
    r"\bSendMessage\b",
    r"\bTaskCreate\b",
    r"\bTaskUpdate\b",
    r"\bTodoWrite\b",
    r"\bExitWorktree\b",
    r"\bWorkflow tool\b",
    r"\*\*Workflow\*\* tool",
    r"\bAgent tool\b",
    r"\bMonitor tool\b",
    r"\bsubagent_type\b",
    r"(?<![\w-])/spec:[a-z][a-z0-9-]*",
    r"(?<![\w/-])spec:[a-z][a-z0-9-]*",
    r"(?<![\w/])/model\b",
    r"(?<![\w/])/workflows\b",
)
_LEFTOVER_RES = tuple(re.compile(p) for p in _LEFTOVER_PATTERNS)


def leftovers(text: str) -> tuple[str, ...]:
    """The Claude Code-only tokens that remain in `text`, each once, in order of first appearance."""
    found: list[tuple[int, str]] = []
    for rx in _LEFTOVER_RES:
        for m in rx.finditer(text):
            found.append((m.start(), m.group(0)))
    found.sort()
    out: list[str] = []
    for _, token in found:
        if token not in out:
            out.append(token)
    return tuple(out)


def apply_adaptations(item: str, text: str, adaptations: Iterable[Adaptation] = ADAPTATIONS
                      ) -> tuple[str, tuple[Problem, ...]]:
    """Apply the adaptations of `item`. One that matches zero or several times is a Problem naming the item."""
    problems: list[Problem] = []
    for ad in adaptations:
        if ad.item != item:
            continue
        count = text.count(ad.start)
        if count != 1:
            problems.append(Problem(item, f"adaptation '{ad.label}': its start text matches {count} times, "
                                          "expected exactly once"))
            continue
        begin = text.index(ad.start)
        end = text.find(ad.end, begin + len(ad.start) - len(ad.end) if ad.end in ad.start else begin + len(ad.start))
        if ad.end in ad.start and ad.start.endswith(ad.end):
            end = begin + len(ad.start) - len(ad.end)
        if end < 0:
            problems.append(Problem(item, f"adaptation '{ad.label}': its end text matches 0 times after the start, "
                                          "expected exactly once"))
            continue
        text = text[:begin] + ad.replacement + text[end + len(ad.end):]
    return text, tuple(problems)


def _skill_frontmatter(text: str) -> str:
    """Drop `allowed-tools` (Claude Code tool names) and the `--no-workflow` flag from a skill's frontmatter."""
    if not text.startswith("---\n"):
        return text
    close = text.find("\n---\n", 4)
    if close < 0:
        return text
    head, rest = text[:close], text[close:]
    lines = [ln for ln in head.split("\n") if not ln.startswith("allowed-tools:")]
    head = "\n".join(lines).replace(" [--no-workflow]", "")
    return head + rest


def _argument_rule(text: str, uses_arguments: bool) -> str:
    if not uses_arguments:
        return text
    if text.startswith("---\n"):
        close = text.find("\n---\n", 4)
        if close >= 0:
            cut = close + len("\n---\n")
            return text[:cut] + "\n" + ARGUMENT_RULE + "\n" + text[cut:]
    return ARGUMENT_RULE + "\n\n" + text


def _vocabulary(text: str, install_root: str) -> str:
    for pattern, repl in VOCABULARY:
        if "${INSTALL}" in repl:
            text = re.sub(pattern, lambda m, r=repl: m.expand(r.replace("${INSTALL}", install_root)), text)
        else:
            text = re.sub(pattern, repl, text)
    return text


def _install_text(install_root: "str | PurePath") -> str:
    root = install_root.as_posix() if isinstance(install_root, PurePath) else str(install_root)
    return root.rstrip("/") or "/"


def rewrite_text(item: str, text: str, install_root: "str | PurePath",
                 adaptations: Iterable[Adaptation] = ADAPTATIONS) -> tuple[str, tuple[Problem, ...]]:
    """Rewrite one skill, agent or resource. The problems are those of its adaptations only."""
    kind = item.split("/", 1)[0]
    uses_arguments = "$ARGUMENTS" in text
    text, problems = apply_adaptations(item, text, adaptations)
    if kind == "skills":
        text = _skill_frontmatter(text)
    text = _vocabulary(text, _install_text(install_root))
    if kind == "skills":
        text = _argument_rule(text, uses_arguments)
    return text, problems


def rewrite_tree(sources: Mapping[str, str], install_root: "str | PurePath",
                 adaptations: Sequence[Adaptation] = ADAPTATIONS
                 ) -> tuple[dict[str, str], tuple[Problem, ...]]:
    """Rewrite every item of `sources` (item name to text). Problems cover adaptations and leftovers, every one listed.

    An adaptation whose item is not in `sources` is ignored: there is no passage left to lose.
    """
    out: dict[str, str] = {}
    problems: list[Problem] = []
    for item in sorted(sources):
        new, found = rewrite_text(item, sources[item], install_root, adaptations)
        out[item] = new
        problems.extend(found)
        left = leftovers(new)
        if left:
            problems.append(Problem(item, "leftover Claude Code token: " + ", ".join(left)))
    return out, tuple(problems)
