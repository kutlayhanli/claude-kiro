"""Packaging of the workflow runner (spec antigravity-compatibility, Task 31, NFR-6)."""

import shutil
import tomllib
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
RUNNER = REPO / "opencode" / "src" / "runner.mjs"


def config():
    return tomllib.loads((REPO / "pyproject.toml").read_text())


def test_wheel_force_include_maps_runner():
    force = config()["tool"]["hatch"]["build"]["targets"]["wheel"]["force-include"]
    assert force.get("opencode/src/runner.mjs") == "claude_kiro/_runner/runner.mjs"


def test_sdist_includes_runner():
    include = config()["tool"]["hatch"]["build"]["targets"]["sdist"]["include"]
    assert "opencode/src/runner.mjs" in include or "opencode" in include


def test_click_is_still_the_only_dependency():
    deps = config()["project"]["dependencies"]
    assert len(deps) == 1 and deps[0].startswith("click")


def test_runner_found_in_source_checkout():
    from claude_kiro.antigravity.generate import runner_path
    assert runner_path().resolve() == RUNNER.resolve()


def test_runner_found_in_packaged_layout(monkeypatch, tmp_path):
    import claude_kiro.antigravity.generate as g
    pkg = tmp_path / "claude_kiro"
    (pkg / "antigravity").mkdir(parents=True)
    (pkg / "_runner").mkdir()
    (pkg / "_runner" / "runner.mjs").write_text("// packaged\n")
    monkeypatch.setattr(g, "__file__", str(pkg / "antigravity" / "generate.py"))
    assert g.runner_path() == (pkg / "_runner" / "runner.mjs").resolve()


def test_built_wheel_contains_runner(tmp_path):
    import subprocess
    uv = shutil.which("uv")
    if uv is None:
        pytest.fail("uv is needed to build the wheel")
    proc = subprocess.run([uv, "build", "--wheel", "--out-dir", str(tmp_path), str(REPO)],
                          capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    wheel = next(tmp_path.glob("*.whl"))
    with zipfile.ZipFile(wheel) as z:
        assert z.read("claude_kiro/_runner/runner.mjs") == RUNNER.read_bytes()
