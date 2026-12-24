"""TC-57 (P-17) and the prompt half of TC-13 (P-2): the agent cap and the hosted prompts, through the host.

P-17: for any number of agents and cap, the number of `agent()` calls running at once never exceeds the cap, the peak is
exactly min(cap, agents), all calls finish, and the results keep input order. The host is the real generated host script
(`ck antigravity prepare` writes it), run with `run_host` of `tests/agy_runtime.py` against real Node, the real
`opencode/src/runner.mjs` and a small JS workflow of this file that fans out one `agent()` call per item.

P-2, second half: no Claude Code-only token is left in any prompt that a hosted run passes to `agent()`. Prompts are
recorded from whole hosted runs of both real workflows (`spec-implement.js`, `spec-create.js`), and from a hosted run whose
prompts carry every token of the row in plain, backticked, bold and `tool(args)` form next to the plain words "agent",
"read" and "workflow", which must stay. The P-2 row is listed in Task 30, so these tests stay out of `PROPERTIES`.

Project code is reached only through `ck` and the generated host script; nothing of `claude_kiro` is imported, so this
file collects before the code exists.
"""

import asyncio
import hashlib
import json
import re
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

import agy_helpers as H
import agy_runtime as R

PROPERTIES = {
    "P-17": ["test_tc57_p17_peak_is_min_of_cap_and_agents_with_order_kept"],
}

# TC-57: 15 examples, each one a real Node process. No example database, no per-example time limit.
HOST_SETTINGS = dict(derandomize=True, max_examples=15, database=None, deadline=None,
                     suppress_health_check=list(HealthCheck))
PROMPT_SETTINGS = dict(derandomize=True, max_examples=15, database=None, deadline=None,
                       suppress_health_check=list(HealthCheck))

# --------------------------------------------------------------------------- the small JS workflows

FAN_OUT = """\
export const meta = { name: 'p17-fan-out', description: 'one agent() call per item, in input order', phases: [] }
const S = { type: 'object', properties: { i: { type: 'integer' } }, required: ['i'] }
const out = await parallel(args.items.map((item, i) => async () => {
  try {
    const value = await agent(`call ${i}`, { label: `c${i}`, schema: S })
    return { i, ok: true, value }
  } catch (error) {
    return { i, ok: false }
  }
}))
return { out }
"""

ECHO = """\
export const meta = { name: 'p2-echo', description: 'pass each text of the arguments to agent() as a prompt', phases: [] }
const out = await parallel(args.texts.map((text, i) => async () => {
  try {
    await agent(text, { label: `t${i}` })
    return { i, ok: true }
  } catch (error) {
    return { i, ok: false }
  }
}))
return { out }
"""

# --------------------------------------------------------------------------- Claude Code-only tokens (P-2 row)

TOKENS = ("${CLAUDE_PLUGIN_ROOT}", "$CLAUDE_PLUGIN_ROOT", "<plugin-root>", "$ARGUMENTS", "AskUserQuestion", "SendMessage",
          "TaskCreate", "TaskUpdate", "TodoWrite", "Workflow tool", "/spec:implement", "/spec:create", "/spec:review",
          "/spec:plan", "spec:implementer", "spec:test-writer", "spec:reviewer", "spec:fixer", "spec:auditor")
PLAIN_WORDS = ("agent", "read", "workflow")
FORMS = (
    ("plain", "{t}"),
    ("backticked", "`{t}`"),
    ("bold", "**{t}**"),
    ("call", "{t}(subject: \"x\", status: \"done\")"),
)
ROLES = ("implementer", "test-writer", "reviewer", "fixer", "auditor", "resolver", "arbiter", "runner")
PATTERNS = (
    r"\$\{CLAUDE_PLUGIN_ROOT\}", r"\$CLAUDE_PLUGIN_ROOT", r"<plugin-root>", r"\$ARGUMENTS", r"AskUserQuestion",
    r"SendMessage", r"TaskCreate", r"TaskUpdate", r"TodoWrite", r"Workflow tool", r"/spec:[a-z]",
    r"(?<![\w/])spec:(?:%s)\b" % "|".join(ROLES),
)


def leftovers(prompt):
    """The Claude Code-only tokens that are still in `prompt`."""
    return [p for p in PATTERNS if re.search(p, prompt)]


# --------------------------------------------------------------------------- real boundaries


def prepare(env, spec, workflow, workflow_args):
    """`ck antigravity prepare <workflow> --args -`: the host script path and the host arguments it prints."""
    done = env.ck(*H.CMD_PREPARE, workflow, "--args", "-", "--json", cwd=spec.root, input=json.dumps(workflow_args))
    assert done.returncode == 0, "ck antigravity prepare %s failed: %s %s" % (workflow, done.stdout, done.stderr)
    out = json.loads(done.stdout)
    return Path(out["scriptPath"]), dict(out["args"])


def setup(tmp_path, tasks=2):
    env = H.agy_env(tmp_path)
    installed = env.ck(*H.CMD_INSTALL)
    assert installed.returncode == 0, "ck antigravity install failed: %s %s" % (installed.stdout, installed.stderr)
    spec = H.mini_spec(tmp_path, tasks)
    return env, spec


def plan_args(env, spec):
    """Arguments for `spec-implement` as the launch block builds them: `ck plan --json` plus the checkout."""
    plan = env.ck("plan", spec.spec, "--json", cwd=spec.root)
    base = json.loads(plan.stdout) if plan.returncode == 0 and plan.stdout.strip().startswith("{") else {}
    base.update({"spec": spec.spec, "root": str(spec.root), "into": "main", "targetDir": str(spec.root), "handBuilt": True})
    return base


def host_args_for(host_args, js_path, workflow_args, where, *, cap=None):
    """The host arguments pointed at the JS file `js_path`, with its own arguments, result and log files."""
    where.mkdir(parents=True, exist_ok=True)
    args_file = where / "args.json"
    args_file.write_text(json.dumps(workflow_args))
    out = dict(host_args)
    out.update({"script": str(js_path), "scriptSha256": hashlib.sha256(js_path.read_bytes()).hexdigest(),
                "argsFile": str(args_file), "resultFile": str(where / "result.json"), "logFile": str(where / "run.log")})
    if cap is not None:
        out["maxAgents"] = cap
    return out


def write_js(where, name, text):
    where.mkdir(parents=True, exist_ok=True)
    path = where / name
    path.write_text(text)
    return path


def read_result(host_args):
    path = Path(host_args["resultFile"])
    assert path.is_file(), "the host wrote no result file %s" % path
    return json.loads(path.read_text())


# --------------------------------------------------------------------------- P-17


def call_index(prompt):
    m = re.fullmatch(r"call (\d+)", prompt)
    assert m, "unexpected prompt %r" % prompt
    return int(m.group(1))


@pytest.fixture
def kit(tmp_path):
    return setup(tmp_path)


def test_tc57_p17_peak_is_min_of_cap_and_agents_with_order_kept(kit, tmp_path):
    env, spec = kit
    host_script, base_args = prepare(env, spec, "spec-implement", plan_args(env, spec))
    js = write_js(tmp_path / "js", "fan-out.js", FAN_OUT)
    counter = {"n": 0}

    scenario = st.integers(0, 20).flatmap(lambda n: st.tuples(
        st.just(n), st.integers(1, 8),
        st.lists(st.integers(120, 220), min_size=n, max_size=n),          # milliseconds per agent
        st.lists(st.booleans(), min_size=n, max_size=n)))                 # does this agent fail

    @settings(**HOST_SETTINGS)
    @given(scenario)
    def check(case):
        n, cap, millis, fails = case
        counter["n"] += 1
        where = tmp_path / ("run-%d" % counter["n"])
        host_args = host_args_for(base_args, js, {"items": list(range(n))}, where, cap=cap)

        def agents(call):
            i = call_index(call.prompt)

            async def work():
                await asyncio.sleep(millis[i] / 1000.0)
                if fails[i]:
                    raise R.AgentError("scripted failure of agent %d" % i)
                return {"i": i}
            return work()

        run = R.run_host(env, host_script, host_args, agents, cwd=spec.root, timeout=90)
        assert run.ok, "the hosted run failed: %r" % (run.error,)
        accepted = run.accepted
        assert len(accepted) == n and all(c.finished for c in accepted), "every agent must finish"
        assert run.max_concurrency() == min(cap, n), "peak %d for %d agents and cap %d" % (run.max_concurrency(), n, cap)
        # first in, first out: calls start in the order the workflow made them
        started = [call_index(c.prompt) for c in sorted(accepted, key=lambda c: (c.started, c.n))]
        assert started == list(range(n))
        # results keep input order, and each one is its own agent's
        result = read_result(host_args)["result"]["out"]
        assert [r["i"] for r in result] == list(range(n))
        assert [r["ok"] for r in result] == [not f for f in fails]
        assert all(r["value"] == {"i": r["i"]} for r in result if r["ok"])

    check()


# --------------------------------------------------------------------------- P-2 (prompt half)


def test_tc13_p2_prompts_of_whole_hosted_spec_implement_run_hold_no_token(kit, tmp_path):
    env, spec = kit
    host_script, host_args = prepare(env, spec, "spec-implement", plan_args(env, spec))
    run = R.run_host(env, host_script, host_args, R.scripted_agents(spec.root, env=env), cwd=spec.root, timeout=240)
    assert run.calls, "the hosted spec-implement run made no agent() call (error: %r)" % (run.error,)
    assert any(c.type_name == "ck-implementer" for c in run.calls), "no implementer prompt was recorded"
    bad = {c.n: leftovers(c.prompt) for c in run.calls if leftovers(c.prompt)}
    assert not bad, "Claude Code-only tokens in prompts passed to agent(): %r" % bad


def test_tc13_p2_prompts_of_whole_hosted_spec_create_run_hold_no_token(kit, tmp_path):
    env, spec = kit
    spec_dir = spec.root / "specs" / "newfeature"
    spec_dir.mkdir(parents=True)
    (spec_dir / "PLAN.md").write_text("# Plan: New feature\n\nDecided: add a small greeting module.\n")
    create_args = {"mode": "create", "feature": "newfeature", "projectRoot": str(spec.root), "specDir": str(spec_dir),
                   "description": "A small greeting module.", "planPath": str(spec_dir / "PLAN.md"), "evolvesFrom": None,
                   "context": "Use `/spec:review` and `AskUserQuestion` only as the plan says.", "date": "2026-12-01"}
    host_script, host_args = prepare(env, spec, "spec-create", create_args)
    run = R.run_host(env, host_script, host_args, R.scripted_agents(spec.root, env=env), cwd=spec.root, timeout=240)
    assert run.calls, "the hosted spec-create run made no agent() call (error: %r)" % (run.error,)
    bad = {c.n: leftovers(c.prompt) for c in run.calls if leftovers(c.prompt)}
    assert not bad, "Claude Code-only tokens in prompts passed to agent(): %r" % bad


def test_tc13_p2_prompts_hold_no_token_in_any_form_and_keep_plain_words(kit, tmp_path):
    env, spec = kit
    host_script, base_args = prepare(env, spec, "spec-implement", plan_args(env, spec))
    js = write_js(tmp_path / "js", "echo.js", ECHO)
    counter = {"n": 0}

    texts = st.lists(
        st.tuples(st.sampled_from(TOKENS), st.sampled_from([f for _, f in FORMS]),
                  st.sampled_from(PLAIN_WORDS), st.sampled_from(["", " ", "\n", ": ", ", "])),
        min_size=1, max_size=4)

    @settings(**PROMPT_SETTINGS)
    @given(texts)
    def check(parts):
        counter["n"] += 1
        prompts = ["The %s must %s the %s%s%s and the %s." % (
            PLAIN_WORDS[0], PLAIN_WORDS[1], PLAIN_WORDS[2], sep, form.format(t=token), word)
            for token, form, word, sep in parts]
        where = tmp_path / ("echo-%d" % counter["n"])
        host_args = host_args_for(base_args, js, {"texts": prompts}, where, cap=len(prompts))
        run = R.run_host(env, host_script, host_args, None, cwd=spec.root, timeout=90)
        assert run.ok, "the hosted run failed: %r" % (run.error,)
        got = sorted(run.accepted, key=lambda c: c.n)
        assert len(got) == len(prompts)
        for call in got:
            assert not leftovers(call.prompt), "token left in %r: %r" % (call.prompt, leftovers(call.prompt))
        for call in got:
            # the plain words stay in every prompt, whatever was replaced around them
            for word in PLAIN_WORDS[:3]:
                assert word in call.prompt, "%r lost from %r" % (word, call.prompt)

    check()


def test_tc13_p2_prompts_with_plain_words_alone_are_passed_unchanged(kit, tmp_path):
    env, spec = kit
    host_script, base_args = prepare(env, spec, "spec-implement", plan_args(env, spec))
    js = write_js(tmp_path / "js", "echo.js", ECHO)
    prompts = ["Read the workflow and tell the agent what you read.", "agent", "read", "workflow"]
    host_args = host_args_for(base_args, js, {"texts": prompts}, tmp_path / "plain", cap=4)
    run = R.run_host(env, host_script, host_args, None, cwd=spec.root, timeout=90)
    assert run.ok, "the hosted run failed: %r" % (run.error,)
    assert sorted(c.prompt for c in run.accepted) == sorted(prompts)
