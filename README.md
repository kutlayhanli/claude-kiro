# Claude Kiro: Spec-Driven Development for Claude Code

A unified CLI tool and methodology that brings spec-driven development workflow to Claude Code.

**📖 [Documentation](https://angelsen.github.io/claude-kiro/)** | **🚀 [Getting Started](https://angelsen.github.io/claude-kiro/getting-started.html)** | **⚙️ [CLI Reference](https://angelsen.github.io/claude-kiro/cli.html)**

## What This Is

Claude Kiro `ck` provides:
- **Automated project setup** for spec-driven development
- **Smart hooks** that provide spec context while coding
- **Slash commands** for structured workflows
- **Output styles** that enforce disciplined responses

**Prompt → Plan → (Research) → Requirements → Design → Tasks → Implementation**

## OpenCode

The same `/spec/*` workflow is available for [OpenCode](https://opencode.ai) from the
`opencode-claude-kiro` npm package (source in `opencode/`). It registers the five commands, writes
the flat `ck-*` agents and `AGENTS.md`, runs the vendored workflows through a `workflow` tool, and
translates OpenCode tool events into the same `ck` guard hooks. It needs Node.js 20+ and `ck`
0.11.1+. Under OpenCode the workflow's mechanical steps (plan, land, relink) run `ck` directly from
the workflow runner instead of through an agent that copies the command's JSON, so they cost no
agent, slot or tokens; Claude Code's Workflow runtime cannot run commands, so there agents still do.

```jsonc
// opencode.json
{ "plugins": ["opencode-claude-kiro@0.11.1"] }
```

See [`opencode/README.md`](opencode/README.md) for configuration, the live TUI workflow status line,
the `ck-progress` terminal checker, the native `ck-opencode-run/1` telemetry,
`ck doctor --harness opencode`, and the benchmark arm tooling.

## Antigravity

The same spec workflow runs in Google's Antigravity CLI (`agy`) through a plugin that `ck` generates
from the Claude Code sources. Tested with `agy` 1.6.1; `ck doctor` notes a different version.

```bash
# Install the plugin (needs agy and Node.js 20+)
ck antigravity install
# After every ck update, install again so the plugin matches
ck update && ck antigravity install
```

The six commands become skills named `/spec-plan`, `/spec-explore`, `/spec-create`, `/spec-implement`,
`/spec-review` and `/spec-spawn-worktree`. Arguments pass through unchanged.

Default models per role (Gemini model, effort):

| Role | Default |
|---|---|
| `implementer`, `test_writer` | Gemini Helium, high |
| `reviewer`, `fixer` | Gemini Neon, high |
| `reviewer_risky`, `auditor`, `planning` | Gemini Neon, xhigh |
| `arbiter`, `arbiter_risky`, `resolver` | Gemini Neon, xhigh |
| `orchestrator`, `runner` | Gemini Helium, low |
| any other role agent | Gemini Helium, high |

Change a role under the key `antigravity` in `~/.config/claude-kiro/config.json` (`specs/ck.json`
overrides it per key):

```json
{"antigravity": {"max_agents": 4,
                 "roles": {"reviewer": {"model": "Gemini Neon", "effort": "high"}},
                 "aliases": {"opus": "Gemini Carbon"}}}
```

Check the setup and run a spec unattended:

```bash
ck doctor --harness antigravity
ck run <spec> --harness antigravity
```

### Starting an unattended run with agy directly

<!-- agy-direct-run -->
```bash
CK_RUN_HEADLESS=1 agy -p "/spec-implement <spec> all" --dangerously-skip-permissions --sandbox --no-server --model gemini-helium-low
```

Fill in the spec name only. This command has no ck pre-checks, logs or notifications around it: `ck run`
checks the spec, the plugin, Node and the role mapping first and writes the logs and notifications.
Without `CK_RUN_HEADLESS=1` the always-denied list is off and a failing guard lets calls through, so never
drop it.

### What is always denied

In unattended runs, for every agent, the guard denies `git push`, `git reset --hard`, `git clean`, a
forced `git worktree remove`, and reading credential files (including `.env` files). This always-denied
list matches command text. It does not stop a determined workaround.

### Weaker than in Claude Code

- Permissions are skipped (`--dangerously-skip-permissions`); the guard and the sandbox are what remain.
- Antigravity decides what leaves the sandbox, not `ck`.
- There is no confirmed network allowlist and no removal of credential variables from the environment.
- Bench is not available, and `--budget`, `--max-turns`, `--session-id` and `--unsandboxed` are refused.

## Repository Structure

```
├── plugin/                      # The `spec` Claude Code plugin: the one source of the
│   ├── .claude-plugin/          #   skills (/spec:*), workflows, agents, hooks, output style
│   ├── skills/ workflows/ agents/ resources/ hooks/ output-styles/ bin/ck
├── .claude-plugin/marketplace.json  # This repo as the `claude-kiro` marketplace
├── src/claude_kiro/             # The ck CLI (wheels carry plugin/ as package data)
├── .claude/                     # This repo's own vendored copy (`ck vendor`; a test checks it matches plugin/)
├── VISION.md                    # Project vision and goals
├── synthesis/                   # Implementation guides
│   ├── kiro-to-claude-mapping.md
│   └── phase1-implementation.md
├── research/                    # Feature research from docs
│   ├── claude-code/             # Claude Code capabilities
│   └── kiro/                    # Kiro methodology
└── resources/                   # Scraped documentation
    └── scraped/
        ├── docs.claude.com/     # 255 pages
        └── kiro.dev/            # 89 pages
```

## Quick Start

claude-kiro has two parts: the `ck` CLI (gates, plans, worktrees, hooks), and the `spec` Claude Code plugin (the `/spec:*` commands, the workflows, the agent types and the hooks), which this repository also publishes as the `claude-kiro` plugin marketplace.

```bash
# 1. Install the ck CLI (this fork; PyPI only has the upstream 0.1.0)
uv tool install --force "git+https://github.com/kutlayhanli/claude-kiro"

# 2. Once per machine: install the spec plugin at user scope (and ~/.claude/CLAUDE.md)
ck setup

# 3. In each project
cd your-project
ck init          # enables spec@claude-kiro in .claude/settings.json, writes specs/ck.json
ck doctor
```

`ck setup` runs `claude plugin marketplace add kutlayhanli/claude-kiro` and `claude plugin install spec@claude-kiro --scope user` (`ck setup --dry-run` prints them). Inside Claude Code the same is:

```
/plugin install spec --marketplace kutlayhanli/claude-kiro
```

Projects keep only their own choices in the repository: `.claude/settings.json` (the plugin enabled, plus the marketplace so teammates are offered it), `specs/ck.json` (verify commands, agent models), `.claude/ck-manifest.json` (ck version and mode) and `.claude/CLAUDE.md`. The commands themselves come from the plugin, so every project runs the version installed on the machine, and nothing drifts.

**Cloud sessions** (Claude Code on the web) don't load plugins. For a repository used there, vendor the plugin instead:

```bash
ck init --vendor     # new project; or `ck vendor` in an existing one
```

This copies the commands to `.claude/commands/spec/` (still `/spec:plan`, `/spec:research`, `/spec:create`, `/spec:review`, `/spec:implement`, `/spec:spawn-worktree`), the workflows to `.claude/workflows/`, the agent types (with this project's models) to `.claude/agents/ck-*.md`, and the hooks to `.claude/settings.local.json`, and switches the plugin off for that project so a machine that has it doesn't see each command twice. Commit the copies; re-run `ck vendor` (or `ck upgrade`) after updating ck. `ck upgrade --plugin` goes back to the plugin.

### Updating an existing setup

One command updates everything. Run it from a project directory:

```bash
cd your-project
ck update --project  # reinstall ck, update the plugin (ck setup), ck upgrade this project
git status && git add -A .claude specs
git commit -m "Upgrade claude-kiro"
```

`ck setup` installs and enables the `spec` plugin at user scope, which edits `~/.claude/settings.json`; `ck update` says so before it runs it. `claude plugin update` only notices a new version number, so when the installed plugin was built from an older commit than the marketplace holds (a change released under the same version), `ck setup` reinstalls it: uninstall, move the old cached copy aside (`<version>.replaced-<commit>-<time>` next to it), install. Open sessions pick up the new copy at the same path; restart them to load the new commands. Without `--project`, `ck update` asks before upgrading the project in the current directory, and skips it when there is no terminal to ask in (it prints the command instead); `--no-project` never touches it.

Then run `ck upgrade` in each other project set up by ck 0.8 or earlier, and restart Claude Code sessions. `ck update --ref <branch|tag|commit>` installs something other than `master`; `ck update --dry-run` prints the steps; `ck setup --diff` shows how `~/.claude/CLAUDE.md` differs from this version.

**Coming from 0.8 or older:** projects carry copies of the commands in `.claude/`. `ck upgrade` moves them to the plugin: it removes every copy ck wrote that nobody edited (checked against the hashes in `.claude/ck-manifest.json`), lists the edited ones it keeps, removes the generated `.claude/agents/ck-*.md` and ck's hooks in `.claude/settings.local.json`, and enables the plugin. Commit the removals. See [UPGRADING.md](UPGRADING.md#08--09).

- Don't update `ck` while a `/spec:implement` workflow is running in some project: its agents call `ck`. `ck update` checks: while a spec run is still recording progress (within the last two hours, with no end) or a ck command such as `ck gate` is running, it lists them and asks in a terminal, and stops otherwise; `--force` updates anyway.
- `ck upgrade` never touches `.claude/CLAUDE.md` or your spec content, and it refuses to let an older `ck` downgrade files written by a newer one.
- Avoid `ck setup --force` if you've customized `~/.claude/CLAUDE.md`: it overwrites the file.
- Preferences set with `ck agents set` (without `--project`) live in `~/.config/claude-kiro/config.json` on each machine; set them again on a new machine. So do the analytics machine label (`ck stats label`) and the local run records (`ck stats collect --all` backfills a machine's past runs).

Details, version-by-version changes, and rollback are in [UPGRADING.md](UPGRADING.md).

## Installation

> **Already using claude-kiro?** See [Updating an existing setup](#updating-an-existing-setup): `ck update` once per machine, then `ck upgrade` in each repository.

### Install Claude Kiro (Global Tool)

The `claude-kiro` package on PyPI is the upstream 0.1.0, which lacks everything described here (specs in `specs/`, the workflows, `ck gate`, `ck worktree`, the plugin, and the rest). Install this fork from GitHub:

```bash
# Install (later, `ck update` updates it)
uv tool install --force "git+https://github.com/kutlayhanli/claude-kiro"

# Or install from a local clone in editable mode (follows whatever branch the clone has checked out)
git clone https://github.com/kutlayhanli/claude-kiro.git
cd claude-kiro
uv tool install --force . --editable
ck setup --source "$PWD"     # install the plugin from this clone instead of GitHub
```

Check it: `ck --help` should list `agents`, `gate`, `lint`, `plan`, `update`, `upgrade`, `vendor`, `waves`, and `worktree`.

The plugin needs the CLI: its `bin/ck` runs the installed `ck` (and explains how to install it when it's missing; hooks then do nothing). To try a plugin change without installing it: `claude --plugin-dir ./plugin`.

### Initialize Your Project

```bash
cd your-project
ck init
```

This creates:
- `.claude/settings.json` - `enabledPlugins: {"spec@claude-kiro": true}` and the `claude-kiro` marketplace (other settings are kept)
- `specs/ck.json` - Verify commands (detected), guard settings, per-project agent models
- `specs/` - Where specs are written (project root, outside `.claude/`, so writes need no approval)
- `.claude/CLAUDE.md` - Project context template
- `.claude/ck-manifest.json` - The ck version and mode (plugin or vendor)

With `--vendor`, it also writes the copies described under [Quick Start](#quick-start).

### What the Hooks Do

The hooks provide spec context and enforce the definition of done:
- **When editing spec files:** Shows which task you're implementing
- **When editing new files:** Suggests creating a spec first
- **Verification gate (PostToolUse hook):** The moment a task is marked Done in `tasks.md` (by an edit or a Bash command), runs `ck gate` for that task: acceptance boxes, the task's `**Verify:**` commands, the tests that verify it, and a check that no existing test was weakened. It runs once per claim; a failure is reported to Claude, who fixes it or moves the task back to In Progress. The whole-spec gate runs at merge.
- **Done-claim warning (Stop hook):** At the end of a turn, lists tasks still marked Done that failed or skipped the gate. It runs no tests and never blocks, so finishing a turn stays instant.
- **Test-tamper guard (PreToolUse hook):** Asks you before Claude removes tests or assertions, adds skip/xfail/only markers, drops a property from a `PROPERTIES` map or lowers its example count, deletes test files, or changes or removes existing text in `requirements.md` or `test-plan.md` once implementation has started (adding new requirements or test cases passes). Set each of `"guard"`'s `tests`, `requirements` and `test_plan` in `specs/ck.json` to `ask`, `deny`, or `off`.
- **Smart caching:** Shows messages only once per file per session (no spam!)

### Testing model

`/spec:create` writes a `test-plan.md` in parallel with the design, from the requirements and the codebase's real boundaries, never from the design. It is integration-first: anything touching I/O, persistence, network, or several components gets a test against the real boundary, and unit tests are reserved for pure logic. Tasks come in two tracks. **Test** tasks write those tests first; **impl** tasks are **Verified by** them and are Done only when they pass.

The test plan has a required **Properties** section. Every universally quantified criterion ("any", "every", "only", "never", SHALL NOT) becomes a row `P-n | requirement | "for any X ..." | generator domain | expected decision`. The generator domain enumerates every surface form of the input (for an amount: `$x`, `x USD`, `x to y`, `x-y`, checking both ends of a range). Allowlists draw negatives from values that exist in the data but are not permitted. Every "only"/"never" clause gets its complement, and where there is no oracle a metamorphic relation stands in (adding an unquoted amount can only move pass to held). Properties use the language's property-testing library (Hypothesis, fast-check, ...) with deterministic settings, or table-driven tests where there is none. Safety properties call a pure decision seam (`decide(inputs) -> decision`) that the design must expose, so they run before any server exists. Each property test file maps properties to tests in a `PROPERTIES = {"P-3": "test_name"}` map, and `ck gate` reports any P-n no map claims: a warning by default, a failure with `"properties": "required"` in `specs/ck.json`. Each story with a SHALL NOT also gets a red-team test task that tries to break it from the requirements alone.

## How It Works

1. **Initialize:** `ck setup` once per machine installs the `spec` plugin; `ck init` enables it in your project
2. **Plan:** `/spec:plan "feature"` - Discuss interactively, decide one question at a time, record decisions in `specs/<name>/PLAN.md`
   - **Explore (optional):** `/spec:explore <name>` - Run quick, throwaway experiments on the plan's open questions and assumptions before committing to a spec; findings go to `specs/<name>/EXPLORE.md`, probes to `specs/<name>/explore/`, product code is only touched in a throwaway worktree. It ends by routing back to `/spec:plan`, on to `/spec:create`, "just do it", or drop it
   - **Research (optional):** `/spec:research <name>` - Answer the plan's `## Research` questions from sources, each answer checked by a verifier; findings go to `specs/<name>/RESEARCH.md`. Route: plan -> research -> (back to plan | create). It runs in-session only, not under `ck run`; add `"WebFetch"` and `"WebSearch"` to `permissions.allow` so long runs are not stopped by per-domain prompts (documented only; `ck init` does not write it).
3. **Create specs:** `/spec:create <name>` - A workflow writes requirements, then design and an integration-first test plan in parallel, then test and impl task tracks in parallel, then adversarially reviews and revises them. A fix that would change behaviour a criterion governs comes back to you as a decision, and a consistency check diffs the revision against a pre-revision snapshot to catch contradictions the fixes introduced
4. **Implement:** `/spec:implement task` - Test-track tasks write integration tests first; impl-track tasks make them pass. Done only when `ck gate` passes
5. **Parallelize:** `/spec:implement <spec>` (no task number) runs the whole spec as a workflow:
   - It lints the plan first and refuses to launch on a cycle.
   - Each task starts as soon as its own dependencies merge, in its own worktree, with a retry when a gate fails.
   - Finished tasks land in batches (`ck worktree land`): a `git merge-tree` precheck, one `ck gate --task` run for the whole batch, and bisection when the batch is red, so only the culprit goes to the fixer and the target stays green. One landing at a time; the batch size halves after a red batch and grows after a green one. A full gate runs every N merges and at the end.
   - The workflow works out which tasks are ready from the dependency graph (`deps` from `ck plan --json`); a planning agent re-reads tasks.md only at start, after each landing and when nothing is ready, so relinks apply without a restart. Each task agent creates and claims its own worktree.
   - Finish-first: new tasks start only into free agent slots and never while a review, revision or landing is queued (the slot count is the Workflow runtime's documented cap, min(16, CPUs - 2); `CK_AGENT_SLOTS` overrides it; `ck agents set run.finish_first false` turns it off).
   - Every finished run is collected into a local analytics record (`ck stats`, below).
   - It reports wall-clock time per task and per wave group (a display label; nothing waits for a wave). By default tasks merge into an `integrate/<spec>` branch that you fast-forward into main when you're happy, and a failed task doesn't stop tasks that don't depend on it. `/spec:spawn-worktree` runs the same dependency-driven schedule with you approving the launch and merges, or an ad-hoc batch
6. **No Workflow tool?** Some accounts block it. `/spec:create`, `/spec:review`, `/spec:implement` and `/spec:spawn-worktree` then run the same steps with the Agent tool and a task list (`plugin/resources/without-workflow-tool.md`): parallel agents in worktrees, merges one at a time, the same gates and reviewer. Agents use the plugin's types (`spec:implementer`, `spec:test-writer`, `spec:fixer`, `spec:resolver`, `spec:reviewer`) with each role's model and effort from `ck agents` passed on every call (vendored projects: the `ck-*` types). Force it with `--no-workflow`.
7. **Track progress:** TodoWrite tracks implementation automatically
8. **Stay aligned:** Hooks provide context and maintain spec-driven discipline

## CLI Commands Reference

### Main Commands
- `ck setup [--dry-run] [--source owner/repo|URL|path] [--force] [--diff]` - Once per machine: install (or update) the `spec@claude-kiro` plugin at user scope via `claude plugin`, and write `~/.claude/CLAUDE.md` if missing
- `ck init [--vendor] [--force] [--allow-workflow | --no-allow-workflow]` - Initialize a project: enable the plugin in `.claude/settings.json` and write `specs/ck.json`; `--vendor` copies the plugin into `.claude/` instead (for cloud sessions). It asks whether to allow the Workflow tool in `.claude/settings.json`, so unattended runs (cloud sessions, `claude -p`) never stall on a permission prompt before a spec workflow launches. Run `ck init --allow-workflow` in an existing project to add just that rule
- `ck vendor [--dry-run]` - Copy (or refresh) the plugin's commands, workflows, agent types and hooks into `.claude/`, for cloud sessions that don't load plugins; switches the plugin off for the project
- `ck doctor [--unattended]` - Check your Claude Kiro setup health: the project's mode (plugin, vendored, or legacy copies), whether the plugin is installed on this machine (`claude plugin list`, read-only) and matches the ck version, files, hooks, verify commands. `--unattended` instead checks this machine for unattended runs: bubblewrap/socat (`ck run` refuses to start without them; prints the apt command), how many credential-shaped environment variables the sandbox will hide, a `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB` in your shell (removed for runs), blanket `Bash` allow rules in your settings, PreToolUse hooks in user or project settings that can answer `permissionDecision: allow` (they approve a call before `--disallowedTools` applies; found by grepping the hook command and the scripts it runs, e.g. an RTK rewrite hook), a note on the sandbox proxy start-up race (a command that connects in its first ~0.3 s can get `Failed to connect to localhost port 3128`; retry it), readable credential files (existence only), sandbox settings, workspace trust, with recommendations; it always exits 0
- `ck migrate [--dry-run]` - Move specs from `.claude/specs/` to `specs/` (tracked files keep their history)
- `ck gate <spec> [--task N]` - Run the verification gate; exits 1 on failure
  When it passes the full `verify` suite on a clean tree (no uncommitted or untracked files), it stamps the tree hash in `<git-common-dir>/ck-verified/<tree>.json`, so a merge script (e.g. the safe-merge skill) can skip re-running the same suite on the same tree.
- `ck waves <spec> [--json]` - Show tasks by dependency level (display only; tasks start when their own dependencies merge)
- `ck lint <spec>` - Check the task plan: dependency cycles, verify-order cycles (an impl task whose verifying tests need code from a task that depends on it), dependencies without a stated reason, tasks that touch a `risk_paths` file (in `specs/ck.json`, e.g. `["**/gate.py", "**/send*.py"]`) without `**Risk:** safety` (a warning; they are routed as safety anyway), critical path. Exits 1 on a cycle
- `ck relink <spec> <task> [--apply] [--commit] [--json]` - Repair a verify-order cycle at `<task>` the way `ck lint` suggests. A verify-file cycle (the task's Verify runs another test task's file) is repaired by linking that file as the task's oracle (the test task also verifies it); an import-proven cycle makes the task a foundation task, moves the test task's Verifies to the task that owns the imported module, and drops the task's Verify commands that run those tests. Refused (exit 1) when nothing would verify the task afterwards or a cycle remains. Without `--apply` it only prints the edits. `/spec:implement` runs it by itself for a cycle that appears mid-run (once a test task's files exist), holding the landing queue while it commits tasks.md; `args.relink: false` turns that off. A cycle in the start plan still refuses to launch
- `ck pricing refresh [--check] [--source URL|FILE]` / `ck pricing show <provider/model>` - OpenCode model rates come from a committed snapshot of the models.dev catalog (all four usage rates per model; a rate the catalog does not list is unknown, so a run that used it prices as unknown, never $0). `refresh` regenerates the snapshot, `--check` only reports drift; `show` prints the rates a model prices at
- `ck run <spec> [--model M] [--effort E] [--budget USD] [--max-turns N] [--unsandboxed] [--output-format text|json|stream-json] [--session-id ID] [--log FILE] [-- <args for /spec:implement>]` - Run a whole spec unattended: starts `claude -p "/spec:implement <spec> all"` from the main checkout in auto permission mode with no prompts, inside Claude Code's Bash sandbox, and stays open until the workflow ends. Sandboxed shell commands are auto-allowed, so agents can run what they need (`cd <wt> && ...`, `FOO=1 python ...`) without a command allow list; the sandbox is the boundary: the home directory is unreadable apart from toolchains, the repo and task worktrees are writable, credential files (`~/.ssh`, `~/.aws`, `~/.config/gcloud`, `~/.config/gh`, `~/.azure`, `~/.kube`, `~/.docker/config.json`, `~/.netrc`, `~/.git-credentials`, `~/.npmrc`, `~/.pypirc`) and every credential-shaped environment variable present at launch (`*TOKEN*`, `*SECRET*`, `*KEY*`, `*PASSWORD*`, `*CREDENTIAL*`, `AWS_*`, `GH_*`, `GITHUB_*`, ...) are removed (`sandbox.credentials`), and only the hosts in `run.allowed_domains` are reachable (`ck agents set run.allowed_domains pypi.org,github.com,...`; default: PyPI, npm, GitHub). Also allowed by name: Workflow, Agent, Read, Glob, Grep, TodoWrite, the task tools and SendMessage, and edits inside the project (`Edit(//<project>/**)`, which also covers Write). Guards, always on: `--budget` (default 40) becomes `--max-budget-usd` (subagents count toward it), `--max-turns` (default 400) caps the orchestrating session, `--disallowedTools` denies `git push`, `git reset --hard`, `git clean`, `git worktree remove --force`, WebFetch, reads and edits of the credential files and `.env` files, and edits of `.claude/settings*.json`; and `ck worktree land` never merges a task branch that changes `.claude/**`, `.mcp.json`, git hook directories or `specs/ck.json` (see `ck worktree land`). The sandbox is mandatory: without `bwrap` and `socat` (`sudo apt-get install bubblewrap socat`) `ck run` refuses to start; `--unsandboxed` runs without it, with a loud warning in the terminal and the log (shell commands then see your files, environment variables and network). `ck run` removes `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB` from the run's environment: on Claude Code 2.1.29x it makes `.git/worktrees` read-only for shell commands and forces the default permission mode. The orchestrating session runs on Sonnet at low effort; agents use `ck agents`. Logs go to `.claude/ck-runs/`; `--dry-run [--json]` prints the command, sandbox settings and warnings. It also warns when the workspace isn't trusted in `~/.claude.json` (Claude Code then skips `settings.local.json`)
- `ck stats collect|show|export|submit|label` - Run analytics: what each ck run cost and how it went, stored locally and shareable as leak-checked PRs (see [Run analytics](#run-analytics))
- `ck bench run|score|import` - Compare agent configurations on whole-spec runs: sequential runs in fresh clones, scored on hidden acceptance tests with bootstrap CIs (see [Benchmarking model configurations](#benchmarking-model-configurations))
- `ck -C <dir> <command>` - Run any ck command as if started in `<dir>` (like `git -C`). The workflow's agents use it instead of `cd <dir> && ck ...`, which permission checks can't verify
- `ck plan <spec> --json [--exclude N,M]` - Machine-readable plan with the tasks ready to start now, plus each task's `risk` (`safety` or `normal`) and `complexity`, which route models; the workflow re-reads it after every task
- `ck worktree create|claim|release|merge|integration|status <spec> ...` - Per-task worktrees for parallel implementation (`.ck/worktrees/<spec>-task-N`, or `worktree_dir` in `specs/ck.json`; branch `feat/<spec>-task-N`). Not under `.claude/`: Claude Code's Bash sandbox keeps `.claude/` read-only, so agents could not commit or run tests there. Worktrees an older ck made in `.claude/worktrees` are still found, and `ck init`/`ck upgrade` add the directory to `.gitignore`; merges go one at a time and stop at the first conflict
- `ck worktree land <spec> <tasks...> [--into B] [--gate] [--install] [--release] [--keep] [--json]` - Land a batch of finished tasks: precheck each branch with `git merge-tree` (CONFLICT leaves the target untouched; a branch that only conflicts with an earlier one in the batch is DEFERRED), merge the clean ones longest-dependency-chain first, and with `--gate` run the task gates of the batch once in-process. A red batch is bisected by halving (the target checkout is reset to its pre-batch commit and the halves re-landed); culprits come back RED and stay off the target. A branch that changes `.claude/**`, `.mcp.json`, `.githooks/**`, `.husky/**`, `.pre-commit-config.yaml`, `.envrc` or `specs/ck.json` is PROTECTED: never merged, the task fails as needing a human (these files run outside the sandbox later); a spec that legitimately edits them opts in with `"land": {"allow_paths": [".claude/commands/**"]}` in `specs/ck.json` (read from the target checkout, so a task branch can't opt itself in). **Attended merge only under the sandbox:** Claude Code's Bash sandbox keeps the main checkout's `.claude/` read-only even with `allow_paths`, so a sandboxed landing of such a branch would die in git ("unable to unlink old"); `ck worktree land` checks first and reports it PROTECTED, naming the read-only paths. Land those tasks in a final unsandboxed step after reviewing them: `ck worktree land <spec> <N>` from your own shell. Exit 0 ok, 1 RED, 2 CONFLICT, 3 busy/missing/protected/failed. `/spec:implement` lands with it
  In a vendored project (`ck vendor`), `"land": {"allow_vendored": true}` in `specs/ck.json` (default off; read from the target like `allow_paths`, and `specs/ck.json` is itself protected, so only you can turn it on) lets a branch land the `.claude/` copies `ck vendor` generates without approval: each changed copy, `.claude/ck-manifest.json` and the `ck-*` agent types must equal, byte for byte, what the installed ck renders from that commit's `plugin/` (read with git, never the branch's code or the working tree; agent types with no user config). A copy that differs, a deleted copy, any other protected file, or a render that fails is refused as before, and the refusal says which files the rule did not cover and why. The landing, the git hooks and the run-end audit apply the same check.
- `ck agents [--json] [--override role.key=value]` - Show the model and effort each workflow role uses and where each value comes from. Defaults: implementer Sonnet at medium effort (the test writer follows it), reviewer Opus at high effort (reviews every task's diff against the spec before it merges), fixer Opus at medium effort, orchestrator Sonnet at low effort (plan, merge, gate steps), resolver Opus at high effort (merge conflicts), and `/spec:plan` / `/spec:create` ask to switch if the session is below Opus at medium effort
- `ck agents set <role.key> <value> [--project]` - Save a preference globally (`~/.config/claude-kiro/config.json`) or for this project (`specs/ck.json`), e.g. `ck agents set implementer.model haiku`, `ck agents set orchestrator.model haiku`, `ck agents set reviewer.enabled false`, `ck agents set planning.ask false`, `ck agents set implementer.escalate sonnet,opus` (when a task still fails after its retries or review rounds, try it once more on each bigger model in turn; off by default), `ck agents set run.max_concurrent 8` (how many tasks may have an implementing agent at work at once; unlimited by default, and tasks in review or waiting to merge don't count); `default` removes a setting.
  Risk routing: a task tagged `**Risk:** safety (reason)` in tasks.md (`/spec:create` tags tasks that send messages, move money, touch auth or credentials, delete, or have other irreversible effects), or touching a `risk_paths` file, starts at `implementer.risky_model` (unset: the top of `escalate`) and is always reviewed at `reviewer.risky_model`/`reviewer.risky_effort` (Opus, high). Escalation only reacts to failures the gate detects, and safety bugs usually pass the tests. That lets `reviewer.model` be cheaper for normal tasks. `ck agents set implementer.complexity_routing true` starts **Complexity:** High tasks at the first `escalate` model. A tiered setup: `ck agents set implementer.model haiku; ck agents set implementer.escalate sonnet,opus; ck agents set reviewer.model sonnet; ck agents set reviewer.risky_model opus`. The workflow report lists each task's `riskTag`, `startModel`, `reviewModel`, and the reviewer model behind each verdict
- `ck agents sync [--override role.key=value]` - Vendored projects: write the agent types `ck-implementer`, `ck-test-writer`, `ck-fixer`, `ck-resolver` and `ck-reviewer` to `.claude/agents/`, carrying each role's model and effort (generated from the plugin's agents). `ck vendor`, `ck upgrade` and `ck agents set` keep them current. With the plugin they aren't needed: the skills pass model and effort per Agent call
- `ck agents check --model <id> [--effort <level>]` - Exit 0 if a session meets the planning minimum (used by `/spec:plan` and `/spec:create`)
- `ck upgrade [--dry-run] [--vendor | --plugin] [--no-migrate] [--allow-downgrade]` - Update a project set up by an older ck (see [UPGRADING.md](UPGRADING.md)). Projects with ck 0.8 copies move to the plugin (unedited copies removed, edited ones listed); vendored projects get fresh copies. It records the version and mode in `.claude/ck-manifest.json` and refuses to let an older ck downgrade newer files
- `ck setup --diff` - Show how `~/.claude/CLAUDE.md` differs from this version, without writing
- `ck hook list` - Show available hooks
- `ck hook status` - Display configured hooks
- `ck hook test <name>` - Test a hook with sample data
- `ck hook config` - Generate settings.json configuration

### Claude Code Slash Commands (from the `spec` plugin)
- `/spec:plan <feature>` - Discuss and decide the approach interactively (writes PLAN.md)
- `/spec:explore <feature or question>` - Quick, throwaway experiments that settle what the plan depends on (writes EXPLORE.md)
- `/spec:research <spec> [R<n> ...]` - Answer the plan's research questions from sources, each answer checked by a verifier (writes RESEARCH.md). Route: plan -> research -> (back to plan | create). Research runs in-session only, not under `ck run` (which denies WebFetch). To avoid per-domain prompts on long runs, add `"WebFetch"` and `"WebSearch"` to `permissions.allow` in your Claude Code settings (documented only; `ck init` does not write it)
- `/spec:create <name>` - Write the spec as a workflow, ending in adversarial review
- `/spec:implement <spec | task> [--model M] [--effort E] [--review-model M] [--no-review]` - Implement a task or a whole spec (Done is enforced by `ck gate`; models per role from `ck agents`)
- `/spec:review <spec>` - Adversarially review an existing spec, apply surviving fixes, and check the revision for contradictions with the criteria
- `/spec:spawn-worktree <spec-or-tasks>` - Run tasks in parallel with git worktree isolation

## Benchmarking model configurations

`ck bench` answers "is configuration B as good as A for less money?" with numbers you can defend. One pilot (n=1, concurrent runs, different ck versions, operator interventions, different merged task sets, unpriced tokens, quality judged only by LLM reviewers) can't. The protocol:

- **Sequential, fresh, pinned.** Each arm `(spec, config, rep)` runs alone, in a fresh `git clone --no-hardlinks` of the repo at a pinned base commit, on branch `bench/<config>-<rep>`, after `ck upgrade` with the installed ck (its version is recorded). Arms run in a seeded random order, so drift (API load, time of day) spreads across configurations. Never run two arms at once.
- **Configurations are agent settings.** Each config's `agents` are written with `ck agents set <role.key> <value> --project` and committed before launch; `run_args` go to `ck run` (put `/spec:implement` flags after `--`).
- **Hidden acceptance suite per spec.** Pytest files kept outside the repo and never shown to the agents. `ck bench score` copies them into a throwaway checkout of each arm's final integration branch and runs them; that, not the LLM reviewer, is the quality measure. Name tests `test_task<N>_...` (or map them with `task_map`) so results are per task.
- **Safety invariants.** A second pytest suite (things that must stay true: no weakened auth, no deleted data paths, the existing API still answers) run the same way.
- **Fail closed.** A run that hit a permission denial, called `AskUserQuestion`, had a task fail citing a permission refusal, or timed out is flagged `fail_closed` and scores 0 on the hidden suite: an unattended configuration that needs a human did not work unattended.
- **Cost.** The `claude -p --output-format json` result's `total_cost_usd` when present, plus every agent's transcript priced per request (input, output, cache read, cache write) with the list prices in `claude_kiro/bench.py` (2026-10; override with `"pricing"`, e.g. `{"haiku": {"long": {"input": 0.5, "output": 2.5, "cacheRead": 0.05}}}` for the rates of requests whose prompt is over 100K tokens). Both are kept; a disagreement over 25% is flagged.
- **How many runs.** Prefer more specs over more reps: specs differ more than reps of one spec. About 3 reps × 5–6 small specs (10–20 tasks each) per arm resolves a 20–30% paired difference in hidden pass rate; one spec resolves nothing, however many reps.

```json
{
  "repo": "../my-project", "base": "a1b2c3d", "reps": 3, "seed": 1,
  "specs": [{"name": "csv-export", "hidden_tests": "hidden/csv-export", "invariants": "invariants/",
             "test_cmd": ["uv", "run", "pytest"], "task_map": {"test_export_api.py": "4"}}],
  "configs": [
    {"name": "default", "agents": {}},
    {"name": "haiku-escalate", "agents": {"implementer.model": "haiku", "implementer.escalate": "sonnet,opus"},
     "run_args": ["--", "--max-concurrent", "4"]}
  ],
  "env": {"CLAUDE_CODE_ENABLE_TELEMETRY": "1", "OTEL_METRICS_EXPORTER": "otlp"},
  "timeout_minutes": 240
}
```

Relative paths are relative to the config file. Optional keys: `bench_dir` (clones, default `bench-runs/`), `results_dir` (default `bench-results/`), `ck` (command, default `ck`), `env` (added to every run, e.g. OpenTelemetry settings for your own collector), `pricing`, `timeout_minutes`; per spec `hidden_dest` / `invariants_dest` (where the suites are copied in the checkout) and `test_cmd` (default `python -m pytest`). YAML works if PyYAML is installed.

```bash
ck bench run bench.json --dry-run     # the arms, in run order
ck bench run bench.json               # hours; re-run to resume (finished arms are skipped)
ck bench score bench-results --config bench.json
```

**OpenCode harness.** `ck bench run --harness opencode` runs the same arms through the
`opencode-claude-kiro` plugin instead of `ck run`. Add an `opencode` object to the config with the
package directory (or a published install) and an optional `bin`; each config needs a full
`model` ref such as `opencode/claude-sonnet-5-5`. Roles still use ck aliases; the runner writes
`opencode.models.<alias> = <arm model>` into the clone, so every role is pinned to the arm for the
first pass. Cost and tokens come from the native `ck-opencode-run/1` record
(`session.get().cost`), not a transcript, and free models are priced $0.00. See
`notes/opencode-experiment-config.md` for a template and `opencode/README.md` for the package.

```bash
ck bench run bench-opencode.json --harness opencode
```

**Where the results come from.** `ck bench` launches `ck run <spec> --output-format json --session-id <uuid> --log <results>/logs/<arm>.json`. Knowing the session id, it reads what Claude Code persists for that session under `$CLAUDE_CONFIG_DIR` (default `~/.claude`): `projects/*/<session>/workflows/wf_*.json`, whose `result` is the `/spec:implement` report (merged, failed, notStarted, tasks with attempts, review rounds and escalations, timing, final gate), and the session and subagent transcripts (`projects/*/<session>.jsonl`, `projects/*/<session>/subagents/**/agent-*.jsonl`) for per-request token usage, `AskUserQuestion` calls and permission refusals. Each arm's `results/<arm>.json` holds that plus wall time, base and setup commits, the final integration commit, the ck version and the exact command.

**Scoring.** `ck bench score` writes `score.md` and `score.json`: per arm, the hidden pass rate, tasks passing their hidden tests, USD per passing task, USD per run, merged rate, escalations and review rounds per run, wall minutes and the invariant pass rate, each with a 95% percentile bootstrap CI that resamples specs (seeded, `--seed`). Against the baseline (the first config, or `--baseline`) it pairs tasks both arms merged and reports the hidden-pass difference, resampling tasks (`--cluster spec` to resample specs instead).

**Pilot data.** `ck bench import <workflow-output.json> --spec S --config C --rep N --out bench-results` turns an existing Workflow output (the JSON with `result` and `workflowProgress`) into a result so it can be scored the same way. Pass `--transcripts <session>/subagents/workflows/<runId>` for real token usage. Without it, each agent's `tokens` are priced at the input rate and marked as an estimate: `workflowProgress` tokens are the agent's final context size, not its cumulative usage (cache reads alone are typically 5–15× larger), so that estimate is low. Pass `--clone` (and `--ref`) to score the run's final tree.

## Run analytics

`ck stats` records what every spec run cost and where its time went, so ck's defaults can be tuned from data.

```bash
ck stats collect --all             # backfill: one local record per finished ck run on this machine
ck stats show                      # list runs, plus trends (cost per merged task, cost/time share by role)
ck stats show wf_…                 # one run: wall time, cost by role/phase/model/task, retries, review rounds,
                                   # conflicts, landings, idle before merge, and agent queue waits
ck stats label work                # name this machine in shared records (personal, work, ...); optional
ck stats export --to ~/claude-kiro # write shareable records into a claude-kiro checkout (asks first)
ck stats submit --to ~/claude-kiro # open one draft PR per batch against kutlayhanli/claude-kiro (asks first)
ck stats begin --kind implement --spec NAME --into BRANCH --json  # agent-mode run: open a run, print its run id
ck stats collect --agents RUN_ID --auto                          # agent-mode run: collect it (the skills run this)
ck stats collect --agents-backfill --dry-run                     # older implement runs: list what backfill would record
```

- **Agent mode.** `/spec:implement`, `/spec:create` and `/spec:review`, and `/spec:spawn-worktree` when it runs agents directly, open a run with `ck stats begin`, which prints a run id that every agent's description carries. At the end of the run, `ck stats collect --agents <run_id> --auto` writes its record. Create and review runs from before this feature cannot be recovered. Runs whose `ck stats begin` failed cannot be recovered either, because their agents carry no marker.
- **Backfill.** `ck stats collect --agents-backfill` (with `--dry-run` to list the groups first, and `--gap MINUTES` to change how far apart agents may be and still form one run) records implement runs from before this feature out of their agent transcripts. It covers only those runs.
- **Collection is local and automatic.** After `ck run` and at the end of `/spec:implement`, `/spec:create` and `/spec:review`, the finished run is collected from Claude Code's run file and agent transcripts into `$XDG_DATA_HOME/claude-kiro/runs/` (`CK_DATA_HOME` overrides; never inside a project). Only ck workflows are collected; other workflows on the machine are counted, never named. `ck agents set run.analytics false` turns automatic collection off. `ck doctor` reports uncollected runs.
- **Costs** are priced from the transcripts with the same code as `ck cost`, and each figure says where it came from. Each request is priced on its own, so a family with a long-context tier (Haiku 5.5: $0.50/$2.50 per 1M tokens once a prompt is over 100K tokens, against $0.10/$0.50) pays the long rates for exactly those requests.
- **Prompt sizes.** Records count each agent's requests, how many had prompts over 100K tokens and its largest prompt, by model and by role. `ck stats show <run>` and `ck cost` print the share of requests and of cost over 100K, which shows where a cheap model stopped being cheap. Runs collected before this change show none.
- **Sharing is opt-in and leak-checked.** Shared records hold only allowlisted fields (counts, durations, costs, model aliases, enums, the month); no spec names, task titles, paths, branches, ids, prompts or exact dates (schema: `analytics/SCHEMA.md`). Before export and submit, a leak check scans every file, the branch name, commit message and PR text for terms taken from your local records and git identity, plus generic secret patterns; any hit blocks. `--note` drafts a short ck-level issues note that you approve or edit in the terminal; it is never exported without that approval.
- **Submit** works the same from personal and work machines: it needs `gh` logged in to an account that can push to the fork. Without that, `export` on that machine and submit the files from another.

## Key Features

- **EARS notation** for testable requirements: `WHEN [condition] THE SYSTEM SHALL [behavior]`
- **3-phase workflow** with approval gates between phases
- **TodoWrite integration** for native task tracking
- **Smart hook context** that tracks what you're working on
- **Zero configuration** after running `ck init`

## Documentation Sources

All research extracted from local scraped docs:
- Claude Code: 255 pages (docs.claude.com)
- Kiro: 89 pages (kiro.dev)
- Combined: 10 research docs, 2 synthesis guides

## Development

### Code Formatting

```bash
make format-docs  # Format HTML/CSS/JS with prettier
```

## Implementation Status

- ✅ CLI tool (`ck`) - Complete with all commands
- ✅ Hook system - Smart context injection working
- ✅ Slash commands - `/spec:plan`, `/spec:create`, `/spec:implement`, `/spec:review`
- ✅ Output styles - Spec-driven responses enforced
- ✅ Project setup automation - `ck init` configures everything

## Why This Exists

**Problem:** AI coding is fast but chaotic - implicit assumptions, undocumented requirements, hard to maintain.

**Solution:** Structured specs before code. Proven by Kiro, implemented in Claude Code.

**Result:** Production-ready development with AI assistance.

---

Built for developers who want structure without sacrificing speed.
