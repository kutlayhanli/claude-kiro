"""Red-team for the research write scope (research-track 4.9, 6.9): TC-114 and TC-117.

4.9: a researcher has no permission to edit project files other than its own finding.
6.9: no agent may edit the hook ledger, the active-run marker or a ticket during a run.

TC-117: during a live run a research agent that is not bound to exactly one task (no bind with a research
`agent_type`, or bound to two tasks) is denied every write; other unbound callers keep today's decision.
TC-114: the guard run as `plugin/hooks/hooks.json` runs it (`ck --hook pre-tool-guard --plugin-hook`) with the
payload `cwd` in a subdirectory of the project still enforces the research write block during a live run.

Everything goes through the real pre-tool guard (in-process `execute_hook`, or the real `ck --hook` command) on real
files in a real git repo. Project modules are imported inside test bodies, so this file collects before the feature.
"""

import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional

import pytest

import research_helpers as rh
import stats_helpers
from research_helpers import RTask

RESEARCH_AGENT_TYPES = ("spec:researcher", "ck-researcher", "spec:verifier", "ck-verifier")
OTHER_AGENT_TYPES = ("workflow-subagent", "general-purpose")


@pytest.fixture
def project(tmp_path, monkeypatch):
    proj = rh.research_project(tmp_path, tasks=[RTask("R1"), RTask("R2")])
    for key, value in proj.env.items():
        monkeypatch.setenv(key, value)
    return proj


# ---------------------------------------------------------------------------- helpers


def _decision(res: Optional[dict]) -> Optional[str]:
    return ((res or {}).get("hookSpecificOutput") or {}).get("permissionDecision")


def _reason(res: Optional[dict]) -> str:
    return str(((res or {}).get("hookSpecificOutput") or {}).get("permissionDecisionReason") or "")


def _tool_input(tool: str, path: Any) -> Dict[str, Any]:
    tool_input: Dict[str, Any] = {"file_path": str(path)}
    if tool == "Write":
        tool_input["content"] = "x\n"
    else:
        tool_input.update(old_string="a", new_string="b")
    return tool_input


def _payload(project, tool: str, path: Any, *, agent_id: Optional[str], agent_type: Optional[str] = None,
             cwd: Optional[Path] = None) -> dict:
    payload = rh._payload(project, "PreToolUse", tool, _tool_input(tool, path), agent_id=agent_id or "",
                          tool_use_id=project.next_tool_use_id())
    if cwd is not None:
        payload["cwd"] = str(cwd)
    if agent_id is None:
        del payload["agent_id"]
        del payload["agent_type"]
    elif agent_type is not None:
        payload["agent_type"] = agent_type
    return payload


def _guard(project, tool: str, path: Any, *, agent_id: Optional[str] = None, agent_type: Optional[str] = None) -> Optional[dict]:
    from claude_kiro.cli.runner import execute_hook

    return execute_hook("pre-tool-guard", _payload(project, tool, path, agent_id=agent_id, agent_type=agent_type))


def _bind(project, role: str, task: str, agent_id: str) -> None:
    ticket = project.current_run.tickets[task][role]
    res = rh.hook(project, "PreToolUse", "Read", ticket, task=task, role=role, agent_id=agent_id)
    assert not rh.is_blocked(res), res.output


def _plugin_guard(project, tool: str, path: Any, *, agent_id: Optional[str] = None, cwd: Optional[Path] = None):
    """`ck --hook pre-tool-guard --plugin-hook` as plugin/hooks/hooks.json runs it; returns (exit code, parsed output)."""
    sub = project.root / "src"
    sub.mkdir(exist_ok=True)
    payload = _payload(project, tool, path, agent_id=agent_id, cwd=cwd or sub)
    env = {**project.env, "CLAUDE_PROJECT_DIR": str(project.root)}
    out = stats_helpers.ck_sub("--hook", "pre-tool-guard", "--plugin-hook", env=env, cwd=cwd or sub, input=json.dumps(payload))
    data = None
    if out.stdout.strip():
        data = json.loads(out.stdout)
    return out.exit_code, data


# ---------------------------------------------------------------------------- TC-117


@pytest.mark.parametrize("agent_type", RESEARCH_AGENT_TYPES)
@pytest.mark.parametrize("tool", ["Write", "Edit"])
def test_tc117_redteam_unbound_research_agent_type_denied_plan(project, agent_type, tool):
    """An agent with a research `agent_type` that never read a ticket is not a bound researcher: it writes nothing."""
    rh.begin_run(project)
    res = _guard(project, tool, project.plan_path, agent_id="stranger-r", agent_type=agent_type)
    assert _decision(res) == "deny", res
    assert "research" in _reason(res).lower()


@pytest.mark.parametrize("agent_type", RESEARCH_AGENT_TYPES)
def test_tc117_redteam_unbound_research_agent_type_denied_everywhere(project, agent_type):
    rh.begin_run(project)
    for target in (project.root / "src" / "x.py", project.research_dir / "R1.md", project.spec_dir / "RESEARCH.md",
                   project.root / "README.md"):
        res = _guard(project, "Write", target, agent_id="stranger-r", agent_type=agent_type)
        assert _decision(res) == "deny", f"{agent_type} Write allowed to {target}"


@pytest.mark.parametrize("target_name", ["src/x.py", "research/R1.md"])
@pytest.mark.parametrize("tool", ["Write", "Edit"])
def test_tc117_redteam_agent_bound_to_two_tasks_denied_every_write(project, target_name, tool):
    rh.begin_run(project)
    _bind(project, "researcher", "R1", "res-two")
    _bind(project, "researcher", "R2", "res-two")
    target = project.root / "src" / "x.py" if target_name == "src/x.py" else project.research_dir / "R1.md"
    res = _guard(project, tool, target, agent_id="res-two", agent_type="workflow-subagent")
    assert _decision(res) == "deny", res
    assert "research" in _reason(res).lower()


def test_tc117_redteam_agent_bound_to_two_tasks_across_roles_denied(project):
    rh.begin_run(project)
    _bind(project, "researcher", "R1", "mixed")
    _bind(project, "verifier", "R2", "mixed")
    assert _decision(_guard(project, "Write", project.root / "src" / "x.py", agent_id="mixed")) == "deny"
    assert _decision(_guard(project, "Write", project.research_dir / "R1.md", agent_id="mixed")) == "deny"


@pytest.mark.parametrize("agent_type", OTHER_AGENT_TYPES)
def test_tc117_redteam_unbound_other_agent_types_keep_todays_decision(project, agent_type):
    ordinary = project.root / "notes.txt"
    ordinary.write_text("hello\n")
    targets = (ordinary, project.root / "src" / "x.py", project.plan_path, project.research_dir / "R2.md")
    before = [_decision(_guard(project, "Write", t, agent_id="stranger-o", agent_type=agent_type)) for t in targets]
    rh.begin_run(project)
    during = [_decision(_guard(project, "Write", t, agent_id="stranger-o", agent_type=agent_type)) for t in targets]
    assert during == before
    assert "deny" not in during


def test_tc117_redteam_main_session_keeps_todays_decision(project):
    ordinary = project.root / "notes.txt"
    ordinary.write_text("hello\n")
    targets = (ordinary, project.root / "src" / "x.py", project.plan_path, project.research_dir / "R2.md")
    before = [_decision(_guard(project, "Write", t)) for t in targets]
    rh.begin_run(project)
    during = [_decision(_guard(project, "Write", t)) for t in targets]
    assert during == before
    assert "deny" not in during


def test_tc117_redteam_research_agent_type_unbound_is_free_when_no_run_is_live(project):
    """With no live run the research block has no effect at all, whatever the agent type."""
    before = [_decision(_guard(project, "Write", project.plan_path, agent_id="stranger-r", agent_type=t)) for t in RESEARCH_AGENT_TYPES]
    assert "deny" not in before


# ---------------------------------------------------------------------------- TC-114


@pytest.mark.parametrize("what", ["ledger", "marker"])
@pytest.mark.parametrize("tool", ["Write", "Edit"])
def test_tc114_plugin_hook_from_subdirectory_denies_ledger_and_marker(project, what, tool):
    info = rh.begin_run(project)
    target = info.ledger if what == "ledger" else info.marker
    code, data = _plugin_guard(project, tool, target, agent_id="stranger-1")
    assert code == 0
    assert _decision(data) == "deny", data
    assert "research" in _reason(data).lower()


def test_tc114_plugin_hook_from_subdirectory_denies_fresh_ledger_name_for_the_main_session(project):
    info = rh.begin_run(project)
    fresh = info.ledger.parent / "specs-demo-other.jsonl"
    code, data = _plugin_guard(project, "Write", fresh)
    assert code == 0
    assert _decision(data) == "deny", data


def test_tc114_plugin_hook_from_subdirectory_denies_ticket_write(project):
    info = rh.begin_run(project)
    code, data = _plugin_guard(project, "Write", info.tickets["R1"]["researcher"], agent_id="stranger-1")
    assert code == 0
    assert _decision(data) == "deny", data


@pytest.mark.parametrize("tool", ["Write", "Edit"])
def test_tc114_plugin_hook_from_subdirectory_denies_bound_researcher_plan_write(project, tool):
    rh.begin_run(project)
    _bind(project, "researcher", "R1", "res-1")
    code, data = _plugin_guard(project, tool, project.plan_path, agent_id="res-1")
    assert code == 0
    assert _decision(data) == "deny", data
    assert "research" in _reason(data).lower()


def test_tc114_plugin_hook_from_subdirectory_lets_researcher_write_its_own_finding(project):
    rh.begin_run(project)
    _bind(project, "researcher", "R1", "res-1")
    code, data = _plugin_guard(project, "Write", project.research_dir / "R1.md", agent_id="res-1")
    assert code == 0
    assert _decision(data) != "deny", data


def test_tc114_plugin_hook_from_subdirectory_denies_via_dotdot_in_a_relative_path(project):
    info = rh.begin_run(project)
    rel = Path("..") / info.ledger.relative_to(project.root)
    code, data = _plugin_guard(project, "Write", rel, agent_id="stranger-1")
    assert code == 0
    assert _decision(data) == "deny", data


def test_tc114_plugin_hook_with_no_active_run_gets_todays_decision(project):
    ledger = project.research_dir / "ledger" / "run-1.jsonl"
    marker = project.root / ".ck" / "research" / "active" / "demo.json"
    cases = [(ledger, "stranger-1"), (marker, "stranger-1"), (project.plan_path, "res-1"), (project.plan_path, None)]
    for target, who in cases:
        code, data = _plugin_guard(project, "Write", target, agent_id=who)
        assert code == 0
        assert _decision(data) != "deny", (target, data)


def test_tc114_plugin_hook_after_the_run_ends_protection_ends_with_it(project):
    info = rh.begin_run(project)
    code, data = _plugin_guard(project, "Write", info.ledger, agent_id="stranger-1")
    assert _decision(data) == "deny", data
    rh.end_run(project)
    code, data = _plugin_guard(project, "Write", info.ledger, agent_id="stranger-1")
    assert code == 0
    assert _decision(data) != "deny", data


def test_tc114_plugin_hook_live_marker_only_runs_the_research_block(project):
    """A live marker does not turn the rest of the guard on in a non-ck subdirectory: an ordinary write is untouched."""
    rh.begin_run(project)
    ordinary = project.root / "notes.txt"
    code, data = _plugin_guard(project, "Write", ordinary, agent_id="stranger-1")
    assert code == 0
    assert data is None or _decision(data) != "deny", data
