# Plan: Antigravity Compatibility

**Status:** Discussing
**Updated:** 2026-12-19
**Evolves:** none

## Problem
Run claude-kiro in Antigravity's CLI (`agy`), for the maintainer's own use, with the same spec files, `ck` gates and guards.

It worked when `agy` loads all skills and role agents, a ck denial blocks a real edit, and a realistic small spec lands with a green gate on Gemini.

## Scope
**In:**
- Interactive spec commands in `agy` (plan, create, review, implement, explore, spawn-worktree)
- Role agents
- ck hooks: guard, Done check, Stop check
- `spec-create` and `spec-implement` as Antigravity Python workflows
- Unattended whole-spec runs

**Out:**
- Antigravity IDE and desktop app
- Public release and Marketplace publishing
- Claude and GPT models inside Antigravity

## Constraints
- `agy` 1.6.1 is the tested version, and it updates itself.
- Quota: a 2-task spec used about 1% of the weekly and 3% of the five-hour Gemini limit on Google AI Pro (EXPLORE.md Q5).
- The Claude Code and OpenCode paths keep working and keep their JS workflows.
- Google's terms allow running the unmodified harness headless, but not as a raw model proxy.

## Principles
Project defaults (`specs/PRINCIPLES.md`) apply unless overridden here.
- **guarantees-first:** when goals conflict, the same guarantees as in Claude Code win over shipping sooner.
- **agent-latitude:** model mapping, file layout and timeouts may change without asking; guard and sandbox rules never.

## Decisions

### D1: Who is it for?
**Choice:** the maintainer's own use.
**Why:** stated by the user.
**Rejected:** public release like the OpenCode port - not needed now
**Decided by:** user

### D2: Interactive only, or unattended runs too?
**Choice:** both.
**Why:** the real `spec-implement.js` finished a 2-task spec on Gemini with a green gate (EXPLORE.md Q5).
**Rejected:** interactive only - loses the parallel runs
**Decided by:** user

### D3: What runs the workflows?
**Choice:** rewrite them as Antigravity Python workflows (`/run-workflow`).
**Why:** chosen by the user. Offered trade-off: progress can show inside Antigravity, at the price of a second version to maintain.
**Rejected:** the shared JS runner with one `agy -p` process per agent - recommended by Claude and shown working in Q3 and Q5, not chosen
**Decided by:** user
**Note:** not tested yet. Q3 and Q5 used the JS runner, so they do not support this choice.

### D4: Which models?
**Choice:** Gemini only, configurable per role.
**Why:** stated by the user.
**Rejected:** Claude models inside Antigravity
**Decided by:** user

### D5: What may leave the sandbox?
**Choice:** Antigravity's `auto` mode decides.
**Why:** chosen by the user; fewer blocked commands.
**Rejected:** an allowlist of git and ck commands enforced by our hook - recommended by Claude, not chosen
**Decided by:** user
**Note:** weaker than `ck run` in Claude Code; see Open Questions.

## Delegated to Spec
- Model mapping per role, file layout and timeouts (the user agreed these need no further question).

## Risks
- Two workflow versions (5,001 lines of JS today) drift apart -> open
- Five-hour quota runs out mid-run -> open
- An `agy` update breaks the port -> open

## Open Questions
- [ ] D5 against **guarantees-first** and **fail-closed:** does trusting `auto` mode stand as an exception, and why?
- [ ] Does the ck guard deny when it errors or times out? (Asked together with D5, so not answered on its own.)
- [ ] Can a saved Python workflow run headless without a manual approval, call `ck`, and run for hours?
- [ ] Can a Python workflow set effort per agent? The documented `agent()` has no effort argument.
- [ ] Can a Python workflow pick a specific Gemini model? The docs show tiers such as `flash` and `pro`.
- [ ] How do the Python and JS workflows stay in step?
- [ ] Packaging: does ck generate the Antigravity plugin from `plugin/`? (Proposed, not yet accepted.)
- [ ] How are unattended runs launched?
- [ ] What breaks without each In item?

## Research Notes
### Codebase
- `plugin/workflows/spec-implement.js` (3,679 lines), `plugin/workflows/spec-create.js` (1,322 lines) - what D3 rewrites
- `opencode/src/` (5,188 lines with its sync script) - the existing second-harness port
- `src/claude_kiro/harnesses.py` - registry for bench and doctor harnesses
- `src/claude_kiro/hooks/pre_tool_guard.py` - the guard; expects Claude Code tool names and fields
- `src/claude_kiro/cli/run.py` - unattended runs, built around `claude -p`

### Experiments
See [EXPLORE.md](EXPLORE.md) and `explore/`.

### Sources
- [Dynamic Workflows](https://antigravity.google/docs/dynamic-workflows) - Python `agent()`, `parallel()`, `phase()`; each script needs approval unless already allowed
- [Hooks](https://antigravity.google/docs/hooks) - native hooks fail open on errors and timeouts
- [Permissions](https://antigravity.google/docs/permissions) - sandbox and `auto` rules
- [Terms](https://antigravity.google/terms) - headless use from another harness is permitted
