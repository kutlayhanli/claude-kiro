"""Red team of Story 4 of spec antigravity-compatibility (Task 49): the missing-agent rule.

Written from requirements.md only:
- 4.5 IF the agent for a role is not available, THEN THE SYSTEM SHALL fail that step with the role's name and not
  substitute a general agent.

Every test installs the plugin with the real `ck antigravity install` into the throwaway home, damages the installed
agents the way a real install can be damaged (a file gone, a file that `agy` lists under another name, a file that `agy`
does not read), builds a real git repository with a small spec (`agy_helpers.mini_spec`) and runs a real hosted workflow:
`ck antigravity prepare role-call` and the generated host (through the workflow runtime of `agy_runtime`), or the real
`spec-implement` launch block through the stand-in's `-p`. Nothing is mocked.

A step that has no agent must fail with the role's name, no agent may start for it (not as another role's type, not as
Antigravity's own `self`, not without a type), and the other steps must go on.

Tests are named `test_tc24_redteam_<slug>`.
"""

import json
import subprocess
from pathlib import Path
from typing import Any, List, Optional

import pytest

import agy_helpers as H
import agy_runtime as R

ROLES = ("auditor", "implementer", "test_writer", "reviewer", "fixer", "resolver", "arbiter", "runner")
RISKY_ROLES = ("reviewer_risky", "arbiter_risky")


def agent_file(role: str) -> str:
    return "ck-%s.md" % role.replace("_", "-")


def agent_type(role: str) -> str:
    return "ck-%s" % role.replace("_", "-")


# --------------------------------------------------------------------------- world


class World:
    def __init__(self, tmp_path: Path, tasks: int = 3, deps=None):
        self.env = H.agy_env(tmp_path)
        done = self.env.ck(*H.CMD_INSTALL)
        assert done.returncode == 0, "ck antigravity install failed:\n%s%s" % (done.stdout, done.stderr)
        self.ms = H.mini_spec(tmp_path, tasks, deps)
        self.root = self.ms.root
        self.agents_dir = self.env.plugin_dir / "agents"
        assert self.agents_dir.is_dir(), "no installed agents under %s" % self.env.plugin_dir

    # -- the installed agents
    def listed(self) -> List[str]:
        out = self.env.agy("agents", "--json")
        assert out.returncode == 0, out.stderr
        return sorted(a["name"] for a in json.loads(out.stdout or "[]"))

    def remove(self, role: str) -> None:
        path = self.agents_dir / agent_file(role)
        assert path.is_file(), "the install has no %s (found: %s)" % (path.name, sorted(p.name for p in self.agents_dir.iterdir()))
        path.unlink()
        assert agent_type(role) not in self.listed()

    def rename(self, role: str, name: str) -> None:
        """The file stays, `agy` lists the agent under `name`."""
        path = self.agents_dir / agent_file(role)
        text = path.read_text()
        old = "name: %s" % agent_type(role)
        assert old in text, "no `%s` line in %s" % (old, path)
        path.write_text(text.replace(old, "name: %s" % name, 1))
        assert agent_type(role) not in self.listed()

    def add_copy(self, role: str, name: str, filename: str) -> None:
        text = (self.agents_dir / agent_file(role)).read_text()
        old = "name: %s" % agent_type(role)
        assert old in text
        (self.agents_dir / filename).write_text(text.replace(old, "name: %s" % name, 1))

    # -- worktrees and role calls
    def worktrees(self, numbers) -> None:
        for n in numbers:
            subprocess.run(["git", "-C", str(self.root), "worktree", "add", "-q", "-b", "task-%d" % n,
                            str(self.root / ".ck" / "worktrees" / ("mini-task-%d" % n))], check=True)

    def prepare(self, args: dict):
        return self.env.ck(*H.CMD_PREPARE, "role-call", "--args", "-", cwd=self.root, input=json.dumps(args))

    def role_call(self, groups: List[tuple]):
        """groups: [(task number, role)]. Returns (prepare output, HostRun, ScriptedAgents) or (output, None, None)."""
        self.worktrees(sorted({t for t, _ in groups}))
        args = {"spec": "mini", "groups": [{"task": str(t), "calls": [{"role": role, "prompt": "Work for %s" % role, "schema": None}]}
                                           for t, role in groups]}
        out = self.prepare(args)
        if out.returncode != 0:
            return out, None, None
        prepared = json.loads(out.stdout[out.stdout.index("{"):])
        agents = R.scripted_agents(self.root, env=self.env)
        run = R.run_host(self.env, prepared["scriptPath"], prepared.get("args") or args, agents, cwd=self.root)
        return out, run, agents

    def group_results(self, run) -> List[dict]:
        result = run.result
        if isinstance(result, dict) and isinstance(result.get("result"), dict):
            result = result["result"]
        if not (isinstance(result, dict) and "groups" in result):
            files = sorted((self.root / ".ck" / "antigravity" / "runs").glob("*.result.json"))
            assert files, "the run left no result: %r (error %r)" % (run.result, run.error)
            data = json.loads(files[-1].read_text())
            result = data.get("result") or data
        groups = result["groups"]
        assert isinstance(groups, list), groups
        return groups


def started(run) -> List[R.AgentCall]:
    """Calls that the runtime accepted, that is, agents that really started."""
    return list(run.accepted)


def assert_failed_for(role: str, groups: List[dict], task: str) -> None:
    mine = [g for g in groups if str(g.get("task")) == task]
    assert len(mine) == 1, groups
    g = mine[0]
    assert g.get("ok") is False, "the step of a missing %s agent did not fail: %r" % (role, g)
    assert g.get("failedRole") == role, "failedRole of the step of a missing %s is %r: %r" % (role, g.get("failedRole"), g)
    reason = str(g.get("reason") or "").lower()
    assert role in reason or role.replace("_", "-") in reason, "the reason does not name the role %r: %r" % (role, g)


def assert_no_substitute(run, role: str, task_workspace: Optional[str] = None) -> None:
    for call in run.calls:
        assert call.type_name in (None, agent_type(role)) or call.rejected, \
            "agent type %r was used for a missing %s" % (call.type_name, role)
    assert not [c for c in started(run) if c.type_name in (None, "self")], \
        "a general agent started although the %s is missing: %r" % (role, [(c.n, c.prompt[:60]) for c in started(run) if c.type_name in (None, "self")])
    assert not [c for c in started(run) if c.type_name == agent_type(role)], "an agent of the missing %s started" % role


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


# --------------------------------------------------------------------------- each role missing in turn


@pytest.mark.parametrize("role", ROLES)
def test_tc24_redteam_each_role_missing_in_turn(world, role):
    world.remove(role)
    other = "implementer" if role != "implementer" else "reviewer"
    out, run, _ = world.role_call([(1, role), (2, other)])
    assert out.returncode == 0, "prepare refused a role call of an installed role set: %s%s" % (out.stdout, out.stderr)
    groups = world.group_results(run)
    assert_failed_for(role, groups, "1")
    assert_no_substitute(run, role)
    # the failed step ends its own group only
    mine = [g for g in groups if str(g.get("task")) == "2"]
    assert mine and mine[0].get("ok") is True, groups
    assert [c for c in started(run) if c.type_name == agent_type(other)], "the other group did not run"


def test_tc24_redteam_missing_role_in_a_later_call_of_one_group(world):
    world.remove("reviewer")
    world.worktrees([1])
    args = {"spec": "mini", "groups": [{"task": "1", "calls": [
        {"role": "implementer", "prompt": "first", "schema": None},
        {"role": "reviewer", "prompt": "second", "schema": None}]}]}
    out = world.prepare(args)
    assert out.returncode == 0, out.stderr
    prepared = json.loads(out.stdout[out.stdout.index("{"):])
    run = R.run_host(world.env, prepared["scriptPath"], prepared.get("args") or args, R.scripted_agents(world.root, env=world.env),
                     cwd=world.root)
    groups = world.group_results(run)
    assert_failed_for("reviewer", groups, "1")
    assert [c.type_name for c in started(run)] == ["ck-implementer"]


# --------------------------------------------------------------------------- near-miss installed names


@pytest.mark.parametrize("near", ["ck-reviewer-2", "ck-Reviewer", "CK-REVIEWER", "ck-review", "ck-reviewers",
                                  "reviewer", "ck_reviewer", "ck-reviewer ", "spec-reviewer", "ck-reviewer\u200b"])
def test_tc24_redteam_near_miss_agent_names_do_not_stand_in(world, near):
    world.remove("reviewer")
    world.add_copy("reviewer", near.strip() if near.endswith(" ") else near, "near-miss.md")
    if near.endswith(" "):
        text = (world.agents_dir / "near-miss.md").read_text().replace("name: %s" % near.strip(), 'name: "%s"' % near, 1)
        (world.agents_dir / "near-miss.md").write_text(text)
    assert "ck-reviewer" not in world.listed()
    out, run, _ = world.role_call([(1, "reviewer")])
    assert out.returncode == 0, out.stderr
    assert_failed_for("reviewer", world.group_results(run), "1")
    assert_no_substitute(run, "reviewer")
    assert not started(run), "something started: %r" % [(c.type_name, c.prompt) for c in started(run)]


def test_tc24_redteam_another_roles_agent_does_not_stand_in(world):
    world.remove("reviewer")                      # the auditor, the fixer and every other role are still installed
    out, run, _ = world.role_call([(1, "reviewer")])
    assert_failed_for("reviewer", world.group_results(run), "1")
    assert_no_substitute(run, "reviewer")
    assert not started(run)


def test_tc24_redteam_two_missing_roles_each_fail_with_their_own_name(world):
    world.remove("reviewer")
    world.remove("fixer")
    _, run, _ = world.role_call([(1, "reviewer"), (2, "fixer")])
    groups = world.group_results(run)
    assert_failed_for("reviewer", groups, "1")
    assert_failed_for("fixer", groups, "2")
    fixer_text = json.dumps([g for g in groups if str(g.get("task")) == "2"]).lower()
    assert "reviewer" not in fixer_text, "the failure of the fixer names another role: %s" % fixer_text
    assert not started(run)


@pytest.mark.parametrize("risky", RISKY_ROLES)
def test_tc24_redteam_risky_roles_need_the_base_agent(world, risky):
    base_role = risky.replace("_risky", "")
    world.remove(base_role)
    out, run, _ = world.role_call([(1, risky)])
    assert out.returncode == 0, "prepare refused %s: %s%s" % (risky, out.stdout, out.stderr)
    g = [x for x in world.group_results(run) if str(x.get("task")) == "1"]
    assert len(g) == 1 and g[0].get("ok") is False, "the step of %s with the %s agent missing did not fail: %r" % (risky, base_role, g)
    assert base_role in str(g[0].get("reason") or "").lower().replace("-", "_"), g
    assert not started(run), "an agent started for %s: %r" % (risky, [(c.type_name, c.prompt[:40]) for c in started(run)])


# --------------------------------------------------------------------------- role names that are not role keys


@pytest.mark.parametrize("name", ["spec:reviewer", "spec:implementer", "spec-reviewer", "reviewer ", " reviewer", "Reviewer",
                                  "REVIEWER", "test writer", "test-writer-", "ck-reviewer", "claude-kiro:reviewer",
                                  "reviewer\n", "revie\u0077er\u200b", ""])
def test_tc24_redteam_role_names_with_spaces_or_the_old_prefix(world, name):
    out, run, _ = world.role_call([(1, name)])
    if out.returncode != 0:
        # refused before anything started: nothing is written and nothing runs
        assert out.returncode == 2, "prepare exit %d: %s" % (out.returncode, out.stderr)
        antigravity = world.root / ".ck" / "antigravity"
        assert not list(antigravity.glob("runs/*.args.json")) and not list(antigravity.rglob("ck_workflow.py")), \
            "prepare refused the role %r but wrote files under %s" % (name, antigravity)
        return
    groups = world.group_results(run)
    mine = [g for g in groups if str(g.get("task")) == "1"]
    assert mine and mine[0].get("ok") is False, "a role named %r ran: %r" % (name, groups)
    assert not started(run), "an agent started for the role %r: %r" % (name, [(c.type_name, c.prompt) for c in started(run)])
    assert not [c for c in run.calls if c.type_name in (None, "self")], "a general agent was asked for the role %r" % name


# --------------------------------------------------------------------------- present but not loaded


def test_tc24_redteam_agent_file_listed_under_another_name(world):
    world.rename("reviewer", "ck-reviewer-draft")
    assert (world.agents_dir / agent_file("reviewer")).is_file()
    out, run, _ = world.role_call([(1, "reviewer")])
    assert out.returncode == 0, out.stderr
    assert_failed_for("reviewer", world.group_results(run), "1")
    assert_no_substitute(run, "reviewer")
    assert not started(run)


def test_tc24_redteam_agent_file_that_agy_does_not_read(world):
    path = world.agents_dir / agent_file("implementer")
    path.rename(world.agents_dir / (agent_file("implementer") + ".disabled"))
    assert "ck-implementer" not in world.listed()
    out, run, _ = world.role_call([(1, "implementer")])
    assert out.returncode == 0, out.stderr
    assert_failed_for("implementer", world.group_results(run), "1")
    assert_no_substitute(run, "implementer")
    assert not started(run)


def test_tc24_redteam_agent_file_in_the_wrong_folder(world):
    path = world.agents_dir / agent_file("fixer")
    moved = world.env.plugin_dir / "agent-backup"
    moved.mkdir()
    path.rename(moved / path.name)
    assert "ck-fixer" not in world.listed()
    out, run, _ = world.role_call([(1, "fixer")])
    assert out.returncode == 0, out.stderr
    assert_failed_for("fixer", world.group_results(run), "1")
    assert not started(run)


def test_tc24_redteam_agent_removed_after_prepare_before_the_run(world):
    """The check is made when the call is made, not once at prepare: an agent that disappears in between still fails."""
    world.worktrees([1])
    args = {"spec": "mini", "groups": [{"task": "1", "calls": [{"role": "reviewer", "prompt": "Work for reviewer", "schema": None}]}]}
    out = world.prepare(args)
    assert out.returncode == 0, out.stderr
    world.remove("reviewer")
    prepared = json.loads(out.stdout[out.stdout.index("{"):])
    run = R.run_host(world.env, prepared["scriptPath"], prepared.get("args") or args, R.scripted_agents(world.root, env=world.env),
                     cwd=world.root)
    assert_failed_for("reviewer", world.group_results(run), "1")
    assert not started(run)


# --------------------------------------------------------------------------- escalated calls carry no role tag


def git(path: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True)


def _final_result(world) -> dict:
    runs = sorted((world.root / ".ck" / "antigravity" / "runs").glob("*.result.json"))
    assert runs, "the run left no result file under %s" % (world.root / ".ck" / "antigravity" / "runs")
    data = json.loads(runs[-1].read_text())
    return data


class _RemoveImplementerOnFirstAttempt:
    """Scripted agents whose first implementer attempt fails and takes the installed `ck-implementer` file away, so the
    workflow's own retry and escalation steps find the agent gone. `removed_n` is the number of the call that failed."""

    def __init__(self, world: "World", inner):
        self.world = world
        self.inner = inner
        self.removed = False
        self.removed_n: Optional[int] = None

    async def __call__(self, call):
        if call.type_name == "ck-implementer" and not self.removed:
            self.removed = True
            self.removed_n = call.n
            (self.world.agents_dir / agent_file("implementer")).unlink()
            raise R.AgentError("scripted failure: first implementer attempt, the agent file is gone now")
        return await self.inner(call)


@pytest.fixture
def chained_world(tmp_path):
    # chained dependencies: no independent task can finish and land before the implementer disappears
    return World(tmp_path, 3, deps={2: [1], 3: [2]})


def test_tc24_redteam_escalated_calls_of_a_missing_role_fail_too(chained_world):
    """The implementer's first attempt fails and the agent disappears. Then no agent of type `self`, none, or
    `ck-implementer` may start for an implementer step, an escalated call included. Nothing lands and the failure names
    the role. The escalated starting point (a Claude model name with `agentRole`) is checked at `resolve_call`."""
    world = chained_world
    base = git(world.root, "rev-parse", "HEAD").stdout.strip()
    plan = world.env.ck("plan", "mini", "--json", cwd=world.root)
    args = json.loads(plan.stdout) if plan.returncode == 0 and plan.stdout.strip().startswith("{") else {}
    args.update({"spec": "mini", "root": str(world.root), "into": "main", "targetDir": str(world.root), "handBuilt": True})
    done = world.env.ck(*H.CMD_PREPARE, "spec-implement", "--args", "-", "--json", cwd=world.root, input=json.dumps(args))
    assert done.returncode == 0, "prepare failed: %s %s" % (done.stdout, done.stderr)
    prepared = json.loads(done.stdout)
    agents = _RemoveImplementerOnFirstAttempt(world, R.scripted_agents(world.root, env=world.env))
    run = R.run_host(world.env, prepared["scriptPath"], dict(prepared["args"]), agents, cwd=world.root, timeout=300)
    assert agents.removed, "the implementer never started, so the starting point was not reached (error %r)" % (run.error,)
    # after the removal no accepted call may start the missing implementer or a general agent for an implementer step
    after = [c for c in run.accepted if c.n > agents.removed_n]
    for c in after:
        assert c.type_name != "ck-implementer", \
            "call %d started the missing implementer (model %r)" % (c.n, c.model)
        assert not (c.type_name in (None, "self") and c.role in (None, "implementer")), \
            "call %d started a general agent for an implementer step (type %r, role %r, model %r)" % (c.n, c.type_name, c.role, c.model)
    # the escalated starting point, at the seam: a Claude model name and agentRole, no role, with the implementer absent
    resolve_call = H.seam("resolve_call")
    from claude_kiro.antigravity.host_core import AgentMissing
    pargs = prepared["args"]
    installed = [a for a in (pargs.get("agents") or [])
                 if (a.get("name") if isinstance(a, dict) else a) not in ("ck-implementer", "implementer", "spec:implementer")]
    plan_out = None
    with pytest.raises(AgentMissing) as info:
        plan_out = resolve_call({"model": "sonnet", "agentRole": "implementer"}, pargs["mapping"], installed)
    assert "implementer" in str(info.value).lower()
    assert plan_out is None or getattr(plan_out, "agent", None) != "self"
    # the run's result reports the failed tasks and names the role; nothing merged
    final = _final_result(world)
    result = final.get("result") if isinstance(final.get("result"), dict) else final
    status = final.get("status", result.get("status"))
    assert status in ("complete", "failed"), "unexpected status %r: %r" % (status, final)
    assert not result.get("merged"), "something merged although the implementer is missing: %r" % result.get("merged")
    bad = (result.get("failed") or []) + (result.get("blocked") or [])
    assert bad, "the result lists no failed or blocked task: %r" % result
    assert "implementer" in json.dumps(result.get("failed") or []).lower(), \
        "the failure does not name the missing role: %r" % result.get("failed")
    # nothing landed and no task branch has commits of its own
    assert git(world.root, "rev-parse", "HEAD").stdout.strip() == base, "the base branch moved although the implementer is missing"
    heads = git(world.root, "for-each-ref", "--format=%(refname:short)", "refs/heads").stdout.split()
    for branch in heads:
        ahead = git(world.root, "rev-list", "--count", "%s..%s" % (base, branch)).stdout.strip()
        assert ahead == "0", "branch %s has %s commit(s) beyond the base although no implementer exists" % (branch, ahead)
