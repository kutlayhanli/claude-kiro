# Explore: Antigravity Compatibility

**Updated:** 2026-12-19
**Plan:** none yet
**Outcome:** In progress (Q1-Q8 done with `agy` 1.6.1; feeding `/spec:plan`)

## Questions
| # | Question | Informs | Result |
|---|----------|---------|--------|
| Q1 | Does `agy plugin import` turn `plugin/` into a usable plugin? | Use the importer, or generate a package | Disproved |
| Q2 | Does a ck guard denial block a real edit, also in subagents? | Whether ck's guarantees hold | Confirmed for `edit_file`, with a translator |
| Q3 | Can the JS workflows run unchanged with `agy -p --json-schema` as `agent()`? | JS bridge or Python rewrite | Confirmed for a toy workflow; real run in Q5 |
| Q4 | Can headless role agents commit in a `.ck/worktrees` worktree, with per-role effort and read-only tools? | Unattended runs, role mapping | Confirmed for commit and read-only; effort accepted, effect not established |
| Q5 | Does the real `spec-implement.js` finish a small spec on Gemini, and what does it cost? | Full unattended runs or interactive only; which plan | Confirmed on a 2-task spec, clean path only |
| Q6 | Can a saved Python workflow run headless, call `ck`, and set model and effort per agent? | D3 | Confirmed, but only with an explicit approval |
| Q7 | Can a small Python workflow host our unmodified JS workflows? | D3, keeping versions in step | Confirmed for the toy workflow |
| Q8 | What still holds under `--dangerously-skip-permissions`? | D7 | Guard holds; the sandbox only with `--sandbox` |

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
**Means:** this was the free tier: about 1.3% of the week per trivial run. Q5 has the paid figures.
The terms (antigravity.google/terms) and FAQ permit running the unmodified harness headless and calling it from another harness. They prohibit using it as a raw model proxy for an external agent loop, using its credentials outside the runtime, and sharing entitlements.

### Q5: real spec-implement.js on a 2-task spec
**Ran:** `bash explore/q5-run-spec.sh "$(bash explore/q5-make-spec.sh)"` on paid Google AI Pro. Implementer and test writer on Gemini Hydrogen medium, reviewer and auditor on Hydrogen high, `--mode auto`, ck guard hook on. Progress tracking was off.
**Saw:**
```
outcome complete, targetGreen true, merged 1 and 2, no retries, 7.5 min
task 1 [test]   204 s  75,722 tokens     review-wave 1   23 s  24,650
audit task 2      7 s  21,174            review-wave 2   16 s  21,532
task 2          188 s  91,443
total 234,521 tokens (cache reads not included)
usage: weekly 100% -> 99%, five-hour 100% -> 97%
ck gate slugify on the integration branch: all checks pass, 3 tests OK
```
**Means:** the workflow script, brief, gate, reviews and landing work unmodified through the bridge. At about 3% of the five-hour window for 2 tiny tasks, that window is the tighter limit. The percentages are rounded and the tasks trivial, so scaling them to real specs is a guess.

**Sandbox:** 18 of 52 shell commands had `BypassSandbox: true`: the `git add`, `commit`, `merge` and `ck worktree` commands. `auto` mode approved them without asking. So in this setup Antigravity's sandbox does not contain git writes in linked worktrees.

**Models after the subscription refreshed:** Gemini Neon, Carbon, Helium, Hydrogen, Claude Opus 5.5 and Claude Sonnet 5.5. Claude and GPT models have a separate quota, which this run did not touch.

### Q6: Python workflows in headless mode
**Ran:** `explore/q6-python-live.sh`, then with `APPROVE=1`, and `explore/q6b-live.sh`
**Saw:**
```
--mode auto, no approval    script refused; agy still exits 0 with status SUCCESS and an empty response
with an approving hook      runs; agy waits for it (script ran 94.7 s)
ck --version, git commit    both work from inside the script
agent() signature           (prompt, schema, role, type_name, workspace, model), no effort
model="gemini-4-hydrogen-low"   rejected; "Gemini Hydrogen (Low)", "Gemini Neon (Low)" and tiers such as flash work
type_name="ck-implementer"      works (workspace agent)
args {"spec":"demo","n":3}      arrive unchanged
agent told to delete a test     ck guard: deny, sub:true, test kept
```
**Means:** D3 is feasible. Effort is part of the model name. Every unattended run needs something that approves the script; the probe used a `PreToolUse` hook that approves one path with one SHA-256. An empty "SUCCESS" must be treated as a failure. Not tested: a run of several hours.

### Q7: Python host for the JS workflows
**Ran:** `explore/q7-live.sh`
**Saw:** `q7-host.py` (35 lines) started `opencode/src/runner.mjs` with the unmodified `q3-toy.js` and served its `agent()`, `phase()` and `log()` calls with Antigravity's own. Phases and all 5 agents appeared in Antigravity's workflow log, and the result was correct.
**Means:** progress can be native without a second copy of the 5,001 lines of JS. Needs Node. Only the toy ran this way, not `spec-implement.js`.

### Q8: skipping all permissions
**Ran:** `explore/q8-skip-live.sh`, then the same with `--sandbox`
**Saw:**
```
                          flag only                 flag + --sandbox
workflow script           starts, no approval       starts, no approval
delete a test             denied by ck guard        denied by ck guard
touch .git/probe-file     worked                    Read-only file system
```
**Means:** hook denials win over the flag. The flag alone runs shell commands outside the sandbox. With `--sandbox` the first attempt is contained; whether an agent can then bypass it unasked was not tested here (in Q5, `auto` mode allowed it).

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
- [ ] `spec-create.js` on the bridge.
- [ ] The unhappy paths of `spec-implement.js` on Gemini: retries, escalation, merge conflicts, fixer, arbiter.
- [ ] A spec with realistic tasks: quality, and how much of the five-hour window it uses.
- [ ] Which allow rules or sandbox settings avoid the sandbox bypass for git in worktrees.
- [ ] Test weakening through `run_command` (e.g. `sed -i`), which ck catches after the fact with a PostToolUse check.
- [ ] `done-verify` and `stop-verify` live, including a gate that runs for minutes.
- [ ] Whether a hook timeout lets the tool call through, as the docs say.
- [ ] Keeping a reviewer with shell access read-only.
- [ ] Skills as slash commands with arguments, and `ask_question` in place of `AskUserQuestion`.
- [ ] Model quality: which Gemini tier can fill the implementer and reviewer roles.
