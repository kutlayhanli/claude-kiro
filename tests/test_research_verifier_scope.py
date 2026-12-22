"""The verifier's fetch scope at the hook (research-track TC-112, TC-113, P-27; requirements 4.3, 5.17, 6.9).

TC-112 and TC-113 send Claude Code-shaped JSON to the real `ck --hook research-ledger` and read the real ledger; TC-112
also runs the real `ck gate --research`. P-27 folds the pure seam `research_ledger.decide_call` over generated URLs whose
equality with the cited URL is fixed by construction from TC-101's table, never decided by `normalize_url`.
Project modules are imported inside the test bodies so the file collects before they exist.
"""

from __future__ import annotations

from typing import Any, List, Optional

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import research_helpers as rh
from research_helpers import Claim, RTask, Source, Verdict

pytestmark = pytest.mark.usefixtures("no_network")

PROPERTIES = {"P-27": "test_tc113_p27_verifier_scope_is_the_cited_snapshot"}

SETTINGS = dict(max_examples=200, derandomize=True, database=None, deadline=None,
                suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture])

URL_A = "https://example.test/r1/a"
URL_B = "https://example.test/r2/b"


def _project(tmp_path: Any) -> rh.ResearchProject:
    proj = rh.research_project(tmp_path, tasks=[RTask("R1", cap=50), RTask("R2", cap=50)], run_call_cap=500)
    rh.begin_run(proj)
    return proj


def _events(proj: rh.ResearchProject) -> List[dict]:
    return rh._jsonl(rh.ledger_path(proj, proj.current_run))


def _of(proj: rh.ResearchProject, kind: str) -> List[dict]:
    return [e for e in _events(proj) if e.get("event") == kind]


def _reason(res: rh.HookResult) -> str:
    out = (res.data or {}).get("hookSpecificOutput") or {}
    return str(out.get("permissionDecisionReason", "")) + res.stderr


def _by_tool_use(proj: rh.ResearchProject, kind: str, res: rh.HookResult) -> Optional[dict]:
    tuid = res.payload["tool_use_id"]
    for e in _of(proj, kind):
        if e.get("toolUseId") == tuid:
            return e
    return None


# --------------------------------------------------------------------------- TC-113


def test_tc113_verifier_may_not_search_or_leave_its_cited_urls(tmp_path):
    proj = _project(tmp_path)
    rh.write_finding(proj, "R1", claims=[Claim("C1", "claim one", ("S1",))], sources=[Source("S1", URL_A, "quote")], verdicts=None)
    rh.write_finding(proj, "R2", claims=[Claim("C1", "claim two", ("S1",))], sources=[Source("S1", URL_B, "quote")], verdicts=None)

    search = rh.hook(proj, "PreToolUse", "WebSearch", task="R1", role="verifier", agent_id="verifier-1", query="find more sources")
    other = rh.hook(proj, "PreToolUse", "WebFetch", URL_B, task="R1", role="verifier", agent_id="verifier-1")
    queried = rh.hook(proj, "PreToolUse", "WebFetch", URL_A + "?page=2", task="R1", role="verifier", agent_id="verifier-1")
    cited = rh.hook(proj, "PreToolUse", "WebFetch", URL_A, task="R1", role="verifier", agent_id="verifier-1")

    for res in (search, other, queried):
        assert rh.is_blocked(res), res.stdout
        out = res.data["hookSpecificOutput"]
        assert out["hookEventName"] == "PreToolUse" and out["permissionDecision"] == "deny", out
        reason = _reason(res)
        assert "verifier" in reason and "R1" in reason, reason
        assert "cap" not in reason, reason
        blocked = _by_tool_use(proj, "blocked", res)
        assert blocked is not None and blocked["task"] == "R1" and blocked["role"] == "verifier", _events(proj)
        assert _by_tool_use(proj, "call", res) is None
    assert not rh.is_blocked(cited), cited.stdout
    call = _by_tool_use(proj, "call", cited)
    assert call is not None and call["task"] == "R1" and call["role"] == "verifier", _events(proj)
    assert _by_tool_use(proj, "blocked", cited) is None


# --------------------------------------------------------------------------- TC-112


def test_tc112_scope_is_the_snapshot_taken_at_the_first_bind(tmp_path):
    from claude_kiro.research_ledger import normalize_url

    proj = _project(tmp_path)
    # the researcher reaches both pages, so only the verifier's scope can stop the gate
    for url in (URL_A, URL_B):
        assert not rh.is_blocked(rh.hook(proj, "PreToolUse", "WebFetch", url, task="R1", role="researcher", agent_id="researcher-1"))
    rh.write_finding(proj, "R1", claims=[Claim("C1", "claim one", ("S1",))], sources=[Source("S1", URL_A, "quote")], verdicts=None)

    first = rh.hook(proj, "PreToolUse", "WebFetch", URL_A, task="R1", role="verifier", agent_id="verifier-1")
    assert not rh.is_blocked(first), first.stdout
    binds = [e for e in _of(proj, "bind") if e.get("agentId") == "verifier-1"]
    assert len(binds) == 1 and binds[0]["role"] == "verifier", binds
    assert binds[0].get("cited") == [normalize_url(URL_A)], binds[0]

    # the finding now cites B, and C1 points at it
    rh.write_finding(proj, "R1", claims=[Claim("C1", "claim one", ("S2",))],
                     sources=[Source("S1", URL_A, "quote"), Source("S2", URL_B, "quote")], verdicts=None)
    later_b = rh.hook(proj, "PreToolUse", "WebFetch", URL_B, task="R1", role="verifier", agent_id="verifier-1")
    assert rh.is_blocked(later_b), later_b.stdout
    assert "verifier" in _reason(later_b) and "cap" not in _reason(later_b), _reason(later_b)
    blocked = _by_tool_use(proj, "blocked", later_b)
    assert blocked is not None and blocked["task"] == "R1", _events(proj)
    # the second ticket Read wrote a bind but did not widen the snapshot
    binds = [e for e in _of(proj, "bind") if e.get("agentId") == "verifier-1"]
    assert len(binds) == 2, binds
    assert binds[0].get("cited") == [normalize_url(URL_A)], binds[0]

    again_a = rh.hook(proj, "PreToolUse", "WebFetch", URL_A, task="R1", role="verifier", agent_id="verifier-1")
    assert not rh.is_blocked(again_a), again_a.stdout

    rh.write_finding(proj, "R1", claims=[Claim("C1", "claim one", ("S2",))],
                     sources=[Source("S1", URL_A, "quote"), Source("S2", URL_B, "quote")],
                     verdicts=[Verdict("C1", "S2", URL_B, "supported")])
    code, data = rh.gate(proj, "R1")
    assert data is not None and code == 1, (code, data)
    by_name = {c["name"]: c for c in data["checks"]}
    have = by_name["R1 claims-have-verdict"]
    assert not have["ok"] and "no verifier fetch of" in have["detail"] and URL_B in have["detail"], have


# --------------------------------------------------------------------------- P-27

# (cited URL, [forms equal to it by TC-101's table], [forms not equal to it]); written by hand, not via normalize_url
CASES = [
    ("https://cited.example/a/b",
     ["https://cited.example/a/b", "HTTPS://cited.example/a/b", "https://CITED.example/a/b", "https://cited.example:443/a/b"],
     ["https://cited.example/a/b?page=2", "https://cited.example/a/b?x=1&y=2", "https://cited.example/a/b/",
      "http://cited.example/a/b", "https://cited.example/a/c", "https://cited.example/a/B", "https://cited.example:8443/a/b",
      "https://other-task.example/c/d", "https://cited.example/a"]),
    ("http://plain.example/p",
     ["http://plain.example/p", "HTTP://PLAIN.example/p", "http://plain.example:80/p"],
     ["https://plain.example/p", "http://plain.example:8080/p", "http://plain.example/p?q=1", "http://plain.example/p/"]),
    ("https://bare.example",
     ["https://bare.example", "https://bare.example/", "https://BARE.example:443/"],
     ["https://bare.example/x", "https://bare.example/?q=1", "http://bare.example"]),
]


@st.composite
def _p27_cases(draw):
    cited, equal, unequal = draw(st.sampled_from(CASES))
    tool = draw(st.sampled_from(["WebSearch", "WebFetch", "WebFetch"]))
    is_equal = draw(st.booleans())
    form = draw(st.sampled_from(equal if is_equal else unequal))
    if draw(st.booleans()):
        form += "#" + draw(st.sampled_from(["top", "section-2", ""]))  # a fragment never changes equality
    return cited, tool, form, is_equal


@settings(**SETTINGS)
@given(_p27_cases())
def test_tc113_p27_verifier_scope_is_the_cited_snapshot(case):
    from claude_kiro.research_ledger import Attribution, CallAttempt, CallCounts, RunCaps, decide_call

    cited, tool, form, is_equal = case
    call = CallAttempt(tool=tool, url=None, query="anything") if tool == "WebSearch" else CallAttempt(tool=tool, url=form, query=None)
    decision = decide_call(call, Attribution(task="R1", role="verifier", reason="bound"), CallCounts({}, 0),
                           RunCaps({"R1": 10_000}, 10_000), frozenset({cited}))
    assert decision.allow is (tool == "WebFetch" and is_equal), (case, decision)
    if not decision.allow:
        assert "verifier" in decision.reason and "cap" not in decision.reason, decision.reason
