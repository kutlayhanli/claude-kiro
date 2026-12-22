"""`ck update`: reinstall ck, add missing global files, upgrade the project, in that order."""

import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from claude_kiro.cli import update as upd
from claude_kiro.cli.main import cli


@pytest.fixture
def calls(monkeypatch, tmp_path):
    """Record subprocess calls instead of running them; `fail` lists commands that exit 1."""
    log = {"cmds": [], "fail": set()}

    def fake_run(cmd, cwd=None):
        log["cmds"].append((cmd, cwd))
        return SimpleNamespace(returncode=1 if cmd[1] in log["fail"] or cmd[0] in log["fail"] else 0)

    monkeypatch.setattr(upd.subprocess, "run", fake_run)
    monkeypatch.setattr(upd, "_ck_processes", lambda: log.get("procs", []))
    monkeypatch.setenv("CK_PROGRESS_DIR", str(tmp_path / "no-progress"))  # never this machine's real runs
    monkeypatch.setattr(upd.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.delenv("CK_SOURCE", raising=False)
    return log


def run(cwd: Path, *args: str):
    old = os.getcwd()
    os.chdir(cwd)
    try:
        return CliRunner().invoke(cli, ["update", *args])
    finally:
        os.chdir(old)


def project(tmp_path: Path) -> Path:
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "ck-manifest.json").write_text("{}")
    return tmp_path


def test_dry_run_prints_the_plan_and_runs_nothing(tmp_path, calls):
    out = run(project(tmp_path), "--dry-run")
    assert out.exit_code == 0
    assert "uv tool install --force --reinstall git+https://github.com/kutlayhanli/claude-kiro" in out.output
    assert "ck setup" in out.output and "ck upgrade" in out.output
    assert calls["cmds"] == []


def test_in_a_project_reinstalls_then_sets_up_then_upgrades_with_project(tmp_path, calls):
    p = project(tmp_path)
    out = run(p, "--project")
    assert out.exit_code == 0, out.output
    cmds = [c for c, _ in calls["cmds"]]
    assert cmds[0] == ["uv", "tool", "install", "--force", "--reinstall", upd.DEFAULT_SOURCE]
    assert cmds[1] == ["/bin/ck", "setup"]
    assert cmds[2] == ["/bin/ck", "upgrade"] and calls["cmds"][2][1] == p
    assert "Restart open Claude Code sessions" in out.output


def test_outside_a_project_skips_upgrade(tmp_path, calls):
    out = run(tmp_path)
    assert out.exit_code == 0
    assert [c[1] for c, _ in calls["cmds"]] == ["tool", "setup"]
    assert "run `ck upgrade` in each project" in out.output


def test_without_project_flag_a_non_interactive_update_leaves_the_project_alone(tmp_path, calls):
    # A stale checkout was silently switched to plugin mode by a plain `ck update`.
    out = run(project(tmp_path))
    assert out.exit_code == 0, out.output
    assert all(c[1] != "upgrade" for c, _ in calls["cmds"])
    assert "ck update --project" in out.output and "ck upgrade" in out.output


def test_interactive_update_asks_before_upgrading_the_project(tmp_path, calls, monkeypatch):
    monkeypatch.setattr(upd, "_interactive", lambda: True)
    p = project(tmp_path)
    old = os.getcwd()
    os.chdir(p)
    try:
        no = CliRunner().invoke(cli, ["update"], input="n\n")
        assert all(c[1] != "upgrade" for c, _ in calls["cmds"]), no.output
        assert str(p) in no.output
        yes = CliRunner().invoke(cli, ["update"], input="y\n")
    finally:
        os.chdir(old)
    assert yes.exit_code == 0, yes.output
    assert [c for c, _ in calls["cmds"]][-1] == ["/bin/ck", "upgrade"]


def test_announces_the_user_scope_plugin_install_before_setup(tmp_path, calls):
    out = run(tmp_path)
    notice = out.output.index("~/.claude/settings.json")
    assert "user scope" in out.output[:out.output.index("$ /bin/ck setup")]
    assert notice < out.output.index("$ /bin/ck setup")


def test_no_project_flag_skips_upgrade(tmp_path, calls):
    run(project(tmp_path), "--no-project")
    assert all(c[1] != "upgrade" for c, _ in calls["cmds"])


def test_failed_reinstall_stops_before_touching_anything(tmp_path, calls):
    calls["fail"].add("tool")
    out = run(project(tmp_path))
    assert out.exit_code == 1
    assert len(calls["cmds"]) == 1
    assert "nothing else was changed" in out.output


def test_ref_and_source(tmp_path, calls, monkeypatch):
    monkeypatch.setenv("CK_SOURCE", "git+https://example.com/fork/claude-kiro")
    run(tmp_path, "--ref", "v0.5.0")
    assert calls["cmds"][0][0][-1] == "git+https://example.com/fork/claude-kiro@v0.5.0"


def test_missing_uv_is_reported(tmp_path, calls, monkeypatch):
    monkeypatch.setattr(upd.shutil, "which", lambda name: None)
    out = run(tmp_path)
    assert out.exit_code == 2 and "uv is not on PATH" in out.output
    assert calls["cmds"] == []


def _live_run(tmp_path: Path, monkeypatch, *, minutes_ago: float = 1, ended: bool = False) -> None:
    from datetime import datetime, timedelta, timezone

    d = tmp_path / "progress"
    d.mkdir(exist_ok=True)
    monkeypatch.setenv("CK_PROGRESS_DIR", str(d))
    from claude_kiro import progress

    at = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    key = "demo--20261222T000000Z-abc123"
    progress.run_file(key, {"CK_PROGRESS_DIR": str(d)}).unlink(missing_ok=True)
    assert progress.append(key, {"kind": "start", "at": at, "spec": "demo", "root": "/work/demo"}, {"CK_PROGRESS_DIR": str(d)}) is None
    if ended:
        assert progress.append(key, {"kind": "end", "at": at}, {"CK_PROGRESS_DIR": str(d)}) is None


def test_a_running_spec_run_stops_a_non_interactive_update(tmp_path, calls, monkeypatch):
    _live_run(tmp_path, monkeypatch)
    out = run(tmp_path)
    assert out.exit_code == 3, out.output
    assert "spec run demo in /work/demo" in out.output and "--force" in out.output
    assert calls["cmds"] == []


def test_a_running_ck_command_stops_the_update_too(tmp_path, calls, monkeypatch):
    monkeypatch.setenv("CK_PROGRESS_DIR", str(tmp_path / "none"))
    calls["procs"] = ["4242 ck gate demo --task 3"]
    out = run(tmp_path)
    assert out.exit_code == 3 and "ck command running: 4242 ck gate demo" in out.output
    assert calls["cmds"] == []


def test_force_updates_while_a_run_is_live(tmp_path, calls, monkeypatch):
    _live_run(tmp_path, monkeypatch)
    out = run(tmp_path, "--force")
    assert out.exit_code == 0, out.output
    assert calls["cmds"][0][0][:3] == ["uv", "tool", "install"]


def test_interactive_update_asks_before_updating_during_a_run(tmp_path, calls, monkeypatch):
    _live_run(tmp_path, monkeypatch)
    monkeypatch.setattr(upd, "_interactive", lambda: True)
    out = CliRunner().invoke(cli, ["update", "--no-project"], input="n\n")
    assert out.exit_code == 3 and "Update anyway?" in out.output and calls["cmds"] == []
    out = CliRunner().invoke(cli, ["update", "--no-project"], input="y\n")
    assert out.exit_code == 0, out.output and calls["cmds"]


def test_finished_and_stale_runs_do_not_block(tmp_path, calls, monkeypatch):
    _live_run(tmp_path, monkeypatch, ended=True)
    assert run(tmp_path).exit_code == 0
    _live_run(tmp_path, monkeypatch, minutes_ago=600)
    assert run(tmp_path).exit_code == 0


def test_dry_run_lists_what_is_running_and_runs_nothing(tmp_path, calls, monkeypatch):
    _live_run(tmp_path, monkeypatch)
    out = run(tmp_path, "--dry-run")
    assert out.exit_code == 0 and "spec run demo" in out.output and calls["cmds"] == []


def test_ck_processes_finds_a_ck_gate_but_not_hooks(tmp_path):
    import subprocess
    import sys
    import time

    fake = tmp_path / "ck"
    fake.write_text(f"#!{sys.executable}\nimport time; time.sleep(30)\n")
    fake.chmod(0o755)
    procs = [subprocess.Popen([str(fake), "gate", "demo"]), subprocess.Popen([str(fake), "--hook", "stop-verify"])]
    try:
        time.sleep(0.3)
        found = upd._ck_processes()
        assert any(f"{procs[0].pid} " in line and "gate demo" in line for line in found), found
        assert not any(f"{procs[1].pid} " in line for line in found), found
    finally:
        for p in procs:
            p.kill()
