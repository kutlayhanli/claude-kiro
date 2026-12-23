"""Only the task's researcher can prove a cited source (research-track TC-124; requirements 5.18, 5.4, 5.17).

Every case builds a hook ledger with real `ck --hook research-ledger` processes (the ticket Read that binds an agent, then
the fetch and its result) and runs the real `ck gate --research`. A source counts as fetched only when an agent bound to
the task as its researcher only fetched it; a fetch by the verifier, by one agent bound as both roles, or by another
task's researcher proves nothing.
"""

from __future__ import annotations

from typing import Any, Optional, Tuple

import pytest

import research_helpers as rh
from research_helpers import Claim, RTask, Source, Verdict

pytestmark = pytest.mark.usefixtures("no_network")

URL_A = "https://example.test/r1/a"
URL_B = "https://example.test/r1/b"


def _project(tmp_path: Any) -> rh.ResearchProject:
    proj = rh.research_project(tmp_path, tasks=[RTask("R1", cap=50), RTask("R2", cap=50)], run_call_cap=500)
    rh.begin_run(proj)
    return proj


def _fetch(proj: rh.ResearchProject, url: str, *, task: str, role: str, agent: str) -> None:
    res = rh.hook(proj, "PreToolUse", "WebFetch", url, task=task, role=role, agent_id=agent)
    assert not rh.is_blocked(res), res.stdout or res.stderr


def _finding_a(proj: rh.ResearchProject, *, verdict: bool) -> None:
    rh.write_finding(proj, "R1", claims=[Claim("C1", "claim one", ("S1",))], sources=[Source("S1", URL_A, "quote")],
                     verdicts=[Verdict("C1", "S1", URL_A, "supported")] if verdict else None)


def _sources_fetched(proj: rh.ResearchProject) -> Tuple[int, dict]:
    code, data = rh.gate(proj, "R1")
    assert data is not None, code
    by_name = {c["name"]: c for c in data["checks"]}
    return code, by_name["R1 sources-fetched"]


def _assert_fails_naming(proj: rh.ResearchProject, url: str) -> None:
    code, check = _sources_fetched(proj)
    assert code == 1, (code, check)
    assert not check["ok"] and url in check["detail"], check


def test_tc124_a_researcher_and_a_verifier_fetch_pass(tmp_path):
    proj = _project(tmp_path)
    _fetch(proj, URL_A, task="R1", role="researcher", agent="researcher-1")
    _finding_a(proj, verdict=False)
    _fetch(proj, URL_A, task="R1", role="verifier", agent="verifier-1")
    _finding_a(proj, verdict=True)
    code, data = rh.gate(proj, "R1")
    assert data is not None and code == 0, (code, data)
    assert _sources_fetched(proj)[1]["ok"]


def test_tc124_a_fetch_only_by_the_verifier_proves_nothing(tmp_path):
    proj = _project(tmp_path)
    _finding_a(proj, verdict=False)
    _fetch(proj, URL_A, task="R1", role="verifier", agent="verifier-1")
    _finding_a(proj, verdict=True)
    _assert_fails_naming(proj, URL_A)


def test_tc124_one_agent_bound_as_both_roles_proves_nothing(tmp_path):
    proj = _project(tmp_path)
    _fetch(proj, URL_A, task="R1", role="researcher", agent="both-1")
    _finding_a(proj, verdict=False)
    _fetch(proj, URL_A, task="R1", role="verifier", agent="both-1")
    _fetch(proj, URL_A, task="R1", role="verifier", agent="verifier-1")
    _finding_a(proj, verdict=True)
    _assert_fails_naming(proj, URL_A)


def test_tc124_another_tasks_researcher_proves_nothing(tmp_path):
    proj = _project(tmp_path)
    _fetch(proj, URL_A, task="R2", role="researcher", agent="researcher-2")
    _finding_a(proj, verdict=False)
    _fetch(proj, URL_A, task="R1", role="verifier", agent="verifier-1")
    _finding_a(proj, verdict=True)
    _assert_fails_naming(proj, URL_A)


def _repointed(proj: rh.ResearchProject, *, researcher_fetched_b: Optional[bool]) -> Tuple[int, dict]:
    _fetch(proj, URL_A, task="R1", role="researcher", agent="researcher-1")
    if researcher_fetched_b:
        _fetch(proj, URL_B, task="R1", role="researcher", agent="researcher-1")
    # At bind time C1 cites S1 (A) and C2 cites S2 (B): B is in the verifier's cited snapshot.
    rh.write_finding(proj, "R1", claims=[Claim("C1", "claim one", ("S1",)), Claim("C2", "claim two", ("S2",))],
                     sources=[Source("S1", URL_A, "quote"), Source("S2", URL_B, "quote")], verdicts=None)
    _fetch(proj, URL_A, task="R1", role="verifier", agent="verifier-1")
    # After binding, the verifier re-points C1 to S2 and fetches B.
    rh.write_finding(proj, "R1", claims=[Claim("C1", "claim one", ("S2",)), Claim("C2", "claim two", ("S2",))],
                     sources=[Source("S1", URL_A, "quote"), Source("S2", URL_B, "quote")], verdicts=None)
    _fetch(proj, URL_B, task="R1", role="verifier", agent="verifier-1")
    rh.write_finding(proj, "R1", claims=[Claim("C1", "claim one", ("S2",)), Claim("C2", "claim two", ("S2",))],
                     sources=[Source("S1", URL_A, "quote"), Source("S2", URL_B, "quote")],
                     verdicts=[Verdict("C1", "S2", URL_B, "supported"), Verdict("C2", "S2", URL_B, "supported")])
    return _sources_fetched(proj)


def test_tc124_a_claim_repointed_after_binding_to_a_source_no_researcher_fetched_fails(tmp_path):
    proj = _project(tmp_path)
    code, check = _repointed(proj, researcher_fetched_b=False)
    assert code == 1 and not check["ok"] and URL_B in check["detail"], (code, check)


def test_tc124_a_claim_repointed_after_binding_passes_when_the_researcher_fetched_it(tmp_path):
    proj = _project(tmp_path)
    code, check = _repointed(proj, researcher_fetched_b=True)
    assert check["ok"], check
    code, data = rh.gate(proj, "R1")
    assert data is not None and code == 0, (code, data)
