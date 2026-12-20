"""Registration of the research agents, roles, hook, workflow and vendoring (TC-26, 27, 31, 34, 56, 82, 84).

Reads the real agent files, hooks.json, HOOK_SETTINGS, vendor_files() and this repo's `.claude/` copies.
Nothing under test is copied into the test; project modules are imported inside the test bodies so that a
missing implementation fails the test, not collection.
"""

import json
import os
import re
from pathlib import Path

import pytest
from click.testing import CliRunner

from research_helpers import research_project

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugin"
GUARD_MARKER = ".ck/research/active"


def frontmatter(text: str) -> dict:
    head = text.split("---")[1]
    out = {}
    for line in head.strip().splitlines():
        if ": " in line:
            key, value = line.split(": ", 1)
            out[key.strip()] = value.strip()
    return out


def agent_text(name: str) -> str:
    path = PLUGIN / "agents" / f"{name}.md"
    assert path.exists(), f"agent {name} is not registered: plugin/agents/{name}.md does not exist"
    return path.read_text()


def body(name: str) -> str:
    return agent_text(name).split("---", 2)[2]


def tools(name: str) -> set:
    return {t.strip() for t in frontmatter(agent_text(name))["tools"].split(",")}


def ck(cwd: Path, *args: str):
    from claude_kiro.cli.main import cli

    old = os.getcwd()
    os.chdir(cwd)
    try:
        return CliRunner().invoke(cli, list(args))
    finally:
        os.chdir(old)


# --- TC-26 -------------------------------------------------------------------------------------

def test_tc26_verifier_tools_fetch_but_never_search_or_write_files():
    got = tools("verifier")
    assert "WebFetch" in got
    assert not got & {"WebSearch", "Write", "MultiEdit", "Bash", "NotebookEdit"}, got


def test_tc26_researcher_tools_search_fetch_and_read_but_never_edit_or_run():
    got = tools("researcher")
    assert {"WebSearch", "WebFetch", "Read"} <= got
    assert not got & {"Edit", "MultiEdit", "Bash", "NotebookEdit"}, got


# --- TC-27 -------------------------------------------------------------------------------------

def test_tc27_verifier_body_refetches_only_the_cited_url_and_never_searches():
    text = body("verifier").lower()
    assert "re-fetch" in text or "refetch" in text
    assert re.search(r"only the url|only that url|only the cited", text), "must limit the re-fetch to the cited URL"
    assert re.search(r"never (use |run |do )?(a )?search|do not search|don't search|no search|never searches", text)
    assert re.search(r"never substitute|not substitute|don't substitute|do not substitute", text)


# --- TC-31 -------------------------------------------------------------------------------------

def test_tc31_ck_agents_lists_the_research_roles_and_set_changes_them(tmp_path, monkeypatch):
    monkeypatch.setenv("CK_CONFIG_HOME", str(tmp_path / "prefs"))
    project = tmp_path / "proj"
    (project / "specs").mkdir(parents=True)

    def roles():
        out = ck(project, "agents", "--json")
        assert out.exit_code == 0, out.output
        return json.loads(out.output)["roles"]

    r = roles()
    assert "researcher" in r and "verifier" in r, f"ck agents does not list the research roles: {sorted(r)}"
    assert (r["researcher"]["model"], r["researcher"]["effort"]) == ("sonnet", "medium")
    assert (r["verifier"]["model"], r["verifier"]["effort"]) == ("sonnet", "high")
    assert ck(project, "agents", "set", "researcher.model", "opus").exit_code == 0
    assert ck(project, "agents", "set", "researcher.effort", "high").exit_code == 0
    r = roles()
    assert (r["researcher"]["model"], r["researcher"]["effort"]) == ("opus", "high")
    assert (r["verifier"]["model"], r["verifier"]["effort"]) == ("sonnet", "high")


# --- TC-34 -------------------------------------------------------------------------------------

def test_tc34_researcher_body_names_only_its_finding_file_as_a_write_target():
    text = body("researcher")
    assert "specs/<f>/research/R<n>.md" in text or "research/R<n>.md" in text
    paths = set(re.findall(r"[\w<>./-]+\.(?:md|json|jsonl)\b", text))
    allowed = [p for p in paths if p.endswith("research/R<n>.md")]
    assert allowed, paths
    for p in paths - set(allowed):
        # any other file the body names is read, not written: it must not sit next to a write verb
        for line in text.splitlines():
            if p in line and not re.search(r"\b(never|do not|don't|not|only read)\b", line, re.I):
                assert not re.search(r"\b(write|edit|create|append|save|update|add to)\b", line, re.I), (p, line)


# --- TC-56 -------------------------------------------------------------------------------------

def _hooks_json():
    return json.loads((PLUGIN / "hooks/hooks.json").read_text())["hooks"]


def _research_groups(event):
    return [g for g in _hooks_json().get(event, []) if any("research-ledger" in h["command"] for h in g["hooks"])]


def test_tc56_hooks_json_runs_the_research_hook_through_the_fast_shim():
    pre, post = _research_groups("PreToolUse"), _research_groups("PostToolUse")
    assert len(pre) == 1 and len(post) == 1, "hooks.json has no research-ledger PreToolUse/PostToolUse group"
    assert set(pre[0]["matcher"].split("|")) == {"WebFetch", "WebSearch", "Read"}
    assert post[0]["matcher"] == "WebFetch"
    for group in (pre[0], post[0]):
        assert [h["command"] for h in group["hooks"]] == ['"${CLAUDE_PLUGIN_ROOT}/bin/ck-research-hook" --hook research-ledger --plugin-hook']
    assert os.access(PLUGIN / "bin/ck-research-hook", os.X_OK)


def test_tc56_hook_settings_carry_research_ledger_with_the_marker_guard():
    from claude_kiro.cli.runner import HOOK_SETTINGS

    specs = [s for s in HOOK_SETTINGS if s["hook"] == "research-ledger"]
    assert sorted(s["event"] for s in specs) == ["PostToolUse", "PreToolUse"], "HOOK_SETTINGS has no research-ledger entries"
    by_event = {s["event"]: s for s in specs}
    assert set(by_event["PreToolUse"]["matcher"].split("|")) == {"WebFetch", "WebSearch", "Read"}
    assert by_event["PostToolUse"]["matcher"] == "WebFetch"
    for s in specs:
        command = s["command"]
        assert command != "ck --hook research-ledger"
        assert GUARD_MARKER in command and "exec ck --hook research-ledger" in command


def test_tc56_install_twice_leaves_one_entry_per_event_and_status_reports_it():
    from claude_kiro.cli.runner import HOOK_SETTINGS, configured_hooks, install_hook_settings

    settings = install_hook_settings(install_hook_settings({}))
    for event in ("PreToolUse", "PostToolUse"):
        entries = [h for g in settings["hooks"][event] for h in g["hooks"] if "research-ledger" in h["command"]]
        assert len(entries) == 1, f"{event}: expected one research-ledger entry, got {entries}"
        want = next(s for s in HOOK_SETTINGS if s["hook"] == "research-ledger" and s["event"] == event)
        assert entries[0]["command"] == want["command"]
    found = configured_hooks(settings)
    assert "research-ledger" in found["PreToolUse"] and "research-ledger" in found["PostToolUse"]


def test_tc56_switch_to_plugin_mode_removes_both_research_entries(tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    (project / "pyproject.toml").write_text("[project]\nname='p'\n")
    (project / "uv.lock").write_text("")
    assert ck(project, "init", "--vendor", "--no-allow-workflow").exit_code == 0
    settings = project / ".claude/settings.local.json"
    assert "research-ledger" in settings.read_text(), "ck init --vendor installed no research-ledger hook"
    out = ck(project, "upgrade", "--plugin")
    assert out.exit_code == 0, out.output
    assert not settings.exists() or "research-ledger" not in settings.read_text()


# --- TC-82 -------------------------------------------------------------------------------------

def test_tc82_vendor_files_carry_the_research_command_workflow_and_agent_types():
    from claude_kiro import agents as ag
    from claude_kiro import plugin as pl

    files = pl.vendor_files()
    assert ".claude/commands/spec/research.md" in files, "research.md is not registered for vendoring"
    assert ".claude/workflows/spec-research.js" in files, "spec-research.js is not registered for vendoring"
    assert files[".claude/workflows/spec-research.js"] == (PLUGIN / "workflows/spec-research.js").read_text()
    types = ag.agent_type_files(ag.resolve(REPO)["roles"])
    assert "ck-researcher.md" in types and "ck-verifier.md" in types, "researcher/verifier are not registered as agent types"
    assert ag.GENERATED_MARK in types["ck-researcher.md"]


def test_tc82_this_repos_dogfood_copies_include_the_research_files():
    from claude_kiro import agents as ag
    from claude_kiro import plugin as pl

    drift = []
    assert ".claude/workflows/spec-research.js" in pl.vendor_files(), "spec-research.js is not registered for vendoring"
    for target in (".claude/commands/spec/research.md", ".claude/workflows/spec-research.js"):
        path = REPO / target
        if not path.exists() or path.read_text() != pl.vendor_files().get(target):
            drift.append(target)
    types = ag.agent_type_files(ag.resolve(REPO)["roles"])
    for name in ("ck-researcher.md", "ck-verifier.md"):
        path = REPO / ag.AGENTS_DIR / name
        if not path.exists() or path.read_text() != types.get(name):
            drift.append(f"{ag.AGENTS_DIR}/{name}")
    assert not drift, f"re-vendor this repo (`uv run ck vendor`): {drift}"


# --- TC-84 -------------------------------------------------------------------------------------

def test_tc84_ck_run_dry_run_still_denies_webfetch(tmp_path, monkeypatch):
    import shutil

    real = shutil.which
    monkeypatch.setattr(shutil, "which", lambda n, *a, **k: f"/usr/bin/{n}" if n in ("bwrap", "socat") else real(n, *a, **k))
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    proj = research_project(
        tmp_path, tasks_md="# Tasks\n\n### Task 1: a\n**Status:** Not Started\n**Dependencies:** None\n")
    out = ck(proj.root, "run", "demo", "--dry-run", "--json")
    assert out.exit_code == 0, out.output
    argv = json.loads(out.output)["argv"]
    denied = argv[argv.index("--disallowedTools") + 1].split(",")
    assert "WebFetch" in denied
    allowed = argv[argv.index("--allowedTools") + 1].split(",")
    assert not any(r.startswith("WebFetch") for r in allowed)
