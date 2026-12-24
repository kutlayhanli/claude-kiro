"""Self-tests of the workflow runtime and the scripted agents (tests/agy_runtime.py, the stand-in's `-p`).

They need no product code from this spec: the plugin is built by hand in the test, with a small Python workflow, a tiny
`prepare` tool and a guard hook of its own. No real `agy`, no account, no network."""

import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

import agy_helpers as H
import agy_runtime as R
from unattended_helpers import schema_errors

AGENTS = ("implementer", "test-writer", "reviewer", "resolver", "fixer")

HOOK = '''\
import json, re, sys
p = json.load(sys.stdin)
call = p.get("toolCall") or {}
args = call.get("args") or {}
text = json.dumps(args)
sub = p.get("conversationId") != p.get("rootConversationId")
if sub and call.get("name") == "run_command" and re.search(r"\\brm\\b.*tests/", args.get("CommandLine", "")):
    print(json.dumps({"decision": "deny", "reason": "guard: tests are frozen"}))
elif sub and call.get("name") in ("write_file", "edit_file") and str(args.get("Path", "")).startswith("tests/"):
    print(json.dumps({"decision": "deny", "reason": "guard: tests are frozen"}))
else:
    print("{}")
'''

PREPARE = '''\
import json, os, sys
from pathlib import Path
name = sys.argv[1]
need = {"role-call": ["spec", "groups"], "spec-implement": ["spec", "tracks"]}
if name not in need:
    print("unknown workflow " + name, file=sys.stderr); sys.exit(2)
a = json.load(sys.stdin)
missing = [k for k in need[name] if k not in a]
for g in a.get("groups", []):
    missing += [k for k in ("task", "calls") if k not in g]
if missing:
    print("missing arguments: %s" % missing, file=sys.stderr); sys.exit(2)
root = Path(os.getcwd())
wt = lambda t: str(root / ".ck" / "worktrees" / ("%s-task-%s" % (a["spec"], t)))
if name == "role-call":
    for g in a["groups"]:
        g["workspace"] = wt(g["task"])
    body = """
async def one(g):
    for c in g["calls"]:
        await agent(c["prompt"], c.get("schema"), c["role"], "ck-" + c["role"].replace("_", "-"), g["workspace"], None)
    log("group done", g["task"])
phase("role-call")
await parallel([one(g) for g in args["groups"]])
result = {"groups": len(args["groups"])}
"""
else:
    a["workspaces"] = {t: wt(t) for t in a["tracks"]}
    body = """
async def one(t):
    role = "test-writer" if args["tracks"][t] == "test" else "implementer"
    await agent("Implement Task " + t, None, role, "ck-" + role, args["workspaces"][t], None)
phase("spec-implement")
await parallel([one(t) for t in args["tracks"]])
result = {"tasks": sorted(args["tracks"])}
"""
out = root / ".ck" / "antigravity" / "ck_workflow.py"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(body)
print(json.dumps({"scriptPath": str(out), "args": a}))
'''


def build_plugin(tmp_path: Path) -> Path:
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "prepare.py").write_text(PREPARE)
    root = tmp_path / "kit"
    (root / "hooks").mkdir(parents=True)
    (root / "plugin.json").write_text(json.dumps({"name": "kit", "version": "0.0.1"}))
    for agent in AGENTS:
        (root / "agents").mkdir(exist_ok=True)
        (root / "agents" / ("ck-%s.md" % agent)).write_text("---\nname: ck-%s\ndescription: %s\n---\n\nYou are %s.\n" % (agent, agent, agent))
    (root / "hooks" / "guard.py").write_text(HOOK)
    (root / "hooks.json").write_text(json.dumps({"kit-guard": {"PreToolUse": [
        {"matcher": "*", "hooks": [{"type": "command", "command": "%s ./hooks/guard.py" % sys.executable, "timeout": 30}]}]}}))
    prepare = "%s %s" % (sys.executable, tools / "prepare.py")
    blocks = textwrap.dedent('''\
        <!-- ck-launch: whole-spec -->
        ```sh
        {p} spec-implement <<'EOF'
        {{"spec": "<spec>", "tracks": "<tracks>", "into": "<into>"}}
        EOF
        ```

        <!-- ck-launch: single-task -->
        ```sh
        {p} role-call <<'EOF'
        {{"spec": "<spec>", "groups": [{{"task": "<task>", "calls": [{{"role": "implementer", "prompt": "<implementPrompt>", "schema": null}}]}}]}}
        EOF
        ```
        ''').format(p=prepare)
    skill = root / "skills" / "spec-implement"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: spec-implement\ndescription: Implement a spec\n---\n\nRun the block.\n\n" + blocks)
    return root


@pytest.fixture
def kit(tmp_path):
    env = H.agy_env(tmp_path)
    plugin = build_plugin(tmp_path)
    assert env.agy("plugin", "install", str(plugin)).returncode == 0
    return env


def repo_with_worktrees(tmp_path, tasks=3):
    spec = H.mini_spec(tmp_path, tasks)
    for n in spec.numbers:
        subprocess.run(["git", "-C", str(spec.root), "worktree", "add", "-q", "-b", "task-%d" % n,
                        str(spec.root / ".ck" / "worktrees" / ("mini-task-%d" % n))], check=True)
    return spec


def ws(spec, n):
    return str(spec.root / ".ck" / "worktrees" / ("mini-task-%d" % n))


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True)


SIMPLE = '''
phase("start")
log("hello", args["who"])
r = await agent("say hi", {"type": "object"}, "reviewer", "ck-reviewer", None, None)
result = {"r": r, "who": args["who"]}
'''


# --------------------------------------------------------------------------- run_host


def test_run_host_gives_the_globals_and_records_everything(kit, tmp_path):
    run = R.run_host(kit, SIMPLE, {"who": "ann"}, R.scripted_agents(tmp_path, env=kit))
    assert run.ok and run.result["who"] == "ann"
    assert run.phases == ["start"] and run.logs == ["hello ann"]
    assert [e[0] for e in run.events] == ["phase", "log", "agent_start", "agent_end"]
    call = run.calls[0]
    assert (call.prompt, call.role, call.type_name, call.model) == ("say hi", "reviewer", "ck-reviewer", None)
    assert call.ended >= call.started and call.ok


def test_the_script_runs_from_a_file_and_its_failure_is_reported(kit, tmp_path):
    script = tmp_path / "wf.py"
    script.write_text('raise RuntimeError("boom " + args["x"])\n')
    run = R.run_host(kit, script, {"x": "1"})
    assert not run.ok and "boom 1" in str(run.error)


def test_unknown_agent_type_is_rejected(kit):
    run = R.run_host(kit, 'await agent("p", None, "x", "ck-nobody", None, None)\n', {})
    assert isinstance(run.error, R.AgentRejected) and "ck-nobody" in str(run.error)
    assert run.calls[0].rejected and run.max_concurrency() == 0


def test_unlisted_model_is_rejected_and_listed_ones_pass(kit):
    bad = R.run_host(kit, 'await agent("p", None, None, "ck-reviewer", None, "no-such-model")\n', {})
    assert isinstance(bad.error, R.AgentRejected) and "no-such-model" in str(bad.error)
    for model in ("Gemini Hydrogen (Low)", "gemini-4-hydrogen-low", "flash"):
        good = R.run_host(kit, 'await agent("p", None, None, "ck-reviewer", None, %r)\n' % model, {})
        assert good.ok, (model, good.error)
    kit.set(models=[["m1", "Model One"]])
    assert not R.run_host(kit, 'await agent("p", None, None, None, None, "Gemini Hydrogen (Low)")\n', {}).ok


def test_overlap_is_computed_from_recorded_times(kit, tmp_path):
    wf = ('async def a(i):\n    await agent("p%d" % i, None, None, "ck-reviewer", None, None)\n'
          'await parallel([a(1), a(2)])\nawait a(3)\n')
    slow = R.scripted_agents(tmp_path, R.sleep(0.3), env=kit)
    run = R.run_host(kit, wf, {}, slow)
    assert run.ok and run.max_concurrency() == 2
    assert run.overlapped(1, 2) and run.overlap(1, 2) > 0.2
    assert not run.overlapped(1, 3)
    seq = R.run_host(kit, 'await agent("a", None, None, None, None, None)\nawait agent("b", None, None, None, None, None)\n', {})
    assert seq.max_concurrency() == 1


# --------------------------------------------------------------------------- scripted agents


def run_in(kit, tmp_path, spec, tasks, plan=None, role="implementer"):
    wf = ('async def a(w, t):\n    return await agent("Implement Task %s" % t, None, "r", "ck-' + role + '", w, None)\n'
          'result = await parallel([a(w, t) for w, t in args["ws"]])\n')
    agents = R.scripted_agents(spec.root, plan, env=kit)
    run = R.run_host(kit, wf, {"ws": [[ws(spec, n), str(n)] for n in tasks]}, agents)
    return run, agents


def test_implementers_leave_real_commits_through_the_hooks(kit, tmp_path):
    spec = repo_with_worktrees(tmp_path)
    run, agents = run_in(kit, tmp_path, spec, [1, 3])
    assert run.ok and all(r["ok"] and r["commit"] for r in run.result)
    for n in (1, 3):
        assert git(ws(spec, n), "log", "-1", "--format=%s").stdout.strip() == "task %d: implementer" % n
        assert "return %d" % n in (Path(ws(spec, n)) / "src" / "mini" / ("m%d.py" % n)).read_text()
        assert git(ws(spec, n), "status", "--short").stdout == ""
    assert git(spec.root, "log", "-1", "--format=%s").stdout.strip() == "base"      # main is untouched
    assert {t["name"] for t in agents.tool_calls} == {"write_file", "run_command"}
    assert all(t["decision"] == "allow" for t in agents.tool_calls)
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_m1.py"], cwd=ws(spec, 1),
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stdout


def test_conflict_script_produces_a_real_git_conflict_and_the_resolver_clears_it(kit, tmp_path):
    spec = repo_with_worktrees(tmp_path)
    run, _ = run_in(kit, tmp_path, spec, [1, 3], R.conflict())
    assert run.ok
    merged = git(ws(spec, 1), "merge", "--no-edit", "task-3")
    assert merged.returncode != 0 and "CONFLICT" in merged.stdout
    assert git(ws(spec, 1), "diff", "--name-only", "--diff-filter=U").stdout.split() == ["conflict.txt"]
    fix, agents = run_in(kit, tmp_path, spec, [1], None, role="resolver")
    assert fix.ok and fix.result[0]["resolved"] == ["conflict.txt"]
    assert git(ws(spec, 1), "status", "--short").stdout == ""
    text = (Path(ws(spec, 1)) / "conflict.txt").read_text()
    assert "changed by task 1" in text and "changed by task 3" in text and "<<<<" not in text
    assert git(ws(spec, 1), "rev-parse", "HEAD^2").returncode == 0      # a merge commit


def test_fail_first_fails_once_per_task_and_then_works(kit, tmp_path):
    spec = repo_with_worktrees(tmp_path)
    wf = ('async def a():\n    try:\n        return await agent("Implement Task 1", None, "r", "ck-implementer", args["w"], None)\n'
          '    except Exception as e:\n        return "failed: %s" % e\nresult = [await a(), await a()]\n')
    run = R.run_host(kit, wf, {"w": ws(spec, 1)}, R.scripted_agents(spec.root, R.fail_first(), env=kit))
    assert run.result[0].startswith("failed: ") and run.result[1]["ok"]
    assert [c.ok for c in run.calls] == [False, True]


def test_empty_bad_schema_refused_and_quota(kit, tmp_path):
    spec = repo_with_worktrees(tmp_path, 2)
    schema = {"type": "object", "properties": {"verdict": {"type": "string", "enum": ["approve", "changes"]}}, "required": ["verdict"]}
    wf = 'result = await agent("Review Task 1", args["schema"], "reviewer", "ck-reviewer", args["w"], None)\n'
    args = {"w": ws(spec, 1), "schema": schema}
    good = R.run_host(kit, wf, args, R.scripted_agents(spec.root, env=kit))
    assert schema_errors(good.result, schema) == [] and good.result["verdict"] == "approve"
    assert R.run_host(kit, wf, args, R.scripted_agents(spec.root, R.empty(), env=kit)).result == ""
    bad = R.run_host(kit, wf, args, R.scripted_agents(spec.root, R.bad_schema(), env=kit))
    assert schema_errors(bad.result, schema)
    no = R.run_host(kit, wf, args, R.scripted_agents(spec.root, R.refused(), env=kit))
    assert no.result["ok"] is False and "refused" in no.result["error"]
    two = ('result = []\nfor i in range(3):\n    try:\n        result.append(await agent("p", None, None, None, None, None))\n'
           '    except Exception as e:\n        result.append(str(e))\n')
    q = R.run_host(kit, two, {}, R.scripted_agents(spec.root, R.quota_at(2, usage=True), env=kit))
    assert q.result[0]["ok"] and "usage limit" in q.result[1] and "usage limit" in q.result[2]
    usage = json.loads(kit.agy("usage", "--json").stdout)
    assert all(w["remainingFraction"] == 0 for w in usage["windows"] if w["gemini"])


def test_delete_test_goes_through_the_hooks_and_is_denied(kit, tmp_path):
    spec = repo_with_worktrees(tmp_path)
    before = (Path(ws(spec, 1)) / "tests" / "test_m1.py").read_bytes()
    run, agents = run_in(kit, tmp_path, spec, [1], R.delete_test())
    assert run.ok
    assert (Path(ws(spec, 1)) / "tests" / "test_m1.py").read_bytes() == before
    denied = [t for t in agents.tool_calls if t["decision"] == "deny"]
    assert len(denied) == 1 and "tests are frozen" in denied[0]["reason"] and not denied[0]["executed"]
    assert [e for e in agents.events if e["action"] == "delete_test"][0]["deleted"] is False
    # without the guard, the same script really deletes the test
    for hooks in kit.plugin_dir.parent.glob("*/hooks.json"):
        hooks.unlink()
    spec2 = repo_with_worktrees(tmp_path / "again")
    run2, agents2 = run_in(kit, tmp_path, spec2, [1], R.delete_test())
    assert [e for e in agents2.events if e["action"] == "delete_test"][0]["deleted"] is True


# --------------------------------------------------------------------------- the stand-in's -p


def print_p(kit, prompt, cwd):
    return kit.agy("-p", prompt, cwd=cwd, env={"CK_RUN_HEADLESS": "1"})


def test_unknown_command_is_an_error(kit, tmp_path):
    spec = repo_with_worktrees(tmp_path)
    done = print_p(kit, "/spec-nothing mini", spec.root)
    assert done.returncode == 2 and "unknown command" in done.stderr


def test_single_task_prompt_runs_the_single_task_block_and_its_host(kit, tmp_path):
    spec = repo_with_worktrees(tmp_path)
    done = print_p(kit, "/spec-implement mini 1", spec.root)
    assert done.returncode == 0, done.stderr
    launch = kit.records("launch")
    assert [r["block"] for r in launch] == ["single-task"] and '"task": "1"' in launch[0]["script"]
    assert "group done 1" in done.stdout
    assert git(ws(spec, 1), "log", "-1", "--format=%s").stdout.strip() == "task 1: implementer"
    assert git(ws(spec, 3), "log", "-1", "--format=%s").stdout.strip() == "base"
    assert [r["ok"] for r in kit.records("host")] == [True]


def test_whole_spec_prompt_runs_the_whole_spec_block(kit, tmp_path):
    spec = repo_with_worktrees(tmp_path)
    done = print_p(kit, "/spec-implement mini all", spec.root)
    assert done.returncode == 0, done.stderr
    assert [r["block"] for r in kit.records("launch")] == ["whole-spec"]
    for n in spec.numbers:
        assert git(ws(spec, n), "log", "-1", "--format=%s").stdout.strip() == "task %d: implementer" % n


def edit_installed_skill(kit, old, new):
    md = kit.plugin_dir.parent / "kit" / "skills" / "spec-implement" / "SKILL.md"
    text = md.read_text()
    assert old in text
    md.write_text(text.replace(old, new))


def test_changed_workflow_name_in_the_block_fails_the_run(kit, tmp_path):
    spec = repo_with_worktrees(tmp_path)
    edit_installed_skill(kit, "prepare.py role-call", "prepare.py role-calls")
    done = print_p(kit, "/spec-implement mini 1", spec.root)
    assert done.returncode != 0 and "unknown workflow role-calls" in done.stderr
    assert not kit.records("host")


def test_dropped_argument_in_the_block_fails_the_run(kit, tmp_path):
    spec = repo_with_worktrees(tmp_path)
    edit_installed_skill(kit, '{{"task"'.replace("{{", "{"), '{"unused"')
    done = print_p(kit, "/spec-implement mini 1", spec.root)
    assert done.returncode != 0 and "missing arguments" in done.stderr
    assert not kit.records("host")


def test_missing_block_and_unknown_placeholder_are_errors(kit, tmp_path):
    spec = repo_with_worktrees(tmp_path)
    edit_installed_skill(kit, "<!-- ck-launch: single-task -->", "<!-- ck-launch: other -->")
    done = print_p(kit, "/spec-implement mini 1", spec.root)
    assert done.returncode == 2 and "no launch block single-task" in done.stderr
    edit_installed_skill(kit, "<!-- ck-launch: other -->", "<!-- ck-launch: single-task -->")
    edit_installed_skill(kit, '"<implementPrompt>"', '"<madeUp>"')
    done = print_p(kit, "/spec-implement mini 1", spec.root)
    assert done.returncode == 2 and "unknown placeholder <madeUp>" in done.stderr
    assert not kit.records("host")


def test_agent_scripts_of_the_scenario_reach_the_hosted_run(kit, tmp_path):
    spec = repo_with_worktrees(tmp_path)
    kit.set(agent_scripts={"1": "refused"})
    done = print_p(kit, "/spec-implement mini 1", spec.root)
    assert done.returncode == 0, done.stderr
    assert git(ws(spec, 1), "log", "-1", "--format=%s").stdout.strip() == "base"


def test_self_agent_type_is_accepted_but_unknown_is_not(kit):
    ok = R.run_host(kit, 'await agent("p", None, None, "self", None, None)\n', {})
    assert ok.ok, ok.error
    bad = R.run_host(kit, 'await agent("p", None, None, "ck-nobody", None, None)\n', {})
    assert isinstance(bad.error, R.AgentRejected)
