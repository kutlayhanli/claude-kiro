"""Long full gates on the lean runner (fix/final-gate-runner): the Bash ceiling ck reports and sets.

The workflow's thin gate runs as one foreground Bash command whose timeout is `gateWaitMs`, which the implement skill
copies from `runtime.bashTimeoutMs` of `ck agents --json`; `ck run` raises BASH_MAX_TIMEOUT_MS for its child session
so that one command can hold a whole attributed gate. Real CLI (`ck agents` as a subprocess, `ck run --dry-run`) on
tmp projects.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

import stats_helpers
from claude_kiro.cli.main import cli

DEFAULT_MS = 600000
UNSET = {"BASH_MAX_TIMEOUT_MS": "", "BASH_DEFAULT_TIMEOUT_MS": ""}


@pytest.fixture
def env_project(tmp_path):
    env = {
        "CK_CONFIG_HOME": str(tmp_path / "prefs"),
        "CLAUDE_CONFIG_DIR": str(tmp_path / "claude-home"),
        "HOME": str(tmp_path / "home"),
        **UNSET,
    }
    (tmp_path / "home").mkdir()
    project = tmp_path / "proj"
    (project / "specs").mkdir(parents=True)
    return env, project


def runtime(env, project, **extra):
    r = stats_helpers.ck_sub("agents", "--json", env={**env, **extra}, cwd=project)
    assert r.exit_code == 0, r.output
    return json.loads(r.stdout)["runtime"]


def test_bash_timeout_is_the_ten_minute_default_when_the_session_sets_nothing(env_project):
    env, project = env_project
    rt = runtime(env, project)
    assert rt["bashTimeoutMs"] == DEFAULT_MS
    assert type(rt["bashTimeoutMs"]) is int


@pytest.mark.parametrize("extra, want", [
    ({"BASH_MAX_TIMEOUT_MS": "14400000"}, 14400000),
    ({"BASH_MAX_TIMEOUT_MS": "2e7"}, 20000000),           # Claude Code reads scientific notation
    ({"BASH_MAX_TIMEOUT_MS": "7_200_000"}, 7200000),      # and digit separators
    ({"BASH_DEFAULT_TIMEOUT_MS": "9000000"}, 9000000),    # the ceiling is the larger of the two
    ({"BASH_MAX_TIMEOUT_MS": "300000"}, DEFAULT_MS),      # never below the default
    ({"BASH_MAX_TIMEOUT_MS": "soon"}, DEFAULT_MS),
])
def test_bash_timeout_follows_the_session_variables(env_project, extra, want):
    env, project = env_project
    assert runtime(env, project, **extra)["bashTimeoutMs"] == want


def ck(cwd: Path, *args: str):
    old = os.getcwd()
    os.chdir(cwd)
    try:
        return CliRunner().invoke(cli, list(args))
    finally:
        os.chdir(old)


def repo(tmp_path: Path, config=None) -> Path:
    root = tmp_path / "proj"
    (root / "specs" / "demo").mkdir(parents=True)
    (root / "specs" / "demo" / "tasks.md").write_text("# Tasks\n\n### Task 1: a\n**Status:** Not Started\n**Dependencies:** None\n")
    if config is not None:
        (root / "specs" / "ck.json").write_text(json.dumps(config))
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    return root


@pytest.fixture
def clean_env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for k in UNSET:
        monkeypatch.delenv(k, raising=False)
    import shutil
    real = shutil.which
    monkeypatch.setattr(shutil, "which", lambda n, *a, **k: f"/usr/bin/{n}" if n in ("bwrap", "socat") else real(n, *a, **k))
    return monkeypatch


def dry_env(root):
    out = ck(root, "run", "demo", "--dry-run", "--json")
    assert out.exit_code == 0, out.output
    plan = json.loads(out.output)
    assert "BASH_MAX_TIMEOUT_MS" not in plan["env"], "the headless env block stays as it is (8.3)"
    return plan["gateEnv"]


def test_ck_run_sets_a_bash_ceiling_that_holds_this_repos_full_gate(tmp_path, clean_env):
    # This repo's shape: two verify commands, verify_timeout 3600. Install, collect, both suites and the rerun of
    # failures are each bounded by verify_timeout: 5 steps of an hour plus 10 minutes of slack.
    root = repo(tmp_path, {"verify": ["pytest -q a", "pytest -q b"], "verify_timeout": 3600})
    env = dry_env(root)
    assert env["BASH_MAX_TIMEOUT_MS"] == str(5 * 3600 * 1000 + DEFAULT_MS)


def test_ck_run_uses_the_default_verify_timeout_without_a_config(tmp_path, clean_env):
    root = repo(tmp_path)
    assert int(dry_env(root)["BASH_MAX_TIMEOUT_MS"]) == 3 * 540 * 1000 + DEFAULT_MS


def test_ck_run_keeps_a_larger_ceiling_the_shell_already_sets(tmp_path, clean_env):
    root = repo(tmp_path, {"verify": ["pytest -q"], "verify_timeout": 60})
    clean_env.setenv("BASH_MAX_TIMEOUT_MS", "36000000")
    assert dry_env(root)["BASH_MAX_TIMEOUT_MS"] == "36000000"
