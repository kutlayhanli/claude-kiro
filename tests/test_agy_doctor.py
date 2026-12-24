"""`ck doctor --harness antigravity` (spec antigravity-compatibility, Task 58: TC-84, TC-86, TC-87, TC-88).

Real boundaries: the real `ck` command line run as a subprocess against the stand-in `agy` of `tests/agy_helpers.py`,
a real plugin install into the throwaway HOME, real Node, a real git repository, and a copy of the plugin source.
TC-85 (the version warning) needs a whole run and lives in `tests/test_agy_run.py`.
"""

import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

import agy_helpers as H


def _project(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    project.mkdir()
    for args in (["init", "-q"], ["config", "user.email", "t@example.com"], ["config", "user.name", "T"]):
        subprocess.run(["git", "-C", str(project), *args], check=True, capture_output=True)
    (project / "README.md").write_text("project\n")
    subprocess.run(["git", "-C", str(project), "add", "-A"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(project), "commit", "-q", "-m", "base"], check=True, capture_output=True)
    return project


def _installed(tmp_path: Path, scenario=None, *, source=None):
    """A throwaway environment with the plugin installed by `ck antigravity install`, and a project directory."""
    env = H.agy_env(tmp_path, scenario, source=source)
    done = env.ck(*H.CMD_INSTALL)
    assert done.returncode == 0, "install must work before doctor can be tested:\n%s%s" % (done.stdout, done.stderr)
    return env, _project(tmp_path)


def _no_agent_started(env) -> None:
    """TC-88: nothing the stand-in recorded starts an agent."""
    assert env.agent_calls() == []
    for call in env.invocations():
        argv = call["argv"]
        assert "-p" not in argv and "--print" not in argv, "doctor started an agent: %r" % (argv,)
        assert not any(str(a).startswith("/run-workflow") or str(a).startswith("/spec-") for a in argv), argv


def _doctor(env, project: Path):
    result = env.ck(*H.CMD_DOCTOR, cwd=project)
    _no_agent_started(env)
    return result, result.stdout + result.stderr


def _count(text: str, word: str, n: int) -> bool:
    return bool(re.search(r"\b%d\b[^\n]*%s|%s[^\n]*\b%d\b" % (n, word, word, n), text, re.I))


def _sorted_entries(path: Path):
    return sorted(p for p in path.iterdir())


def test_tc84_good_setup_reports_every_part_and_exits_zero(tmp_path):
    env, project = _installed(tmp_path)
    result, out = _doctor(env, project)
    assert result.returncode == 0, out
    low = out.lower()
    assert "agy" in low and H.AGY_VERSION in out
    assert "node" in low
    assert H.PLUGIN_NAME in low
    skills = len([p for p in (env.plugin_dir / "skills").iterdir()])
    agents = len([p for p in (env.plugin_dir / "agents").iterdir()])
    assert _count(out, "skill", skills), out
    assert _count(out, "agent", agents), out
    assert re.search(r"guard[^\n]*den", low) or re.search(r"den[^\n]*guard", low), out


def test_tc84_guard_line_fails_when_the_installed_plugin_has_no_hooks(tmp_path):
    env, project = _installed(tmp_path)
    shutil.rmtree(env.plugin_dir / "hooks")
    result, out = _doctor(env, project)
    guard_lines = [line for line in out.splitlines() if "guard" in line.lower()]
    assert guard_lines, out
    assert any(re.search(r"fail|not denied|missing|broken|error|\bno\b|cannot", line, re.I) for line in guard_lines), guard_lines
    assert not any(re.search(r"\bdenied\b", line, re.I) and not re.search(r"not denied", line, re.I)
                   and not re.search(r"fail|missing|broken|error", line, re.I) for line in guard_lines), guard_lines


def test_tc86_changed_skill_is_out_of_date_and_the_named_command_makes_doctor_clean(tmp_path):
    source = H.source_copy(tmp_path)
    env, project = _installed(tmp_path, source=source)
    skill = source.plugin / "skills" / "plan" / "SKILL.md"
    skill.write_text(skill.read_text() + "\nA changed line in the source copy.\n")
    result, out = _doctor(env, project)
    assert re.search(r"out of date|out-of-date|outdated", out, re.I), out
    named = re.search(r"ck antigravity install[^\n`'\"]*", out)
    assert named, "doctor must name the command that updates the plugin:\n" + out
    args = named.group(0).split()[1:]
    fixed = env.ck(*args)
    assert fixed.returncode == 0, fixed.stdout + fixed.stderr
    again, out2 = _doctor(env, project)
    assert again.returncode == 0, out2
    assert not re.search(r"out of date|out-of-date|outdated", out2, re.I), out2


def _break_no_agy(env):
    env.agy_bin.unlink()


def _break_no_node(env):
    keep = env.root / "no-node-bin"
    keep.mkdir()
    for tool in ("agy", "ck", "bwrap", "socat"):
        (keep / tool).symlink_to(env.bin / tool)
    for tool in ("git", "sh", "env", "python3", "dirname", "cat", "mkdir", "rm", "date", "sleep", "uname", "basename"):
        found = shutil.which(tool, path=env.env["PATH"])
        if found and not (keep / tool).exists():
            (keep / tool).symlink_to(found)
    env.env["PATH"] = str(keep)


def _break_old_node(env):
    node = env.bin / "node"
    if node.is_symlink() or node.exists():
        node.unlink()
    node.write_text('#!/bin/sh\necho v18.19.0\n')
    node.chmod(node.stat().st_mode | stat.S_IXUSR)


def _break_no_plugin(env):
    shutil.rmtree(env.plugin_dir)


def _break_missing_agent(env):
    victim = _sorted_entries(env.plugin_dir / "agents")[0]
    env.env["MISSING_AGENT_NAME"] = victim.stem
    victim.unlink()


BROKEN = {
    "no-agy": (_break_no_agy, r"agy"),
    "no-node": (_break_no_node, r"node"),
    "old-node": (_break_old_node, r"node"),
    "no-plugin": (_break_no_plugin, r"plugin"),
    "missing-agent": (_break_missing_agent, r"agent"),
}


@pytest.mark.parametrize("case", sorted(BROKEN))
def test_tc87_each_missing_or_broken_part_is_named_with_a_fix_and_exits_nonzero(tmp_path, case):
    env, project = _installed(tmp_path)
    break_it, part = BROKEN[case]
    break_it(env)
    result, out = _doctor(env, project)
    assert result.returncode != 0, out
    lines = [line for line in out.splitlines() if re.search(part, line, re.I)]
    assert lines, out
    assert re.search(r"fix|install|run|use|set|upgrade|update|add|put|set", "\n".join(lines), re.I), lines
    if case == "missing-agent":
        assert env.env["MISSING_AGENT_NAME"] in out, out
    if case == "old-node":
        assert "18" in out and "20" in out, out
    if case == "no-plugin":
        assert "ck antigravity install" in out, out


def test_tc88_a_good_setup_starts_no_agent_and_needs_no_live_option(tmp_path):
    env, project = _installed(tmp_path)
    before = len(env.invocations())
    result, _ = _doctor(env, project)
    assert result.returncode == 0
    new = env.invocations()[before:]
    assert new, "doctor is expected to query agy (version at least)"
    _no_agent_started(env)
