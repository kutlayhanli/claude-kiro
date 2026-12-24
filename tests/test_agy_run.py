"""`ck run` and its harness choice (Stories 9 and 10 of antigravity-compatibility).

Task 56 adds TC-66, TC-67 and TC-74 (option refusals and the dry run with the Antigravity harness); they run the real
`ck` as a subprocess against the stand-in `agy`. This part: TC-60 (`--harness nope` is refused and names the harnesses) and TC-64 (without `--harness`, and with
`--harness claude`, `ck run --dry-run --json` equals the baseline captured at commit 8c4eee7). TC-102 and TC-103 are
the existing Python, JS and OpenCode suites, run by the Verify of Task 54.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from agy_helpers import AgyEnv, agy_env  # noqa: F401  (AgyEnv: the stand-in agy, used by later cases)

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "tests" / "fixtures" / "agy" / "run-dry-run-baseline.json"
TIME = re.compile(r"\d{8}-\d{6}")


def ck_run(cwd: Path, *args: str):
    """`ck` through the real click entry point, started in `cwd`."""
    from claude_kiro.cli.main import cli
    old = os.getcwd()
    os.chdir(cwd)
    try:
        return CliRunner().invoke(cli, list(args))
    finally:
        os.chdir(old)


def project(tmp_path: Path) -> Path:
    """The environment of the baseline: a git project with one commit and a spec named demo."""
    root = tmp_path / "proj"
    (root / "specs" / "demo").mkdir(parents=True)
    (root / "specs" / "demo" / "tasks.md").write_text(
        "# Tasks\n\n### Task 1: a\n**Status:** Not Started\n**Dependencies:** None\n")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q",
                    "--allow-empty", "-m", "init"], check=True)
    return root.resolve()


def apply_baseline_env(monkeypatch, tmp_path: Path) -> Path:
    """A clean HOME, no CK_* variable, both sandbox tools found, and the two credential-shaped variables the
    baseline recorded (CLAUDE_CODE_MESSAGING_TOKEN, SSH_AUTH_SOCK). Returns the HOME."""
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    monkeypatch.setenv("HOME", str(home))
    from claude_kiro.cli.run import credential_env_names
    for name in credential_env_names(os.environ):
        monkeypatch.delenv(name, raising=False)
    for name in [n for n in os.environ if n.startswith("CK_") and n != "CK_CONFIG_HOME"]:
        monkeypatch.delenv(name, raising=False)
    # A stand-in `claude` first on PATH: a run that is wrongly started records a call here and never reaches a real one.
    stubs = tmp_path / "stub-bin"
    stubs.mkdir(exist_ok=True)
    calls = tmp_path / "claude-calls.txt"
    stub = stubs / "claude"
    stub.write_text('#!/bin/sh\necho "$@" >> "%s"\nexit 1\n' % calls)
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(stubs) + os.pathsep + os.environ["PATH"])
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)       # the data directory is then <HOME>/.local/share
    for name in ("BASH_MAX_TIMEOUT_MS", "BASH_DEFAULT_TIMEOUT_MS"):  # the session's Bash ceiling would leak into gateEnv
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CLAUDE_CODE_MESSAGING_TOKEN", "x")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/nonexistent/agent.sock")
    real_which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: "/usr/bin/" + name if name in ("bwrap", "socat")
                        else real_which(name, *a, **k))
    return home.resolve()


@pytest.fixture
def baseline_env(tmp_path, monkeypatch):
    return apply_baseline_env(monkeypatch, tmp_path)


def normalized(text: str, root: Path, home: Path) -> str:
    return TIME.sub("<TIME>", text.replace(str(root), "<PROJECT>").replace(str(home), "<HOME>"))


def dry_run(root: Path, home: Path, args, *harness):
    """The dry-run JSON of `ck run demo <args>`, normalized like the baseline. Options go before any `--`."""
    real = [a.replace("<PROJECT>", str(root)) for a in args]
    at = real.index("--") if "--" in real else len(real)
    out = ck_run(root, "run", "demo", *real[:at], "--dry-run", "--json", *harness, *real[at:])
    assert out.exit_code == 0, out.output
    return json.loads(normalized(out.output, root, home))


def baseline_cases():
    return json.loads(BASELINE.read_text())["cases"]


def test_tc60_unknown_harness_lists_the_valid_names(tmp_path, baseline_env):
    root = project(tmp_path)
    out = ck_run(root, "run", "demo", "--harness", "nope")
    assert out.exit_code != 0, out.output
    assert "claude" in out.output and "antigravity" in out.output, out.output
    assert not (tmp_path / "claude-calls.txt").exists(), "a refused run started claude"
    assert not (root / ".claude" / "ck-runs").exists(), "a refused run started something"


@pytest.mark.parametrize("case", baseline_cases(), ids=lambda c: c["id"])
def test_tc64_without_a_harness_the_dry_run_equals_the_baseline(tmp_path, baseline_env, case):
    root = project(tmp_path)
    assert dry_run(root, baseline_env, case["args"]) == case["output"]


@pytest.mark.parametrize("case", baseline_cases(), ids=lambda c: c["id"])
def test_tc64_harness_claude_equals_the_baseline(tmp_path, baseline_env, case):
    root = project(tmp_path)
    assert dry_run(root, baseline_env, case["args"], "--harness", "claude") == case["output"]


# --------------------------------------------------------------------------------------------------------------
# Task 56: option refusals and the dry run with `--harness antigravity` (TC-66, TC-67, TC-74)
# --------------------------------------------------------------------------------------------------------------

AGY = ("--harness", "antigravity")


def agy_project(tmp_path: Path, scenario=None):
    """The stand-in `agy` environment with the plugin installed by `ck antigravity install`, and a git project with
    one commit and a spec named demo. Returns (env, project)."""
    import agy_helpers as H
    env = H.agy_env(tmp_path, scenario)
    done = env.ck(*H.CMD_INSTALL)
    assert done.returncode == 0, "install must work before `ck run` can be tested:\n%s%s" % (done.stdout, done.stderr)
    return env, project(tmp_path)


def started_agents(env) -> list:
    """Every call of the stand-in that would start an agent (`-p` / `--print`), over all recorded invocations."""
    return [c["argv"] for c in env.invocations() if "-p" in c["argv"] or "--print" in c["argv"]]


def tree_state(root: Path) -> dict:
    """Everything a run could leave behind in the project: files (not .git), refs, worktrees."""
    files = {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*"))
             if p.is_file() and ".git" not in p.relative_to(root).parts}
    git = lambda *a: subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True, check=True).stdout
    return {"files": files, "refs": git("for-each-ref"), "worktrees": git("worktree", "list", "--porcelain"),
            "head": git("rev-parse", "HEAD")}


def test_tc66_budget_is_refused_by_name(tmp_path):
    env, root = agy_project(tmp_path)
    for extra in ((), ("--dry-run",), ("--dry-run", "--json")):
        done = env.ck("run", "demo", *AGY, "--budget", "5", *extra, cwd=root)
        out = done.stdout + done.stderr
        assert done.returncode, (extra, out)
        assert "--budget" in out, (extra, out)
    assert not started_agents(env), "a refused run started agy"
    assert not (root / ".claude" / "ck-runs").exists(), "a refused run made a log"


def test_tc66_configured_budget_runs_with_a_notice_naming_the_setting(tmp_path):
    env, root = agy_project(tmp_path)
    done = env.ck("agents", "set", "run.budget_usd", "9", cwd=root)
    assert not done.returncode, done.stdout + done.stderr
    done = env.ck("run", "demo", *AGY, "--dry-run", cwd=root)
    out = done.stdout + done.stderr
    assert not done.returncode, out
    assert "run.budget_usd" in out, "no notice naming the configured setting:\n" + out
    assert not started_agents(env)


def test_tc66_configured_budget_notice_is_in_the_json_dry_run_too(tmp_path):
    env, root = agy_project(tmp_path)
    assert not env.ck("agents", "set", "run.budget_usd", "9", cwd=root).returncode
    done = env.ck("run", "demo", *AGY, "--dry-run", "--json", cwd=root)
    assert not done.returncode, done.stdout + done.stderr
    data = json.loads(done.stdout)
    assert "run.budget_usd" in json.dumps(data.get("warnings")), data


@pytest.mark.parametrize("extra", [(), ("--json",)], ids=["plain", "json"])
def test_tc67_dry_run_starts_and_writes_nothing(tmp_path, extra):
    env, root = agy_project(tmp_path)
    before = tree_state(root)
    done = env.ck("run", "demo", *AGY, "--dry-run", *extra, cwd=root)
    out = done.stdout + done.stderr
    assert done.returncode == 0, out
    assert started_agents(env) == [], "a dry run started agy"
    assert tree_state(root) == before, "a dry run wrote to the project, a ref or a worktree"
    assert not (root / ".claude" / "ck-runs").exists(), "a dry run made a log"
    for needle in ("agy", "--dangerously-skip-permissions", "--sandbox", "--no-server", "CK_RUN_HEADLESS"):
        assert needle in out, "the dry run does not print %r:\n%s" % (needle, out)
    if extra:
        data = json.loads(done.stdout)
        assert data["harness"] == "antigravity"
        for key in ("argv", "env", "log", "cwd"):
            assert key in data, (key, sorted(data))
        assert data["argv"].count("--sandbox") == 1 and data["argv"].count("--dangerously-skip-permissions") == 1
        assert not (Path(data["log"]) if Path(data["log"]).is_absolute() else root / data["log"]).exists()


@pytest.mark.parametrize("extra", [(), ("--dry-run",), ("--dry-run", "--json")], ids=["run", "dry", "dry-json"])
def test_tc74_unsandboxed_is_refused(tmp_path, extra):
    env, root = agy_project(tmp_path)
    done = env.ck("run", "demo", *AGY, "--unsandboxed", *extra, cwd=root)
    out = done.stdout + done.stderr
    assert done.returncode != 0, out
    assert "--unsandboxed" in out, out
    assert started_agents(env) == [], "a refused run started agy"
    assert not (root / ".claude" / "ck-runs").exists()


# --------------------------------------------------------------------------------------------------------------
# Task 64: pre-checks, logs, notifications and failed runs (TC-61, TC-62, TC-63, TC-65, TC-69, TC-85)
#
# Real `ck` as a subprocess against the stand-in `agy`, real git, real Node, a real plugin install. Where a test needs
# an `agy` that does something the shared stand-in cannot (print an envelope with an empty response, run scripted `ck`
# steps, report another version), `stand_in()` writes a small wrapper over it: everything but `-p` still reaches the
# shared stand-in, and a `-p` call is recorded in the same `records.jsonl`.
# --------------------------------------------------------------------------------------------------------------

import sys
import time

STAND_IN = r'''#!__PY__
import json, os, subprocess, sys, time
from pathlib import Path

conf_path = Path("__CONF__")
conf = json.loads(conf_path.read_text()) if conf_path.exists() else {}
argv = sys.argv[1:]
CK = ["__PY__", "-m", "claude_kiro.cli"]

if "__KIND__" == "agy":
    if argv[:1] in (["--version"], ["version"]) and conf.get("version"):
        print(conf["version"])
        sys.exit(0)
    if "-p" not in argv or conf.get("mode", "delegate") == "delegate":
        os.execv("__PY__", ["__PY__", "__FAKE__", *argv])
    with open(os.environ["FAKE_AGY_STATE"] + "/records.jsonl", "a") as fh:
        fh.write(json.dumps({"kind": "invoke", "argv": argv, "cwd": os.getcwd(), "at": time.time(),
                             "env": {k: v for k, v in os.environ.items() if k == "HOME" or k.startswith("CK_")}}) + "\n")
else:
    with open(conf["calls"], "a") as fh:
        fh.write(json.dumps({"argv": argv}) + "\n")

if conf.get("mode") == "envelope":
    print(json.dumps({"status": "SUCCESS", "response": conf.get("response", ""), "error": None,
                      "structured_output": None, "usage": {}}))
    sys.exit(conf.get("exit", 0))
for step in conf.get("steps", []):
    if "ck" in step:
        subprocess.run(CK + step["ck"], input=step.get("stdin"), text=True, capture_output=True)
    elif "sleep" in step:
        time.sleep(step["sleep"])
if conf.get("result") and os.environ.get("CK_ANTIGRAVITY_RUN"):
    run = os.environ["CK_ANTIGRAVITY_RUN"]
    out = Path(os.getcwd()) / ".ck" / "antigravity" / "runs" / (run + ".result.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"schema": "ck-antigravity-result/1", "run": run, "workflow": "spec-implement",
                               "spec": conf["result"], "status": "complete", "reason": None, "resetsAt": None,
                               "result": {"merged": [], "failed": [], "blocked": [], "targetGreen": True},
                               "merged": [], "unfinished": [], "resume": None, "notes": []}))
sys.exit(0)
'''


def stand_in(env, kind: str = "agy", **conf) -> Path:
    """Replace `agy` (or add `claude`) with the wrapper above and write its configuration."""
    import agy_helpers as H
    path = (env.agy_bin if kind == "agy" else env.bin / "claude")
    conf_path = env.state / ("wrap.json" if kind == "agy" else "claude-wrap.json")
    if kind == "claude":
        conf["calls"] = str(env.state / "claude-calls.jsonl")
    conf_path.write_text(json.dumps(conf))
    text = (STAND_IN.replace("__PY__", sys.executable).replace("__CONF__", str(conf_path))
            .replace("__FAKE__", str(H.FAKE_AGY)).replace("__KIND__", kind))
    path.write_text(text)
    path.chmod(0o755)
    return path


def mini_world(tmp_path: Path, tasks: int = 2, *, source=None):
    """(env, mini spec): the stand-in environment with the plugin installed, and a git project with a spec named mini."""
    import agy_helpers as H
    env = H.agy_env(tmp_path, source=source)
    done = env.ck(*H.CMD_INSTALL)
    assert done.returncode == 0, "install must work before `ck run` can be tested:\n%s%s" % (done.stdout, done.stderr)
    return env, H.mini_spec(tmp_path, tasks)


def break_no_agy(env, root: Path):
    env.agy_bin.unlink()


def break_no_plugin(env, root: Path):
    shutil.rmtree(env.plugin_dir)


def break_stale_plugin(env, root: Path):
    skill = env.source.plugin / "skills" / "plan" / "SKILL.md"
    skill.write_text(skill.read_text() + "\nA changed line in the source copy.\n")


def break_no_node(env, root: Path):
    keep = env.root / "no-node-bin"
    keep.mkdir(exist_ok=True)
    for tool in ("agy", "ck", "bwrap", "socat"):
        if not (keep / tool).is_symlink():
            (keep / tool).symlink_to(env.bin / tool)
    for tool in ("git", "sh", "env", "python3", "dirname", "cat", "mkdir", "rm", "date", "sleep", "uname", "basename"):
        found = shutil.which(tool, path=env.env["PATH"])
        if found and not (keep / tool).exists():
            (keep / tool).symlink_to(found)
    env.env["PATH"] = str(keep)


def break_linked_worktree(env, root: Path):
    wt = env.root / "linked-wt"
    subprocess.run(["git", "-C", str(root), "worktree", "add", "-q", "--detach", str(wt)], check=True, env=env.env)
    return wt


PRECHECKS = {
    # name: (break function, regex the refusal must match, regex that must not appear: another check's reason)
    "no-agy": (break_no_agy, r"\bagy\b", r"ck antigravity install"),
    "no-plugin": (break_no_plugin, r"ck antigravity install", r"out of date|out-of-date|outdated"),
    "stale-plugin": (break_stale_plugin, r"(out of date|out-of-date|outdated)[\s\S]*ck antigravity install|ck antigravity install[\s\S]*(out of date|out-of-date|outdated)", r"not installed"),
    "no-node": (break_no_node, r"node", r"ck antigravity install"),
    "linked-worktree": (break_linked_worktree, r"worktree", r"ck antigravity install"),
    "unknown-spec": (None, r"nosuchspec", r"ck antigravity install"),
}


@pytest.mark.parametrize("case", sorted(PRECHECKS))
def test_tc61_each_failed_precheck_refuses_with_its_own_reason_and_starts_no_agent(tmp_path, case):
    break_it, reason, other = PRECHECKS[case]
    env, ms = mini_world(tmp_path, source=H_source(tmp_path) if case == "stale-plugin" else None)
    cwd, spec = ms.root, ms.spec
    if case == "unknown-spec":
        spec = "nosuchspec"
    else:
        moved = break_it(env, ms.root)
        cwd = moved or cwd
    done = env.ck("run", spec, *AGY, cwd=cwd)
    out = done.stdout + done.stderr
    assert done.returncode != 0, out
    assert re.search(reason, out, re.I), "the refusal does not give its own reason (%s):\n%s" % (case, out)
    assert not re.search(other, out, re.I), "the refusal for %s names another check's reason:\n%s" % (case, out)
    assert started_agents(env) == [], "a refused run started agy: %s" % started_agents(env)
    assert not any(c["argv"][:1] == ["-p"] for c in env.invocations())
    assert not (ms.root / ".claude" / "ck-runs").exists() or not list((ms.root / ".claude" / "ck-runs").glob("*.log")), \
        "a refused run made a log"


def H_source(tmp_path: Path):
    import agy_helpers as H
    return H.source_copy(tmp_path)


def test_tc62_terminal_and_log_show_harness_version_log_path_sandbox_and_skipped_permissions(tmp_path):
    env, ms = mini_world(tmp_path)
    stand_in(env, mode="envelope", response="done")
    log = tmp_path / "logs" / "agy-run.log"
    done = env.ck("run", ms.spec, *AGY, "--log", str(log), cwd=ms.root)
    out = done.stdout + done.stderr
    assert log.exists(), "no log was written at the requested path:\n" + out
    text = log.read_text()
    skipped = re.compile(r"all permissions[^\n]{0,40}skipp|skipp\w*[^\n]{0,40}all permissions", re.I)
    for where, body in (("terminal", out), ("log", text)):
        assert re.search(r"antigravity", body, re.I), "%s lacks the harness:\n%s" % (where, body)
        assert re.search(r"(?<![\d.])1\.6\.1(?![\d.])", body), "%s lacks the agy version:\n%s" % (where, body)
        assert str(log) in body, "%s lacks the log path:\n%s" % (where, body)
        assert re.search(r"sandbox on", body, re.I), "%s lacks the sandbox state:\n%s" % (where, body)
        assert skipped.search(body), "%s does not say that all permissions are skipped:\n%s" % (where, body)


def _typed_run(tmp_path: Path, kind: str):
    """One `ck run` of spec mini whose child (a stand-in `agy` or a fake `claude`) parks task 1 and ends the run.
    Returns the (message, type) notifications a typed notify command received."""
    import agy_helpers as H
    from eta_helpers import typed_notices, typed_notify_script
    env = H.agy_env(tmp_path / kind)
    if kind == "agy":
        done = env.ck(*H.CMD_INSTALL)
        assert done.returncode == 0, done.stdout + done.stderr
    ms = H.mini_spec(tmp_path / kind, 3)
    sink = tmp_path / kind / "notices.jsonl"
    done = env.ck("agents", "set", "run.notify_command", typed_notify_script(env.bin, sink), cwd=ms.root)
    assert done.returncode == 0, done.stdout + done.stderr
    note = {"file": "tests/test_m1.py", "kind": "test", "test": "tests/test_m1.py::test_m1", "requirement": "1.1",
            "decision": "The test contradicts the requirement; which one wins?"}
    steps = [{"ck": ["progress", "begin", ms.spec, "--kind", "implement", "--json"]},
             {"ck": ["progress", "event", ms.spec, "task-start", "--task", "1"]},
             {"ck": ["worktree", "park", ms.spec, "1", "--json"], "stdin": json.dumps(note)},
             {"sleep": 4},
             {"ck": ["progress", "end", ms.spec, "--outcome", "halted"]}]
    if kind == "agy":
        stand_in(env, "agy", mode="steps", steps=steps, result=ms.spec)
        done = env.ck("run", ms.spec, *AGY, cwd=ms.root, timeout=300)
    else:
        stand_in(env, "claude", mode="steps", steps=steps)
        done = env.ck("run", ms.spec, "--command", "implement", "--unsandboxed", cwd=ms.root, timeout=300)
    return typed_notices(sink), done.stdout + done.stderr


def _plain(notices):
    """Notifications as (type, message) with durations and counts of time masked."""
    mask = re.compile(r"\b\d+(?:\.\d+)?\s?(?:ms|s|sec|secs|seconds?|m|min|mins|minutes?|h|hours?)\b")
    return sorted((t or "", mask.sub("<T>", m)) for m, t in notices)


def test_tc63_notifications_equal_those_of_a_claude_code_run_that_does_the_same_ck_steps(tmp_path):
    claude, claude_out = _typed_run(tmp_path, "claude")
    park = "ck: mini task 1 needs a decision (parked as needs input)"
    assert park in [m for m, _ in claude], "the Claude Code run sent no park notification:\n%s\n%s" % (claude, claude_out)
    assert len(claude) >= 2, "the Claude Code run sent no notification at its end:\n%s\n%s" % (claude, claude_out)
    agy, agy_out = _typed_run(tmp_path, "agy")
    assert _plain(agy) == _plain(claude), "notifications differ:\nantigravity: %s\nclaude: %s\n%s" % (agy, claude, agy_out)


@pytest.mark.parametrize("response,label", [("", "empty"), ("All tasks are done, nothing else to report.", "text-only")])
def test_tc65_success_without_a_workflow_result_is_a_failed_run(tmp_path, response, label):
    env, ms = mini_world(tmp_path)
    stand_in(env, mode="envelope", response=response)
    done = env.ck("run", ms.spec, *AGY, cwd=ms.root, timeout=300)
    out = done.stdout + done.stderr
    assert env.agent_calls() == [] and any("-p" in c["argv"] for c in env.invocations()), "the stand-in was not started:\n" + out
    assert done.returncode != 0, "%s response: run reported success:\n%s" % (label, out)
    assert re.search(r"fail", out, re.I), "%s response: the run is not reported as failed:\n%s" % (label, out)
    runs = ms.root / ".ck" / "antigravity" / "runs"
    assert not list(runs.glob("*.result.json")) if runs.is_dir() else True


@pytest.mark.parametrize("command", ["implement", "create", "review"])
def test_tc69_both_flags_are_in_the_argv_agy_received(tmp_path, command):
    env, ms = mini_world(tmp_path)
    stand_in(env, mode="envelope", response="")
    done = env.ck("run", ms.spec, *AGY, "--command", command, cwd=ms.root, timeout=300)
    calls = started_agents(env)
    assert len(calls) == 1, "expected one agy start, got %s:\n%s" % (calls, done.stdout + done.stderr)
    argv = calls[0]
    assert argv.count("--dangerously-skip-permissions") == 1, argv
    assert argv.count("--sandbox") == 1, argv


def test_tc85_another_agy_version_warns_with_both_versions_in_doctor_and_run_and_neither_stops(tmp_path):
    import agy_helpers as H
    env, ms = mini_world(tmp_path)
    stand_in(env, mode="delegate", version="1.7.0")
    tested = H.AGY_VERSION

    def versions_line(body):
        return [ln for ln in body.splitlines() if "1.7.0" in ln and re.search(r"(?<![\d.])%s(?![\d.])" % re.escape(tested), ln)
                and re.search(r"warn|differ|tested|expected|other than", ln, re.I)]

    doctor = env.ck(*H.CMD_DOCTOR, cwd=ms.root)
    dout = doctor.stdout + doctor.stderr
    assert doctor.returncode == 0, "a version difference alone made doctor fail:\n" + dout
    assert versions_line(dout), "doctor does not warn with both versions on one line:\n" + dout
    done = env.ck("run", ms.spec, *AGY, cwd=ms.root, timeout=900)
    out = done.stdout + done.stderr
    assert versions_line(out), "ck run does not warn with both versions on one line:\n" + out
    assert done.returncode == 0, "the run did not complete:\n" + out
