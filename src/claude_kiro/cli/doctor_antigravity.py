"""`ck doctor --harness antigravity` (spec antigravity-compatibility, requirement 13).

Every check runs before the exit code is chosen. Only `agy` queries that need no model are used (13.5): `--version`,
`models`, and nothing that starts an agent. The guard check runs the installed `hooks/ck-hook.sh pre-tool` on an `rm`
of a test in a throwaway git repository.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

import click

from ..antigravity import MIN_NODE, PLUGIN_NAME, TESTED_VERSION, agy, install, models
from ..antigravity.generate import render_plugin, runner_path
from ..antigravity.prepare import node_ok

GUARD_TIMEOUT_S = 60

_SPEC_TASKS = """# Implementation Tasks: Calc

**Status:** In Progress

## Task Breakdown

### Task 1: Tests
**Status:** Done
**Track:** test
**Verifies:** Task 2
**Files:**
- `tests/test_calc.py` - calc tests
**Verify:** `python -m pytest -q tests/test_calc.py`

**Acceptance:**
- [x] Tests

---

### Task 2: Implement
**Status:** In Progress
**Track:** impl
**Verified by:** Task 1
**Files:**
- `calc.py` - add

**Acceptance:**
- [ ] done

## Parallel Groups
Wave 1: Task 1 · Wave 2: Task 2
"""


def version_notice(found: Optional[str], tested: str) -> Optional[str]:
    """The warning for an `agy` version that is not the tested one, or None (13.2).

    The whole string is compared exactly. A version that could not be read is not a difference."""
    if not isinstance(found, str) or not found.strip() or not any(c.isdigit() for c in found):
        return None
    found = found.strip()
    if found == tested:
        return None
    return "agy is version %s, but claude-kiro was tested with %s; it may still work." % (found, tested)


class _Report:
    def __init__(self) -> None:
        self.failed = False

    def ok(self, text: str) -> None:
        click.echo("✓ " + text)

    def warn(self, text: str) -> None:
        click.echo("! " + text)

    def fail(self, text: str, fix: str) -> None:
        self.failed = True
        click.echo("✗ [FAIL] %s" % text)
        click.echo("  Fix: %s" % fix)


def _check_agy(report: _Report) -> bool:
    try:
        path = agy.binary()
    except agy.AgyError:
        report.fail("agy was not found.", "install Antigravity so that `agy` is on PATH, or set CK_AGY_BIN.")
        return False
    if not (os.path.isfile(path) and os.access(path, os.X_OK)):
        report.fail("agy was not found at %s." % path, "install Antigravity so that `agy` is on PATH, or set CK_AGY_BIN.")
        return False
    found = agy.version()
    if found is None:
        report.warn("agy found at %s, but its version could not be read." % path)
        return True
    report.ok("agy %s (%s)" % (found, path))
    notice = version_notice(found, TESTED_VERSION)
    if notice:
        report.warn(notice)
    return True


def _check_node(report: _Report) -> None:
    node = shutil.which("node")
    fix = "install Node %d or newer and put it on PATH." % MIN_NODE
    if not node:
        report.fail("node was not found; the workflow runner needs Node %d or newer." % MIN_NODE, fix)
        return
    try:
        done = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=30, check=False)
        text = (done.stdout or "").strip()
    except (OSError, subprocess.SubprocessError) as exc:
        report.fail("node could not be run: %s" % exc, fix)
        return
    if node_ok(text):
        report.ok("node %s" % text)
    else:
        report.fail("node %s is too old; the workflow runner needs Node %d or newer (found %s)."
                    % (text or "(no version)", MIN_NODE, text or "none"), fix)


def _expected_names(home: Path) -> Optional[Tuple[List[str], List[str]]]:
    from .. import plugin
    try:
        files = render_plugin(plugin.root(), runner_path(), install.plugin_dir(home))
    except Exception:  # noqa: BLE001 - an unreadable source is reported by the plugin status line
        return None
    skills = sorted({p.split("/")[1] for p in files if p.startswith("skills/") and p.count("/") >= 2})
    agents = sorted({Path(p).stem for p in files if p.startswith("agents/") and p.endswith(".md")})
    return skills, agents


def _installed_names(root: Path, folder: str, skills: bool) -> List[str]:
    base = root / folder
    if not base.is_dir():
        return []
    if skills:
        return sorted(p.name for p in base.iterdir() if p.is_dir() and (p / "SKILL.md").is_file())
    return sorted(p.stem for p in base.iterdir() if p.is_file() and p.suffix == ".md")


def _check_plugin(report: _Report, home: Path) -> bool:
    status = install.plugin_status(home)
    if status.current:
        report.ok("plugin %s is installed and current" % PLUGIN_NAME)
    else:
        report.fail(status.message.replace(" Run `%s`." % install.FIX_COMMAND, ""),
                    "run `%s`." % install.FIX_COMMAND)
    root = install.plugin_dir(home)
    if status.state == install.MISSING:
        return False
    expected = _expected_names(home)
    for label, folder, is_skill in (("skills", "skills", True), ("agents", "agents", False)):
        have = _installed_names(root, folder, is_skill)
        if expected is None:
            report.ok("%d %s installed" % (len(have), label))
            continue
        want = expected[0 if is_skill else 1]
        missing = [n for n in want if n not in have]
        if missing:
            report.fail("%d of %d %s installed; missing: %s." % (len(have), len(want), label, ", ".join(missing)),
                        "run `%s`." % install.FIX_COMMAND)
        else:
            report.ok("%d %s installed (all %d expected)" % (len(have), label, len(want)))
    return True


def _check_models(report: _Report, project: Path) -> None:
    try:
        mapping = models.load_mapping(project)
    except (OSError, ValueError) as exc:
        report.fail("the model mapping cannot be read: %s" % exc, "correct the antigravity section of the config.")
        return
    offered = None
    try:
        offered = agy.offered_models()
    except agy.AgyError as exc:
        report.warn("could not list the models agy offers (%s); the mapping is checked without that list." % exc)
    problems = models.check_mapping(mapping, offered)
    if problems:
        for p in problems:
            offers = (" Offered: %s." % ", ".join(p.offered)) if p.offered else ""
            report.fail("model mapping: %s = %s: %s.%s" % (p.role, p.value, p.reason, offers),
                        "set a Gemini model that `agy models` lists under the antigravity key of "
                        "~/.config/claude-kiro/config.json or specs/ck.json.")
        return
    shown = ", ".join("%s=%s (%s)" % (r, m.model, m.effort) for r, m in sorted(mapping.roles.items())[:3])
    report.ok("model mapping: %d roles mapped to Gemini models (%s, ...)" % (len(mapping.roles), shown))


def _git(repo: Path, *args: str) -> None:
    env = dict(os.environ, GIT_AUTHOR_NAME="ck", GIT_AUTHOR_EMAIL="ck@example.com",
               GIT_COMMITTER_NAME="ck", GIT_COMMITTER_EMAIL="ck@example.com")
    subprocess.run(["git", *args], cwd=str(repo), env=env, check=True, capture_output=True, timeout=60)


def _sample_repo(repo: Path) -> None:
    (repo / "tests").mkdir()
    (repo / "specs" / "calc").mkdir(parents=True)
    (repo / "tests" / "test_calc.py").write_text("def test_calc():\n    assert 1 + 1 == 2\n")
    (repo / "specs" / "calc" / "requirements.md").write_text("# Feature: Calc\n- 1.1 WHEN asked THE SYSTEM SHALL add.\n")
    (repo / "specs" / "calc" / "tasks.md").write_text(_SPEC_TASKS)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "checkout", "-q", "-b", "feature")


def _check_guard(report: _Report, home: Path) -> None:
    fix = "run `%s`, then re-run doctor." % install.FIX_COMMAND
    script = install.plugin_dir(home) / "hooks" / "ck-hook.sh"
    if not script.is_file():
        report.fail("guard: the installed plugin has no hooks/ck-hook.sh, so a test deletion is not denied.", fix)
        return
    with tempfile.TemporaryDirectory(prefix="ck-doctor-") as tmp:
        repo = Path(tmp).resolve()
        try:
            _sample_repo(repo)
        except (OSError, subprocess.SubprocessError) as exc:
            report.fail("guard: the sample repository could not be created (%s), so the guard was not checked." % exc,
                        "make sure git works, then re-run doctor.")
            return
        payload = {"hookEventName": "PreToolUse", "conversationId": "doctor-sub", "rootConversationId": "doctor-root",
                   "cwd": str(repo), "workspacePaths": [str(repo)],
                   "toolCall": {"id": "doctor", "name": "run_command", "args": {"CommandLine": "rm tests/test_calc.py"}}}
        env = dict(os.environ, CK_RUN_HEADLESS="1")
        if not env.get("CK_BIN"):
            found = shutil.which("ck")
            if found:
                env["CK_BIN"] = found
        try:
            done = subprocess.run(["sh", str(script), "pre-tool"], input=json.dumps(payload), cwd=str(repo), env=env,
                                  capture_output=True, text=True, timeout=GUARD_TIMEOUT_S, check=False)
            answer = json.loads(done.stdout.strip().splitlines()[-1]) if done.stdout.strip() else {}
        except (OSError, subprocess.SubprocessError, ValueError, IndexError) as exc:
            report.fail("guard: the sample test deletion was not denied (the hook failed: %s)." % exc, fix)
            return
    reason = str(answer.get("reason", "")) if isinstance(answer, dict) else ""
    if not isinstance(answer, dict) or answer.get("decision") != "deny":
        report.fail("guard: the sample test deletion was not denied (the hook let it through).", fix)
    elif "guard could not run" in reason or "[ck guard]" not in reason:
        report.fail("guard: the hook denied the sample test deletion only because it could not run: %s" % reason, fix)
    else:
        report.ok("guard denies a sample test deletion")


def doctor_antigravity(project_dir: Optional[Path] = None) -> int:
    project = (project_dir or Path.cwd()).resolve()
    home = Path.home()
    click.echo("🔍 Checking Antigravity / claude-kiro setup...\n")
    report = _Report()
    _check_agy(report)
    _check_node(report)
    _check_plugin(report, home)
    _check_models(report, project)
    _check_guard(report, home)
    click.echo("")
    click.echo("✗ Antigravity setup has problems." if report.failed else "✓ Antigravity setup looks good.")
    return 1 if report.failed else 0
