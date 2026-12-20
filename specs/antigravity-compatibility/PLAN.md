# Plan: Antigravity Compatibility

**Status:** Decided
**Updated:** 2026-12-20
**Evolves:** none

## Problem
Run claude-kiro in Antigravity's CLI (`agy`), for the maintainer's own use, with the same spec files, `ck` gates and guards.

It worked when `agy` loads all skills and role agents, a ck denial blocks a real edit, and a realistic small spec lands with a green gate on Gemini.

## Scope
**In:**
- Interactive spec commands in `agy` (plan, create, review, implement, explore, spawn-worktree)
  *Without it:* specs have to be planned and created in Claude Code.
- Role agents
  *Without it:* reviewers run as general agents that can edit files.
- ck hooks: guard, Done check, Stop check
  *Without it:* agents can weaken tests unnoticed until landing.
- `spec-create` and `spec-implement`, hosted in an Antigravity Python workflow
  *Without it:* tasks are run one by one by hand.
- Unattended whole-spec runs
  *Without it:* someone has to stay to approve actions.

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
- **Overrides guarantees-first for the sandbox:** Antigravity's `auto` mode decides what leaves the sandbox (D5). **Reason:** fewer blocked commands matter more to the user here than a strict sandbox.
- **Overrides fail-closed for unattended runs:** all permissions are skipped, apart from ck's guard and the always-denied list (D7). **Reason:** a run that stalls on a permission costs the user more than the extra risk on their own machine.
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
**Choice:** Antigravity Python workflows (`/run-workflow`), built as a small Python host that runs the existing JS scripts unchanged.
**Why:** chosen by the user. Phases and agents show inside Antigravity, and the logic stays in one copy.
**Rejected:** full Python rewrite - every fix would be made twice; one `agy -p` process per agent - progress stays outside Antigravity
**Decided by:** user
**Note:** tested after the choice. Q6 shows Python workflows run headless once the script is approved; Q7 shows the host working with a toy JS workflow; `spec-implement.js` has not run this way. Needs Node.

### D4: Which models?
**Choice:** Gemini only, configurable per role.
**Why:** stated by the user.
**Rejected:** Claude models inside Antigravity
**Decided by:** user

### D5: What may leave the sandbox?
**Choice:** Antigravity's `auto` mode decides in interactive sessions. Unattended runs follow D7.
**Why:** a deliberate exception to guarantees-first: fewer blocked commands matter more to the user here than a strict sandbox.
**Rejected:** an allowlist of git and ck commands enforced by our hook - recommended by Claude, not chosen
**Decided by:** user
**Note:** weaker than `ck run` in Claude Code; accepted knowingly.

### D6: What happens when ck's hook itself fails?
**Choice:** in interactive sessions the action goes through; in unattended runs it is blocked.
**Why:** chosen by the user. Interactive matches the guard in Claude Code, which passes the call on an internal error; the landing gate re-checks. Unattended runs ask nobody for permission, and the always-denied list (D7) runs in the same hook, so a crash must not open it.
**Rejected:** block everywhere; let through everywhere
**Note:** per the docs, Antigravity lets the call through when a hook times out, so a hard timeout may still slip past. The hook should stop itself and answer before that.
**Decided by:** user

### D7: What approves actions in unattended runs?
**Choice:** skip all permissions (`--dangerously-skip-permissions`), with the sandbox kept on (`--sandbox`).
**Why:** chosen by the user; an unattended run that stops or silently fails on a permission costs more than the extra risk on the user's own machine. `auto` mode alone refuses to start the workflow script (Q6).
**Rejected:** a hook that approves only ck's own unchanged workflow file - recommended by Claude, not chosen; approving each run by hand - not fully unattended
**Decided by:** user
**Still denied:** ck's hook always denies `git push`, destructive git (hard reset, clean, forced worktree removal) and reading credential files. It matches command text, so it does not stop a determined workaround.
**Note:** ck's guard denials hold under the flag. The flag alone turns the sandbox off; `--sandbox` keeps it on (Q8).

### D8: How do skills, agents and hooks get into Antigravity?
**Choice:** ck generates an Antigravity plugin from `plugin/` and installs it.
**Why:** `agy plugin import` yields no agents, drops 2 of 6 skills and leaves the guard silently off (Q1).
**Rejected:** a separate hand-kept copy - drifts
**Decided by:** user

### D9: How are unattended runs started?
**Choice:** both `ck run` with a harness option, and `agy` directly with the implement command.
**Why:** stated by the user. `ck run` keeps logs, spec checks and notifications; a direct `agy` run has none of these around it.
**Rejected:** a separate ck command - duplicated code
**Decided by:** user

### D10: Questions raised by the spec review (2026-12-20)
- **Headless `agy` without the unattended marker:** not covered. The protections are promised for `ck run` and the documented direct command; the README warns about the rest. **Decided by:** user
- **Commit messages that name a credential file:** literal text is allowed; a message that runs a command is still checked. **Decided by:** user
- **Quota stop in the middle of a merge:** never lose uncommitted work; leave that merge open, name the checkout and say what to do. **Decided by:** user
- **Nine OpenCode tests that were already outdated:** repair them first; editing their outdated assertions is approved. **Decided by:** user
- **End-of-turn reminder in task worktrees:** as in Claude Code, a task whose gate never ran is not named there. **Decided by:** earlier discussion (guarantees-first: "the same guarantees as in Claude Code")

## Delegated to Spec
- Model mapping per role, file layout and timeouts (the user agreed these need no further question). Starting map: Gemini Hydrogen for implementer and test writer, Carbon for reviewer, Neon for arbiter and fixer. Only Hydrogen has been tried.

## Order of Work
1. Before anything is built on top: a workflow run of several hours, and git commits and network access from sandboxed unattended runs without stalling. If either fails, stop and return to this plan.
2. The rest is ordered by the spec. It ends with a realistic small spec that forces a retry and a merge conflict.

## Risks
- Long runs fail: the longest workflow tried took under two minutes -> first task; stop if it fails
- The sandbox stalls unattended runs, because git writes in worktrees need to leave it -> first task, with the check above
- Unattended agents act without approval on the user's machine -> accepted by the user (D7); ck's guard, the always-denied list and the sandbox remain
- The five-hour quota runs out mid-run -> concurrency cap, and a clean stop and resume
- `agy` updates itself and breaks the port -> record the tested version; doctor warns on others
- `agy` reports SUCCESS with an empty answer when a permission is refused (Q6) -> treat an empty result as a failure
- A direct `agy` run has no ck checks or logs around it -> accepted (D9)

## Open Questions
None.

## Research Notes
### Codebase
- `plugin/workflows/spec-implement.js` (3,679 lines), `plugin/workflows/spec-create.js` (1,322 lines) - what the host runs
- `opencode/src/runner.mjs` - the runner the host starts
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
