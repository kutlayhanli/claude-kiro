# Explore: Antigravity Compatibility

**Updated:** 2026-12-19
**Plan:** none yet
**Outcome:** In progress (live probes wait for `agy` to be installed and signed in)

## Questions
| # | Question | Informs | Result |
|---|----------|---------|--------|
| Q1 | Does `agy plugin import` turn `plugin/` into a usable plugin? | Use the importer, or generate a package | Not run (needs `agy`) |
| Q2 | Does a ck guard denial block a real edit, also in subagents? | Whether ck's guarantees hold | Our half confirmed; live half not run |
| Q3 | Can the JS workflows run unchanged with `agy -p --json-schema` as `agent()`? | JS bridge or Python rewrite | Our half confirmed with a stand-in; live half not run |
| Q4 | Can headless role agents commit in a `.ck/worktrees` worktree, with per-role effort and read-only tools? | Unattended runs, role mapping | Not run (needs `agy`) |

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

## From the docs (unverified)
Source: antigravity.google/docs, read 2026-12-19 (hooks, plugins, build-plugins, subagents, skills, cli/headless, dynamic-workflows, migration/claude-code).
- Native hooks fail open on a crash, timeout, non-zero exit or bad JSON. `agy-hook.py` returns `deny` on its own errors, but a timeout would still pass.
- `PostToolUse` has no "add context" field, only `overwriteResult`; `done-verify` and `post-file-ops` would append to the tool result.
- Dynamic Workflows are Python. `agent()` there takes `model` tiers but lists no effort option, and each script needs approval unless already allowed. Headless `agy -p` has both `--model` and `--effort`.
- Custom subagent `model` is `inherit`, `flash` or `pro`, so ck's per-role model and effort would have to come from headless flags.
- The import page lists skills, commands, MCP servers and hooks as converted; it does not mention `agents/`, `workflows/` or `resources/`.
- `SKILL.md` needs `name`; none of ours has it. The body of `implement/SKILL.md` is over the 24,000-byte preload limit (the file is 35,458 bytes) but under the 46,080-byte limit for normal activation.
- A forum post reports that plugin hooks don't run in the IDE or desktop app.

## Surprises
- The harness registry (`src/claude_kiro/harnesses.py`) already accepts external harness modules, so `ck bench` and `ck doctor` support could be added without touching the existing harnesses.

## Still Unknown
Install `agy` and sign in once interactively, then run from the repo root. These three scripts pass a syntax check but have never run against `agy`:
- [ ] Q1: `bash specs/antigravity-compatibility/explore/q1-import.sh` (throwaway HOME, no model calls)
- [ ] Q2: `bash specs/antigravity-compatibility/explore/q2-guard-live.sh` (3 agent runs)
- [ ] Q3: `node specs/antigravity-compatibility/explore/q3-bridge.mjs specs/antigravity-compatibility/explore/q3-toy.js specs/antigravity-compatibility/explore/q3-args.json` (5 agent runs)
- [ ] Q4: `bash specs/antigravity-compatibility/explore/q4-roles-live.sh` (3 agent runs)
- [ ] Whether Google's terms allow driving `agy -p` from another orchestrator. A third-party page raises it; not checked.
