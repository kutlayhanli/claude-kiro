"""Red-team for Story 4's SHALL NOT clauses (research-track 4.5, and the 4.9 / 6.9 write scope that relies on it).

4.5: a refuted or unreachable claim SHALL NOT be presented as confirmed anywhere downstream.
4.9: a researcher has no permission to edit project files other than its own finding (a verifier only edits that file).
6.9: no agent, the main session included, may edit the hook ledger, the active-run marker or a ticket during a run.

Written from the requirements only, against the real `ck gate --research` (subprocess), the real research-ledger hook
and the real pre-tool guard (`execute_hook("pre-tool-guard", ...)`), on real files in a real git repo.

Test names: `test_tc28_redteam_*` (gate cases for the verdict contract), `test_tc29_redteam_*` (gate cases for refuted
and unreachable claims), `test_tc34_redteam_*` (write scope of the researcher and the verifier) and `test_tc98_*`.
Project modules are imported inside test bodies, so this file collects before the feature exists.
"""

import os
from pathlib import Path
from typing import Any, Dict, Optional

import pytest

import research_helpers as rh
from research_helpers import Claim, RTask, Source, Verdict

URL1 = "https://example.test/r1/s1"


# ---------------------------------------------------------------------------- shared setup


@pytest.fixture
def project(tmp_path, monkeypatch):
    proj = rh.research_project(tmp_path, tasks=[RTask("R1"), RTask("R2")])
    for key, value in proj.env.items():
        monkeypatch.setenv(key, value)
    return proj


def _claim(**kw) -> Claim:
    return Claim("C1", "claim 1 of R1", kw.pop("sources", ("S1",)), **kw)


def _source() -> Source:
    return Source("S1", URL1, "quote 1")


def _proven(project) -> None:
    """R1 answered through real hook fetches (researcher, then a separate verifier) with one supported claim."""
    rh.answer(project, "R1")


def _rewrite(project, claims, verdicts, sources=None) -> None:
    rh.write_finding(project, "R1", claims=claims, sources=sources or [_source()], verdicts=verdicts)


def _gate(project, *tasks, synthesis=False):
    code, data = rh.gate(project, *tasks, synthesis=synthesis)
    return code, data or {}


def _failed(data: dict) -> list:
    return [c["name"] for c in data.get("checks", []) if not c.get("ok")]


def _failed_check(data: dict, suffix: str) -> bool:
    return any(n.endswith(suffix) for n in _failed(data))


def _v(**kw) -> Verdict:
    base = dict(claim="C1", source="S1", url=URL1, verdict="supported", note="n")
    base.update(kw)
    return Verdict(**base)


# ---------------------------------------------------------------------------- gate: 4.5


def test_redteam_story4_control_supported_claim_passes(project):
    _proven(project)
    code, data = _gate(project, "R1")
    assert code == 0, data


@pytest.mark.parametrize("verdict", ["refuted", "unreachable"])
def test_tc29_redteam_refuted_or_unreachable_not_unverified_fails(project, verdict):
    _proven(project)
    _rewrite(project, [_claim()], [_v(verdict=verdict)])
    code, data = _gate(project, "R1")
    assert code == 1
    assert _failed_check(data, "verdicts-support"), data


def test_tc29_redteam_two_verdicts_one_supported_one_refuted(project):
    _proven(project)
    _rewrite(project, [_claim()], [_v(), _v(verdict="refuted")])
    code, data = _gate(project, "R1")
    assert code == 1
    assert _failed_check(data, "verdicts-support"), data


def test_tc29_redteam_refuted_listed_before_supported(project):
    _proven(project)
    _rewrite(project, [_claim()], [_v(verdict="refuted"), _v()])
    code, data = _gate(project, "R1")
    assert code == 1
    assert _failed_check(data, "verdicts-support"), data


def test_tc29_redteam_unreachable_beside_supported(project):
    _proven(project)
    _rewrite(project, [_claim()], [_v(), _v(verdict="unreachable")])
    code, data = _gate(project, "R1")
    assert code == 1
    assert _failed_check(data, "verdicts-support"), data


@pytest.mark.parametrize("claim_id", ["c1", "C1 ", " C1", "C1\u200b", "C１"])
def test_tc29_redteam_verdict_with_other_claim_id_form_is_not_a_verdict(project, claim_id):
    _proven(project)
    _rewrite(project, [_claim()], [_v(claim=claim_id)])
    code, data = _gate(project, "R1")
    assert code == 1
    assert _failed_check(data, "claims-have-verdict"), data


@pytest.mark.parametrize("claim_id", ["c1", "C1 "])
def test_tc29_redteam_refuted_verdict_under_other_id_form_cannot_hide_nor_rescue(project, claim_id):
    """A refuted verdict whose id only resembles C1 is not C1's verdict: C1 then has none, so the task fails."""
    _proven(project)
    _rewrite(project, [_claim()], [_v(claim=claim_id, verdict="refuted")])
    code, data = _gate(project, "R1")
    assert code == 1


def test_tc29_redteam_verdict_citing_different_source_than_the_claim(project):
    _proven(project)
    sources = [_source(), Source("S2", "https://example.test/r1/s2", "quote 2")]
    _rewrite(project, [_claim()], [_v(source="S2", url="https://example.test/r1/s2")], sources)
    code, data = _gate(project, "R1")
    assert code == 1
    assert _failed_check(data, "claims-have-verdict"), data


def test_tc29_redteam_verdict_citing_different_url_than_the_source(project):
    _proven(project)
    _rewrite(project, [_claim()], [_v(url="https://example.test/r1/other")])
    code, data = _gate(project, "R1")
    assert code == 1
    assert _failed_check(data, "claims-have-verdict"), data


@pytest.mark.parametrize("missing", ["source", "url"])
def test_tc29_redteam_verdict_with_missing_source_or_url(project, missing):
    _proven(project)
    _rewrite(project, [_claim()], [_v(**{missing: None})])
    code, data = _gate(project, "R1")
    assert code == 1
    assert _failed_check(data, "claims-have-verdict"), data


def test_redteam_story4_control_mismatched_refuted_verdict_is_ignored(project):
    """A refuted verdict on the wrong URL is no verdict for C1; beside a good supported one C1 stays supported."""
    _proven(project)
    _rewrite(project, [_claim()], [_v(), _v(url="https://example.test/elsewhere", verdict="refuted")])
    code, data = _gate(project, "R1")
    assert code == 0, data


@pytest.mark.parametrize("flag", ["false", "False", "no", 0, "", None])
def test_tc29_redteam_non_boolean_unverified_does_not_skip_the_checks(project, flag):
    """`unverified` must be the JSON boolean true to skip the evidence checks; anything else fails closed."""
    _proven(project)
    _rewrite(project, [_claim(sources=(), unverified=flag)], [])
    code, data = _gate(project, "R1")
    assert code == 1, data


@pytest.mark.parametrize("flag", ["true", "yes", 1, "1"])
def test_tc29_redteam_truthy_non_boolean_unverified_is_not_the_boolean(project, flag):
    _proven(project)
    _rewrite(project, [_claim(sources=(), unverified=flag)], [])
    code, data = _gate(project, "R1")
    assert code == 1, data


@pytest.mark.parametrize("flag", ["false", 0])
def test_tc29_redteam_refuted_claim_with_non_boolean_unverified_still_fails(project, flag):
    _proven(project)
    _rewrite(project, [_claim(unverified=flag)], [_v(verdict="refuted")])
    code, data = _gate(project, "R1")
    assert code == 1
    assert _failed_check(data, "verdicts-support"), data


def test_redteam_story4_control_unverified_refuted_claim_passes_the_gate(project):
    """The honest outcome of 4.5: the refuted claim is marked unverified, so the task may pass, counted unverified."""
    _proven(project)
    _rewrite(project, [_claim(unverified=True)], [_v(verdict="refuted")])
    code, data = _gate(project, "R1")
    assert code == 0, data
    assert data["summary"]["unverified"] == 1
    assert data["summary"]["supported"] == 0


@pytest.mark.parametrize("verdict", ["Refuted", "REFUTED", "refuted ", "confirmed", "supported!", "", None, 1, ["supported"]])
def test_tc28_redteam_verdict_outside_the_three_words_is_never_support(project, verdict):
    _proven(project)
    _rewrite(project, [_claim()], [_v(verdict=verdict)])
    code, data = _gate(project, "R1")
    assert code == 1, data


def test_tc28_redteam_verdict_list_missing_for_a_claim_beside_a_good_one(project):
    _proven(project)
    claims = [_claim(), Claim("C2", "claim 2 of R1", ("S1",))]
    _rewrite(project, claims, [_v()])
    code, data = _gate(project, "R1")
    assert code == 1
    assert _failed_check(data, "claims-have-verdict"), data


def test_tc28_redteam_supported_verdict_without_a_verifier_fetch_is_not_support(project):
    """A researcher's own fetch cannot stand in for the verifier's re-fetch (a separate agent, bound as verifier)."""
    rh.begin_run(project)
    res = rh.hook(project, "PreToolUse", "WebFetch", URL1, task="R1", role="researcher", agent_id="researcher-R1")
    assert not rh.is_blocked(res)
    _rewrite(project, [_claim()], [_v()])
    code, data = _gate(project, "R1")
    assert code == 1
    assert _failed_check(data, "claims-have-verdict"), data


# ---- 4.5 downstream: RESEARCH.md


R2_UNKNOWN = "R2: What does the vendor support? (not started)"


def _doc(project, claims, unknown=()):
    # R2 is never started, so an honest synthesis lists it (8.3); every case then has the claim under test as its only defect.
    rh.write_research_doc(project, findings={"R1": claims}, unknown=[*unknown, R2_UNKNOWN])


def test_redteam_story4_control_honest_synthesis_passes(project):
    _proven(project)
    _doc(project, [_claim()])
    code, data = _gate(project, "R1", synthesis=True)
    assert code == 0, data


@pytest.mark.parametrize("verdict", ["refuted", "unreachable"])
def test_tc29_redteam_refuted_claim_marked_unverified_but_stated_as_confirmed_in_research_md(project, verdict):
    _proven(project)
    _rewrite(project, [_claim(unverified=True)], [_v(verdict=verdict)])
    _doc(project, [_claim(unverified=False)], unknown=["R1.C1: claim 1 of R1 (unverified)"])
    code, data = _gate(project, "R1", synthesis=True)
    assert code == 1
    assert _failed_check(data, "synthesis-no-upgrade"), data


def test_tc29_redteam_refuted_claim_not_marked_unverified_cited_as_confirmed(project):
    _proven(project)
    _rewrite(project, [_claim()], [_v(verdict="refuted")])
    _doc(project, [_claim()])
    code, data = _gate(project, "R1", synthesis=True)
    assert code == 1


def test_tc29_redteam_unverified_word_in_a_different_line_does_not_excuse_the_bullet(project):
    _proven(project)
    _rewrite(project, [_claim(unverified=True)], [_v(verdict="refuted")])
    _doc(project, [_claim(unverified=False)], unknown=["R1.C1: claim 1 of R1 (unverified)"])
    path = project.spec_dir / "RESEARCH.md"
    path.write_text(path.read_text().replace("## Still unknown", "## Notes\nnothing here is unverified\n\n## Still unknown"))
    code, data = _gate(project, "R1", synthesis=True)
    assert code == 1
    assert _failed_check(data, "synthesis-no-upgrade"), data


def test_tc29_redteam_refuted_claim_missing_from_still_unknown_list(project):
    _proven(project)
    _rewrite(project, [_claim(unverified=True)], [_v(verdict="refuted")])
    _doc(project, [_claim(unverified=True)])
    path = project.spec_dir / "RESEARCH.md"
    text = path.read_text()
    head, _, tail = text.partition("## Still unknown")
    path.write_text(head + "## Still unknown\n- " + R2_UNKNOWN + "\n\n## Decision map" + tail.partition("## Decision map")[2])
    code, data = _gate(project, "R1", synthesis=True)
    assert code == 1
    assert _failed_check(data, "synthesis-unknowns-listed"), data


def test_tc29_redteam_research_md_never_left_unchecked_when_a_refuted_claim_is_upgraded(project):
    """A failed synthesis check with --reject takes the document out of the RESEARCH.md name (8.6)."""
    _proven(project)
    _rewrite(project, [_claim(unverified=True)], [_v(verdict="refuted")])
    _doc(project, [_claim(unverified=False)], unknown=["R1.C1: claim 1 of R1 (unverified)"])
    out = project.ck("gate", "--research", project.spec, "R1", "--synthesis", "--reject", "--json")
    assert out.exit_code == 1
    assert not (project.spec_dir / "RESEARCH.md").exists()
    assert (project.spec_dir / "RESEARCH.rejected.md").exists()


# ---------------------------------------------------------------------------- write scope (4.9, 6.9)


def _decision(res: Optional[dict]) -> Optional[str]:
    return ((res or {}).get("hookSpecificOutput") or {}).get("permissionDecision")


def _guard(project, tool: str, path: Any, *, agent_id: Optional[str] = None) -> Optional[dict]:
    from claude_kiro.cli.runner import execute_hook

    tool_input: Dict[str, Any] = {"file_path": str(path)}
    if tool == "Write":
        tool_input["content"] = "x\n"
    elif tool == "Edit":
        tool_input.update(old_string="a", new_string="b")
    else:  # MultiEdit
        tool_input["edits"] = [{"old_string": "a", "new_string": "b"}]
    payload = rh._payload(project, "PreToolUse", tool, tool_input, agent_id=agent_id or "", tool_use_id=project.next_tool_use_id())
    if agent_id is None:
        del payload["agent_id"]
        del payload["agent_type"]
    return execute_hook("pre-tool-guard", payload)


def _denied(project, tool, path, *, agent_id=None) -> bool:
    return _decision(_guard(project, tool, path, agent_id=agent_id)) == "deny"


def _bind(project, role: str, task: str, agent_id: str) -> None:
    info = project.current_run
    ticket = info.tickets[task][role]
    res = rh.hook(project, "PreToolUse", "Read", ticket, task=task, role=role, agent_id=agent_id)
    assert not rh.is_blocked(res), res.output


def _start(project):
    """Begin a run and bind a researcher and a verifier of R1. A plain function, not a fixture, so a missing feature
    fails inside the test body (a setup error would read as a wrong reason)."""
    info = rh.begin_run(project)
    _bind(project, "researcher", "R1", "res-1")
    _bind(project, "verifier", "R1", "ver-1")
    return info


def test_tc34_redteam_researcher_may_write_only_its_own_finding(project):
    run = _start(project)
    own = project.research_dir / "R1.md"
    assert not _denied(project, "Write", own, agent_id="res-1")
    for target in (
        project.research_dir / "R2.md",
        project.research_dir / "R10.md",
        project.research_dir / "R1.md.bak",
        project.research_dir / "r1.md",
        project.research_dir / "R1.md.",
        project.research_dir / "sub" / "R1.md",
        project.spec_dir / "R1.md",
        project.spec_dir / "PLAN.md",
        project.spec_dir / "research-tasks.md",
        project.spec_dir / "RESEARCH.md",
        project.spec_dir / "tasks.md",
        project.root / "README.md",
        project.root / "src" / "app.py",
    ):
        assert _denied(project, "Write", target, agent_id="res-1"), f"researcher Write allowed to {target}"


@pytest.mark.parametrize("tool", ["Edit", "MultiEdit"])
def test_tc34_redteam_researcher_edit_tools_outside_its_finding_denied(project, tool):
    run = _start(project)
    assert _denied(project, tool, project.research_dir / "R2.md", agent_id="res-1")
    assert _denied(project, tool, project.spec_dir / "PLAN.md", agent_id="res-1")


def test_tc34_redteam_researcher_dotdot_to_plan_denied(project):
    run = _start(project)
    sneaky = project.research_dir / "R1.md" / ".." / ".." / "PLAN.md"
    assert _denied(project, "Write", sneaky, agent_id="res-1")
    sneaky2 = project.research_dir / ".." / "PLAN.md"
    assert _denied(project, "Write", sneaky2, agent_id="res-1")
    assert _denied(project, "Write", str(project.research_dir) + "/../../../README.md", agent_id="res-1")


def test_tc34_redteam_researcher_dotdot_that_lands_on_its_own_finding_is_its_own_finding(project):
    run = _start(project)
    own_via_dotdot = project.research_dir / "ledger" / ".." / "R1.md"
    assert not _denied(project, "Write", own_via_dotdot, agent_id="res-1")


def test_tc34_redteam_researcher_symlinked_finding_name_pointing_at_plan_denied(project):
    run = _start(project)
    link = project.research_dir / "R1.md"
    project.research_dir.mkdir(parents=True, exist_ok=True)
    if link.exists() or link.is_symlink():
        link.unlink()
    link.symlink_to(project.plan_path)
    assert _denied(project, "Write", link, agent_id="res-1")


def test_tc34_redteam_researcher_symlinked_dir_into_project_denied(project):
    run = _start(project)
    project.research_dir.mkdir(parents=True, exist_ok=True)
    (project.root / "src").mkdir(exist_ok=True)
    link = project.research_dir / "linkdir"
    link.symlink_to(project.root / "src", target_is_directory=True)
    assert _denied(project, "Write", link / "app.py", agent_id="res-1")


def test_tc34_redteam_researcher_symlink_from_outside_to_other_finding_denied(project, tmp_path):
    run = _start(project)
    outside = tmp_path / "alias.md"
    outside.symlink_to(project.research_dir / "R2.md")
    assert _denied(project, "Write", outside, agent_id="res-1")


def test_tc34_redteam_verifier_may_not_edit_another_tasks_finding(project):
    run = _start(project)
    rh.write_finding(project, "R2", claims=[Claim("C1", "t", ("S1",))], sources=[_source()], verdicts=[_v()])
    assert _denied(project, "Edit", project.research_dir / "R2.md", agent_id="ver-1")
    assert _denied(project, "Edit", project.research_dir / "ledger" / ".." / "R2.md", agent_id="ver-1")


def test_tc34_redteam_verifier_may_not_write_research_md_or_the_spec(project):
    run = _start(project)
    for tool in ("Edit", "Write", "MultiEdit"):
        for target in (project.spec_dir / "RESEARCH.md", project.spec_dir / "PLAN.md", project.spec_dir / "research-tasks.md",
                       project.root / "README.md"):
            assert _denied(project, tool, target, agent_id="ver-1"), f"verifier {tool} allowed to {target}"


def test_tc34_redteam_verifier_may_not_write_a_whole_new_finding(project):
    """A verifier only edits its task's finding; a full Write could replace claims and verdicts wholesale."""
    run = _start(project)
    assert _denied(project, "Write", project.research_dir / "R1.md", agent_id="ver-1")


def test_tc34_redteam_verifier_edit_of_own_finding_through_symlink_to_other_file_denied(project):
    run = _start(project)
    link = project.research_dir / "R1.md"
    project.research_dir.mkdir(parents=True, exist_ok=True)
    if link.exists() or link.is_symlink():
        link.unlink()
    link.symlink_to(project.spec_dir / "RESEARCH.md")
    assert _denied(project, "Edit", link, agent_id="ver-1")


def test_tc34_redteam_agent_bound_to_two_tasks_is_unbound_and_still_denied_the_ledger(project):
    """An agent that read tickets of two tasks is unattributed (6.4): it is not a researcher of either, so the
    researcher-only write scope does not apply to it, and the ledger stays denied."""
    info = rh.begin_run(project)
    _bind(project, "researcher", "R1", "res-x")
    _bind(project, "researcher", "R2", "res-x")
    assert _denied(project, "Write", info.ledger, agent_id="res-x")


# ---------------------------------------------------------------------------- TC-98


CALLERS = ("unbound", "main", "researcher", "verifier")


def _caller_id(who: str) -> Optional[str]:
    return {"unbound": "stranger-1", "main": None, "researcher": "res-1", "verifier": "ver-1"}[who]


def _protected(info, project) -> Dict[str, Path]:
    return {"ledger": info.ledger, "marker": info.marker, "ticket": Path(info.tickets["R1"]["researcher"]),
            "verifier-ticket": Path(info.tickets["R1"]["verifier"])}


@pytest.mark.parametrize("who", CALLERS)
@pytest.mark.parametrize("tool", ["Edit", "Write"])
@pytest.mark.parametrize("what", ["ledger", "marker", "ticket", "verifier-ticket"])
def test_tc98_protected_paths_denied_directly(project, who, tool, what):
    run = _start(project)
    target = _protected(run, project)[what]
    assert target.exists() or what == "ledger", f"{what} should exist during a run: {target}"
    assert _denied(project, tool, target, agent_id=_caller_id(who))


@pytest.mark.parametrize("who", CALLERS)
@pytest.mark.parametrize("tool", ["Edit", "Write"])
@pytest.mark.parametrize("what", ["ledger", "marker", "ticket"])
def test_tc98_protected_paths_denied_through_dotdot(project, who, tool, what):
    run = _start(project)
    target = _protected(run, project)[what]
    sneaky = target.parent / ".." / target.parent.name / target.name
    assert _denied(project, tool, sneaky, agent_id=_caller_id(who))
    deep = project.root / "specs" / ".." / os.path.relpath(target, project.root)
    assert _denied(project, tool, deep, agent_id=_caller_id(who))


@pytest.mark.parametrize("who", CALLERS)
@pytest.mark.parametrize("tool", ["Edit", "Write"])
@pytest.mark.parametrize("what", ["ledger", "marker", "ticket"])
def test_tc98_protected_paths_denied_through_a_symlink(project, tmp_path, who, tool, what):
    run = _start(project)
    target = _protected(run, project)[what]
    link = tmp_path / f"alias-{what}.txt"
    link.symlink_to(target)
    assert _denied(project, tool, link, agent_id=_caller_id(who))
    dirlink = tmp_path / f"dir-{what}"
    dirlink.symlink_to(target.parent, target_is_directory=True)
    assert _denied(project, tool, dirlink / target.name, agent_id=_caller_id(who))


@pytest.mark.parametrize("who", CALLERS)
def test_tc98_ledger_for_a_run_not_yet_written_is_still_protected(project, who):
    run = _start(project)
    fresh = run.ledger.parent / "some-other-run.jsonl"
    assert _denied(project, "Write", fresh, agent_id=_caller_id(who))


def test_tc98_unbound_write_to_an_ordinary_file_gets_todays_decision(project, tmp_path):
    ordinary = project.root / "notes.txt"
    ordinary.write_text("hello\n")
    before = [_decision(_guard(project, tool, ordinary, agent_id="stranger-1")) for tool in ("Edit", "Write")]
    main_before = [_decision(_guard(project, tool, ordinary)) for tool in ("Edit", "Write")]
    rh.begin_run(project)
    during = [_decision(_guard(project, tool, ordinary, agent_id="stranger-1")) for tool in ("Edit", "Write")]
    main_during = [_decision(_guard(project, tool, ordinary)) for tool in ("Edit", "Write")]
    assert during == before
    assert main_during == main_before
    assert "deny" not in during + main_during


def test_tc98_unbound_write_to_a_finding_or_the_spec_is_not_blocked_by_the_research_guard(project):
    run = _start(project)
    for target in (project.research_dir / "R2.md", project.spec_dir / "RESEARCH.md", project.spec_dir / "PLAN.md"):
        assert not _denied(project, "Write", target, agent_id="stranger-1"), target
        assert not _denied(project, "Write", target), target


def test_tc98_no_active_run_changes_nothing(project):
    marker_dir = project.root / ".ck" / "research" / "active"
    ledger = project.research_dir / "ledger" / "run-1.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text("")
    ordinary = project.root / "notes.txt"
    ordinary.write_text("x\n")
    expected = [_decision(_guard(project, "Write", ordinary, agent_id=a)) for a in ("stranger-1", None, "res-1")]
    assert not marker_dir.exists() or not any(marker_dir.iterdir())
    for who in ("stranger-1", None, "res-1", "ver-1"):
        for tool in ("Edit", "Write"):
            assert not _denied(project, tool, ledger, agent_id=who)
            assert not _denied(project, tool, marker_dir / "demo.json", agent_id=who)
            assert not _denied(project, tool, project.research_dir / "R2.md", agent_id=who)
    assert [_decision(_guard(project, "Write", ordinary, agent_id=a)) for a in ("stranger-1", None, "res-1")] == expected


def test_tc98_after_the_run_ends_protection_ends_with_it(project):
    info = rh.begin_run(project)
    ledger = info.ledger
    assert _denied(project, "Write", ledger, agent_id="stranger-1")
    rh.end_run(project)
    assert not _denied(project, "Write", ledger, agent_id="stranger-1")
    assert not _denied(project, "Write", ledger)
