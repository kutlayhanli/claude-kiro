"""TC-25 to TC-30 and TC-105: the Gemini model mapping in real runs (spec antigravity-compatibility, requirements 5.1 to 5.8).

Every test starts the real `ck` against the stand-in `agy`, with a real git project (`mini_spec`), the real installed
plugin (`ck antigravity install`), real Node and the real workflow scripts. Model names are asserted on the `agent()`
calls the hosted workflow made, as the stand-in records them (`records.jsonl`, kind `agent_call`), never on configuration
output. The mapping is set in the `antigravity` section of the global config (`$CK_CONFIG_HOME/config.json`) or of
`specs/ck.json`.

The stand-in keeps its own record of `agent()` calls only for `/run-workflow` probes. A hosted launch-block run executes
in the stand-in's process with the test runtime of `tests/agy_runtime.py`, which records nothing on disk. So each test
puts a small `sitecustomize.py` first on the stand-in's `PYTHONPATH`. It runs only in the stand-in process (it checks
`argv[0]`), wraps `HostRuntime.agent` so every call is appended to `records.jsonl`, and, when the scenario names
`ck_call_json`, answers the thin `ck` calls of a hosted `spec-create` with that JSON (the scripted agents otherwise return
an empty object, so the arbiter would never run). It changes no product code and no harness file.

Project modules are not imported here, so this file collects before the code exists.
"""

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

import agy_helpers as H
from unattended_helpers import commit_all

TESTS_DIR = Path(__file__).resolve().parent

SITECUSTOMIZE = '''\
import os, sys
if os.path.basename(sys.argv[0] or "") == "fake_agy.py":
    try:
        import json
        from pathlib import Path
        sys.path.insert(0, %(tests)r)
        import agy_runtime as R

        _state = Path(os.environ.get("FAKE_AGY_STATE") or ".")
        _agent = R.HostRuntime.agent

        async def agent(self, prompt, schema=None, role=None, type_name=None, workspace=None, model=None):
            row = {"kind": "agent_call", "n": len(self.run.calls) + 1, "role": role, "type_name": type_name, "model": model,
                   "workspace": str(workspace) if workspace is not None else None, "prompt": prompt}
            with open(_state / "records.jsonl", "a") as fh:
                fh.write(json.dumps(row) + "\\n")
            return await _agent(self, prompt, schema, role, type_name, workspace, model)

        R.HostRuntime.agent = agent
        _call = R.ScriptedAgents.__call__

        async def call(self, c):
            try:
                sc = json.loads((_state / "scenario.json").read_text())
            except Exception:
                sc = {}
            props = (c.schema or {}).get("properties") or {}
            if "exitCode" in props and sc.get("ck_call_json") is not None:
                return {"exitCode": 0, "json": sc["ck_call_json"]}
            return await _call(self, c)

        R.ScriptedAgents.__call__ = call
    except Exception as exc:                                   # the tests then see no recorded calls and say so
        sys.stderr.write("t63 sitecustomize failed: %%r\\n" %% (exc,))

if os.environ.get("CK_TEST_NET_LOG"):                           # keep the network guard of the `no_network` fixture working
    try:
        _guard = os.path.join(%(tests)r, "netguard", "sitecustomize.py")
        exec(compile(open(_guard).read(), _guard, "exec"), {"__name__": "netguard_sitecustomize"})
    except Exception as exc:
        sys.stderr.write("t63 netguard chain failed: %%r\\n" %% (exc,))
'''

# ---------------------------------------------------------------------------- the documented defaults (design.md)

EFFORT_LABEL = {"low": "Low", "medium": "Medium", "high": "High", "xhigh": "XHigh"}


def label(family, effort):
    return "%s (%s)" % (family, EFFORT_LABEL[effort])


HELIUM_HIGH = label("Gemini Helium", "high")
HELIUM_LOW = label("Gemini Helium", "low")
NEON_HIGH = label("Gemini Neon", "high")
NEON_XHIGH = label("Gemini Neon", "xhigh")

DEFAULT_BY_TYPE = {                       # agent type of the call -> display name it must get with no mapping set
    "ck-implementer": HELIUM_HIGH,
    "ck-test-writer": HELIUM_HIGH,
    "ck-reviewer": NEON_HIGH,
    "ck-fixer": NEON_HIGH,
    "ck-auditor": NEON_XHIGH,
    "ck-arbiter": NEON_XHIGH,
    "ck-resolver": NEON_XHIGH,
    "ck-runner": HELIUM_LOW,
}

OFFERED = H.offered_rows()
GEMINI_LABELS = {display for _slug, display in OFFERED if display.startswith("Gemini ")}
FOREIGN_LABELS = {display for _slug, display in OFFERED if not display.startswith("Gemini ")}
READ_FAILURE = re.compile(r"could not be read|cannot be read|could not read|unable to read", re.I)


# ---------------------------------------------------------------------------- the project and the stand-in


def _instrument(env, tmp_path):
    site = tmp_path / "t63-site"
    site.mkdir(parents=True, exist_ok=True)
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE % {"tests": str(TESTS_DIR)})
    env.env["PYTHONPATH"] = os.pathsep.join([str(site), env.env.get("PYTHONPATH", "")]).rstrip(os.pathsep)


def _setup(tmp_path, tasks=2, scenario=None):
    env = H.agy_env(tmp_path, scenario)
    _instrument(env, tmp_path)
    ms = H.mini_spec(tmp_path, tasks)
    return env, ms


def _install(env, ms):
    done = env.ck(*H.CMD_INSTALL, cwd=ms.root, timeout=240)
    assert done.returncode == 0, "ck antigravity install failed (exit %d):\n%s%s" % (done.returncode, done.stdout, done.stderr)


def _out(done):
    return (done.stdout or "") + (done.stderr or "")


def _print_calls(env):
    return [r for r in env.invocations() if "-p" in (r.get("argv") or [])]


def _calls(env):
    return env.agent_calls()


def _is_task(call, n):
    """The call is for task n: by the workspace when the host passed one, else by the prompt (as the harness does)."""
    ws = (call.get("workspace") or "").rstrip("/")
    if ws:
        m = re.search(r"task-(\d+)$", ws)
        if m:
            return int(m.group(1)) == n
    return re.search(r"(?<![\w-])Task %d\b" % n, call.get("prompt") or "") is not None


def _with_test_track(ms):
    """Make Task 1 a test-track task that verifies Task 2, so a whole run has a ck-test-writer call."""
    path = ms.root / "specs" / ms.spec / "tasks.md"
    text = path.read_text()
    head, rest = text.split("### Task 1:", 1)
    block, tail = rest.split("---", 1)
    block = block.replace("**Track:** impl", "**Track:** test").replace("**Dependencies:**", "**Verifies:** Task 2\n**Dependencies:**")
    path.write_text(head + "### Task 1:" + block + "---" + tail)
    commit_all(ms.root, "test track")


def _describe(env, done=None):
    rows = ["%s %s %s %s" % (c["n"], c.get("role"), c.get("type_name"), c.get("model")) for c in _calls(env)]
    text = "recorded agent() calls (n role type model):\n  " + "\n  ".join(rows or ["none"])
    if done is not None:
        text += "\nexit %d\nstdout:\n%s\nstderr:\n%s" % (done.returncode, (done.stdout or "")[-3000:], (done.stderr or "")[-3000:])
    return text


def _merge_json(path, key, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        data = {}
    if value is None:
        data.pop(key, None)
    else:
        data[key] = value
    path.write_text(json.dumps(data, indent=2))


def set_global(env, mapping):
    """Set (or with None remove) the `antigravity` section of the global config."""
    _merge_json(Path(env.env["CK_CONFIG_HOME"]) / "config.json", "antigravity", mapping)


def set_project(ms, mapping):
    """Set (or with None remove) the `antigravity` section of the project's `specs/ck.json`, and commit it."""
    _merge_json(ms.root / "specs" / "ck.json", "antigravity", mapping)
    commit_all(ms.root, "mapping")


def _ck_run(env, ms, *extra, command=None):
    argv = ["run", ms.spec, "--harness", "antigravity"]
    if command:
        argv += ["--command", command]
    return env.ck(*argv, *extra, cwd=ms.root, timeout=420)


def _direct(env, ms, command="/spec-implement mini all", slug="gemini-helium-low"):
    """The documented direct command (design.md, Unattended runs), without the extra variables of `ck run`."""
    return env.agy("-p", command, H.FLAGS["skip_permissions"], H.FLAGS["sandbox"], "--no-server", H.FLAGS["model"], slug,
                   cwd=ms.root, env={"CK_RUN_HEADLESS": "1"}, timeout=420)


def _models_by_type(env):
    seen = {}
    for c in _calls(env):
        seen.setdefault(c.get("type_name"), []).append(c.get("model"))
    return seen


def _check_defaults(env, done, skip=()):
    """Every recorded call of a role agent got the documented default of its agent type."""
    wrong = [(c["n"], c.get("type_name"), c.get("model"), DEFAULT_BY_TYPE[c["type_name"]]) for c in _calls(env)
             if c.get("type_name") in DEFAULT_BY_TYPE and c["type_name"] not in skip and c.get("model") != DEFAULT_BY_TYPE[c["type_name"]]]
    assert not wrong, "calls with the wrong model (n, type, got, wanted): %r\n%s" % (wrong, _describe(env, done))


# ---------------------------------------------------------------------------- TC-25


def test_tc25_default_models_per_role_in_a_whole_spec_run(tmp_path):
    """TC-25: no mapping set; implementer Helium (High), reviewer Neon (High), resolver Neon (XHigh), as received by agent()."""
    env, ms = _setup(tmp_path, 3, {"agent_scripts": {"*": "conflict"}})     # tasks that conflict get the resolver
    _with_test_track(ms)                                                    # Task 1 is a test task: the test writer runs
    _install(env, ms)
    done = _ck_run(env, ms)
    seen = _models_by_type(env)
    # No scripted path reaches ck-fixer here: it starts only when a landing turns the gate red, and the stand-in's agents
    # always commit passing work. Its default (Neon High) is covered by _check_defaults whenever a fixer call is recorded.
    for needed in ("ck-implementer", "ck-test-writer", "ck-reviewer", "ck-resolver"):
        assert seen.get(needed), "no recorded call of %s\n%s" % (needed, _describe(env, done))
    _check_defaults(env, done)
    assert set(seen["ck-implementer"]) == {HELIUM_HIGH} and set(seen["ck-reviewer"]) == {NEON_HIGH}, _describe(env, done)
    assert set(seen["ck-resolver"]) == {NEON_XHIGH}, _describe(env, done)
    assert set(seen["ck-test-writer"]) == {HELIUM_HIGH}, _describe(env, done)
    assert done.returncode == 0, _describe(env, done)


def test_tc25_hosted_spec_create_arbiter_and_runner_calls_get_their_models(tmp_path):
    """TC-25: in a hosted spec-create the arbiter calls get Neon (XHigh), the runner calls Helium (Low), the writers Neon (XHigh)."""
    env, ms = _setup(tmp_path, 2, {"ck_call_json": {"plan": "present", "planLayer": "present", "principles": [],
                                                    "implementationStarted": False}})
    (ms.root / "specs" / ms.spec / "PLAN.md").write_text("# Plan: Mini\n\n## Decisions\n\n- Each module has `value()`.\n")
    commit_all(ms.root, "plan")
    _install(env, ms)
    done = _ck_run(env, ms, command="create")
    seen = _models_by_type(env)
    assert seen.get("ck-arbiter"), "the hosted spec-create made no arbiter call\n%s" % _describe(env, done)
    assert seen.get("ck-runner"), "the hosted spec-create made no runner call\n%s" % _describe(env, done)
    assert set(seen["ck-arbiter"]) == {NEON_XHIGH}, _describe(env, done)
    assert set(seen["ck-runner"]) == {HELIUM_LOW}, _describe(env, done)
    writers = [c for c in _calls(env) if c.get("type_name") in (None, "self") and c.get("role") in (None, "planning")]
    assert writers, "no spec-writing call without a role agent\n%s" % _describe(env, done)
    assert {c.get("model") for c in writers} == {NEON_XHIGH}, _describe(env, done)


# ---------------------------------------------------------------------------- TC-26


REVIEWER_OVERRIDE = {"roles": {"reviewer": {"model": "Gemini Carbon", "effort": "medium"}}}
CARBON_MEDIUM = label("Gemini Carbon", "medium")


def _override_applied(env, done):
    seen = _models_by_type(env)
    assert seen.get("ck-reviewer"), "no recorded reviewer call\n%s" % _describe(env, done)
    assert set(seen["ck-reviewer"]) == {CARBON_MEDIUM}, _describe(env, done)
    assert seen.get("ck-implementer"), "no recorded implementer call\n%s" % _describe(env, done)
    _check_defaults(env, done, skip=("ck-reviewer",))                  # every other role is unchanged


def test_tc26_reviewer_override_in_an_interactive_start(tmp_path):
    """TC-26: a reviewer model and effort in the global config reach the reviewer's calls of an interactive start."""
    env, ms = _setup(tmp_path, 2)
    _install(env, ms)
    set_global(env, REVIEWER_OVERRIDE)
    done = env.agy("-p", "/spec-implement mini 1", cwd=ms.root, timeout=420)         # no CK_RUN_HEADLESS: interactive rules
    _override_applied(env, done)


@pytest.mark.parametrize("where", ["global", "project"])
def test_tc26_reviewer_override_through_ck_run(tmp_path, where):
    """TC-26: the same override through `ck run`, set in the global config or in specs/ck.json; other roles unchanged."""
    env, ms = _setup(tmp_path, 2)
    _install(env, ms)
    if where == "global":
        set_global(env, REVIEWER_OVERRIDE)
    else:
        set_project(ms, REVIEWER_OVERRIDE)
    done = _ck_run(env, ms)
    _override_applied(env, done)
    assert done.returncode == 0, _describe(env, done)


# ---------------------------------------------------------------------------- TC-27


@pytest.mark.parametrize("model, effort, value", [
    ("Claude Sonnet 4.5 (Thinking)", "high", "Claude Sonnet 4.5"),
    ("Claude Opus 4.5", "high", "Claude Opus 4.5"),
    ("GPT-OSS 120B", "medium", "GPT-OSS"),
    ("Gemini Carbon", "xhigh", "xhigh"),                  # Carbon offers low, medium and high only
    ("Gemini Neon", "ultra", "ultra"),
], ids=["claude-thinking", "claude", "gpt", "effort-not-offered", "effort-unknown"])
def test_tc27_a_foreign_model_or_an_unoffered_effort_is_refused(tmp_path, model, effort, value):
    """TC-27: `ck run` exits non-zero, names the role and the value, and makes no -p call."""
    env, ms = _setup(tmp_path, 2)
    _install(env, ms)
    set_project(ms, {"roles": {"reviewer": {"model": model, "effort": effort}}})
    done = _ck_run(env, ms)
    text = _out(done)
    assert done.returncode != 0, "the run was not refused:\n%s" % text
    assert "reviewer" in text.lower(), "the refusal does not name the role:\n%s" % text
    assert value.lower() in text.lower(), "the refusal does not name %r:\n%s" % (value, text)
    assert _print_calls(env) == [], "agy -p was called after a refusal: %r" % _print_calls(env)
    assert env.agent_calls() == [], _describe(env, done)


# ---------------------------------------------------------------------------- TC-28


def test_tc28_an_account_without_neon_is_refused_with_the_offered_gemini_models(tmp_path):
    """TC-28: no Neon on the account; `ck run` names reviewer and Gemini Neon, lists exactly the offered Gemini models."""
    env, ms = _setup(tmp_path, 2)
    _install(env, ms)
    rows = [row for row in OFFERED if "Neon" not in row[1]]
    env.set(models=rows)
    done = _ck_run(env, ms)
    text = _out(done)
    assert done.returncode != 0, "the run was not refused:\n%s" % text
    assert "reviewer" in text.lower() and "Gemini Neon" in text, "the refusal must name reviewer and Gemini Neon:\n%s" % text
    families = {d.split(" (")[0] for _s, d in rows if d.startswith("Gemini ")}
    missing = sorted(f for f in families if f not in text)
    assert not missing, "offered Gemini models missing from the refusal: %s\n%s" % (missing, text)
    labels = sorted(d for _s, d in rows if d.startswith("Gemini "))
    missing = [d for d in labels if d not in text and d.split(" (")[0] not in text]
    assert not missing, "offered Gemini rows missing from the refusal: %s\n%s" % (missing, text)
    assert "Claude" not in text and "GPT" not in text, "the refusal lists a model that is not Gemini:\n%s" % text
    assert _print_calls(env) == [], "agy -p was called after a refusal: %r" % _print_calls(env)


# ---------------------------------------------------------------------------- TC-29


def test_tc29_escalation_uses_only_gemini_models_and_at_least_one_other(tmp_path):
    """TC-29: a task that fails until it escalates; every later attempt is a Gemini model, and one differs from the first."""
    env, ms = _setup(tmp_path, 2, {"agent_scripts": {"1": {"name": "fail_first", "times": 3}}})
    _install(env, ms)
    done = env.ck("agents", "set", "implementer.escalate", "opus,fable", "--project", cwd=ms.root)
    assert done.returncode == 0, _out(done)
    commit_all(ms.root, "escalation")
    done = _ck_run(env, ms)
    attempts = [c for c in _calls(env) if _is_task(c, 1) and c.get("type_name") in ("ck-implementer", "ck-test-writer")]
    assert len(attempts) >= 3, "task 1 was attempted %d times, expected an escalation\n%s" % (len(attempts), _describe(env, done))
    models = [c.get("model") for c in attempts]
    assert all(m in GEMINI_LABELS for m in models), "an attempt used a model that is not an offered Gemini model: %r" % (models,)
    assert any(m != models[0] for m in models[1:]), "no attempt after the first used another model: %r" % (models,)
    assert not [c for c in _calls(env) if c.get("model") in FOREIGN_LABELS], _describe(env, done)


# ---------------------------------------------------------------------------- TC-30


def _hash_dir(path, pattern):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(path.glob(pattern))} if path.is_dir() else {}


def _normal(text):
    text = re.sub(r"\d{8}T\d{6}Z?", "<time>", text)
    return re.sub(r"\d{4}-\d{2}-\d{2}[T_ ]\d{2}[:\-]\d{2}[:\-]\d{2}(\.\d+)?Z?", "<time>", text)


def _claude_side(env, ms):
    """What the Claude Code harness shows and writes: `ck agents --json`, `ck run --dry-run --json`, the vendored agent files."""
    sync = env.ck("agents", "sync", cwd=ms.root)
    assert sync.returncode == 0, _out(sync)
    agents = env.ck("agents", "--json", cwd=ms.root)
    assert agents.returncode == 0, _out(agents)
    dry = env.ck("run", ms.spec, "--dry-run", "--json", cwd=ms.root)
    assert dry.returncode == 0, _out(dry)
    return {"agents": agents.stdout, "dry-run": _normal(dry.stdout),
            "agent files": _hash_dir(ms.root / ".claude" / "agents", "*.md")}


def test_tc30_the_claude_side_stays_identical_while_the_mapping_is_set_changed_and_removed(tmp_path):
    """TC-30: `ck agents --json`, `ck run --dry-run --json` and the vendored agent files do not change with the mapping."""
    env, ms = _setup(tmp_path, 2)
    (ms.root / ".claude").mkdir()
    done = env.ck("vendor", cwd=ms.root)
    assert done.returncode == 0, _out(done)
    commit_all(ms.root, "vendor")
    _install(env, ms)                                    # the Antigravity side is really there
    baseline = _claude_side(env, ms)
    assert baseline["agent files"], "no vendored agent files to compare"
    stages = [
        ("set (global)", lambda: set_global(env, {"roles": {"reviewer": {"model": "Gemini Carbon", "effort": "medium"}},
                                                   "aliases": {"opus": "Gemini Carbon"}, "max_agents": 3})),
        ("changed (global and project)", lambda: (set_global(env, {"roles": {"implementer": {"model": "Gemini Carbon", "effort": "high"}}}),
                                                  set_project(ms, {"roles": {"reviewer": {"model": "Gemini Hydrogen", "effort": "low"}},
                                                                   "aliases": {"sonnet": "Gemini Neon"}}))),
        ("removed", lambda: (set_global(env, None), set_project(ms, None))),
    ]
    for name, change in stages:
        change()
        now = _claude_side(env, ms)
        for key in baseline:
            assert now[key] == baseline[key], "%s changed when the mapping was %s" % (key, name)


# ---------------------------------------------------------------------------- TC-105


NODE_SPY = '#!/bin/sh\necho "node $*" >> "%(log)s"\nexec "%(real)s" "$@"\n'
AGY_FIRST_MODELS_FAIL = '''#!/bin/sh
state="%(state)s"
if [ "$1" = "models" ]; then
  n=$(cat "$state/models.count" 2>/dev/null || echo 0)
  n=$((n + 1))
  echo "$n" > "$state/models.count"
  if [ "$n" -le "%(fails)d" ]; then
    echo "cannot list models (first call)" >&2
    exit 1
  fi
fi
exec "%(python)s" "%(fake)s" "$@"
'''


def _spy_on_node(env):
    real = shutil.which("node", path=env.env["PATH"])
    assert real, "node is needed for this test"
    log = env.state / "node-calls.log"
    link = env.bin / "node"
    if link.exists() or link.is_symlink():
        link.unlink()
    link.write_text(NODE_SPY % {"log": log, "real": real})
    link.chmod(link.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return log


def _runner_starts(log):
    """Lines of the Node spy that start a script (the runner), not a version probe."""
    if not log.exists():
        return []
    return [l for l in log.read_text().splitlines() if not re.search(r"\s(--version|-v|-e|--eval|-p)\b", l)]


def _result_text(ms):
    runs = ms.root / ".ck" / "antigravity" / "runs"
    return "\n".join(p.read_text() for p in sorted(runs.glob("*.result.json"))) if runs.is_dir() else ""


def test_tc105_ck_run_refuses_when_the_model_list_cannot_be_read(tmp_path):
    """TC-105: `agy models` fails; `ck run` refuses, says the list could not be read, makes no -p call."""
    env, ms = _setup(tmp_path, 2)
    _install(env, ms)
    env.set(models_fail=True)
    done = _ck_run(env, ms)
    text = _out(done)
    assert done.returncode != 0, "the run was not refused:\n%s" % text
    assert READ_FAILURE.search(text), "the refusal does not say that the list could not be read:\n%s" % text
    assert _print_calls(env) == [], "agy -p was called after a refusal: %r" % _print_calls(env)


def test_tc105_the_direct_command_ends_failed_before_node_or_an_agent_starts(tmp_path):
    """TC-105: the documented direct command with an unreadable list ends as failed with the same statement; no Node, no agent."""
    env, ms = _setup(tmp_path, 2)
    _install(env, ms)
    node_log = _spy_on_node(env)
    env.set(models_fail=True)
    done = _direct(env, ms)
    text = _out(done) + _result_text(ms)
    assert done.returncode != 0, "the direct run did not end as failed:\n%s" % text
    assert READ_FAILURE.search(text), "the run does not say that the list could not be read:\n%s" % text
    assert "agy models" in text, "the run does not say how to check the list:\n%s" % text
    assert _runner_starts(node_log) == [], "Node started a script: %r" % _runner_starts(node_log)
    assert env.agent_calls() == [], "an agent started:\n%s" % _describe(env, done)


def test_tc105_a_list_that_only_prepare_could_not_read_does_not_stop_the_run(tmp_path):
    """TC-105: the first `agy models` call (the one inside prepare) fails, the host's own call works, and the run goes on."""
    env, ms = _setup(tmp_path, 2)
    _install(env, ms)
    (env.state / "models.count").unlink(missing_ok=True)
    wrapper = env.agy_bin
    wrapper.write_text(AGY_FIRST_MODELS_FAIL % {"state": env.state, "fails": 1, "python": sys.executable, "fake": H.FAKE_AGY})
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    done = _direct(env, ms)
    text = _out(done)
    assert (env.state / "models.count").exists(), "nothing asked `agy models`"
    assert not READ_FAILURE.search(text), "the run stopped on a list that only prepare could not read:\n%s" % text
    assert _calls(env), "no agent started after prepare's failed call\n%s" % _describe(env, done)
    assert done.returncode == 0, _describe(env, done)
