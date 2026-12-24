"""TC-3: the stand-in's plugin validator agrees with the real `agy plugin validate` (spec antigravity-compatibility, 2.5, NFR-5).

Opt-in: skipped without CK_AGY_LIVE=1 (it needs the real `agy`, with no quota spent). This is the only test file the
tripwire fixture of tests/conftest.py lets reach a real `agy`, and only with CK_AGY_LIVE=1. The real validator runs with
a throwaway HOME, so nothing in the developer's account is read or changed.
"""

import json
import re
import os
import shutil
import subprocess

import pytest

from agy_helpers import ENV_AGY_BIN, PLUGIN_CASES, agy_env, plugin_fixture

pytestmark = pytest.mark.skipif(os.environ.get("CK_AGY_LIVE") != "1", reason="live check: set CK_AGY_LIVE=1")


def _real_agy() -> str:
    found = os.environ.get(ENV_AGY_BIN) or shutil.which("agy")
    assert found, "CK_AGY_LIVE=1 needs the real agy: set CK_AGY_BIN or put agy on PATH"
    return found


def _items(done: subprocess.CompletedProcess, who: str) -> set:
    """The items a validator named as errors, read only as design.md's ValidatorReport: errors[*].item.

    Output that is not JSON, not an object, lacks the findings list, or has a finding without a string severity and
    file fails the case. There is no fallback to searching the text.
    """
    try:
        report = json.loads(done.stdout)
    except ValueError:
        pytest.fail("%s output is not JSON:\n%s%s" % (who, done.stdout, done.stderr))
    assert isinstance(report, dict), "%s output is not a JSON object: %r" % (who, report)
    assert isinstance(report.get("findings"), list), "%s report has no findings list: %r" % (who, report)
    items = set()
    for entry in report["findings"]:
        assert isinstance(entry, dict) and isinstance(entry.get("severity"), str) and isinstance(entry.get("file"), str), (
            "%s report has a finding without a string severity and file: %r" % (who, entry))
        if entry["severity"] == "error":
            items.add(re.sub(r"(/SKILL)?\.md$", "", entry["file"]))
    return items


def _real(path, tmp_path):
    home = tmp_path / "real-home"
    home.mkdir(exist_ok=True)
    env = {**os.environ, "HOME": str(home)}
    return subprocess.run([_real_agy(), "plugin", "validate", str(path), "--json"], capture_output=True, text=True,
                          env=env, timeout=120)


def _compare(path, tmp_path, expected_items=()):
    env = agy_env(tmp_path)
    standin = env.agy("plugin", "validate", str(path), "--json")
    real = _real(path, tmp_path)
    assert (standin.returncode == 0) == (real.returncode == 0), (
        "pass or fail differs for %s:\nstand-in exit %d: %s\nreal exit %d: %s"
        % (path, standin.returncode, standin.stdout + standin.stderr, real.returncode, real.stdout + real.stderr))
    standin_items = _items(standin, "the stand-in")
    real_items = _items(real, "the real validator")
    assert standin_items == real_items, "the items named differ for %s:\nstand-in: %s\nreal: %s" % (
        path, sorted(standin_items), sorted(real_items))
    for item in expected_items:
        assert item in standin_items, "the stand-in does not name %s: %s" % (item, sorted(standin_items))
        assert item in real_items, "the real validator does not name %s: %s" % (item, sorted(real_items))


@pytest.mark.parametrize("name", sorted(PLUGIN_CASES))
def test_tc3_fixture_plugin_validates_alike(tmp_path, name):
    _compare(plugin_fixture(name), tmp_path, [item for item, _ in PLUGIN_CASES[name]])


def test_tc3_generated_plugin_validates_alike(tmp_path):
    env = agy_env(tmp_path)
    installed = env.ck("antigravity", "install", "--json")
    assert installed.returncode == 0, "ck antigravity install failed:\n%s%s" % (installed.stdout, installed.stderr)
    assert env.plugin_dir.is_dir(), "install left no plugin at %s" % env.plugin_dir
    _compare(env.plugin_dir, tmp_path)
