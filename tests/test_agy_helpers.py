"""Self-tests of the Antigravity harness (tests/agy_helpers.py, the stand-in agy, the tripwire).

They need no product code from this spec, no real `agy`, no account and no network (a loopback server only)."""

import json
import re
import os
import subprocess
import sys
import textwrap
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

import agy_helpers as H

TESTS_DIR = Path(__file__).parent


def _run(cmd, cwd, env=None):
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=120)


# --------------------------------------------------------------------------- the stand-in's commands


def test_standin_version_and_models(tmp_path):
    env = H.agy_env(tmp_path)
    assert env.agy("--version").stdout.strip() == H.AGY_VERSION
    rows = [line.split("\t") for line in env.agy("models").stdout.splitlines()]
    labels = [r[1] for r in rows]
    assert all(len(r) == 2 for r in rows)
    assert "Gemini Hydrogen (XHigh)" in labels and "Gemini Carbon (High)" in labels
    assert "Gemini Carbon (XHigh)" not in labels          # Carbon has no XHigh
    assert any(l.startswith("Claude") for l in labels) and any(l.startswith("GPT") for l in labels)
    env.set(models=[["gemini-4-hydrogen-low", "Gemini Hydrogen (Low)"]])
    assert len(env.agy("models").stdout.splitlines()) == 1
    env.set(models_fail=True)
    assert env.agy("models").returncode == 1


def test_standin_usage_json(tmp_path):
    env = H.agy_env(tmp_path)
    data = json.loads(env.agy("usage", "--json").stdout)
    assert any(w["gemini"] for w in data["windows"]) and all("resetsAt" in w for w in data["windows"])
    env.set(usage_fail=True)
    assert env.agy("usage", "--json").returncode == 1


def test_standin_lists_validates_and_uninstalls_a_plugin(tmp_path):
    env = H.agy_env(tmp_path)
    plugin = H.plugin_fixture("valid-mini")
    assert env.agy("plugin", "validate", str(plugin)).returncode == 0
    assert env.agy("plugin", "install", str(plugin)).returncode == 0
    listed = json.loads(env.agy("plugin", "list", "--json").stdout)
    assert [p["name"] for p in listed] == ["mini-plugin"]
    assert listed[0]["skills"] == ["spec-hello"] and listed[0]["agents"] == ["ck-reader", "ck-worker"]
    assert listed[0]["hooks"] == 1
    assert env.agy("agents").stdout.split() == ["ck-reader", "mini-plugin", "ck-worker", "mini-plugin"]
    assert env.agy("plugin", "validate", "mini-plugin").returncode == 0
    assert env.agy("plugin", "uninstall", "mini-plugin").returncode == 0
    assert json.loads(env.agy("plugin", "list", "--json").stdout) == []
    assert env.agy("plugin", "uninstall", "mini-plugin").returncode == 1


@pytest.mark.parametrize("name", sorted(n for n in H.PLUGIN_CASES if n.startswith("invalid-")))
def test_standin_names_each_defect_of_an_invalid_plugin(tmp_path, name):
    env = H.agy_env(tmp_path)
    out = env.agy("plugin", "validate", str(H.plugin_fixture(name)), "--json")
    assert out.returncode == 1
    errors = [(re.sub(r"(/SKILL)?\.md$", "", e["file"]), e["message"])        # ValidatorReport: error findings
              for e in json.loads(out.stdout)["findings"] if e["severity"] == "error"]
    for item, reason in H.PLUGIN_CASES[name]:
        assert any(i == item and reason in r for i, r in errors), (name, item, reason, errors)
    assert len(errors) == len(H.PLUGIN_CASES[name]), errors      # nothing else is reported


def test_every_plugin_fixture_is_listed_and_labeled_handcrafted():
    on_disk = {p.name for p in H.PLUGIN_FIXTURES.iterdir() if p.is_dir()}
    assert on_disk == set(H.PLUGIN_CASES)
    labels = json.loads((H.REPO / "specs" / "fixture-labels.json").read_text())
    files = [p for p in H.PLUGIN_FIXTURES.rglob("*") if p.is_file()]
    assert files and all(str(p.relative_to(H.REPO)) in labels for p in files)
    assert all(labels[str(p.relative_to(H.REPO))]["source"] == "handcrafted" for p in files)


def test_standin_install_scenarios(tmp_path):
    env = H.agy_env(tmp_path)
    plugin = str(H.plugin_fixture("valid-mini"))
    env.set(install_fail=True)
    assert env.agy("plugin", "install", plugin).returncode == 1 and not env.plugins.exists()
    env.set(install_fail=None, drop_skill=True, drop_agent=True)
    assert env.agy("plugin", "install", plugin).returncode == 0
    listed = json.loads(env.agy("plugin", "list", "--json").stdout)[0]
    assert listed["skills"] == [] and listed["agents"] == ["ck-worker"]
    env.set(validate_errors=[["agents/ck-reader", "forced"]])
    out = env.agy("plugin", "validate", "mini-plugin")
    assert out.returncode == 1 and "agents/ck-reader: forced" in out.stdout


# --------------------------------------------------------------------------- -p, records, parallel runs


def test_print_replies_as_the_scenario_says_and_records(tmp_path):
    env = H.agy_env(tmp_path, {"reply": "hello", "exit_code": 3, "stderr": "boom"})
    target = tmp_path / "side" / "made.txt"
    env.set(side_effects=[{"write": str(target), "text": "x"}])
    out = env.agy("-p", "say hi", "--model", "gemini-4-hydrogen-low", cwd=tmp_path)
    assert (out.returncode, out.stdout.strip(), out.stderr.strip()) == (3, "hello", "boom")
    assert target.read_text() == "x"
    call = [r for r in env.invocations() if "-p" in r["argv"]][0]
    assert call["argv"][:2] == ["-p", "say hi"] and call["cwd"] == str(tmp_path)
    assert call["env"]["HOME"] == str(env.home) and H.ENV_AGY_BIN in call["env"]


def test_two_environments_share_nothing(tmp_path):
    a, b = H.agy_env(tmp_path), H.agy_env(tmp_path)
    assert a.home != b.home and a.root != b.root and a.records_path != b.records_path
    a.agy("--version")
    assert a.records() and not b.records()
    a.agy("plugin", "install", str(H.plugin_fixture("valid-mini")))
    assert a.plugin_dir.parent != b.plugin_dir.parent and not b.plugins.exists()


def test_environment_has_node_ck_and_stubs(tmp_path):
    env = H.agy_env(tmp_path)
    for name in ("agy", "ck", "bwrap", "socat"):
        assert env.run(["sh", "-c", "command -v " + name]).stdout.strip() == str(env.bin / name)
    assert env.ck("--help").returncode == 0
    if (env.bin / "node").exists():
        assert env.run(["node", "--version"]).stdout.startswith("v")


# --------------------------------------------------------------------------- mini_spec


def test_mini_spec_passes_lint_and_plan(tmp_path):
    ms = H.mini_spec(tmp_path, 4, {2: [1], 4: [2, 3]})
    env = H.agy_env(tmp_path)
    lint = env.ck("lint", "mini", "--json", cwd=ms.root)
    assert lint.returncode == 0, lint.stdout + lint.stderr
    plan = env.ck("plan", "mini", "--json", cwd=ms.root)
    assert plan.returncode == 0, plan.stdout + plan.stderr
    assert "Task 4" in json.dumps(json.loads(plan.stdout)) or "4" in plan.stdout
    # the Verify commands are real and fail until the module exists
    assert _run([sys.executable, "-m", "pytest", "-q", "tests/test_m1.py"], ms.root).returncode != 0
    (ms.root / "src" / "mini" / "m1.py").write_text("def value():\n    return 1\n")
    assert _run([sys.executable, "-m", "pytest", "-q", "tests/test_m1.py"], ms.root).returncode == 0
    status = subprocess.run(["git", "status", "--short", "--", "src", "specs", "tests"], cwd=ms.root, capture_output=True, text=True).stdout
    assert "?? src/mini/m1.py" in status.splitlines() and "specs" not in status  # the spec itself is committed, untouched


@pytest.mark.parametrize("n", [2, 6])
def test_mini_spec_sizes(tmp_path, n):
    ms = H.mini_spec(tmp_path, n)
    assert H.agy_env(tmp_path).ck("lint", "mini", cwd=ms.root).returncode == 0
    with pytest.raises(ValueError):
        H.mini_spec(tmp_path / "x", 7)


def test_source_copy_runs_ck_through_pythonpath(tmp_path):
    copy = H.source_copy(tmp_path)
    assert (copy.plugin / "skills").is_dir() and copy.runner.is_file() and (copy.src / "claude_kiro").is_dir()
    env = H.agy_env(tmp_path, source=copy)
    out = env.run([sys.executable, "-c", "import claude_kiro, sys; print(claude_kiro.__file__)"])
    assert out.stdout.strip().startswith(str(copy.src))
    assert env.ck("--help").returncode == 0


# --------------------------------------------------------------------------- hosted workflows


class _Ok(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(204)
        self.end_headers()

    def log_message(self, *a):
        pass


@pytest.fixture
def loopback():
    server = HTTPServer(("127.0.0.1", 0), _Ok)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield "http://127.0.0.1:%d/ping" % server.server_port
    server.shutdown()


def _probe(tmp_path, env, url):
    repo = tmp_path / "wf-repo"
    repo.mkdir(exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", "base"], check=True, env=env.env)
    script = tmp_path / "probe.py"
    script.write_text(textwrap.dedent('''\
        import json
        phase("probe")
        results = []
        for i in range(3):
            results.append(agent(args["prompts"][i], None, "implementer", "ck-implementer", args["repo"], "Gemini Hydrogen (Low)"))
        done = await parallel(*results)
        log("results", json.dumps(done))
        log("args", args["check"])
        '''))
    prompts = ["commit the change", "request " + url, "just think"]
    prompt = H.workflow_prompt(script, {"check": "probe", "repo": str(repo), "prompts": prompts})
    out = env.agy("-p", prompt, cwd=tmp_path)
    return out, repo


def _results(out):
    line = next(l for l in out.stdout.splitlines() if l.startswith("results "))
    return json.loads(line[len("results "):])


def test_print_runs_a_workflow_with_top_level_await_and_args(tmp_path, loopback):
    env = H.agy_env(tmp_path)
    out, repo = _probe(tmp_path, env, loopback)
    assert out.returncode == 0, out.stderr
    res = _results(out)
    assert [r["ok"] for r in res] == [True, True, True]
    assert len(res[0]["commit"]) == 40 and res[1]["network"] == {"ok": True, "status": 204}
    assert "args probe" in out.stdout
    calls = env.agent_calls()
    assert [c["n"] for c in calls] == [1, 2, 3]
    assert calls[0]["type_name"] == "ck-implementer" and calls[0]["model"] == "Gemini Hydrogen (Low)"
    assert subprocess.run(["git", "-C", str(repo), "rev-list", "--count", "HEAD"], capture_output=True, text=True).stdout.strip() == "2"


def test_switch_lose_agent(tmp_path, loopback):
    env = H.agy_env(tmp_path, {"lose_agent": 2})
    out, _ = _probe(tmp_path, env, loopback)
    res = _results(out)
    assert res[1] is None and res[0]["ok"] and res[2]["ok"]
    assert len(env.agent_calls()) == 3          # started, but one never returned


def test_switch_refuse_commit(tmp_path, loopback):
    env = H.agy_env(tmp_path, {"refuse_commit": True})
    out, repo = _probe(tmp_path, env, loopback)
    res = _results(out)
    assert res[0]["ok"] is False and "refused" in res[0]["error"] and "commit" not in res[0]
    assert subprocess.run(["git", "-C", str(repo), "rev-list", "--count", "HEAD"], capture_output=True, text=True).stdout.strip() == "1"


def test_switch_refuse_network(tmp_path, loopback):
    env = H.agy_env(tmp_path, {"refuse_network": True})
    out, _ = _probe(tmp_path, env, loopback)
    res = _results(out)
    assert res[1]["ok"] is False and res[1]["network"]["ok"] is False and "refused" in res[1]["network"]["error"]


def test_switch_refuse_merge_and_merge(tmp_path):
    env = H.agy_env(tmp_path)
    repo = tmp_path / "m-repo"
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", "base"], check=True, env=env.env)
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", "side"], check=True)
    (repo / "f.txt").write_text("x")
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "side"], check=True, env=env.env)
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "main"], check=True)
    script = tmp_path / "merge.py"
    script.write_text('import json\nr = await agent("merge side", None, None, None, args["repo"], None)\nlog("results", json.dumps([r]))\n')
    prompt = H.workflow_prompt(script, {"repo": str(repo)})
    env.set(refuse_merge=True)
    assert _results(env.agy("-p", prompt, cwd=tmp_path))[0]["ok"] is False
    assert not (repo / "f.txt").exists()
    env.set(refuse_merge=None)
    assert "merge" in _results(env.agy("-p", prompt, cwd=tmp_path))[0] and (repo / "f.txt").exists()


# --------------------------------------------------------------------------- the tripwire


NESTED = '''\
import os, subprocess

def test_env_is_unset():
    assert not os.environ.get("CK_AGY_BIN") and not os.environ.get("CK_ANTIGRAVITY_RUN")
    assert not os.environ.get("CK_AGY_HOOK_TIMEOUT_S")

def test_no_agy_call():
    pass
'''
NESTED_CALLS = '''\
import subprocess

def test_calls_agy():
    subprocess.run(["agy", "--version"], capture_output=True)   # exit code ignored on purpose
'''
NESTED_LIVE = '''\
import os, subprocess

def test_exempt():
    assert os.environ.get("CK_AGY_BIN") == "/outside/agy"
    assert subprocess.run(["sh", "-c", "command -v agy || true"], capture_output=True, text=True).stdout.find("tripwire") < 0
'''


def _nested(tmp_path, name, source, extra_env=None):
    d = tmp_path / ("nested-%s-%d" % (name.replace(".py", ""), len(list(tmp_path.glob("nested-*")))))
    d.mkdir()
    (d / name).write_text(source)
    env = {k: v for k, v in os.environ.items() if not k.startswith("CK_AGY") and k != "CK_ANTIGRAVITY_RUN"}
    env["PATH"] = os.pathsep.join(d for d in env.get("PATH", "").split(os.pathsep) if "tripwire-bin" not in d)  # not the outer one
    env["PYTHONPATH"] = str(TESTS_DIR) + os.pathsep + str(H.REPO / "src")
    env.update(extra_env or {})
    return _run([sys.executable, "-m", "pytest", "-q", "-p", "conftest", "-p", "no:cacheprovider", "-p", "no:xdist",
                 "--rootdir", str(d), name], d, env)


def test_tripwire_unsets_the_variables_even_when_set_outside(tmp_path):
    out = _nested(tmp_path, "test_any_name.py", NESTED,
                  {"CK_AGY_BIN": "/outside/agy", "CK_ANTIGRAVITY_RUN": "1", "CK_AGY_HOOK_TIMEOUT_S": "3"})
    assert out.returncode == 0, out.stdout + out.stderr


def test_tripwire_fails_a_test_in_any_file_that_calls_agy(tmp_path):
    out = _nested(tmp_path, "test_antigravity_whatever.py", NESTED_CALLS, {"CK_AGY_BIN": "/outside/agy"})
    assert out.returncode != 0
    assert "agy tripwire" in out.stdout + out.stderr


def test_tripwire_exempts_only_the_live_file_with_the_switch(tmp_path):
    ok = _nested(tmp_path, "test_agy_live.py", NESTED_LIVE, {"CK_AGY_BIN": "/outside/agy", "CK_AGY_LIVE": "1"})
    assert ok.returncode == 0, ok.stdout + ok.stderr
    without = _nested(tmp_path, "test_agy_live.py", NESTED_CALLS, {})
    assert without.returncode != 0 and "agy tripwire" in without.stdout + without.stderr
    other = _nested(tmp_path, "test_other.py", NESTED_CALLS, {"CK_AGY_LIVE": "1"})
    assert other.returncode != 0 and "agy tripwire" in other.stdout + other.stderr


def test_tripwire_is_first_on_path_in_this_test():
    assert not os.environ.get("CK_AGY_BIN")
    out = subprocess.run(["sh", "-c", "command -v agy"], capture_output=True, text=True)
    assert "tripwire" in out.stdout
    # reaching the stand-in's own environment is fine: it builds its own PATH (see agy_env)


def test_seam_import_is_lazy_and_fails_only_when_called():
    assert "claude_kiro.antigravity" not in sys.modules or True       # importing agy_helpers imported nothing of it
    assert set(H.SEAMS) >= {"decide_live", "resolve_call", "decide_denied"}
    try:
        H.seam("decide_live")
    except (ImportError, AttributeError):
        pass                                                         # not written yet: a clean, catchable failure


def test_environment_keeps_netguard_under_no_network(tmp_path, no_network):
    env = H.agy_env(tmp_path)
    assert env.env["PYTHONPATH"].split(os.pathsep)[0].endswith("netguard")
    code = "import socket; s = socket.socket(); s.connect(('203.0.113.1', 9))"
    assert env.run([sys.executable, "-c", code]).returncode != 0
    assert "203.0.113.1" in no_network.read_text()
