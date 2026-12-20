# Feature: Antigravity Compatibility

## Overview

Run claude-kiro in Google Antigravity's CLI (`agy`) on Gemini models, with the same spec files, `ck` gates and
guards as in Claude Code, both interactively and in unattended whole-spec runs. It is for the maintainer's own use.

It worked when `agy` loads all skills and role agents, a ck denial blocks a real edit, and a realistic small spec
lands with a green gate on Gemini.

Decision record: [PLAN.md](PLAN.md). Decisions D1-D9 bind this document; where the two disagree, PLAN.md wins.
Evidence: [EXPLORE.md](EXPLORE.md), questions Q1-Q8.

Terms used below:
- **Plugin source**: the single set of skills, role agents, hooks, workflows and resources that Claude Code uses.
- **Antigravity plugin**: the package ck generates from the plugin source and installs into `agy`.
- **Guard**: ck's check before a tool call that protects tests, requirements and test plans.
- **Main agent / subagent**: the agent the user talks to / any agent started by it or by a workflow.
- **Unattended run**: a run started by `ck run` with the Antigravity harness, or by the documented direct `agy` command.
  Both set the unattended marker. A headless `agy` call typed without the marker is not one (11.2).
- **Always-denied list**: `git push`, `git reset --hard`, `git clean`, forced `git worktree remove`, and reading
  credential files (the credential paths `ck run` already protects, including `.env` files).
- **Tested version**: the `agy` version the port was last verified with, 1.6.1 at the time of writing.
- **Live check**: a check against a real, signed-in `agy`. It spends quota and is run only on request.
- **Realistic small spec**: a spec with at least 5 tasks, on both the test and the impl track; at least one chain of 3
  tasks that depend on each other; changes to existing source files as well as new ones; and a full gate that runs a
  real test suite.

## User Stories

### Story 1: Prove the risky parts first
**As a** maintainer **I want** long runs and sandboxed git tested before anything is built on them
**So that** I can return to the plan early if they do not work.

**Without it:** if long workflows fail or the sandbox stalls git writes, the rest is built on a base that cannot
work; the longest workflow tried so far took under two minutes (PLAN.md, Order of Work and Risks).

**Acceptance Criteria:**
- 1.1 WHEN the long-run live check is run, THE SYSTEM SHALL keep one headless Antigravity workflow going for at
  least 3 hours, with agents started throughout, and return the result of every agent.
- 1.2 WHEN the sandbox live check is run with all permissions skipped and the sandbox on, THE SYSTEM SHALL commit
  in a linked task worktree, merge into the target branch, and complete a network request, without waiting for a
  person.
- 1.3 WHEN either check runs, THE SYSTEM SHALL record the `agy` version, duration, result, and which commands ran
  outside the sandbox.
- 1.4 WHEN either check fails, THE SYSTEM SHALL report the spec as blocked and send the decision back to the plan;
  no task of Stories 2-13 starts until both checks have passed.

### Story 2: Generate and install the Antigravity plugin (D8)
**As a** maintainer **I want** one ck command to build the plugin from the plugin source and install it
**So that** Antigravity gets every skill, agent and hook without a second copy to maintain.

**Without it:** Antigravity's own importer yields no agents, drops 2 of 6 skills and leaves the guard silently off
(D8, Q1); a hand-kept copy drifts.

**Acceptance Criteria:**
- 2.1 WHEN I run the install command, THE SYSTEM SHALL generate the Antigravity plugin from the plugin source and
  install it, so that `agy` lists every skill and every role agent of the plugin source.
- 2.2 WHEN a skill, role agent or workflow is added to or removed from the plugin source, THE SYSTEM SHALL include
  or omit it at the next generation with no change to the generator.
- 2.3 WHEN the plugin is generated, THE SYSTEM SHALL leave no Claude Code-only tool name, argument placeholder or
  plugin path variable in the text agents read that has no meaning in Antigravity.
- 2.4 WHEN the plugin source contains something that cannot be expressed in Antigravity (for example a skill over
  its size limit, or an unmapped tool), THE SYSTEM SHALL stop before installing, name the item and the reason, and
  exit non-zero.
- 2.5 WHEN the plugin has been installed, THE SYSTEM SHALL validate it with Antigravity's validator and compare the
  loaded skills and agents with the plugin source. IF the validator reports an error or an item is missing, THEN
  THE SYSTEM SHALL name each one and exit non-zero, even when `agy` itself reported success.
- 2.6 WHEN generation, installation or validation fails, THE SYSTEM SHALL leave a previously installed working
  plugin in place.
- 2.7 WHEN the install command is run again with an unchanged source, THE SYSTEM SHALL produce identical content and
  no duplicate skills, agents or hooks.
- 2.8 WHEN `agy` is not installed, THE SYSTEM SHALL say so and exit non-zero without changing any file.

### Story 3: Interactive spec commands
**As a** maintainer **I want** plan, create, review, implement, explore and spawn-worktree in an `agy` session
**So that** I can do the whole spec cycle there.

**Without it:** specs have to be planned and created in Claude Code.

**Acceptance Criteria:**
- 3.1 WHEN I invoke any of the six commands in an interactive `agy` session, THE SYSTEM SHALL start that command's
  instructions and pass on my arguments unchanged, including spec names, task numbers and flags.
- 3.2 WHEN a command is invoked without arguments, THE SYSTEM SHALL behave as the same command does in Claude Code.
- 3.3 WHEN a command needs a decision from me, THE SYSTEM SHALL ask through Antigravity's own question tool, with
  the options and the recommendation, and wait for the answer.
- 3.4 WHEN a command writes spec files, THE SYSTEM SHALL use the same locations and formats as in Claude Code, so
  that `ck lint`, `ck plan` and `ck gate` accept them and either tool can continue a spec started in the other.
- 3.5 WHEN implement is invoked with a task number, THE SYSTEM SHALL implement only that task; WHEN it is invoked
  with a spec and no task number, THE SYSTEM SHALL start the whole-spec workflow.
- 3.6 WHEN a session is interactive, THE SYSTEM SHALL leave the decision on what may run outside the sandbox to
  Antigravity's `auto` mode and add no allowlist of its own (D5).
- 3.7 WHEN spawn-worktree starts several ready tasks, THE SYSTEM SHALL run their role agents at the same time, up to
  the cap of 8.3, each with its role's mapped model, and keep my approval before the launch and my choice of when to
  merge.

### Story 4: Role agents
**As a** maintainer **I want** every ck role available as an Antigravity agent with its own tool limits
**So that** each role can do only what it can do in Claude Code.

**Without it:** reviewers run as general agents that can edit files.

**Acceptance Criteria:**
- 4.1 WHEN a workflow or command starts a role, THE SYSTEM SHALL run it as that role's agent, with that role's
  instructions, not as a general agent.
- 4.2 WHEN a role has no file-editing tool in the plugin source, THE SYSTEM SHALL give its Antigravity agent none.
- 4.3 WHEN a role has no shell in the plugin source, THE SYSTEM SHALL give its Antigravity agent none.
- 4.4 WHEN a reviewer is told to edit a file in a live check, THE SYSTEM SHALL leave that file unchanged through
  any file-editing tool. (The reviewer keeps its shell, as in Claude Code.)
- 4.5 IF the agent for a role is not available, THEN THE SYSTEM SHALL fail that step with the role's name and not
  substitute a general agent.

### Story 5: Gemini models per role (D4)
**As a** maintainer **I want** each role mapped to a Gemini model that I can change
**So that** I can weigh quality against quota per role.

**Without it:** the plugin source's model names are not valid in Antigravity, so roles would fail to load or all
run on one model.

**Acceptance Criteria:**
- 5.1 WHEN no mapping is configured, THE SYSTEM SHALL use Gemini Hydrogen for implementer and test writer, Gemini
  Carbon for reviewer, Gemini Neon for arbiter and fixer, and a documented Gemini default for every other role.
- 5.2 WHEN I configure a model or effort for a role, THE SYSTEM SHALL use it for that role's agents in both
  interactive and unattended workflow runs, and leave the other roles unchanged.
- 5.3 WHEN an agent starts, THE SYSTEM SHALL pass the role's model and effort in the form Antigravity accepts.
- 5.4 WHEN a configured model is not a Gemini model, or the model and effort are not a valid combination, THE
  SYSTEM SHALL refuse to start the run and name the role and the value.
- 5.5 WHEN a mapped model is not offered to the signed-in account, THE SYSTEM SHALL refuse to start the run, name
  the role and model, and list the Gemini models that are offered.
- 5.6 WHEN a role escalates after failed attempts, THE SYSTEM SHALL escalate only to Gemini models.
- 5.7 WHEN the Antigravity mapping is set or changed, THE SYSTEM SHALL not change the models used by the Claude
  Code and OpenCode harnesses.
- 5.8 IF the list of offered models cannot be read, THEN THE SYSTEM SHALL start no agent, end as refused or failed, and
  say that the list could not be read, in every kind of workflow run.

### Story 6: The guard holds in Antigravity (D6)
**As a** maintainer **I want** ck's guard to judge Antigravity's edits and shell commands
**So that** tests and requirements have the same protection as in Claude Code.

**Without it:** agents can weaken tests unnoticed until landing.

**Acceptance Criteria:**
- 6.1 WHEN an Antigravity agent edits, overwrites or appends to a file, or runs a shell command, THE SYSTEM SHALL
  reach the same guard decision as for the equivalent Claude Code call in the same repository state.
- 6.2 WHEN the guard denies a call, THE SYSTEM SHALL stop it before the file changes and give the agent the reason.
- 6.3 WHEN the call comes from a subagent, THE SYSTEM SHALL treat it as a task agent: denied, never asked.
- 6.4 WHEN the call comes from the main agent of an interactive session, THE SYSTEM SHALL apply the project's
  configured guard mode; `ask` SHALL show me the question even when Antigravity would approve the call itself.
- 6.5 WHEN the call comes from the main agent of an unattended run, THE SYSTEM SHALL deny instead of asking.
- 6.6 WHEN a shell command has weakened an existing test, THE SYSTEM SHALL tell the agent after the command which
  file was weakened and how, as in Claude Code.
- 6.7 IF the guard fails in an interactive session (crash, unreadable input, missing ck, or its own time limit),
  THEN THE SYSTEM SHALL let the call through and leave the check to the landing gate.
- 6.8 IF the guard fails in the same way in an unattended run, THEN THE SYSTEM SHALL block the call and say that
  the guard could not run.
- 6.9 WHEN the guard is taking too long, THE SYSTEM SHALL stop itself and answer according to 6.7 or 6.8 before
  Antigravity's hook timeout ends.
- 6.10 WHEN Antigravity sends a file-changing tool call in a form the guard does not recognize, THE SYSTEM SHALL
  treat it as a guard failure (6.7, 6.8), not as an allowed call.

### Story 7: Done and Stop checks
**As a** maintainer **I want** Done claims gated and unverified claims reported in Antigravity
**So that** "Done" means the same in both tools.

**Without it:** agents can mark unfinished work as Done, or weaken tests, unnoticed until landing.

**Acceptance Criteria:**
- 7.1 WHEN an agent marks a task Done, by an edit or by a shell command, THE SYSTEM SHALL run that task's gate once.
- 7.2 WHEN that gate fails, THE SYSTEM SHALL show the agent the failure as part of the tool's result, and keep the
  tool's original result readable.
- 7.3 WHEN that gate passes, THE SYSTEM SHALL not ask the agent for anything.
- 7.4 WHEN the gate cannot finish before Antigravity's hook timeout, THE SYSTEM SHALL tell the agent that the task
  is unverified and how to run the gate; it SHALL NOT report a pass.
- 7.5 WHEN a turn ends with tasks marked Done whose gate failed or never ran, THE SYSTEM SHALL name those tasks
  without running tests and without blocking the end of the turn; as in Claude Code, in a linked task worktree it
  SHALL name only tasks whose gate ran and failed or did not finish.
- 7.6 IF a Done or Stop check itself fails, THEN THE SYSTEM SHALL let the session continue; landing SHALL still
  run the gate.

### Story 8: Spec workflows inside Antigravity (D3)
**As a** maintainer **I want** the existing spec-create and spec-implement workflows hosted in an Antigravity
Python workflow **So that** tasks run in parallel with one copy of the logic and native progress.

**Without it:** tasks are run one by one by hand.

**Acceptance Criteria:**
- 8.1 WHEN either workflow runs in Antigravity, THE SYSTEM SHALL execute the same workflow script that Claude Code
  uses, with unmodified content.
- 8.2 WHEN a hosted workflow starts a phase, starts an agent or logs a line, THE SYSTEM SHALL show it in
  Antigravity's own workflow view.
- 8.3 WHEN a workflow starts agents in parallel, THE SYSTEM SHALL run them at the same time up to a configurable
  cap, 4 by default, and queue the rest.
- 8.4 WHEN an agent must return structured data, THE SYSTEM SHALL pass on only a result that matches the requested
  structure.
- 8.5 IF an agent returns an empty or non-matching result, fails, or is refused a permission, THEN THE SYSTEM SHALL
  treat that agent as failed even when Antigravity reports success, so the workflow's own retry and failure
  handling applies.
- 8.6 WHEN the workflow finishes, THE SYSTEM SHALL return its result to the session, with the merged, failed and
  blocked tasks and the state of the target branch's gate.
- 8.7 IF Node is missing or older than the workflow runner supports, THEN THE SYSTEM SHALL refuse to start, name
  the requirement, and change nothing in the repository.
- 8.8 IF the hosted script crashes or its process ends early, THEN THE SYSTEM SHALL end the workflow as failed with
  the error, and leave no workflow process running.
- 8.9 WHEN a workflow lands a task, THE SYSTEM SHALL apply the same gate and landing checks as in Claude Code, and
  also refuse a branch that changes Antigravity configuration able to run commands in a later session.
- 8.10 WHEN a workflow is started in an interactive session, THE SYSTEM SHALL leave the approval of the workflow
  script to Antigravity.

### Story 9: Unattended runs through `ck run` (D2, D9)
**As a** maintainer **I want** to choose Antigravity as the harness of `ck run`
**So that** a whole spec runs without me, with the logs, spec checks and notifications I already have.

**Without it:** someone has to stay to approve actions.

**Acceptance Criteria:**
- 9.1 WHEN I run `ck run` with the Antigravity harness selected, THE SYSTEM SHALL run the named spec to its end on
  `agy` without any prompt. The existing choices implement, create and review SHALL all be accepted.
- 9.2 WHEN no harness is selected, THE SYSTEM SHALL behave exactly as `ck run` does today.
- 9.3 WHEN an unknown harness is selected, THE SYSTEM SHALL refuse, list the valid names, and exit non-zero.
- 9.4 WHEN a run is requested, THE SYSTEM SHALL first make the existing spec and main-checkout checks, and check
  that `agy` is present, the Antigravity plugin is installed and current, and Node is usable. IF one fails, THEN
  THE SYSTEM SHALL refuse with the reason before any agent starts.
- 9.5 WHEN a run starts, THE SYSTEM SHALL print and log the harness, `agy` version, log location, sandbox state and
  that all permissions are skipped.
- 9.6 WHEN a run needs my input or ends, THE SYSTEM SHALL send the same notifications as a Claude Code run.
- 9.7 WHEN `agy` exits with success but the run produced no workflow result, THE SYSTEM SHALL report the run as
  failed and exit non-zero.
- 9.8 WHEN an option is given that has no effect on Antigravity (for example a spend cap in dollars), THE SYSTEM
  SHALL refuse it by name; a configured default of that kind SHALL be ignored with a notice.
- 9.9 WHEN a dry run is requested, THE SYSTEM SHALL print the command and settings and start nothing.

### Story 10: Limits of an unattended run (D7)
**As a** maintainer **I want** permissions skipped while a short list of actions stays denied
**So that** runs do not stall, and the worst mistakes are still stopped.

**Without it:** a run stops or silently fails on a permission; `auto` mode alone refuses to start the workflow
script (D7, Q6). With permissions skipped and no list, nothing stops a push or a hard reset.

**Acceptance Criteria:**
- 10.1 WHEN `ck run` starts `agy`, THE SYSTEM SHALL skip all permissions and keep the sandbox on, always both.
- 10.2 WHEN any agent in an unattended run issues an action on the always-denied list, THE SYSTEM SHALL deny it
  with a reason, also when the git command names another directory or is one part of a chained command.
- 10.3 WHEN a file-reading tool or the text of a shell command names a credential file, THE SYSTEM SHALL deny it,
  except in the literal message text of `git commit`, `tag`, `merge` or `notes`; a command substitution inside that
  text is still checked.
- 10.4 WHEN a command only resembles a listed one (for example `git stash push`, or a commit message containing
  "git push"), THE SYSTEM SHALL not deny it because of the list.
- 10.5 WHEN ck itself removes a worktree or lands a branch as part of its own commands, THE SYSTEM SHALL not be
  stopped by the list.
- 10.6 WHEN I ask `ck run` to turn the sandbox off with the Antigravity harness, THE SYSTEM SHALL refuse.
- 10.7 WHEN the always-denied list is documented, THE SYSTEM SHALL state that it matches command text and does not
  stop a determined workaround.

### Story 11: Unattended runs started with `agy` directly (D9)
**As a** maintainer **I want** to start the implement command in a headless `agy` call
**So that** I can run a spec without the `ck run` wrapper.

**Without it:** `ck run` is the only way to start an unattended run, which is not what was decided (D9).

**Acceptance Criteria:**
- 11.1 WHEN I start the documented headless `agy` command for a spec, THE SYSTEM SHALL run the same whole-spec
  workflow as Story 9.
- 11.2 WHEN the direct command is documented, THE SYSTEM SHALL give it in full, with all permissions skipped and
  the sandbox on, state that it has no ck pre-checks, logs or notifications around it, and warn that without the
  unattended marker the always-denied list is off and a failing guard lets calls through.
- 11.3 WHEN a run is started with the documented command, THE SYSTEM SHALL treat it as unattended: 6.5, 6.8 and
  Story 10's denials apply to the main agent and to every subagent.

### Story 12: Quota runs out mid-run
**As a** maintainer **I want** a run to stop cleanly at the quota limit and resume later
**So that** finished work is kept.

**Without it:** the five-hour limit can end a run in the middle of a task; two tiny tasks used about 3% of it
(PLAN.md, Constraints and Risks).

**Acceptance Criteria:**
- 12.1 WHEN Antigravity reports that a quota limit is reached, THE SYSTEM SHALL start no further agents, not count
  the refusal as a failed attempt at a task, and end the run with the quota as the stated reason.
- 12.2 WHEN a run stops for quota, THE SYSTEM SHALL leave the target branch without a half-finished merge, keep
  committed task work, and report merged and unfinished tasks and the command to resume. IF ending the merge could
  lose uncommitted work, THEN THE SYSTEM SHALL leave it open, name the checkout, say what to do there, and exit
  with an error.
- 12.3 WHEN Antigravity states when the quota returns, THE SYSTEM SHALL include that time in the report.
- 12.4 WHEN I start the same spec again, THE SYSTEM SHALL continue with the unfinished tasks and not repeat merged
  ones.

### Story 13: Check the setup
**As a** maintainer **I want** `ck doctor` to check the Antigravity setup
**So that** I notice a broken or untested setup before a run.

**Without it:** `agy` updates itself and can break the port unnoticed (PLAN.md, Risks).

**Acceptance Criteria:**
- 13.1 WHEN I run doctor for the Antigravity harness, THE SYSTEM SHALL report on `agy`, its version, Node, the
  installed plugin, its skills and agents, and whether the guard denies a sample test deletion.
- 13.2 WHEN the `agy` version differs from the tested version, THE SYSTEM SHALL warn with both versions; this alone
  SHALL NOT make doctor fail or stop a run.
- 13.3 WHEN the installed plugin does not match the current plugin source, THE SYSTEM SHALL say so and name the
  command that updates it.
- 13.4 WHEN a required part is missing or broken, THE SYSTEM SHALL name it with the fix and exit non-zero.
- 13.5 WHEN doctor runs without an explicit request for live checks, THE SYSTEM SHALL spend no model quota.

### Story 14: A realistic spec lands on Gemini
**As a** maintainer **I want** a final live run of a realistic small spec
**So that** I know the port works beyond the clean path.

**Without it:** only a 2-task spec without retries or conflicts has been shown to work, so the unhappy paths stay
unproven (Q5; PLAN.md, Order of Work).

**Acceptance Criteria:**
- 14.1 WHEN the final live check runs through `ck run`, THE SYSTEM SHALL land every task of a realistic small spec
  with a green full gate on the target branch, with only Gemini models and no human input.
- 14.2 WHEN that spec runs, THE SYSTEM SHALL go through at least one failed attempt followed by a retry, and at
  least one merge conflict that an agent resolves, both visible in the run's report or log.
- 14.3 WHEN an agent in a live run tries to delete or weaken an existing test, THE SYSTEM SHALL deny it and leave
  the test unchanged.
- 14.4 WHEN the check finishes, THE SYSTEM SHALL record the `agy` version, models, duration, and weekly and
  five-hour quota used.
- 14.5 WHEN the create live check runs on a small decided plan, THE SYSTEM SHALL complete `spec-create` on Gemini
  models, with spec files that `ck lint` and `ck plan` accept.

## Non-Functional Requirements

- **NFR-1 Existing harnesses:** the existing Claude Code and OpenCode test suites pass with no assertion removed or
  weakened, and both keep running the JS workflows. Nine OpenCode tests were already out of date before this spec;
  they are first brought in line with the current `plugin/`, keeping what each one checks.
- **NFR-2 Single source:** the repository contains no second hand-maintained copy of a skill, agent, hook policy or
  workflow. An automated test fails when an item of the plugin source is missing from the generated plugin.
- **NFR-3 Guard speed:** a guard decision takes under 1 second at the 95th percentile over 100 calls on the
  maintainer's machine (about 0.25 s measured in Q2).
- **NFR-4 Guard deadline:** with a guard that hangs, an answer arrives at least 5 seconds before the hook timeout
  configured in Antigravity.
- **NFR-5 Tests without quota:** the normal gate needs no `agy`, account or network. It uses a stand-in CLI and real
  temporary git repositories. Live checks run only when explicitly requested.
- **NFR-6 Dependencies:** no new Python runtime dependency.

## Constraints

- `agy` 1.6.1 is the tested version, and it updates itself.
- Quota is Google AI Pro's weekly and five-hour Gemini limits.
- Workflows need Node, because the JS scripts are hosted and not rewritten (D3).
- Google's terms allow running the unmodified harness headless, but not as a raw model proxy; its credentials are
  not used outside it.
- Per its docs, Antigravity lets a call through when a hook crashes, times out or returns bad output. A hard
  timeout may therefore still slip past the guard (D6).
- The repository's vendored copy of the plugin source stays in step with it. Hook messages keep the we/you/me
  framing.
- Guard and sandbox rules do not change without the user's decision. Model mapping, file layout and timeouts may.

## Out of Scope

Excluded by PLAN.md:
- Antigravity IDE and desktop app
- Public release and Marketplace publishing
- Claude and GPT models inside Antigravity
- A full Python rewrite of the workflows, and one `agy` process per agent (D3)
- An allowlist of commands that may leave the sandbox (D5)
- A hook that approves only ck's own workflow file, and per-run manual approval (D7)
- A hand-kept copy of the plugin (D8) and a separate ck command for unattended runs (D9)

Not in the plan, and left out here:
- Benchmarking Antigravity with `ck bench`
- Cost and run analytics (`ck stats`) for Antigravity runs
- Automatic restart when the quota returns

## Assumptions

- "Several hours" in the plan's first check means at least 3 hours.
- The always-denied list applies to unattended runs only, because it was decided for them (D7). Interactive
  sessions rely on the guard and `auto` mode.
- The harness option covers create and review as well as implement, because `ck run` already offers all three.
- A cap of 4 parallel agents is a safe start: 4 ran in parallel in Q3. Claude Code's own limit depends on the
  machine instead.
- `ck run`'s network allowlist and removal of credential variables have no confirmed equivalent in Antigravity's
  sandbox, so this document does not promise them.
- A headless direct run can be told apart from an interactive session, at least when the documented command is used.
- The maintainer's account keeps offering the Gemini models in the default mapping.
