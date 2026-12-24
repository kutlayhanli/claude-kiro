"""Red team of Story 13 of spec antigravity-compatibility (Task 66): version warnings and doctor's quota use.

Written from requirements.md only:
- 13.2 WHEN the `agy` version differs from the tested version, THE SYSTEM SHALL warn with both versions; this alone
  SHALL NOT make doctor fail or stop a run.
- 13.5 WHEN doctor runs without an explicit request for live checks, THE SYSTEM SHALL spend no model quota.

Real boundaries: the real `ck` command line against the stand-in `agy` of `tests/agy_helpers.py`, a real plugin install
into a throwaway HOME, real Node, real git. Only what `agy --version` prints is changed: a thin wrapper in front of the
stand-in prints the chosen bytes for `--version` and hands every other call to the stand-in, which records it.

Tests are named `test_tc85_redteam_<slug>` (13.2) and `test_tc88_redteam_<slug>` (13.5).
"""

import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

import agy_helpers as H

TESTED = H.AGY_VERSION
FAIL_WORDS = re.compile(r"fail|error|broken|missing|cannot|\bno\b", re.I)


# --------------------------------------------------------------------------- world


def _project(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    project.mkdir()
    for args in (["init", "-q"], ["config", "user.email", "t@example.com"], ["config", "user.name", "T"]):
        subprocess.run(["git", "-C", str(project), *args], check=True, capture_output=True)
    (project / "README.md").write_text("project\n")
    subprocess.run(["git", "-C", str(project), "add", "-A"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(project), "commit", "-q", "-m", "base"], check=True, capture_output=True)
    return project


def _say_version(env, raw: bytes, exit_code: int = 0) -> None:
    """Make `agy --version` print exactly `raw`; every other call still reaches the recording stand-in."""
    (env.state / "version.bytes").write_bytes(raw)
    wrapper = ('#!/bin/sh\n'
               'case "$1" in\n'
               '  --version|version) cat "%s"; exit %d ;;\n'
               'esac\n'
               'exec "%s" "%s" "$@"\n' % (env.state / "version.bytes", exit_code, sys.executable, H.FAKE_AGY))
    env.agy_bin.write_text(wrapper)
    env.agy_bin.chmod(env.agy_bin.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _installed(tmp_path: Path):
    env = H.agy_env(tmp_path)
    done = env.ck(*H.CMD_INSTALL)
    assert done.returncode == 0, "install must work before doctor can be tested:\n%s%s" % (done.stdout, done.stderr)
    return env, _project(tmp_path)


def _no_agent_started(env) -> None:
    assert env.agent_calls() == []
    for call in env.invocations():
        argv = [str(a) for a in call["argv"]]
        assert "-p" not in argv and "--print" not in argv, "doctor started an agent: %r" % (argv,)
        assert not any(a.startswith("/run-workflow") or a.startswith("/spec-") for a in argv), argv


def _doctor(env, project: Path, *extra: str, run_env=None):
    result = env.ck(*H.CMD_DOCTOR, *extra, cwd=project, env=run_env)
    return result, result.stdout + result.stderr


def _names_tested_apart_from(line: str, found: str) -> bool:
    """True when the line names the tested version as a whole token once `found` is taken out of it."""
    rest = line.replace(found, " ")
    return re.search(r"(?<![\w.+-])" + re.escape(TESTED) + r"(?![\w.+-])", rest) is not None


def _version_lines(out: str, found: str):
    return [line for line in out.splitlines() if found in line]


# --------------------------------------------------------------------------- 13.2: surface forms of the version

DIFFERENT = {
    "prefix-near-miss": "1.6.10",
    "prerelease": "1.6.1-beta",
    "newer-minor": "1.7.0",
    "newer-major": "2.0.0",
    "older-minor": "1.5.9",
    "older-major": "0.9.0",
    "four-parts": "1.6.1.1",
    "build-metadata": "1.6.1+build5",
}


@pytest.mark.parametrize("slug", sorted(DIFFERENT))
def test_tc85_redteam_a_different_version_warns_with_both_versions_and_doctor_still_passes(tmp_path, slug):
    found = DIFFERENT[slug]
    env, project = _installed(tmp_path)
    _say_version(env, (found + "\n").encode())
    result, out = _doctor(env, project)
    assert result.returncode == 0, "a version difference alone made doctor fail:\n" + out
    assert "Traceback" not in out, out
    lines = _version_lines(out, found)
    assert lines, "doctor does not show the version it found (%s):\n%s" % (found, out)
    assert any(_names_tested_apart_from(line, found) for line in lines), \
        "the warning must carry both versions on one line:\n" + "\n".join(lines)
    assert not any(re.search(r"\b(fail|failed|error)\b", line, re.I) for line in lines), lines
    _no_agent_started(env)


def test_tc85_redteam_the_prefix_near_miss_is_not_taken_for_the_tested_version(tmp_path):
    """1.6.10 starts with 1.6.1 but is another version: it gets a warning, the tested one does not."""
    env, project = _installed(tmp_path)
    _say_version(env, b"1.6.10\n")
    _, out = _doctor(env, project)
    warned = [line for line in _version_lines(out, "1.6.10")
              if re.search(r"warn|differ|tested|expected|other than|not the", line, re.I)
              and _names_tested_apart_from(line, "1.6.10")]
    assert warned, "1.6.10 was not told apart from the tested %s on its own line:\n%s" % (TESTED, out)
    sub = tmp_path / "tested"
    sub.mkdir()
    env2, project2 = _installed(sub)
    _, clean = _doctor(env2, project2)
    assert not re.search(r"warn[^\n]*(differ|tested)|differ[^\n]*tested", clean, re.I), clean
    assert not [line for line in clean.splitlines()
                if TESTED in line and re.search(r"warn|differ|expected|other than|not the", line, re.I)], clean


@pytest.mark.parametrize("raw", [
    b"agy %s\n" % TESTED.encode(),
    b"v%s\n" % TESTED.encode(),
    b"\x1b[32m%s\x1b[0m\n" % TESTED.encode(),
    b"%s\r\n" % TESTED.encode(),
    b"  %s  \n\n" % TESTED.encode(),
    b"%s\nA new version is available: 1.7.0\nRun agy update\n" % TESTED.encode(),
], ids=["word-prefix", "v-prefix", "colour-codes", "crlf", "padding", "extra-lines"])
def test_tc85_redteam_noisy_output_of_the_tested_version_does_not_fail_doctor(tmp_path, raw):
    env, project = _installed(tmp_path)
    _say_version(env, raw)
    result, out = _doctor(env, project)
    assert result.returncode == 0, out
    assert "Traceback" not in out, out
    _no_agent_started(env)


@pytest.mark.parametrize("raw", [
    b"agy 1.7.0\n",
    b"\x1b[1;31m1.7.0\x1b[0m\n",
    b"1.7.0\r\n",
    b"v1.7.0\n",
    b"1.7.0\nA new version is available: 1.8.0\n",
    b"banner line\n1.7.0\n",
], ids=["word-prefix", "colour-codes", "crlf", "v-prefix", "extra-lines", "banner"])
def test_tc85_redteam_noisy_output_of_a_different_version_never_fails_doctor(tmp_path, raw):
    env, project = _installed(tmp_path)
    _say_version(env, raw)
    result, out = _doctor(env, project)
    assert result.returncode == 0, "a version difference alone made doctor fail:\n" + out
    assert "Traceback" not in out, out
    assert "1.7.0" in out and TESTED in out, "the warning must name both versions:\n" + out
    _no_agent_started(env)


def test_tc85_redteam_empty_version_output_does_not_crash_doctor_or_start_an_agent(tmp_path):
    env, project = _installed(tmp_path)
    _say_version(env, b"")
    result, out = _doctor(env, project)
    assert "Traceback" not in out, out
    assert out.strip(), "doctor printed nothing"
    _no_agent_started(env)


def test_tc85_redteam_a_version_with_no_digits_is_reported_not_crashed_on(tmp_path):
    env, project = _installed(tmp_path)
    _say_version(env, b"unknown build \xff\xfe\n")
    result, out = _doctor(env, project)
    assert "Traceback" not in out, out
    assert result.returncode == 0, "an unreadable version alone made doctor fail:\n" + out
    _no_agent_started(env)


def test_tc85_redteam_a_very_long_version_line_is_survived(tmp_path):
    env, project = _installed(tmp_path)
    _say_version(env, (b"9." * 5000) + b"9\n")
    result, out = _doctor(env, project)
    assert "Traceback" not in out, out
    assert result.returncode == 0, out[:2000]


# --------------------------------------------------------------------------- 13.2: only a defect fails doctor


def _break_no_plugin(env):
    shutil.rmtree(env.plugin_dir)


def _break_missing_agent(env):
    victim = sorted((env.plugin_dir / "agents").iterdir())[0]
    victim.unlink()


def _break_old_node(env):
    node = env.bin / "node"
    if node.is_symlink() or node.exists():
        node.unlink()
    node.write_text("#!/bin/sh\necho v18.19.0\n")
    node.chmod(node.stat().st_mode | stat.S_IXUSR)


def _break_no_hooks(env):
    shutil.rmtree(env.plugin_dir / "hooks")


DEFECTS = {"no-plugin": (_break_no_plugin, r"plugin"), "missing-agent": (_break_missing_agent, r"agent"),
           "old-node": (_break_old_node, r"node"), "no-hooks": (_break_no_hooks, r"guard")}


@pytest.mark.parametrize("case", sorted(DEFECTS))
def test_tc85_redteam_a_real_defect_fails_doctor_and_the_version_line_does_not(tmp_path, case):
    break_it, part = DEFECTS[case]
    env, project = _installed(tmp_path)
    break_it(env)
    _say_version(env, b"1.7.0\n")
    result, out = _doctor(env, project)
    assert result.returncode != 0, "the defect must fail doctor even with a version difference:\n" + out
    assert [l for l in out.splitlines() if re.search(part, l, re.I) and FAIL_WORDS.search(l)], out
    version_lines = [l for l in _version_lines(out, "1.7.0") if not re.search(part, l, re.I)]
    assert version_lines, "the version difference should still be reported next to the defect:\n" + out
    assert not any(re.search(r"\b(fail|failed|error|broken)\b", l, re.I) for l in version_lines), version_lines
    _no_agent_started(env)


@pytest.mark.parametrize("case", sorted(DEFECTS))
def test_tc85_redteam_the_verdict_is_the_same_with_and_without_a_version_difference(tmp_path, case):
    break_it, _ = DEFECTS[case]
    verdicts = []
    for raw in (b"%s\n" % TESTED.encode(), b"2.0.0\n"):
        sub = tmp_path / ("v%d" % len(verdicts))
        sub.mkdir()
        env, project = _installed(sub)
        break_it(env)
        _say_version(env, raw)
        result, _ = _doctor(env, project)
        verdicts.append(result.returncode != 0)
    assert verdicts == [True, True], verdicts


def test_tc85_redteam_a_failing_version_command_does_not_crash_or_start_an_agent(tmp_path):
    env, project = _installed(tmp_path)
    _say_version(env, b"1.7.0\n", exit_code=3)
    result, out = _doctor(env, project)
    assert "Traceback" not in out, out
    _no_agent_started(env)


def test_tc85_redteam_doctors_own_warning_fed_back_as_the_version_gives_the_same_verdict(tmp_path):
    env, project = _installed(tmp_path)
    _say_version(env, b"1.7.0\n")
    first, out = _doctor(env, project)
    assert first.returncode == 0, out
    warning = next(l for l in out.splitlines() if "1.7.0" in l)
    _say_version(env, (warning + "\n").encode())
    second, out2 = _doctor(env, project)
    assert second.returncode == 0, out2
    assert "Traceback" not in out2, out2
    _no_agent_started(env)


# --------------------------------------------------------------------------- 13.2: a version difference never stops a run


@pytest.mark.parametrize("found", ["1.7.0", "2.0.0", "1.6.1-beta", "1.6.10"])
def test_tc85_redteam_a_dry_run_warns_with_both_versions_and_is_not_refused(tmp_path, found):
    import json
    env = H.agy_env(tmp_path)
    assert env.ck(*H.CMD_INSTALL).returncode == 0
    ms = H.mini_spec(tmp_path, 2)
    _say_version(env, (found + "\n").encode())
    result = env.ck("run", ms.spec, *H.CMD_RUN_HARNESS, "--dry-run", "--json", cwd=ms.root)
    assert result.returncode == 0, "a version difference stopped the run:\n%s%s" % (result.stdout, result.stderr)
    data = json.loads(result.stdout)
    text = json.dumps(data.get("warnings"))
    assert found in text and TESTED in text, "the run's warning must carry both versions: %r" % (data.get("warnings"),)
    assert env.agent_calls() == []


def test_tc85_redteam_a_real_run_on_a_different_version_completes(tmp_path):
    env = H.agy_env(tmp_path)
    assert env.ck(*H.CMD_INSTALL).returncode == 0
    ms = H.mini_spec(tmp_path, 2)
    _say_version(env, b"2.0.0\n")
    result = env.ck("run", ms.spec, *H.CMD_RUN_HARNESS, cwd=ms.root, timeout=600)
    out = result.stdout + result.stderr
    assert result.returncode == 0, "a version difference stopped the run:\n" + out
    assert "2.0.0" in out and TESTED in out, "the run must warn with both versions:\n" + out
    assert env.agent_calls(), "the run never started an agent"


# --------------------------------------------------------------------------- 13.5: no model quota without a live request

BROKEN_SETUPS = {
    "good": None,
    "no-agy": lambda env: env.agy_bin.unlink(),
    "no-plugin": _break_no_plugin,
    "missing-agent": _break_missing_agent,
    "old-node": _break_old_node,
    "no-hooks": _break_no_hooks,
}


@pytest.mark.parametrize("case", sorted(BROKEN_SETUPS))
@pytest.mark.parametrize("version", [None, b"1.7.0\n"], ids=["tested", "other-version"])
def test_tc88_redteam_no_setup_makes_doctor_start_an_agent(tmp_path, case, version):
    env, project = _installed(tmp_path)
    breaker = BROKEN_SETUPS[case]
    if breaker:
        breaker(env)
    if version and case != "no-agy":
        _say_version(env, version)
    _doctor(env, project)
    _no_agent_started(env)


@pytest.mark.parametrize("scenario", [{"models_fail": True}, {"usage_fail": True}, {"models": []}],
                         ids=["models-fail", "usage-fail", "no-models"])
def test_tc88_redteam_a_failing_model_or_usage_query_does_not_trigger_a_model_call(tmp_path, scenario):
    env, project = _installed(tmp_path)
    env.set(**scenario)
    _doctor(env, project)
    _no_agent_started(env)


@pytest.mark.parametrize("run_env", [{"CK_AGY_LIVE": "1"}, {"CK_AGY_LIVE": "true"}, {"CK_RUN_HEADLESS": "1"}],
                         ids=["live-env-1", "live-env-true", "headless"])
def test_tc88_redteam_environment_variables_do_not_count_as_an_explicit_live_request(tmp_path, run_env):
    env, project = _installed(tmp_path)
    _doctor(env, project, run_env=run_env)
    _no_agent_started(env)


@pytest.mark.parametrize("extra", [["--live"], ["--yes-spend"], ["--live", "--dry-run"], ["--hours", "1"]],
                         ids=["live-flag", "yes-spend", "live-dry", "hours"])
def test_tc88_redteam_odd_options_never_start_an_agent_on_their_own(tmp_path, extra):
    """Whatever doctor does with an unknown or half option (refuse it, ignore it), it must not start an agent
    unless the option is a complete live request, which none of these is: spending also needs an explicit yes."""
    env, project = _installed(tmp_path)
    _doctor(env, project, *extra)
    _no_agent_started(env)


def test_tc88_redteam_doctor_inside_a_spec_project_and_run_twice_starts_no_agent(tmp_path):
    env = H.agy_env(tmp_path)
    assert env.ck(*H.CMD_INSTALL).returncode == 0
    ms = H.mini_spec(tmp_path, 3)
    for _ in range(2):
        env.ck(*H.CMD_DOCTOR, cwd=ms.root)
    _no_agent_started(env)


def test_tc88_redteam_doctor_leaves_the_quota_windows_as_it_found_them(tmp_path):
    env, project = _installed(tmp_path)
    usage = env.agy("usage", "--json")
    before = usage.stdout
    _doctor(env, project)
    after = env.agy("usage", "--json").stdout
    assert before == after
    _no_agent_started(env)
