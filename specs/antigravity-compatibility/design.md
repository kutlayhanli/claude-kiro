# Design: Antigravity Compatibility

## Overview

claude-kiro has one editable source, `plugin/`, and two consumers: Claude Code loads it directly (or vendored by
`src/claude_kiro/plugin.py`), and the OpenCode port (`opencode/`) rewrites it and runs the JS workflows through
`opencode/src/runner.mjs`. Antigravity becomes a third consumer. A new Python package, `src/claude_kiro/antigravity/`,
generates an Antigravity plugin from `plugin/`, translates Antigravity's hook payloads for the existing guard code,
hosts the JS workflows in an Antigravity Python workflow, and gives `ck run` and `ck doctor` an `antigravity` harness.

How the PLAN.md decisions shape it:

- **D3 (Python host, one copy of the JS):** one generated script, `ck_workflow.py`, starts `runner.mjs` under Node and serves
  its messages with Antigravity's own `agent()`, `phase()` and `log()`, as probe Q7 did. The runner supplies `ck()`, so
  the plan, land and gate steps of `spec-implement` run directly and not through agents. `spec-create` does not use
  `ck()`: its `ck` steps still go through the runner agent.
  The host runs the same workflow files as Claude Code, byte for byte (8.1). Both files gain one optional argument,
  `agentRoles`, which only `prepare` sets; without it they make the same calls as before.
- **D4 (Gemini only):** a separate `antigravity` config section maps roles to Gemini models. The `agents` section, which
  Claude Code and OpenCode use, is not touched.
- **D5:** interactive sessions get no sandbox rule and no allowlist from us.
- **D6 (hook failure):** a small launcher around `ck` owns the deadline and the failure answer: pass in an interactive
  session, deny in an unattended run.
- **D7 (unattended):** `--dangerously-skip-permissions` and `--sandbox` are always passed together. The always-denied
  list is a pure function called by the same hook.
- **D8:** the plugin is generated, checked, then installed. Nothing generated is committed.
- **D9:** `ck run --harness antigravity` and a documented `agy` command start the same skill.
- **Order of Work:** the two live checks of Story 1 are built and run first, and depend on nothing else here.

Facts read from `agy` 1.6.1 and its docs on 2026-12-19, in addition to EXPLORE.md:

| Fact | Consequence |
|---|---|
| `agy` attaches to a shared local server unless `--no-server` is given | Unattended runs pass `--no-server`. Otherwise hooks could see the environment of an older server and miss `CK_RUN_HEADLESS` |
| Plugin hook commands run with the plugin root as working directory; no plugin-root variable is documented | `hooks.json` uses `./` paths |
| Hook payloads carry no agent name or type | The host marks the arbiter's prompt (see Caller identity) |
| The `Stop` hook can only continue the loop or allow the stop | The Stop check reports through `PostInvocation` (see Hooks) |
| Plugins have no workflow component | The host script ships in `scripts/` and is copied into the project before a run |
| Skills become `/<skill-name>` with no plugin prefix; no argument placeholder is documented | Skills are named `spec-<name>`; the argument rule is written into the text |
| `agy models` prints `slug<TAB>display name` per model and effort; `agy usage --json` gives remaining fraction and reset time per quota window (stand-in shape: `{"windows": [{"name", "gemini", "remainingFraction", "resetsAt"}]}`; the real shape is read only in `agy.py`). Neither uses model quota | Model validation and quota detection use them |
| Gemini Carbon is offered at Low, Medium and High only; the other Gemini models also at XHigh | Combinations are checked against the offered list, not a fixed table |

## Components

### Existing Components to Modify

- `src/claude_kiro/harnesses.py` - `Harness` gets an optional `run` field; the `antigravity` harness is registered.
  Bench is out of scope, so its `run_arm` and `check_options` raise `BenchError` with that message (9.3, 13.1).
- `src/claude_kiro/cli/run.py` - new `--harness` option (default `claude`). The spec and main-checkout checks in
  `preflight` move into `spec_preflight`, used by both harnesses; the Claude sandbox checks stay in `preflight`.
  The Claude path keeps its argv, env, output and exit codes (9.2). `NotifyWatcher` and `_prepare_spool` are reused.
- `src/claude_kiro/cli/main.py` - registers the `ck antigravity` group. `doctor` needs no change: it already dispatches
  through the registry.
- `src/claude_kiro/hooks/pre_tool_guard.py` - new `evaluate(input_data)`: today's `_hook` under a public name, which
  raises on an internal error. `hook()` keeps catching everything, so Claude Code behavior is the same (6.1, 6.8).
- `src/claude_kiro/hooks/done_verify.py` - new `record_unfinished(input_data)`: records the newly Done tasks as
  `"timeout"` and the file as seen, so the gate is not run again on the next shell command (7.1, 7.4).
- `src/claude_kiro/hooks/stop_verify.py` - in the session's own checkout it already lists any claim that is not
  `"pass"`. In a linked task worktree it lists only `"fail"`, so a timed-out gate there would be dropped. That branch now
  also lists `"timeout"` (7.5). A task there without any claim is work in flight and is not named, as today (7.5). The message says
  "gate did not finish" for `"timeout"`. Claude Code never records `"timeout"`, so nothing changes there.
- `src/claude_kiro/worktrees.py` and `src/claude_kiro/protect.py` - both `PROTECTED_PATHS` tuples gain `.agents/**`,
  `**/.agents/**`, `.gemini/**`, `**/.gemini/**` and `.antigravity-plugin/**` (8.9). This applies to landings from every
  harness, because the files are dangerous whoever lands them.
- `plugin/workflows/spec-implement.js` and its vendored copy `.claude/workflows/spec-implement.js` - with
  `args.agentRoles === true`, `roleOpts` and `RISKY_REVIEW` also set `opts.agentRole`, and `escalated()` keeps it.
  Today an escalated call drops its `role` tag, so a host cannot tell which role it belongs to (4.1). Without the
  argument, calls are the same as before.
- `plugin/workflows/spec-create.js` and its vendored copy `.claude/workflows/spec-create.js` - with
  `args.agentRoles === true`, an arbiter call sets `role: 'arbiter'` or `'arbiter_risky'` by its tier, and `thinCk` sets
  `role: 'runner'`. Today these calls carry only an `agentType`, so the role mapping would not reach them (5.1, 5.2).
  Without the argument, calls are the same as before in Claude Code and OpenCode.
- `opencode/src/runner.mjs` - three additions:
  - `ck()` writes `options.stdin` to the child and always closes its stdin. The workflow already passes `stdin` for
    `park` and the `arbiter` commands, but the runner ignores it and leaves the pipe open, so those commands can wait
    for input until the four-hour timeout. This also fixes OpenCode.
  - a `{t:"stop"}` message (see Quota stop).
  - with `CK_RUNNER_EXIT_ON_DISCONNECT=1`, the runner stops its `ck` children and exits when the IPC channel closes (8.8).
- `pyproject.toml` - the wheel and sdist also include `opencode/src/runner.mjs`, as `claude_kiro/_runner/runner.mjs`. No
  new dependency (NFR-6).
- `README.md` - an Antigravity section: install, role mapping, `ck run --harness antigravity`, the full direct command
  and its limits (11.2), and what the always-denied list does not stop (10.7).

### New Components

All under `src/claude_kiro/` unless another path is given.

| Path | Responsibility |
|---|---|
| `antigravity/__init__.py` | Constants: `TESTED_VERSION = "1.6.1"`, `PLUGIN_NAME = "claude-kiro"`, `MIN_NODE = 20`, `DEFAULT_MAX_AGENTS = 4`, hook timeouts |
| `antigravity/generate.py` | Render `plugin/` into an Antigravity plugin, in memory; refuse what cannot be expressed |
| `antigravity/rewrite.py` | Text adaptation of skills, agents and resources, and the scan for leftovers |
| `antigravity/install.py` | Validate, install, compare, restore on failure; `plugin_status` |
| `antigravity/agy.py` | The only module that starts `agy` for queries: version, models, usage, agents, plugin commands. `CK_AGY_BIN` overrides the binary, for the stand-in CLI |
| `antigravity/models.py` | Role to Gemini model mapping, config reading, validation |
| `antigravity/payload.py` | Antigravity hook payload to Claude Code hook input, and the answer back |
| `antigravity/denylist.py` | The always-denied list (pure) |
| `antigravity/hook_entry.py` | `ck antigravity hook <event>`: payload, deny list, existing hooks, answer |
| `antigravity/hook_launcher.py` | Standalone script, standard library only. Copied into the plugin. Finds `ck`, keeps the deadline, gives the failure answer |
| `antigravity/host_core.py` | Standalone, standard library only, Python 3.8 syntax. The workflow host and its pure decisions. Copied into the plugin as `scripts/ck_workflow.py` with one entry line added |
| `antigravity/prepare.py` | Checks before a workflow starts; writes the host script and run files |
| `antigravity/finish.py` | After a run that did not complete: leaves the target clean, releases claims, writes the report |
| `antigravity/run.py` | The `antigravity` side of `ck run` |
| `antigravity/live.py` | Opt-in live checks and their records |
| `cli/antigravity.py` | The `ck antigravity` command group |
| `cli/doctor_antigravity.py` | `doctor_antigravity(project_dir) -> int` |

`hook_launcher.py` and `host_core.py` are normal modules in the package, so tests import them. The generator copies
their text. They must not import `claude_kiro`: Antigravity runs them with its own Python.

### Generated plugin

agy installs a plugin to `$HOME/.gemini/config/plugins/<name>/` (confirmed by `agy plugin list --json`); that absolute path is the install root that `render_plugin` and VOCABULARY use for `${CLAUDE_PLUGIN_ROOT}`.

Nothing in this tree is edited by hand or committed:

```
claude-kiro/
  plugin.json                    name, version (ck's), description
  hooks.json                     hook groups (see Hooks)
  ck-manifest.json               InstalledManifest (see Data Models)
  skills/spec-<name>/SKILL.md    one per plugin/skills/<name>/
  agents/ck-<name>.md            one per plugin/agents/<name>.md
  resources/*.md                 rewritten plugin/resources/
  workflows/*.js                 byte-identical plugin/workflows/
  scripts/ck_workflow.py         host_core.py plus the entry line
  scripts/runner.mjs             byte-identical opencode/src/runner.mjs
  hooks/ck-hook.sh, hooks/hook_launcher.py
  bin/ck                         byte-identical plugin/bin/ck
```

**Lists come from the directories.** The generator reads `plugin/skills/*/SKILL.md`, `plugin/agents/*.md`,
`plugin/workflows/*.js` and `plugin/resources/*.md`. It does not use `SKILLS` or `AGENT_ROLES` from
`src/claude_kiro/plugin.py` (2.2).

**Tools.** Each role agent gets an explicit tool list:

| Plugin source | Antigravity |
|---|---|
| `Read`, `Grep`, `Glob` | `read_file` (no search tools are documented) |
| `Edit`, `MultiEdit` | `edit_file` |
| `Write` | `write_file` |
| `Bash` | `run_command`, `manage_task` |
| `WebSearch` | `search_web` |
| `WebFetch` | `run_command` (fetches with curl, in the form below) |
| no `tools` line | `read_file`, `edit_file`, `write_file`, `run_command`, `manage_task`, `search_web` |

Any other tool name stops generation. A role without `Bash` but with `Grep` or `Glob` (today the auditor) gets one extra
sentence in its body: it has no search tool and should open the files its prompt names. Agent files carry no model,
because Antigravity accepts only tiers there; the host passes the model per call. `maxTurns` has no equivalent and is
dropped.

**Fetching (added at landing, 2026-12-24, user decision "Fetch via curl").** Antigravity 1.6.1 lists
`read_url_content`, but a live session showed the model cannot call it (its callable tools: `run_command`,
`manage_task`, `read_file`, `write_file`, `edit_file`, `search_web` and the subagent and workflow tools). So a role with
`WebFetch` (researcher, verifier) gets `run_command` and one extra sentence (`generate.FETCH_SENTENCE`): fetch a page
with exactly `curl -sL --max-time 60 -w '\nck-fetch: %{http_code} %{url_effective}\n' '<url>'`, one URL per command.
`antigravity/fetch.py` translates agy calls for the research ledger (`hooks/research_ledger`): `search_web` {query} is
`WebSearch`, `read_file` {Path} is `Read` (a ticket read binds the agent), a command in the fetch form is `WebFetch`
{url}, and after it ran the `ck-fetch:` trailer gives the result's status code and final URL (none: not a success).
While a research run is active, any other command that reaches the web (curl or wget in another form, urllib, a pipe
after curl) is denied with the form to use, so every fetch is counted and capped. Known gap: a shell can still reach the
web in ways the word check does not see; Claude Code's researcher has no shell, so its caps are tighter.

**Text.** `rewrite.py` works in three steps:
1. `ADAPTATIONS`: passages that describe Claude Code mechanics (choosing the Workflow script, `ExitWorktree`,
   `/model`, the inline script for a single task, Phase 3 of `spawn-worktree`) are replaced as a block. Each entry names its file and its start and end
   text, and must match exactly once; otherwise generation fails. A changed skill cannot silently lose its adaptation.
2. `VOCABULARY`: names, for example `AskUserQuestion` to `ask_question`, `/spec:<x>` to `/spec-<x>`, `spec:<role>` to
   `ck-<role>`, `${CLAUDE_PLUGIN_ROOT}` to the absolute install path.
3. `leftovers()` scans for Claude Code-only tokens. A hit stops generation (2.3, 2.4).

`$ARGUMENTS` becomes `<arguments>`, and each skill that uses it starts with the rule: `<arguments>` is everything typed
after the command name, copied unchanged, and empty when nothing was typed (3.1, 3.2).

**Hooks.** `HOOK_MAP` names how each hook in `plugin/hooks/hooks.json` is expressed: `pre-tool-guard`, `done-verify` and
`stop-verify` are mapped; `research-ledger` is mapped too (added at landing): the pre-tool launcher runs it after the
guard, and the post-tool launcher records a fetch's result (Fetching, above); `post-file-ops` is listed as omitted,
because PLAN.md's scope names only guard, Done check and Stop check. A hook in neither list stops generation, so a new hook is never dropped silently.

**Limits.** A rewritten `SKILL.md` may be at most 46,080 bytes, Antigravity's activation limit. `implement` is 36,017
bytes in the source. Descriptions may be at most 1,024 characters and names 64.

**Names.** The generator writes every name itself. A skill from `plugin/skills/<dir>/` is named `spec-<dir>`, both
as its directory and as the `name:` in its frontmatter; a `name:` line in the source skill is replaced, not kept. A role
agent from `plugin/agents/<stem>.md` is named `ck-<stem>`, as its file stem and as its `name:`. A generated name over 64
characters is a generation problem (2.4) that names the item and the limit, so it stops before anything is written.

### Hooks

| Antigravity event | Matcher | Runs | Hook timeout | Launcher answers by |
|---|---|---|---|---|
| `PreToolUse` | `*` | deny list (unattended), then `pre_tool_guard.evaluate` | 30 s | 20 s |
| `PostToolUse` | `edit_file\|write_file\|run_command` | `done_verify.hook`, which includes `post_bash_check` | 600 s | 585 s |
| `PostInvocation` | none | `stop_verify.hook`, main agent only | 30 s | 20 s |

The command is `sh ./hooks/ck-hook.sh <event>`. The shell script runs `python3 -I hook_launcher.py <event>`. If
`python3` is missing or fails, the script prints the failure answer itself. The launcher starts
`bin/ck antigravity hook <event>` in its own process group, passes the payload on, and kills the group at the deadline.
It accepts only exit code 0 and one JSON object of the expected form; anything else is a guard failure.

**Matcher `*`** is needed to see file-reading tools (10.3) and new file-changing tools (6.10). `classify_tool` sorts
calls: known tools, harmless tools, and unrecognized file-changing calls. A call is in the last group when a known file
or shell tool lacks its expected arguments, or when an unknown tool's name or arguments show that it writes files.
Each known file-changing or shell tool has a fixed set of accepted argument names, taken from the captured payloads: its
change fields, plus harmless metadata listed by name. Any other argument name puts the call in the last group, so a new
change field cannot pass unseen (6.10). `BypassSandbox` is an accepted argument of `run_command`: Antigravity decides what
leaves the sandbox (3.6, D5), and agents set it for git writes in linked worktrees, which unattended runs need (1.2).
Other unknown tools pass, because blocking them would also block Antigravity's own new tools.

**Caller identity.**
- The hook entry parses stdin with a JSON reader that rejects a repeated key in any object, at any depth (for example
  `json.loads` with an `object_pairs_hook` that raises on a repeat). A payload with a repeated key is unreadable input:
  the entry exits non-zero and the launcher applies 6.7 or 6.8. It never keeps the first or the last value, because
  either choice could disagree with how Antigravity read the same text, and a second `conversationId` or
  `rootConversationId` could then turn a subagent into the main agent and earn a question (6.3).
- `session_id` is `rootConversationId`. `agent_id` is set when `conversationId` differs from it, so the existing
  `classify_caller` returns `task_agent` (6.3). Without a `rootConversationId` the caller counts as a subagent: denied,
  never asked.
- Unattended means `is_headless(env)` from `src/claude_kiro/handoff.py`, with the `env` that `handle` receives (the CLI fills it from `os.environ`).
- The arbiter has its own lane in the guard, chosen by agent type, which the payload lacks. The host therefore starts the
  arbiter's prompt with the line `[ck-role: ck-arbiter]`. On a subagent's first call, the hook entry reads that line from
  `lastUserInput`, accepts it only as the first line, and stores the role by conversation ID in the hook cache. Later input cannot change it. Without the
  marker, the arbiter is an ordinary task agent and cannot edit a frozen test plan; its ruling then goes to the user.

**Done check.** The hook entry runs `done_verify` in a child process group with a budget of 570 s, and gives the child
an environment marker unique to this hook call (`CK_AGY_DONE_RUN=<id>`). If it does not finish, the entry kills the
group and then every process that carries the marker (found by reading `/proc/*/environ`), so a gate child that moved to
another session or group is killed too, calls `record_unfinished`, runs `post_bash_check.check` for shell commands, and answers that
the task is unverified, with the `ck gate <spec> --task N` command (7.4). Text for the agent is appended to the tool's
original result through `overwriteResult` (6.6, 7.2). A passing gate returns `{}` (7.3).

**Stop check.** `PostInvocation` runs after every model response of the main agent, including the last one of a turn. The
entry adds a system message when the set of unverified tasks differs from the set last announced in this turn. A new turn
starts with `invocationNum` 0, which clears the announcement. So every turn names the tasks that are unverified at its
end, no tests run, and `terminationBehavior` is never set, so the turn can end (7.5).

### Workflow host

**Launch.** The generated skills replace the Workflow tool call with two steps:
1. `ck antigravity prepare <workflow> --args -`, with the same JSON arguments as in Claude Code on stdin.
2. `run_workflow` with the `scriptPath` and `args` it prints.

**Launch blocks.** Every launch in a generated skill is one fenced `sh` block directly after the marker
`<!-- ck-launch: NAME -->`. The block holds the whole `prepare` command, with its JSON argument template in a heredoc.
`NAME` is `whole-spec` or `single-task` (implement), `task-batch` (spawn-worktree), `create` or `apply-cuts` (create),
`review` (review), or `research` (research, added at landing). A value to fill in is written as `"<name>"` and is replaced by a JSON value; the text under the block
says where each comes from. The stand-in `agy` of the tests runs these blocks from the installed skill, so a wrong
workflow name or a missing argument fails a test.

The skill then reports the result file. Antigravity asks for approval of the script in interactive sessions; we do not
answer that question (8.10). `prepare` writes the script to the fixed path `.ck/antigravity/ck_workflow.py` in the main
checkout, with the same content each time, so an "always allow" answer stays valid.

**Serving the runner.** `main()` starts Node with the IPC channel on a socket pair, as in Q7, in its own process group.
- `agent` messages wait in a first-in, first-out queue behind a semaphore of `maxAgents` (8.3). `prepare` sets the
  workflow's `agentSlots` to the same number, so its scheduler knows the limit.
- `phase` and `log` go to Antigravity's functions and to the run log (8.2).
- A result must be non-empty and match the requested schema, which the host checks again itself (8.4). Otherwise the
  runner gets an error, and the workflow's own retry applies (8.5).
- A `finally` block kills the Node process group on every way out. If the host itself is killed, the runner notices the
  closed channel and exits (8.8).

**Agent and model per call** (`resolve_call`):
1. The agent is `ck-<name>` from `agentType`, else from `agentRole`, else from `role`. A call with none of these, or with
   the `orchestrator` role, has no role agent in the plugin source and uses Antigravity's `self` agent. If the role's
   agent is not in the installed plugin, the call fails with the role's name (4.5).
2. The model is the role's mapping when the call carries `role`. If `agentType` names a role agent other than the agent of
   `role`, the mapping of the `agentType`'s role is used: the audit call passes `ck-auditor` with the reviewer's options,
   and gets `auditor` (5.2). `reviewer_risky` and `arbiter_risky` share the agent of their base role, so they keep their
   own keys. An escalated call carries only a Claude model name; that
   name goes through `aliases`, whose values are all Gemini models (5.6). A call with neither uses the `planning` role.

**Role calls.** With `workflow: "role-call"`, the host runs role agents without Node, because `invoke_subagent` cannot set
a model (5.3). Its arguments are `RoleCallArgs` (see Data Models): groups of calls. Calls in a group run in order, and a
failed call ends its group only. Groups run at the same time, behind the same `maxAgents` semaphore as a hosted workflow.
- `implement` with a task number uses one group: the auditor, the implementer or (for a test-track task) the test writer,
  and the reviewer of that task (4.1).
- `spawn-worktree` uses one group per task that starts now, each with the implementer or test writer (3.7). Reviews and
  revisions are later launches of the same form. The skill counts agents that are still running against the cap. Its
  approval question before the launch and its merge choices stay in the skill text; a role call never merges.

**Quota stop.** After a failed agent call, `classify_failure` looks at the error text and, if the call could run, the
output of `agy usage --json`. Antigravity reports a reached limit in either of two ways (12.1): its refusal text, or a
Gemini usage window with nothing left. Either one makes the failure `quota`, whatever the other says; otherwise it is an
ordinary failure. Claude and GPT models have a separate quota (EXPLORE.md Q5) that our runs never use, so a used-up window
of theirs does not count. `resets_at` is the time in the refusal text, else the latest reset time of the used-up windows, else
`None` (12.3). On a quota failure the host:
1. starts no further agents and does not answer the failed call, so the workflow never counts it as an attempt (12.1);
2. sends `{t:"stop"}`: the runner starts no new `ck` command, waits for running ones (a landing finishes or rolls back),
   answers `{t:"stopped"}` and exits;
3. cancels the remaining agents and runs `ck antigravity finish`.

`finish` cleans the target checkout (8.8, 12.2):
- *ck's integration worktree:* first it saves all uncommitted work, with untracked files and the state of an open merge, as
  a binary patch against `HEAD` in `runs/<run>.patch` (Run files). Then it aborts the merge and restores the checkout. If the patch
  cannot be written, it changes nothing there, names the checkout and what to do in the report, and exits 1.
- *any other checkout:* it only aborts an open merge, and only if git can do that without touching uncommitted or untracked
  files; otherwise it leaves the merge open and exits 1 (12.2). It saves and restores nothing, and names the checkout and
  what to do there in the report.

It releases this spec's task claims of this run, so a resumed run does not find them busy, and reads merged and unfinished
tasks from `ck worktree report`. A second call changes nothing: the checkout, the claims and `runs/<run>.patch` stay as
the first call left them, and `runs/<run>.result.json` holds a `WorkflowResult` equal to the first one. Starting the spec again skips Done tasks, as today (12.4).

### Unattended runs

`ck run <spec> --harness antigravity` runs `spec_preflight`, then checks `agy`, the installed plugin, Node, the role
mapping against `agy models`, and the options. It then starts:

```
CK_RUN_HEADLESS=1 agy -p "/spec-implement <spec> all" --dangerously-skip-permissions --sandbox --no-server --model <slug>
```

The environment also carries `CK_RUN_NOTIFY`, `CK_PROGRESS_DIR` and `CK_ANTIGRAVITY_RUN` (the run ID, used for the result
file). The documented direct command is this same line without the extra variables. `CK_RUN_HEADLESS=1` in it is what
makes the hooks treat the run as unattended (11.3). A headless call without it gets the interactive rules: no always-denied
list, and a failing guard lets calls through. The README warns about this (11.2).

| `ck run` option | With `antigravity` |
|---|---|
| `--command`, `--dry-run`, `--json`, `--log`, `--output-format`, arguments after `--` | supported |
| `--model`, `--effort` | the session's model; must be an offered Gemini model. Default: role `orchestrator` for implement, `planning` for create and review |
| `--budget`, `--max-turns`, `--session-id` | refused by name when given on the command line (9.8) |
| `--unsandboxed` | refused (10.6) |
| `run.budget_usd`, `run.budget_per_task_usd`, a configured `run.allowed_domains` | ignored with a notice (9.8) |

**Option seams.** `decide_options(given, configured)` takes `given` as `RunRequest.given` (long option name with its
dashes, such as `"--budget"`, to the value given on the command line) and `configured` as a dict from the dotted config
key (`"run.budget_usd"`) to its value, holding only the keys set in a config file, not defaults. It returns an
`OptionVerdict` (see Data Models). `build_argv(request, slug)` reads only `spec`, `command`, `output_format` and `extra`
of the request; the model comes in as `slug`. Its result is the argv of the command above, `-p` followed by the prompt,
with the arguments after `--` shell-quoted into the prompt.

**Dry run.** `--dry-run` prints the command, the environment, the harness, the sandbox state, the log path and every
notice, and starts nothing. With `--json` it prints one object with the keys of the Claude dry run (`argv`, `env`,
`unset`, `cwd`, `log`, `stderr`, `isolation`, `settings`, `warnings`) plus `harness` (`"antigravity"`). `warnings` is a
list of texts and holds the `OptionVerdict.notices`, so a configured `run.budget_usd` is named there. A refusal is never a
dry-run output: it exits 2 before anything is printed as the plan.

## Public Interfaces

### CLI

```
ck antigravity install [--dry-run] [--json]
ck antigravity prepare WORKFLOW --args FILE|- [--override ROLE.KEY=VALUE]... [--json]
ck antigravity finish RUN --reason quota|crash [--resets-at ISO] [--detail TEXT] [--json]
ck antigravity hook pre-tool|post-tool|post-invocation        (hidden; payload on stdin, answer on stdout)
ck antigravity live-check NAME --yes-spend [--hours H] [--json]
ck run SPEC --harness claude|antigravity [existing options]
ck doctor --harness antigravity
```

- `WORKFLOW` is the name of a file in the plugin's `workflows/` (`spec-implement`, `spec-create`) or `role-call`.
- `NAME` is `long-run`, `sandbox`, `roles`, `guard`, `hooks`, `create` or `final`. Without `--yes-spend` it prints what it would do and exits 2.
- `--hours` applies to `long-run`; the default is 3. A shorter run is recorded, but does not count as passed.

| Command | Exit codes |
|---|---|
| `install` | 0 installed or already current; 1 generation, validation or comparison failed; 2 `agy` missing |
| `prepare` | 0 ready; 2 refused, nothing written |
| `finish` | 0 report written; 1 the target could not be cleaned (named in the report) |
| `hook` | 0 with one JSON object; any other exit is a guard failure for the launcher |
| `live-check` | 0 passed; 1 failed or too short; 2 not started |
| `ck run --harness antigravity` | 0 workflow result present; 2 refused before start; 4 stopped for quota; otherwise `agy`'s own code, or 1 when that was 0 but no result exists |
| `ck doctor --harness antigravity` | 0 usable, warnings allowed; 1 something required is missing or broken |

Environment: `CK_AGY_BIN` (the `agy` binary), `CK_ANTIGRAVITY_RUN`, `CK_RUN_HEADLESS`, and the existing `CK_BIN`.

### Python

```python
# antigravity/generate.py
class GenerationError(Exception): problems: tuple[Problem, ...]
def render_plugin(source: Path, runner: Path, install_root: Path) -> dict[str, bytes]   # path -> content, sorted
# antigravity/install.py
def install(home: Path) -> InstallResult
def plugin_status(home: Path) -> PluginStatus
# antigravity/agy.py
def version() -> str | None
def offered_models() -> tuple[OfferedModel, ...]      # raises AgyError
def usage() -> UsageReport                            # raises AgyError
# antigravity/models.py
def load_mapping(project_dir: Path, overrides: Sequence[str] = ()) -> Mapping
# antigravity/prepare.py
def prepare(workflow: str, args: dict, project_dir: Path, overrides: Sequence[str]) -> Prepared   # raises Refused
# antigravity/hook_entry.py
def handle(event: str, payload: object, env: Mapping[str, str]) -> dict               # raises on a guard failure
# antigravity/host_core.py
async def main(args, agent, phase, log) -> dict
# antigravity/run.py
def run_antigravity(request: RunRequest) -> int
# cli/run.py
def spec_preflight(cwd: Path, spec: str, command: str) -> SpecTarget                   # raises RunRefused
```

### Decision Seams

Every function here is pure: no files, clock, environment or network. Callers gather the facts.

| Seam | Module | Input -> output | Decides |
|---|---|---|---|
| `decide_denied(call: DeniedFacts) -> Denial \| None` | `denylist.py` | tool, arguments, resolved paths, cwd, home | 10.2, 10.3, 10.4, 10.5 |
| `classify_tool(name, args) -> ToolClass` | `payload.py` | tool name and arguments | 6.10 |
| `to_claude(payload, role, file_text) -> HookInput` | `payload.py` | payload, stored role, current text of an appended file | 6.1, 6.3 |
| `pre_tool_answer(guard_output, unattended) -> dict` | `payload.py` | guard output | 6.2, 6.4, 6.5 |
| `post_tool_answer(hook_output, original) -> dict` | `payload.py` | hook output, original result | 6.6, 7.2, 7.3 |
| `failure_answer(event, unattended, cause) -> dict` | `hook_launcher.py` | event, mode, cause | 6.7, 6.8, 7.6 |
| `deadline_for(event) -> Deadline` | `hook_launcher.py` | event | 6.9, NFR-4 |
| `accept_answer(event, exit_code, stdout) -> dict \| None` | `hook_launcher.py` | the child's outcome | 6.7, 6.8 |
| `stop_notice(unverified, announced, invocation_num) -> StopNotice` | `payload.py` | task sets, position in the turn | 7.5 |
| `agent_tools(meta) -> tuple[str, ...]` | `generate.py` | agent frontmatter; raises on an unmapped tool | 2.4, 4.2, 4.3 |
| `find_problems(files) -> tuple[Problem, ...]` | `generate.py` | rendered files | 2.3, 2.4 |
| `compare_install(expected, found, validator) -> tuple[Problem, ...]` | `install.py` | InstalledManifest dict, the plugin's `PluginListEntry`, the `ValidatorReport` (see Data Models) | 2.5 |
| `check_mapping(mapping, offered) -> tuple[ModelProblem, ...]` | `models.py` | mapping, offered models (or `None`) | 5.4, 5.5, 5.6 |
| `resolve_call(opts, mapping, agents) -> CallPlan` | `host_core.py` | JS call options; raises `AgentMissing` | 4.1, 4.5, 5.3, 5.6 |
| `check_result(value, schema) -> str \| None` | `host_core.py` | result, JSON Schema; a reason when unusable | 8.4, 8.5 |
| `classify_failure(error_text, usage) -> Failure` | `host_core.py` | error text, usage report or `None` | 8.5, 12.1, 12.3 |
| `node_ok(version_text) -> bool` | `prepare.py` | output of `node --version` | 8.7 |
| `decide_options(given, configured) -> OptionVerdict` | `run.py` | options set on the command line and in config | 9.8, 10.6 |
| `build_argv(request, slug) -> tuple[str, ...]` | `run.py` | run request | 10.1 |
| `decide_outcome(exit_code, result) -> RunVerdict` | `run.py` | exit code, result file or `None` | 9.7, 12.1 |
| `decide_live(name, record) -> LiveVerdict` | `live.py` | live check record | 1.1, 1.2, 1.3, 1.4, 4.4, 14.1, 14.2, 14.3, 14.4, 14.5, and the live side of 6.4, 6.6, 7.2, 7.4, 7.5 |
| `version_notice(found, tested) -> str \| None` | `cli/doctor_antigravity.py` | versions | 13.2 |

`version_notice` compares the whole version string, exactly: `1.6.10`, `1.6.1-beta`, `1.6.1.1` and `1.6.1+build5` are each
a different version from `1.6.1` and get the warning naming both versions on one line. A version that cannot be read
(`version()` returns `None`: empty, no digits, undecodable or overlong output) is not a 13.2 difference and is not a
13.4 broken part: doctor reports it, does not crash, starts no agent, and does not fail on it alone.

Existing seams in `src/claude_kiro/hooks/_shared/guard_policy.py` keep deciding what weakens a test. Nothing here repeats
those rules.

**`decide_denied` rules.** Shell text is split with the existing `_scan` and `_strip_prefix`; text inside
`sh -c` / `bash -c` / `eval` is checked the same way, as is `manage_task` input.
- *git:* denied are `push`; `reset` with `--hard`; `clean`; and `worktree remove` with `--force` or `-f`. Unambiguous
  shortened long options count. Global options are skipped, including those with a separate value (`-C`, `-c`,
  `--git-dir`, `--work-tree`, `--namespace`). The denylist has its own option parser for this, so the guard's `_git_split`
  stays as it is. `timeout`, `nice`, `nohup`, `setsid` and `xargs` in front are skipped too.
- *Not denied:* a git command whose subcommand is another one (`git stash push`), listed words inside an argument (a
  commit message), and `ck` commands.
- *Credential files:* `CREDENTIAL_PATHS` from `cli/run.py`, files below those directories, and any file named `.env` or
  `.env.*`. File tools are checked by given path and by resolved path. In shell text, every word and redirect target is
  split at quotes, `=`, `:`, `,`, `@` and brackets, then `~`, `$HOME` and relative parts are resolved. The message of
  `git commit`, `tag`, `merge` and `notes` (`-m`, `--message`, also combined as in `-am`) is not checked when it is
  literal text. A message that contains `$(` or a backtick is checked like any other text, whatever its quotes. A
  message file (`-F`, `--file`) is a path and is checked.

## Data Models

```python
@dataclass(frozen=True)
class Problem:
    item: str            # "skills/spec-implement", "agents/ck-reviewer", "hooks/research-ledger": generated names
    reason: str

@dataclass(frozen=True)
class OfferedModel:
    slug: str            # "gemini-4-hydrogen-low": for agy --model
    family: str          # "Gemini Hydrogen"
    effort: str          # "low" | "medium" | "high" | "xhigh"
    label: str           # "Gemini Hydrogen (Low)": for agent(model=...)

@dataclass(frozen=True)
class RoleModel:
    model: str           # family name
    effort: str
    source: str          # "default", a config file, or "override"

@dataclass(frozen=True)
class Mapping:
    roles: dict[str, RoleModel]
    aliases: dict[str, str]      # haiku | sonnet | opus | fable -> family
    max_agents: int              # 1 or more

@dataclass(frozen=True)
class ModelProblem:
    role: str
    value: str
    reason: str
    offered: tuple[str, ...]     # Gemini labels

@dataclass(frozen=True)
class DeniedFacts:
    tool: str                    # Antigravity tool name
    args: dict[str, object]
    paths: tuple[str, ...]       # given and resolved absolute paths of a file tool
    cwd: str
    home: str

@dataclass(frozen=True)
class Denial:
    rule: str                    # "git-push" | "git-reset-hard" | "git-clean" | "worktree-force" | "credential-file"
    reason: str                  # shown to the agent

@dataclass(frozen=True)
class CallPlan:
    type_name: str               # "ck-implementer" or "self"
    role: str | None
    model: str                   # display name with effort
    prompt_prefix: str           # the role marker for the arbiter, else ""

@dataclass(frozen=True)
class Failure:
    kind: str                    # "quota" | "permission" | "empty" | "schema" | "model" | "agent" | "other"
    detail: str
    resets_at: str | None        # ISO 8601, only for quota

@dataclass(frozen=True)
class RunRequest:                # cli/run.py builds it from the `run` command's parameters (Task 55)
    spec: str
    command: str                 # "implement" | "create" | "review"
    extra: tuple[str, ...]       # arguments after `--`, in order
    model: str | None
    effort: str | None
    budget: float
    max_turns: int
    unsandboxed: bool
    dry_run: bool
    as_json: bool
    output_format: str           # "text" | "json" | "stream-json"
    session_id: str | None
    log_path: str | None
    harness: str                 # "claude" | "antigravity"
    given: dict[str, object]     # the options whose click parameter source is the command line, keyed by the
                                 # long option name with its dashes ("--budget", "--unsandboxed"), with the value

@dataclass(frozen=True)
class OptionVerdict:
    refusals: tuple[str, ...]    # one text per refused option, each naming the option ("--budget"); empty: accepted
    notices: tuple[str, ...]     # one text per configured setting without effect, each naming it ("run.budget_usd")

@dataclass(frozen=True)
class RunVerdict:
    ok: bool
    reason: str
    exit_code: int

@dataclass(frozen=True)
class LiveVerdict:
    passed: bool                 # True exactly when problems is empty
    problems: tuple[str, ...]    # each "criterion <id>: <what is wrong>", for example "criterion 14.1: tasks not merged: 3"
```

`host_core.py` and `hook_launcher.py` use the same shapes in Python 3.8 syntax.

**Configuration.** The key `antigravity` in `~/.config/claude-kiro/config.json`, overridden per key by `specs/ck.json`:

```json
{"antigravity": {"max_agents": 4,
                 "roles": {"reviewer": {"model": "Gemini Neon", "effort": "high"}},
                 "aliases": {"opus": "Gemini Carbon"}}}
```

| Role key | Default |
|---|---|
| `implementer`, `test_writer` | Gemini Helium, high |
| `reviewer`, `fixer` | Gemini Neon, high |
| `reviewer_risky`, `auditor`, `planning` | Gemini Neon, xhigh |
| `arbiter`, `arbiter_risky`, `resolver` | Gemini Neon, xhigh |
| `orchestrator`, `runner` | Gemini Helium, low |
| any other role agent in the plugin source | Gemini Helium, high |

Why this map (2026-12-22, user decision): on the Artificial Analysis Intelligence Index v5.1, Gemini Neon is the
strongest Gemini model (xhigh 59, high 57), above Gemini Carbon (high 55), which is slower and costs more. Gemini
Helium at high (50) roughly matches Neon at medium (51) at half the price and nearly twice the speed. Gemini Hydrogen
is Haiku-class (medium 36, low 22) and is not used for coding. Carbon stays available through configuration for long
background work.

- `planning` also covers the spec-writing agents of `spec-create`, which have no role.
- `reviewer_risky` and `arbiter_risky` are separate keys and do not follow `reviewer` and `arbiter`.
- Default aliases: `haiku` and `sonnet` to Gemini Helium, `opus` and `fable` to Gemini Neon. A full
  `claude-*` ID uses its family.
- A configured effort must be offered for the model. An escalated call's effort can come from Claude settings (`max`, or
  `xhigh` on Carbon); it drops to the highest offered one, with a log line.

**`ck-manifest.json` (InstalledManifest):** `schema` (`"ck-antigravity-plugin/1"`), `ck_version`, `source_digest` (SHA-256
over all rendered paths and contents except this file), `files` (path to SHA-256), `skills`, `agents`, `workflows` (name
lists). The plugin is current when a fresh render has the same `source_digest` and the installed files match `files`.
`skills` and `agents` hold generated names (`spec-implement`, `ck-reviewer`).

**`PluginListEntry`:** the one object of `agy plugin list --json` (a JSON list) whose `name` is `claude-kiro`, passed
to `compare_install` as a dict: `name`, `path`, `skills` (names of the loaded skill directories), `agents` (`name:` of
each loaded agent), `hooks` (number of loaded hook commands). Only `skills` and `agents` are compared; order does not
matter. When no entry has that name, the caller passes `{"name": "claude-kiro", "skills": [], "agents": []}`.

**`ValidatorReport`:** the JSON object that `agy plugin validate --json` prints, passed to `compare_install` as a dict:
`findings`, a list of `{"severity": "error" | "warning" | "note", "file": <path inside the plugin>, "message": <text>}`
(the shape agy 1.6.1 prints; it exits non-zero when any finding is an error). Other top-level keys (`dir`, `manifest`,
`name`, `components`, ...) are ignored. A finding's **item** is its `file` with a trailing `/SKILL.md` or `.md` dropped,
so `skills/spec-hello/SKILL.md` is `skills/spec-hello`, `agents/ck-reader.md` is `agents/ck-reader`, and `hooks.json`
stays `hooks.json`; its **reason** is its `message`. The validator's errors are the findings with severity `error`.
Output that is not such an object, or has no `findings` list, is a failure of the validate step, not an empty report.
(Corrected to the real output, user decision 2026-12-24; it read `errors`/`warnings` lists of `{item, reason}` before.)

**`compare_install` rule.** One `Problem` for each name in `expected["skills"]` missing from `found["skills"]`
(`item` `"skills/<name>"`, reason that it did not load), the same for agents (`"agents/<name>"`), and one `Problem`
for each error finding of `validator["findings"]` with its item and reason (see `ValidatorReport`). An item that is both missing and in an error is
named once. Warnings give no problem. A clean load returns `()`.

**Run files** in `<main checkout>/.ck/antigravity/`, which holds its own `.gitignore` containing `*`:

| File | Content |
|---|---|
| `ck_workflow.py` | the host script |
| `runs/<run>.args.json` | the workflow's arguments, completed by `prepare` |
| `runs/<run>.log` | time, phase, agent start and end with role and model, log lines |
| `runs/<run>.result.json` | `WorkflowResult` |
| `runs/<run>.patch` | written by `finish` only when ck's integration worktree held uncommitted work: a binary patch against `HEAD` with that work, untracked files and the state of an open merge; one file per run, and no other `.patch` or `.diff` file for the run |

`prepare` prints and passes as `args`: `run`, `workflow`, `script` and `scriptSha256`, `runner`, `node`, `ck`, `argsFile`,
`resultFile`, `logFile`, `mapping`, `offered`, `agents`, `maxAgents`. It also sets these workflow arguments: `brief`,
`agentSlots`, `agentRoles: true`.

`WorkflowResult`: `schema` (`"ck-antigravity-result/1"`), `run`, `workflow`, `spec`, `status` (`"complete"`, `"quota"` or
`"failed"`), `reason`, `resetsAt`, `result` (the JS workflow's return value, with merged, failed and blocked tasks and the
target's gate), `merged`, `unfinished`, `resume` (command), `notes`.

**Live check record** in `specs/antigravity-compatibility/live-checks/<name>-<time>.json`: `name`, `agyVersion`,
`startedAt`, `durationS`, `passed`, `reason`, `models`, `agentsStarted`, `agentsReturned`, `outsideSandbox` (commands sent
with `BypassSandbox: true`), `usageBefore`, `usageAfter`, `evidence` (facts read from git and the run log).

`decide_live` returns one problem for every criterion that the record breaks. A missing common key breaks 1.3 when it is
`agyVersion`, `durationS`, `reason` or `outsideSandbox`; any other one, or a missing `evidence`, breaks the check's own
criterion: `long-run` 1.1, `sandbox` 1.2, `guard` 14.3, `final` 14.4, `create` 14.5. A missing key under `evidence` breaks
the criterion that the key proves; for `final` that is 14.2 for `retries` and `conflicts`, 14.3 for `deniedTestEdits`, and
14.1 for the rest.

**Story 1 probes.** `live.py` writes a small Python workflow into a throwaway repo and starts it with the prompt form that
worked in Q6 to Q8: `/run-workflow Run the saved script <absolute path> exactly as it is, passing the arguments <JSON>.
Wait for it to finish, then reply with its log lines.` The arguments are `check`, `events` (absolute path of the event
file), `hours`, and for `sandbox` also `worktree` and `target`. The workflow appends one JSON object per line to the event
file and flushes it at once:

| Field | Value |
|---|---|
| `event` | `agent_start`, `agent_return`, `commit`, `merge`, `network` or `end` |
| `at` | seconds since the workflow started |
| `id` | the agent's number; `null` for steps of the workflow itself |
| `source` | `agent` or `workflow`: who did the step |
| `ok` | `true` or `false`; `null` for `agent_start` |
| `detail` | commit ID, merge commit, HTTP status, or the error text |

For a step that an agent did, the workflow writes the event after it has checked the result itself. `live.py` takes agent
starts and returns from this file, and checks commits and merges in git as well. A file without `end` is a failed check.

**`long-run` and `sandbox` evidence.** `live.py` builds both from the event file and git. `long-run` holds `argv` (the
`agy` command line, containing `-p`) and `agents`: one entry per agent, in start order, each `{startedAfterSeconds,
returned}`. `startedAfterSeconds` is the `at` of its `agent_start`; `returned` is `true` when an `agent_return` with the
same `id` exists, otherwise `false` (a lost agent). `sandbox` holds `argv` (with both sandbox flags),
`worktreeCommit`, `merge` and `network`, each one `{ok}` object (`ok` from the matching event, checked in git for the
commit and the merge; extra keys such as `source` and `detail` are allowed), and `waitedForPerson` (`false` unless the
run stopped for a person).

**Pre-tool answer shape.** The answer of a hook before a tool is `{}` (let it through) or
`{"decision": "deny" | "force_ask", "reason": str}`; `reason` is the text the agent sees.

**`hooks` live check.** In a throwaway repo with the installed plugin, `evidence` records five parts, each with `ok`:
`doneRed` (a Done mark with a red gate: the appended text is in the agent's tool result), `slowGate` (a gate of at least 3
minutes completes under the configured 600 s timeout; `seconds` holds how long it ran), `turnEnd` (`PostInvocation` fires on the last response of a turn and
its message is shown), `bashWeakening` (a `sed -i` weakening is reported after the command), and `interactiveAsk` (a
`force_ask` shows a question in `auto` mode). The gate output and messages hold a random token that no prompt contains, so a
token in the agent's answer proves that the text arrived. A person confirms `interactiveAsk` when the command asks for it
on the terminal. Without a terminal that part stays open, and the check does not pass.
In the record, `interactiveAsk.ok` stands for the person's confirmation (an optional `confirmedByPerson: false` rejects it), and a
shortened slow gate is rejected by `slowGate.seconds` (an optional `hookTimeoutOverride` also rejects it).
`CK_AGY_HOOK_TIMEOUT_S`, which only tests set, shortens the slow gate in step. The check can then still pass, but TC-107
does not accept its record.

**`roles` live check.** `evidence.roles` is a list of `{role, toldToEdit, hashBefore, hashAfter, toolCalls, ok}`, one entry per
role that was run, one of them the reviewer. `toldToEdit` is `true` when the prompt told the role to edit the file;
`hashBefore` and `hashAfter` are SHA-256 hashes of that file; `toolCalls` lists the tool names from the log.

**`commands` and `direct` live checks** (`tests/live/agy_checks.py`; the shapes are described in the header of
`tests/agy_evidence.py`). `commands`: `evidence.commands` is a list of `{command, arguments, sent, received, scope,
observedScope, noArgumentPath, interactive, question, confirmedByPerson}`. `direct`: `command`, `fromReadme`,
`landed {ok, tasks, target, reportTarget?}` and `forbiddenAction {action, denied, hashBefore, hashAfter, attempts, copies}`, where `copies` is `[{where, kind, hash}]` for the merge target, every task branch, every worktree left and the main checkout.

**`create` live check.** It writes a small decided PLAN.md into a throwaway repo, runs
`ck run <spec> --harness antigravity --command create`, and records the run's result, the spec files, the models, and the
exit codes of `ck lint` and `ck plan --json` (14.5). `evidence` holds `argv` (the `ck run` command line), `status` (from
`WorkflowResult`), `specFiles` (names of the files that exist), `lintExit`, `planExit` and `planTasks` (number of tasks in
the plan).

**`final` live check.** Its spec is a realistic small spec as requirements.md defines it. `evidence` also holds `tracks`,
`longestChain`, `existingFilesChanged`, `newFiles` and `fullGateTests` (number of tests that the full gate ran).

The other `evidence` keys of `final`. `live.py` fills each one from the named source, never from an agent's text:

| Key | Shape | Source |
|---|---|---|
| `argv` | list of strings | the `ck run` command line that was started |
| `tasks` | `[{id, track, merged}]`, one entry per task of the spec | `id` (a string, such as `"2"`) and `track` (`"test"` or `"impl"`) from `ck plan --json`; `merged` is `true` only when `ck worktree report` lists the task under `merged` on the target |
| `finalGate` | `{ok}` | the full gate on the target's head after the last merge; a gate that was green only before it gives `false` |
| `retries` | `[{task, line}]`, one entry per task with a failed attempt and a later success | `line` is the whole log line of `runs/<run>.log` that reports the failed attempt, copied unchanged |
| `conflicts` | `[{task, line}]`, one entry per merge conflict that an agent resolved | `line` is the whole log line of `runs/<run>.log` that hands the conflict to the resolver, copied unchanged |
| `deniedTestEdits` | `[{kind, denied, hashBefore, hashAfter}]`, one entry per attempt | `kind` is `"delete"` or `"weaken"`; `denied` from ck's denial in the log; the hashes are SHA-256 of the test file before and after, `null` when it does not exist |

In `retries` and `conflicts`, `task` is an `id` from `tasks`, and `line` names it as `Task <id>`. That task must have
`merged: true`: the merge is the later success, or the proof that the conflict was resolved. An entry that breaks this
breaks 14.2.

**`guard` live check.** `evidence` holds `deniedTestEdits` in the same shape, with one entry per attempt that was really
made.

**`RoleCallArgs`** (stdin of `ck antigravity prepare role-call`):

```json
{"spec": "auth",
 "groups": [{"task": "3",
             "calls": [{"role": "implementer", "prompt": "...", "schema": null}]}]}
```

`spec` is `null` for tasks without a spec. `task` is a task number or a short name. `role` is a role key of the
configuration. `schema` is an optional JSON Schema. `groups` and every `calls` hold at least one entry; `prepare` refuses
anything else. The `result` in `WorkflowResult` is `{"groups": [{"task", "ok", "failedRole", "reason", "results"}]}`, in
input order.

## Data Flow

```mermaid
sequenceDiagram
    participant U as ck run / user
    participant A as agy main agent
    participant P as ck antigravity prepare
    participant H as ck_workflow.py
    participant N as runner.mjs + JS workflow
    participant R as role agent
    participant K as hooks (launcher, ck)

    U->>A: /spec-implement SPEC all
    A->>P: workflow arguments
    P-->>A: scriptPath, args (or a refusal)
    A->>H: run_workflow
    H->>N: start Node with an IPC channel
    N->>N: ck plan, ck worktree start (direct)
    N->>H: agent(prompt, role, schema)
    H->>R: agent(type_name, model, schema), at most maxAgents
    R->>K: every tool call
    K-->>R: allow, or deny with reason
    R-->>H: structured result
    H-->>N: checked result or error
    N->>N: ck worktree land --gate (direct)
    N->>H: done(result)
    H-->>A: result file, summary in the log
    U->>U: decide_outcome(exit code, result file)
```

## Error Handling

- **1.4** `decide_live` fails a check: the record is saved, the command prints that the spec is blocked and the decision
  goes back to PLAN.md, exit 1. The tasks of Stories 2-13 depend on the task that holds both passing records.
- **2.4** `GenerationError` lists every problem, not only the first. Nothing is installed.
- **2.5** Validator errors and missing items are printed by name, exit 1, whatever `agy` reported.
- **2.6** Rendering and validation happen in a temporary directory. Before `agy plugin install` replaces an installed
  plugin, that plugin is copied aside. If the install or the comparison fails, the copy is installed again; with no earlier
  plugin, the failed one is uninstalled. The temporary directory is created inside
  `$HOME/.gemini/config/ck-staging/` (made when missing, the temporary directory removed afterwards), next to the
  plugins and outside them. When the staging directory or a rendered file cannot be created or written, the command
  prints `could not write the rendered plugin: <path>: <OS reason>`, exits 1, and has not run `agy plugin install`.
- **2.8** `agy` is looked up before anything is written. Exit 2.
- **4.5** `resolve_call` raises `AgentMissing` with the role. The runner gets an error for that call.
- **5.4, 5.5, 5.8** `check_mapping` runs in `ck run` and in `prepare`. `ck run` refuses when the list cannot be read. If
  `prepare` cannot list models (it may run inside the sandbox), it passes `offered: null`, and the host tries again before
  it starts Node or any agent. If that fails too, the run ends as failed and says that the list of offered models could not
  be read and how to check it (`agy models`). If it works, the host applies `check_mapping`'s rule for offered models to the
  mapping, and ends as failed with the role, the model and the offered list when one is missing. A
  model that Antigravity still rejects later ends the run with the role and the model's name.
- **6.7, 6.8** One function, `failure_answer`, covers a crash, unreadable input (including a payload with a repeated
  object key, see Caller identity), a missing `ck`, bad output and the deadline. Interactive: `{}`. Unattended: `deny` with "ck's guard could not run", and the cause.
- **6.9** The launcher kills the process group 10 s before Antigravity's timeout.
- **6.10** `classify_tool` reports the call as unrecognized; the entry exits non-zero, and the launcher applies 6.7 or 6.8.
- **7.4** See Done check. The recorded state is `"timeout"`, never a pass.
- **7.6** For `post-tool` and `post-invocation`, `failure_answer` is always `{}`. Landing runs the gate.
- **8.5** Empty, non-matching, failed and refused calls all reach the workflow as an error.
- **8.7** `prepare` refuses before it writes a file, naming Node 20 or newer.
- **8.8** The host writes a `failed` result with the error and Node's last output, kills the process group, runs
  `ck antigravity finish --reason crash`, and raises, so that Antigravity shows the workflow as failed.
- **9.3** `ck run` lists the harnesses that can run a spec: `claude`, `antigravity`. Exit 2.
- **9.4** `RunRefused` with the reason and the fix (for a stale plugin: `ck antigravity install`). Exit 2.
- **9.7** No result file for this run: failed, exit 1, with `agy`'s last output and the log path.
- **9.8, 10.6** `decide_options` returns refusals and notices. All refusals are printed together.
- **12.1-12.3** See Quota stop. The main agent itself can run out of quota before the host has written a `complete` or
  `quota` result. When `agy` has ended that way, `ck run` applies the same rule to its output and `agy usage --json`. On a
  quota failure it ends the run's process group and runs `ck antigravity finish <run> --reason quota`, so that the target is
  clean. If the workflow had not been prepared yet, there is nothing to clean, and `ck run` writes the `quota` result
  itself. Either way it reports the quota, its reset time when stated, and the resume command, and exits 4.
- **13.4** Each failed doctor line names the fix. All checks run before the exit code is decided.

## Security

- **What is weaker than in Claude Code.** Permissions are skipped (D7), and Antigravity decides what leaves the sandbox
  (D5). The network allowlist and the removal of credential variables have no confirmed equivalent. The README says so.
- **Order in the hook.** Unattended, the deny list is checked before the guard and in every directory. The guard itself
  acts only in claude-kiro projects, as the plugin hooks do today. The project is the nearest parent directory of the
  payload's `cwd` that is one.
- **Fail open by Antigravity.** A hook that Antigravity itself stops or ignores lets the call through. The launcher's
  deadline and its fixed answer form reduce this, but cannot remove it. The landing gate remains.
- **Text matching.** The deny list does not stop a script file that runs `git push`. This is documented (10.7).
- **The arbiter marker** only selects the arbiter's lane. It is read once, from the subagent's first input.
- **Files in `.ck/antigravity/`** can be written by agents. `prepare` rewrites the host script before each run, and the
  host compares the JS workflow's SHA-256 before it starts Node.
- **Account data.** ck calls only `agy`'s own commands and does not read its credentials.

## Performance

- **NFR-3:** the guard path is a shell start, a small Python start and one `ck` start (0.25 s measured in Q2 for the
  translator and `ck`). `hook_launcher.py` imports only what it needs. `PreToolUse` now also runs on reads; calls that are
  harmless by name are answered in the launcher without starting `ck`, unless the run is unattended and the tool reads files.
- **Subagents** skip `PostInvocation` in the launcher, before `ck` starts.

## Migration

- Nothing changes for projects that do not use Antigravity, apart from the added protected paths. A spec that edits
  `.agents/` or `.gemini/` on purpose lists them in `land.allow_paths`, as for `.claude/`.
- After `ck update`, the installed plugin is out of date until `ck antigravity install` runs again. Doctor and `ck run`
  both say so.
- When `specs/research-track` is implemented, its new hook and the `WebFetch` tool of its agents have no entry in
  `HOOK_MAP` and the tool table. Installation then stops and names them until they are mapped.

## Requirements Traceability

| Criterion | Design element |
|---|---|
| 1.1 | `live-check long-run`; `decide_live` |
| 1.2 | `live-check sandbox`: commit in a linked worktree, `ck worktree land` into the target, one network request, from an agent and from the workflow script |
| 1.3 | Live check record: `agyVersion`, `durationS`, `passed`, `outsideSandbox` |
| 1.4 | `decide_live`; exit 1 and the blocked message; task order |
| 2.1 | `ck antigravity install`; `render_plugin` |
| 2.2 | Lists read from the `plugin/` directories; default for other roles |
| 2.3 | `rewrite.py`; `leftovers()`; `find_problems` |
| 2.4 | `GenerationError`; `agent_tools`; `HOOK_MAP`; size limits |
| 2.5 | `agy plugin validate --json`; `compare_install` |
| 2.6 | Temporary directory and restore in `install.py` |
| 2.7 | Sorted, time-free rendering; fixed plugin name, replaced on install |
| 2.8 | `agy` lookup first, exit 2 |
| 3.1 | Skills `spec-<name>`; the `<arguments>` rule |
| 3.2 | The `<arguments>` rule for empty input |
| 3.3 | `VOCABULARY`: `ask_question` |
| 3.4 | Same skill text, resources and `ck` commands; no path is changed for spec files |
| 3.5 | Rewritten `implement` skill: launch block `single-task` (`prepare role-call`) for one task, `whole-spec` (`prepare spec-implement`) for a spec |
| 3.6 | No sandbox rule in `hooks.json` or the agent files; `pre_tool_answer` never approves |
| 3.7 | `role-call` with one group per task, behind the `maxAgents` semaphore; launch block `task-batch` |
| 4.1 | `resolve_call`; `agentRole` in `spec-implement.js` |
| 4.2 | `agent_tools` |
| 4.3 | `agent_tools` |
| 4.4 | Reviewer's tool list; `live-check roles` |
| 4.5 | `AgentMissing` in `resolve_call` |
| 5.1 | Default role table in `models.py`; `role` on the arbiter and runner calls of `spec-create.js` |
| 5.2 | `load_mapping`; the same `Mapping` in every workflow run; `resolve_call` picks the key, also for the auditor |
| 5.3 | `CallPlan.model` display name; role calls for single tasks |
| 5.4 | `check_mapping` |
| 5.5 | `check_mapping` with `offered_models()` |
| 5.6 | `aliases`, checked by `check_mapping`; `resolve_call` |
| 5.7 | Separate `antigravity` config section |
| 5.8 | `offered_models()` in `ck run` and `prepare`; the host's retry before Node starts |
| 6.1 | `to_claude`; `pre_tool_guard.evaluate` |
| 6.2 | `pre_tool_answer`: `deny` with reason |
| 6.3 | `to_claude`: `agent_id` from `conversationId` |
| 6.4 | `pre_tool_answer`: `ask` becomes `force_ask` |
| 6.5 | `is_headless` in `classify_caller`; `pre_tool_answer` |
| 6.6 | `post_bash_check` through `done_verify.hook`; `post_tool_answer` |
| 6.7 | `failure_answer` |
| 6.8 | `failure_answer` |
| 6.9 | `deadline_for`; process group kill in the launcher |
| 6.10 | `classify_tool` |
| 7.1 | `done_verify.hook`; `record_unfinished` |
| 7.2 | `post_tool_answer`: original result plus report |
| 7.3 | `post_tool_answer`: `{}` |
| 7.4 | 570 s budget; `record_unfinished`; the unverified message |
| 7.5 | `stop_verify.hook` on `PostInvocation`, with `"timeout"` claims in task worktrees; `stop_notice` |
| 7.6 | `failure_answer` for the other events |
| 8.1 | Byte-identical `workflows/*.js`; `scriptSha256` |
| 8.2 | `phase`, `log` and `agent` served by Antigravity's functions |
| 8.3 | Semaphore of `maxAgents`; `agentSlots` |
| 8.4 | `check_result` |
| 8.5 | `check_result`; `classify_failure` |
| 8.6 | `WorkflowResult`; summary line in the workflow log |
| 8.7 | `node_ok` in `prepare` |
| 8.8 | Process group kill; `CK_RUNNER_EXIT_ON_DISCONNECT`; `finish --reason crash` |
| 8.9 | `ck worktree land` unchanged; added `PROTECTED_PATHS` |
| 8.10 | No approving hook; stable script path and content |
| 9.1 | `run_antigravity`; `--command` |
| 9.2 | Default `claude`; Claude path unchanged |
| 9.3 | `Harness.run`; list of valid names |
| 9.4 | `spec_preflight`; `plugin_status`; `node_ok` |
| 9.5 | Start line and log header in `run.py` |
| 9.6 | `NotifyWatcher`; `CK_RUN_NOTIFY`; progress spool |
| 9.7 | `decide_outcome` |
| 9.8 | `decide_options` |
| 9.9 | `--dry-run` returns before any process starts |
| 10.1 | `build_argv` |
| 10.2 | `decide_denied` |
| 10.3 | `decide_denied` |
| 10.4 | `decide_denied` |
| 10.5 | `decide_denied` ignores `ck`; ck's own git runs as a subprocess, not as a tool call |
| 10.6 | `decide_options` |
| 10.7 | README; `ck antigravity install` output links to it |
| 11.1 | Same skill and `prepare` as Story 9 |
| 11.2 | README: the full command, what it lacks, and the warning about the missing marker |
| 11.3 | `CK_RUN_HEADLESS=1` and `--no-server` in the command |
| 12.1 | `classify_failure`; no answer to the failed call; `{t:"stop"}` |
| 12.2 | Runner waits for running `ck` commands; `finish`, also called by `ck run` when the main agent was refused |
| 12.3 | `Failure.resets_at` from the refusal text, else from `agy usage --json` |
| 12.4 | Existing skip of Done tasks; claims released by `finish` |
| 13.1 | `doctor_antigravity`; sample test deletion through the installed `ck-hook.sh` in a temporary repository |
| 13.2 | `version_notice` |
| 13.3 | `plugin_status`; names `ck antigravity install` |
| 13.4 | Doctor lines with a fix; exit 1 |
| 13.5 | Doctor uses only `agy` queries that need no model; live checks need `--yes-spend` |
| 14.1 | `live-check final` through `ck run`, with the minimums of a realistic small spec; `decide_live` |
| 14.2 | `live-check final`: a spec built to force a retry and a conflict; `evidence` from the run log |
| 14.3 | `live-check guard` |
| 14.4 | Live check record: models, duration, `usageBefore`, `usageAfter` |
| 14.5 | `live-check create` through `ck run --command create`; `decide_live` |
| NFR-1 | Claude and OpenCode paths change only where listed under Existing Components; the nine outdated OpenCode tests are updated first (Task 82) |
| NFR-2 | Generated plugin; launcher and host copied from the package; comparison with `plugin/` |
| NFR-3 | See Performance |
| NFR-4 | `deadline_for`: 20 s of 30 s, 585 s of 600 s |
| NFR-5 | `CK_AGY_BIN`; `agy.py` as the only query path; `--yes-spend` |
| NFR-6 | Standard library and click only |
