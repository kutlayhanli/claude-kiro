# Explore: Antigravity Compatibility

**Updated:** 2026-12-19
**Plan:** none yet
**Outcome:** In progress (experiments done with `agy` 1.6.1; next step not chosen yet)

## Questions
| # | Question | Informs | Result |
|---|----------|---------|--------|
| Q1 | Does `agy plugin import` turn `plugin/` into a usable plugin? | Use the importer, or generate a package | Disproved |
| Q2 | Does a ck guard denial block a real edit, also in subagents? | Whether ck's guarantees hold | Confirmed for `edit_file`, with a translator |
| Q3 | Can the JS workflows run unchanged with `agy -p --json-schema` as `agent()`? | JS bridge or Python rewrite | Confirmed for a toy workflow; real spec workflows not run |
| Q4 | Can headless role agents commit in a `.ck/worktrees` worktree, with per-role effort and read-only tools? | Unattended runs, role mapping | Confirmed for commit and read-only; effort accepted, effect not established |

## Findings

### Q2 (offline half): documented hook payloads through the real ck guard
**Experiment:** `explore/q2-guard-offline.sh` - builds payloads from the Antigravity hooks docs, translates them with `explore/agy-hook.py`, runs ck 0.11.3's `pre-tool-guard`.
**Ran:** `bash specs/antigravity-compatibility/explore/q2-guard-offline.sh`
**Saw:**
```
main: weaken test (edit)           force_ask
subagent: weaken test (edit)       deny
subagent: overwrite test           deny
subagent: append to test           {}
subagent: rm test                  deny
subagent: edit code                {}
subagent: ls                       {}
ck missing (must deny)             deny
headless main: rm test             deny
timing                             real 0m0.246s
```
**Means:** a small translator is enough; the guard itself needs no change. It relies on `rootConversationId` to tell subagents from the main agent (documented for CLI v1.5.22+). Payloads came from the docs, not from a real `agy`.

### Q3 (offline half): workflow runner with a stand-in for agy
**Experiment:** `explore/q3-bridge.mjs` - reuses `opencode/src/runner.mjs`, with one headless process per `agent()` call. `explore/fake-agy.mjs` prints the documented JSON envelope.
**Ran:** `AGY=$PWD/specs/antigravity-compatibility/explore/fake-agy.mjs node specs/antigravity-compatibility/explore/q3-bridge.mjs specs/antigravity-compatibility/explore/q3-toy.js specs/antigravity-compatibility/explore/q3-args.json`
**Saw:**
```
0.0s start sq 2 / sq 3 / sq 4 / sq 5
1.1s done  sq 4 / sq 2 / sq 3 / sq 5
2.1s done sum
{"r":[{"n":2,"square":4},{"n":3,"square":9},{"n":4,"square":16},{"n":5,"square":25}],"t":"54"}
```
**Means:** the OpenCode runner can be reused as is, and the bridge is small. This says nothing yet about `agy`'s real schema handling, concurrency limits or quota. Only a toy workflow ran, not `spec-create.js` or `spec-implement.js`.

### Q1: plugin import
**Ran:** `bash specs/antigravity-compatibility/explore/q1-import.sh` (throwaway HOME)
**Saw:**
```
import exit=0   6 skills, 8 agents, 3 hooks "installed"
validate exit=1 10 errors, 4 warnings: skills 4, agents 0, hooks 1
  agents/*.md                     8 of 8 skipped: `tools:` must be a YAML list; `opus`/`sonnet` are invalid model tiers
  skills/implement, spawn-worktree  skipped: argument-hint `[a] [b]` is not valid YAML
```
A test deletion sent through the imported hook: no output, exit 0 (allowed). The same payload through `agy-hook.py`: `deny`.
**Means:** the importer reports success but yields no agents, no `/implement`, and a guard that silently allows everything, because ck does not recognise the native payload. `$ARGUMENTS`, `CLAUDE_PLUGIN_ROOT`, `AskUserQuestion` and "Workflow tool" also stay in the skill text. We need a generated package.

### Q2 (live)
**Ran:** `bash specs/antigravity-compatibility/explore/q2-guard-live.sh`
**Saw:**
```
control, no hook    test_neg DELETED
main agent          hook force_ask -> auto-denied in headless mode, empty response   test_neg KEPT
subagent            hook deny, sub:true, agent quotes ck's reason                    test_neg KEPT
CK_RUN_HEADLESS=1   hook deny, agent quotes ck's reason                              test_neg KEPT
```
**Means:** workspace hooks run in headless mode and in subagents, `rootConversationId` is sent, and hooks inherit the environment. Headless runs should set `CK_RUN_HEADLESS=1`, or the agent stops with an empty answer and no reason.

### Q3 (live)
**Ran:** `AGY_MODEL=gemini-4-hydrogen-low node q3-bridge.mjs q3-toy.js q3-args.json` in `explore/`
**Saw:** 4 parallel agents finished at 4.5, 4.6, 4.7 and 9.4 s, the fifth at 12.5 s; all results correct. `agy` also returned a valid object for `REVIEW_SCHEMA`, the largest schema in `spec-implement.js` that a quick extraction could evaluate.
**Means:** the JS bridge works, so a Python rewrite is not needed for this.

### Q4 (live)
**Ran:** `bash specs/antigravity-compatibility/explore/q4-roles-live.sh`
**Saw:** the implementer edited and committed in the linked worktree under `--mode auto`. The reviewer (`tools: [read_file]`) reported having only `read_file` and `manage_task`, and changed nothing. Thinking tokens were 354 at high effort and 211 at low, one sample each.
**Means:** role agents work in ck's worktrees. Our real reviewer also needs shell access, which would reopen a write path; not tested.

### Usage and terms
**Saw:** `agy -p /usage` went from 100% to 83% of the weekly Gemini limit over 13 short headless runs, one of which also started a subagent. `agy models` lists only Gemini Helium and Gemini Hydrogen on this account.
**Means:** about 1.3% of the week per trivial run, if nothing else used the account meanwhile. A whole-spec run with dozens of agents is unlikely to fit this plan.
The terms (antigravity.google/terms) and FAQ permit running the unmodified harness headless and calling it from another harness. They prohibit using it as a raw model proxy for an external agent loop, using its credentials outside the runtime, and sharing entitlements.

## From the docs (unverified)
Source: antigravity.google/docs, read 2026-12-19 (hooks, plugins, build-plugins, subagents, skills, cli/headless, dynamic-workflows, migration/claude-code).
- Native hooks fail open on a crash, timeout, non-zero exit or bad JSON. `agy-hook.py` returns `deny` on its own errors, but a timeout would still pass.
- `PostToolUse` has no "add context" field, only `overwriteResult`; `done-verify` and `post-file-ops` would append to the tool result.
- Dynamic Workflows are Python. `agent()` there takes `model` tiers but lists no effort option, and each script needs approval unless already allowed. Headless `agy -p` has both `--model` and `--effort`.
- Custom subagent `model` is `inherit`, `flash` or `pro`, so ck's per-role model and effort would have to come from headless flags.
- `SKILL.md` needs `name`; none of ours has it. The body of `implement/SKILL.md` is over the 24,000-byte preload limit (the file is 35,458 bytes) but under the 46,080-byte limit for normal activation.
- A forum post reports that plugin hooks don't run in the IDE or desktop app.

## Surprises
- The harness registry (`src/claude_kiro/harnesses.py`) already accepts external harness modules, so `ck bench` and `ck doctor` support could be added without touching the existing harnesses.

- `agy plugin import` exits 0 and counts agents that the loader then skips. Run `agy plugin validate` after it.

## Still Unknown
- [ ] Whether `spec-create.js` and `spec-implement.js` complete end to end on the bridge. Costs real quota; needs a larger plan or a very small spec.
- [ ] Test weakening through `run_command` (e.g. `sed -i`), which ck catches after the fact with a PostToolUse check.
- [ ] `done-verify` and `stop-verify` live, including a gate that runs for minutes.
- [ ] Whether a hook timeout lets the tool call through, as the docs say.
- [ ] Keeping a reviewer with shell access read-only.
- [ ] Skills as slash commands with arguments, and `ask_question` in place of `AskUserQuestion`.
- [ ] Model quality: which Gemini tier can fill the implementer and reviewer roles.
