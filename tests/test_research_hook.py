"""Research-ledger hook tests (Task 22): TC-48..TC-55, TC-57..TC-59, TC-64, TC-99, TC-100.

Every case sends Claude Code-shaped JSON to the real `ck --hook research-ledger` (a subprocess; `hook_inproc` only for
the bulk calls of TC-64), with runs begun through `ck progress begin --kind research`. Where a case says a claim "fails
the gate" it calls the seam `research_gate.evaluate_task` on the real finding and the real hook ledger. Nothing in the
project is mocked; project modules are imported inside the test bodies so the file collects before they exist.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import pytest

import research_helpers as rh
import stats_helpers
from research_helpers import Claim, RTask, Source

pytestmark = pytest.mark.usefixtures("no_network")

REPO = Path(__file__).resolve().parent.parent
ROOT_USER = hasattr(os, "geteuid") and os.geteuid() == 0


@pytest.fixture(autouse=True)
def _no_ambient_project_dir(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.delenv("CLAUDE_PLUGIN_ROOT", raising=False)
    monkeypatch.delenv("CK_BIN", raising=False)


# --------------------------------------------------------------------------- local helpers


def url_of(task: str, n: int = 1) -> str:
    return f"https://example.test/{task.lower()}/page{n}"


def begun(tmp_path: Any, tasks: Optional[Sequence[RTask]] = None, **kw: Any) -> rh.ResearchProject:
    proj = rh.research_project(tmp_path, tasks=tasks, **kw)
    rh.begin_run(proj)
    return proj


def events(proj: rh.ResearchProject) -> List[dict]:
    run = proj.current_run
    assert run is not None, "no active run"
    return rh._jsonl(rh.ledger_path(proj, run))


def of(proj: rh.ResearchProject, kind: str) -> List[dict]:
    return [e for e in events(proj) if e.get("event") == kind]


def marker_json(proj: rh.ResearchProject) -> dict:
    return json.loads((proj.root / ".ck" / "research" / "active" / f"{proj.spec}.json").read_text())


def bind(proj: rh.ResearchProject, agent: str, task: str, role: str = "researcher") -> rh.HookResult:
    ticket = proj.current_run.tickets[task][role]
    return rh._run_hook_sub(proj, rh._payload(proj, "PreToolUse", "Read", {"file_path": ticket}, agent_id=agent,
                                              tool_use_id=proj.next_tool_use_id()))


def pre(proj: rh.ResearchProject, agent: str, tool: str = "WebFetch", url: Optional[str] = None,
        query: Optional[str] = None) -> rh.HookResult:
    return rh._run_hook_sub(proj, rh._payload(proj, "PreToolUse", tool, rh._tool_input(tool, url, query), agent_id=agent,
                                              tool_use_id=proj.next_tool_use_id()))


def post(proj: rh.ResearchProject, agent: str, url: str, code: int = 200, *, tool_use_id: Optional[str] = None) -> rh.HookResult:
    return rh._run_hook_sub(proj, rh._payload(proj, "PostToolUse", "WebFetch", rh._tool_input("WebFetch", url, None), agent_id=agent,
                                              tool_use_id=tool_use_id or proj.next_tool_use_id(),
                                              tool_response=rh.fetch_response(url, code)))


def deny_text(res: rh.HookResult) -> str:
    out = (res.data or {}).get("hookSpecificOutput") or {}
    return str(out.get("permissionDecisionReason", "")) + res.stderr


def sources_fetched(proj: rh.ResearchProject, task: str, urls: Sequence[str]) -> Any:
    """The `sources-fetched` check of the real gate seam for a finding that cites `urls`, over the real hook ledger."""
    from claude_kiro import research_gate, research_ledger, research_tasks

    claims = [Claim(f"C{i}", f"claim {i}", (f"S{i}",)) for i, _ in enumerate(urls, start=1)]
    sources = [Source(f"S{i}", u, f"quote {i}") for i, u in enumerate(urls, start=1)]
    path = rh.write_finding(proj, task, claims=claims, sources=sources, verdicts=[])
    doc = research_tasks.parse_research_tasks_text(proj.tasks_path.read_text())
    rtask = next(t for t in doc.tasks if t.id == task)
    ledger_events, error = research_ledger.read_ledger(rh.ledger_path(proj, proj.current_run))
    ev = research_gate.evaluate_task(rtask, path.read_text(), ledger_events, error, frozenset({"D1", "D2", "D3"}))
    return next(c for c in ev.checks if c.name.endswith("sources-fetched"))


# --------------------------------------------------------------------------- TC-48


def test_tc48_attributed_post_fetch_is_one_result_record_and_seq_rises(tmp_path):
    proj = begun(tmp_path)
    url = url_of("R1")
    first = rh.hook(proj, "PostToolUse", "WebFetch", url, task="R1", agent_id="agent-a")
    assert first.exit_code == 0, first.output
    results = of(proj, "result")
    assert len(results) == 1
    rec = results[0]
    assert (rec.get("finalUrl") or rec.get("url")) == url
    assert rec["code"] == 200 and rec["ok"] is True
    assert rec["agentId"] == "agent-a" and rec["task"] == "R1"
    assert isinstance(rec["seq"], int)
    rh.hook(proj, "PostToolUse", "WebFetch", url_of("R1", 2), task="R1", agent_id="agent-a")
    results = of(proj, "result")
    assert len(results) == 2 and results[1]["seq"] > results[0]["seq"]
    assert rh.status(proj, proj.current_run)["fetches"] == 2


# --------------------------------------------------------------------------- TC-49


def test_tc49_control_a_200_fetch_proves_the_source(tmp_path):
    proj = begun(tmp_path)
    url = url_of("R1")
    res = rh.hook(proj, "PreToolUse", "WebFetch", url, task="R1", agent_id="agent-a", code=200)
    assert not rh.is_blocked(res) and res.post is not None
    assert [e["ok"] for e in of(proj, "result")] == [True]
    assert sources_fetched(proj, "R1", [url]).ok is True


@pytest.mark.parametrize("code", [404, 500, 301])
def test_tc49_non_success_code_is_no_proof(tmp_path, code):
    proj = begun(tmp_path)
    url = url_of("R1")
    rh.hook(proj, "PreToolUse", "WebFetch", url, task="R1", agent_id="agent-a", code=code)
    assert not any(e.get("ok") is True for e in events(proj))
    assert sources_fetched(proj, "R1", [url]).ok is False


def test_tc49_missing_tool_response_is_no_proof(tmp_path):
    proj = begun(tmp_path)
    url = url_of("R1")
    rh.hook(proj, "PreToolUse", "WebFetch", url, task="R1", agent_id="agent-a", response=False)
    payload = rh._payload(proj, "PostToolUse", "WebFetch", rh._tool_input("WebFetch", url, None), agent_id="agent-a",
                          tool_use_id=proj.next_tool_use_id())
    assert "tool_response" not in payload
    res = rh._run_hook_sub(proj, payload)
    assert res.exit_code == 0, res.output
    assert not any(e.get("ok") is True for e in events(proj))
    assert sources_fetched(proj, "R1", [url]).ok is False


def test_tc49_blocked_pre_tool_use_has_no_post_and_no_proof(tmp_path):
    proj = begun(tmp_path, [RTask("R1", cap=1)])
    rh.hook(proj, "PreToolUse", "WebFetch", url_of("R1", 1), task="R1", agent_id="agent-a", response=False)
    blocked_url = url_of("R1", 2)
    res = rh.hook(proj, "PreToolUse", "WebFetch", blocked_url, task="R1", agent_id="agent-a", response=True)
    assert rh.is_blocked(res) and res.post is None
    assert not any(e.get("ok") is True for e in events(proj))
    assert sources_fetched(proj, "R1", [blocked_url]).ok is False


# --------------------------------------------------------------------------- TC-50


def test_tc50_third_call_over_a_cap_of_two_is_denied_before_it_runs(tmp_path):
    proj = begun(tmp_path, [RTask("R1", cap=2)])
    results = [rh.hook(proj, "PreToolUse", "WebFetch", url_of("R1", n), task="R1", agent_id="agent-a", response=False)
               for n in (1, 2, 3)]
    assert [rh.is_blocked(r) for r in results] == [False, False, True]
    reason = deny_text(results[2])
    assert "R1" in reason and "cap" in reason and "2" in reason, reason
    assert len(of(proj, "call")) == 2 and len(of(proj, "blocked")) == 1


# --------------------------------------------------------------------------- TC-51


def test_tc51_unattributed_and_ambiguous_calls_count_but_prove_nothing(tmp_path):
    proj = begun(tmp_path, [RTask("R1"), RTask("R2")])
    url_a, url_b = url_of("R1"), url_of("R2")
    none_bound = rh.hook(proj, "PreToolUse", "WebFetch", url_a, agent_id="agent-none")
    both_bound = rh.hook(proj, "PreToolUse", "WebFetch", url_b, tasks=("R1", "R2"), agent_id="agent-both")
    assert not rh.is_blocked(none_bound) and not rh.is_blocked(both_bound)
    calls = of(proj, "call")
    assert len(calls) == 2 and all(c.get("task") is None for c in calls)
    state = rh.status(proj, proj.current_run)
    assert state["total"] == 2 and state["unattributed"] == 2 and state["used"] == {}
    assert sources_fetched(proj, "R1", [url_a, url_b]).ok is False
    assert sources_fetched(proj, "R2", [url_b]).ok is False


# --------------------------------------------------------------------------- TC-52


def test_tc52_verifier_calls_count_toward_the_task_cap(tmp_path):
    proj = begun(tmp_path, [RTask("R1", cap=2)])
    url = url_of("R1")
    researcher = rh.hook(proj, "PreToolUse", "WebFetch", url, task="R1", role="researcher", agent_id="researcher-1")
    assert not rh.is_blocked(researcher)
    # the verifier may fetch only cited URLs, so the finding exists first
    rh.write_finding(proj, "R1", claims=[Claim("C1", "claim", ("S1",))], sources=[Source("S1", url, "quote")], verdicts=None)
    verifier = [rh.hook(proj, "PreToolUse", "WebFetch", url, task="R1", role="verifier", agent_id="verifier-1", response=False)
                for _ in range(2)]
    assert [rh.is_blocked(r) for r in verifier] == [False, True]
    assert "R1" in deny_text(verifier[1])
    calls = of(proj, "call")
    assert [(c["task"], c["role"]) for c in calls] == [("R1", "researcher"), ("R1", "verifier")]


# --------------------------------------------------------------------------- TC-53


def _tree(proj: rh.ResearchProject) -> dict:
    return rh.snapshot_tree(proj.root, proj.env["XDG_DATA_HOME"], proj.env["CK_CONFIG_HOME"], proj.env["CLAUDE_CONFIG_DIR"])


def _all_payloads(proj: rh.ResearchProject, ticket: str) -> List[dict]:
    out: List[dict] = []
    for agent in ("agent-plain", "agent-ticket"):
        for tool, tool_input in (("WebFetch", rh._tool_input("WebFetch", url_of("R1"), None)),
                                 ("WebSearch", rh._tool_input("WebSearch", None, "what is it")),
                                 ("Read", {"file_path": ticket if agent == "agent-ticket" else "/etc/hostname"})):
            out.append(rh._payload(proj, "PreToolUse", tool, tool_input, agent_id=agent, tool_use_id=proj.next_tool_use_id()))
        out.append(rh._payload(proj, "PostToolUse", "WebFetch", rh._tool_input("WebFetch", url_of("R1"), None), agent_id=agent,
                               tool_use_id=proj.next_tool_use_id(), tool_response=rh.fetch_response(url_of("R1"))))
        out.append(rh._payload(proj, "PostToolUse", "WebSearch", rh._tool_input("WebSearch", None, "what is it"), agent_id=agent,
                               tool_use_id=proj.next_tool_use_id(), tool_response={"results": []}))
    return out


@pytest.mark.parametrize("how", ["never-begun", "begun-then-ended"])
def test_tc53_no_active_run_passes_everything_through_and_writes_nothing(tmp_path, how):
    proj = rh.research_project(tmp_path)
    ticket = str(proj.root / ".ck" / "research" / proj.spec / "run" / "tickets" / "R1.researcher.md")
    if how == "begun-then-ended":
        info = rh.begin_run(proj)
        ticket = info.tickets["R1"]["researcher"]
        ended = rh.end_run(proj)
        assert ended.exit_code == 0, ended.output
    before = _tree(proj)
    for payload in _all_payloads(proj, ticket):
        res = rh._run_hook_sub(proj, payload)
        assert res.exit_code == 0 and res.stdout == "", (payload["hook_event_name"], payload["tool_name"], res.output)
    assert _tree(proj) == before


# --------------------------------------------------------------------------- TC-54


@pytest.mark.skipif(ROOT_USER, reason="chmod does not stop root")
def test_tc54_unwritable_ledger_reports_and_leaves_no_success_record(tmp_path):
    proj = begun(tmp_path)
    url = url_of("R1")
    allowed = rh.hook(proj, "PreToolUse", "WebFetch", url, task="R1", agent_id="agent-a", response=False)
    assert not rh.is_blocked(allowed)
    ledger = rh.ledger_path(proj, proj.current_run)
    ledger_dir = ledger.parent
    tool_use_id = proj.next_tool_use_id()
    ledger.chmod(0o444)
    ledger_dir.chmod(0o555)
    try:
        res = post(proj, "agent-a", url, 200, tool_use_id=tool_use_id)
    finally:
        ledger_dir.chmod(0o755)
        ledger.chmod(0o644)
    assert res.exit_code == 0, res.output
    context = ((res.data or {}).get("hookSpecificOutput") or {}).get("additionalContext", "")
    assert "research ledger write failed" in context, res.output
    assert not any(e.get("ok") is True for e in events(proj))
    assert sources_fetched(proj, "R1", [url]).ok is False


# --------------------------------------------------------------------------- TC-55


def test_tc55_two_specs_have_separate_ledgers_and_caps(tmp_path):
    alpha = rh.research_project(tmp_path, spec="alpha", tasks=[RTask("R1", cap=2)])
    beta = rh.ResearchProject.open(alpha.root, "beta", [RTask("R1", cap=2)])
    beta.spec_dir.mkdir(parents=True)
    beta.plan_path.write_text(rh.render_plan("beta", tasks=list(beta.tasks.values()), plan_decisions=("D1", "D2", "D3"),
                                             research_questions=("Q1",), research_section=True, status="Research planned",
                                             spend_cap=5.0))
    beta.tasks_path.write_text(rh.render_research_tasks("beta", list(beta.tasks.values())))
    stats_helpers.git(alpha.root, "add", "-A")
    stats_helpers.git(alpha.root, "commit", "-qm", "beta spec")
    rh.begin_run(alpha)
    rh.begin_run(beta)
    assert alpha.current_run.ledger != beta.current_run.ledger
    ua, ub = "https://example.test/alpha/only", "https://example.test/beta/only"
    assert not rh.is_blocked(rh.hook(alpha, "PreToolUse", "WebFetch", ua, task="R1", agent_id="agent-a"))
    assert not rh.is_blocked(rh.hook(beta, "PreToolUse", "WebFetch", ub, task="R1", agent_id="agent-b"))
    assert [e["finalUrl"] for e in of(alpha, "result")] == [ua]
    assert [e["finalUrl"] for e in of(beta, "result")] == [ub]
    assert rh.status(alpha, alpha.current_run)["fetches"] == 1 and rh.status(beta, beta.current_run)["fetches"] == 1
    # caps count separately: alpha reaches its cap of 2 without touching beta's count
    assert not rh.is_blocked(rh.hook(alpha, "PreToolUse", "WebFetch", ua + "2", task="R1", agent_id="agent-a", response=False))
    assert rh.is_blocked(rh.hook(alpha, "PreToolUse", "WebFetch", ua + "3", task="R1", agent_id="agent-a", response=False))
    assert not rh.is_blocked(rh.hook(beta, "PreToolUse", "WebFetch", ub + "2", task="R1", agent_id="agent-b", response=False))


# --------------------------------------------------------------------------- TC-57


def test_tc57_hook_allow_and_deny_equal_the_decide_call_seam(tmp_path):
    from claude_kiro import research_ledger as rl

    proj = begun(tmp_path, [RTask("R1", cap=2), RTask("R2", cap=3)], run_call_cap=6)
    cited_finding = rh.write_finding(proj, "R1", claims=[Claim("C1", "claim", ("S1",))],
                                     sources=[Source("S1", url_of("R1"), "quote")], verdicts=None)
    assert cited_finding.is_file()
    for agent, task, role in (("r1", "R1", "researcher"), ("v1", "R1", "verifier"), ("r2", "R2", "researcher")):
        bind(proj, agent, task, role)
    sequence = [("r1", "WebFetch", url_of("R1"), None), ("r1", "WebSearch", None, "q one"), ("r1", "WebFetch", url_of("R1", 2), None),
                ("v1", "WebSearch", None, "verifier search"), ("v1", "WebFetch", url_of("R1"), None),
                ("v1", "WebFetch", "https://example.test/uncited", None), ("r2", "WebFetch", url_of("R2"), None),
                ("loose", "WebFetch", url_of("R2", 2), None), ("r2", "WebSearch", None, "q two"), ("r2", "WebFetch", url_of("R2", 3), None),
                ("loose", "WebSearch", None, "q three"), ("r2", "WebFetch", url_of("R2", 4), None), ("loose", "WebFetch", url_of("R2", 5), None)]
    # a verifier's scope is the `cited` snapshot on its first verifier bind, never the live finding file
    v1_binds = [e for e in of(proj, "bind") if e.get("agentId") == "v1" and e.get("role") == "verifier"]
    assert v1_binds and v1_binds[0].get("cited") is not None, v1_binds
    verifier_scope = frozenset(rl.normalize_url(u) for u in v1_binds[0]["cited"])
    assert verifier_scope == frozenset({rl.normalize_url(url_of("R1"))}), verifier_scope
    seen = {"allow": 0, "deny": 0}
    for agent, tool, url, query in sequence:
        before = events(proj)
        meta = marker_json(proj)
        expected = rl.decide_call(rl.CallAttempt(tool=tool, url=url, query=query), rl.attribute_agent(before, agent),
                                  rl.counts_from_events(before), rl.RunCaps(by_task=meta["caps"], run_call_cap=meta["run_call_cap"]),
                                  verifier_scope)
        res = pre(proj, agent, tool, url, query)
        assert rh.is_blocked(res) == (not expected.allow), (agent, tool, url, query, expected, res.output)
        seen["allow" if expected.allow else "deny"] += 1
    assert seen["allow"] >= 4 and seen["deny"] >= 3, seen


# --------------------------------------------------------------------------- TC-58 / TC-59


def test_tc58_run_call_cap_counts_unattributed_calls(tmp_path):
    proj = begun(tmp_path, [RTask("R1", cap=10)], run_call_cap=3)
    bind(proj, "agent-a", "R1")
    verdicts = [pre(proj, "agent-a", "WebFetch", url_of("R1", 1)), pre(proj, "agent-a", "WebFetch", url_of("R1", 2)),
                pre(proj, "agent-loose", "WebFetch", url_of("R1", 3)), pre(proj, "agent-a", "WebFetch", url_of("R1", 4))]
    assert [rh.is_blocked(r) for r in verdicts] == [False, False, False, True]
    assert "cap" in deny_text(verdicts[3]) and "run" in deny_text(verdicts[3]), deny_text(verdicts[3])
    assert len(of(proj, "call")) == 3


def test_tc59_exactly_the_cap_of_mixed_calls_is_allowed(tmp_path):
    proj = begun(tmp_path, [RTask("R1", cap=5)])
    bind(proj, "agent-a", "R1")
    mixed = [("WebSearch", None, "q1"), ("WebFetch", url_of("R1", 1), None), ("WebSearch", None, "q2"),
             ("WebFetch", url_of("R1", 2), None), ("WebFetch", url_of("R1", 3), None)]
    results = [pre(proj, "agent-a", tool, url, query) for tool, url, query in mixed]
    assert not any(rh.is_blocked(r) for r in results), [r.output for r in results]
    assert len(of(proj, "call")) == 5
    assert rh.is_blocked(pre(proj, "agent-a", "WebFetch", url_of("R1", 4)))


# --------------------------------------------------------------------------- TC-64


def test_tc64_default_cap_from_the_depth_blocks_exactly_one_past_it(tmp_path):
    from claude_kiro.research_tasks import DEFAULT_CAPS

    cap = DEFAULT_CAPS["brief"]
    proj = begun(tmp_path, [RTask("R1", depth="brief", cap=None)], run_call_cap=10 * cap)
    assert marker_json(proj)["caps"]["R1"] == cap
    for n in range(1, cap):
        res = rh.hook_inproc(proj, "PreToolUse", "WebFetch", url_of("R1", n), task="R1", agent_id="agent-a", response=False)
        assert not rh.is_blocked(res), (n, res.output)
    at_cap = rh.hook(proj, "PreToolUse", "WebFetch", url_of("R1", cap), task="R1", agent_id="agent-a", response=False)
    assert not rh.is_blocked(at_cap), at_cap.output
    over = rh.hook(proj, "PreToolUse", "WebFetch", url_of("R1", cap + 1), task="R1", agent_id="agent-a", response=False)
    assert rh.is_blocked(over), over.output
    assert len(of(proj, "call")) == cap


# --------------------------------------------------------------------------- TC-99


def _research_commands(settings_hooks: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """event -> {"matcher": ..., "command": ...} for the groups whose command runs the research hook."""
    found: Dict[str, Dict[str, Any]] = {}
    for event, groups in settings_hooks.items():
        for group in groups:
            for h in group.get("hooks", []):
                if "research-ledger" in h.get("command", ""):
                    found[event] = {"matcher": group.get("matcher", ""), "command": h["command"]}
    return found


def _shell_env(proj: rh.ResearchProject, bin_dir: Path) -> Dict[str, str]:
    return {**os.environ, **proj.env, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
            "CLAUDE_PROJECT_DIR": str(proj.root), "CLAUDE_PLUGIN_ROOT": str(REPO / "plugin"), "CK_BIN": str(bin_dir / "ck")}


def _script(path: Path, body: str) -> Path:
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _sh(command: str, payload: dict, env: Dict[str, str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["sh", "-c", command], input=json.dumps(payload), capture_output=True, text=True, env=env, cwd=cwd, timeout=120)


def _command_sets() -> Dict[str, Dict[str, Dict[str, Any]]]:
    from claude_kiro.cli.runner import install_hook_settings

    plugin = json.loads((REPO / "plugin" / "hooks" / "hooks.json").read_text())["hooks"]
    return {"plugin": _research_commands(plugin), "settings": _research_commands(install_hook_settings({}).get("hooks", {}))}


@pytest.mark.parametrize("source", ["plugin", "settings"])
def test_tc99_shipped_commands_record_and_deny_from_a_subdirectory(tmp_path, source):
    commands = _command_sets()[source]
    assert set(commands) == {"PreToolUse", "PostToolUse"}, commands
    for needed in ("WebFetch", "WebSearch", "Read"):
        assert needed in commands["PreToolUse"]["matcher"]
    assert "WebFetch" in commands["PostToolUse"]["matcher"]
    proj = begun(tmp_path, [RTask("R1", cap=2)])
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _script(bin_dir / "ck", f'exec "{sys.executable}" -m claude_kiro.cli "$@"\n')
    sub = proj.root / "src" / "deep"
    sub.mkdir(parents=True)
    env = _shell_env(proj, bin_dir)

    def run(event: str, tool: str, tool_input: dict, **extra: Any) -> subprocess.CompletedProcess:
        payload = rh._payload(proj, event, tool, tool_input, agent_id="agent-a", tool_use_id=proj.next_tool_use_id(), **extra)
        payload["cwd"] = str(sub)
        return _sh(commands[event]["command"], payload, env, sub)

    bound = run("PreToolUse", "Read", {"file_path": proj.current_run.tickets["R1"]["researcher"]})
    assert bound.returncode == 0, bound.stderr
    assert len(of(proj, "bind")) == 1
    for n in (1, 2):
        url = url_of("R1", n)
        allowed = run("PreToolUse", "WebFetch", rh._tool_input("WebFetch", url, None))
        assert allowed.returncode == 0 and "deny" not in allowed.stdout, (allowed.stdout, allowed.stderr)
        done = run("PostToolUse", "WebFetch", rh._tool_input("WebFetch", url, None), tool_response=rh.fetch_response(url))
        assert done.returncode == 0, done.stderr
        assert len(of(proj, "call")) == n and len(of(proj, "result")) == n
    over = run("PreToolUse", "WebFetch", rh._tool_input("WebFetch", url_of("R1", 3), None))
    shape = json.loads(over.stdout)["hookSpecificOutput"]
    assert shape["permissionDecision"] == "deny" and "R1" in shape["permissionDecisionReason"]
    assert len(of(proj, "call")) == 2


@pytest.mark.parametrize("source", ["plugin", "settings"])
def test_tc99_without_a_marker_the_shipped_commands_start_no_ck(tmp_path, source):
    commands = _command_sets()[source]
    proj = rh.research_project(tmp_path)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    sentinel = tmp_path / "ck-was-started"
    _script(bin_dir / "ck", f'echo started >> "{sentinel}"\nexit 0\n')
    sub = proj.root / "docs"
    sub.mkdir()
    env = _shell_env(proj, bin_dir)
    before = _tree(proj)
    for tool in ("Read", "WebFetch", "WebSearch"):
        tool_input = {"Read": {"file_path": "/etc/hostname"}, "WebFetch": rh._tool_input("WebFetch", url_of("R1"), None),
                      "WebSearch": rh._tool_input("WebSearch", None, "q")}[tool]
        for event in ("PreToolUse", "PostToolUse"):
            payload = rh._payload(proj, event, tool, tool_input, agent_id="agent-a", tool_use_id=proj.next_tool_use_id(),
                                  **({"tool_response": rh.fetch_response(url_of("R1"))} if event == "PostToolUse" else {}))
            payload["cwd"] = str(sub)
            res = _sh(commands[event]["command"], payload, env, sub)
            assert res.returncode == 0 and res.stdout == "", (event, tool, res.stdout, res.stderr)
    assert not sentinel.exists(), "the shipped command started ck with no active run"
    assert _tree(proj) == before


# --------------------------------------------------------------------------- TC-100


def test_tc100_a_linked_worktree_keeps_its_own_run_and_the_main_checkout_stays_untouched(tmp_path):
    main = rh.research_project(tmp_path, tasks=[RTask("R1", cap=1)])
    wt_root = tmp_path / "wt"
    stats_helpers.git(main.root, "worktree", "add", "-q", str(wt_root), "-b", "wt-branch")
    wt = rh.ResearchProject.open(wt_root, main.spec, [RTask("R1", cap=1)])
    wt.env = {**wt.env, "CLAUDE_PROJECT_DIR": str(wt_root)}
    main.env = {**main.env, "CLAUDE_PROJECT_DIR": str(main.root)}
    info = rh.begin_run(wt)
    assert (wt_root / ".ck" / "research" / "active" / f"{main.spec}.json").is_file()
    assert wt_root in info.ledger.parents and wt_root in Path(info.tickets["R1"]["researcher"]).parents
    assert not (main.root / ".ck" / "research").exists()

    first = rh.hook(wt, "PreToolUse", "WebFetch", url_of("R1", 1), task="R1", agent_id="agent-a")
    assert not rh.is_blocked(first) and len(of(wt, "call")) == 1 and len(of(wt, "result")) == 1
    before = events(wt)

    stray = rh.hook(main, "PreToolUse", "WebFetch", url_of("R1", 9), agent_id="agent-main")
    assert stray.exit_code == 0 and stray.stdout == "" and not rh.is_blocked(stray)
    assert events(wt) == before, "a main-checkout payload reached the worktree's ledger"
    assert not (main.root / ".ck" / "research").exists()
    assert not (main.research_dir / "ledger").exists()

    # the worktree's own cap still holds: the main checkout's call did not count
    second = rh.hook(wt, "PreToolUse", "WebFetch", url_of("R1", 2), task="R1", agent_id="agent-a", response=False)
    assert rh.is_blocked(second)


# --------------------------------------------------------------------------- follow-ups (Task 28 review)


def _two_runs(tmp_path: Any):
    alpha = rh.research_project(tmp_path, spec="alpha", tasks=[RTask("R1", cap=5)])
    beta = rh.ResearchProject.open(alpha.root, "beta", [RTask("R1", cap=5)])
    beta.spec_dir.mkdir(parents=True)
    beta.plan_path.write_text(rh.render_plan("beta", tasks=list(beta.tasks.values()), plan_decisions=("D1", "D2", "D3"),
                                             research_questions=("Q1",), research_section=True, status="Research planned",
                                             spend_cap=5.0))
    beta.tasks_path.write_text(rh.render_research_tasks("beta", list(beta.tasks.values())))
    stats_helpers.git(alpha.root, "add", "-A")
    stats_helpers.git(alpha.root, "commit", "-qm", "beta spec")
    rh.begin_run(alpha)
    rh.begin_run(beta)
    return alpha, beta


def test_tc55_agent_bound_in_neither_run_is_recorded_unattributed_and_counted_in_both(tmp_path):
    alpha, beta = _two_runs(tmp_path)
    res = pre(alpha, "agent-none", "WebFetch", url_of("R1"))
    assert not rh.is_blocked(res)
    for proj in (alpha, beta):
        calls = of(proj, "call")
        assert len(calls) == 1 and calls[0]["task"] is None
        assert rh.status(proj, proj.current_run)["total"] == 1


def test_tc55_agent_bound_in_both_runs_is_recorded_unattributed_and_counted_in_both(tmp_path):
    alpha, beta = _two_runs(tmp_path)
    bind(alpha, "agent-both", "R1")
    bind(beta, "agent-both", "R1")
    res = pre(alpha, "agent-both", "WebFetch", url_of("R1"))
    assert not rh.is_blocked(res)
    for proj in (alpha, beta):
        calls = of(proj, "call")
        assert len(calls) == 1 and calls[0]["task"] is None
        assert rh.status(proj, proj.current_run)["total"] == 1


@pytest.mark.skipif(ROOT_USER, reason="chmod does not stop root")
def test_tc54_failed_bind_write_denies_the_ticket_read_and_a_retry_binds(tmp_path):
    proj = begun(tmp_path)
    ledger = rh.ledger_path(proj, proj.current_run)
    ledger.chmod(0o444)
    ledger.parent.chmod(0o555)
    try:
        denied = bind(proj, "agent-a", "R1")
    finally:
        ledger.parent.chmod(0o755)
        ledger.chmod(0o644)
    assert rh.is_blocked(denied)
    assert "research ledger unavailable" in deny_text(denied)
    assert of(proj, "bind") == []
    retried = bind(proj, "agent-a", "R1")
    assert not rh.is_blocked(retried)
    assert [b["task"] for b in of(proj, "bind")] == ["R1"]


def test_tc50_a_read_during_another_agents_append_never_yields_a_false_deny(tmp_path):
    import fcntl
    import threading
    import time

    proj = begun(tmp_path, [RTask("R1", cap=2)])
    bind(proj, "agent-a", "R1")
    ledger = rh.ledger_path(proj, proj.current_run)
    done = {}
    with open(ledger, "a+", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        line = json.dumps({"schema": "ck-research-ledger/1", "seq": 2, "event": "call", "agentId": "agent-b", "task": None,
                           "tool": "WebFetch", "url": url_of("R1", 9)}, sort_keys=True)
        fh.write(line[:30])
        fh.flush()
        worker = threading.Thread(target=lambda: done.setdefault("res", pre(proj, "agent-a", "WebFetch", url_of("R1", 1))))
        worker.start()
        time.sleep(1.0)
        assert worker.is_alive(), "the hook read a half-written ledger instead of waiting for the lock"
        fh.write(line[30:] + "\n")
        fh.flush()
        fcntl.flock(fh, fcntl.LOCK_UN)
    worker.join(timeout=60)
    assert not worker.is_alive()
    assert not rh.is_blocked(done["res"]), done["res"].output
    assert len(of(proj, "call")) == 2 and of(proj, "blocked") == []
