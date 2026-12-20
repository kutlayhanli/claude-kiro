"""Red-team for Story 7's SHALL NOT clauses on the hook, `ck plan --research` and `ck gate --research` (research-track Task 40).

7.3: calls at or under a task's cap SHALL NOT be blocked (TC-59 forms).
7.7: claims a capped researcher could not verify SHALL NOT be reported as confirmed (TC-63 forms).

Written from requirements.md only. Every test runs the real hook, `ck plan --research` and `ck gate --research` in a temp git
repo built by `research_helpers`; nothing in the project is mocked and no project module is imported. Each test is named
`test_tc59_redteam_<slug>` or `test_tc63_redteam_<slug>`; the 7.4 and 7.6 workflow cases are in
`tests/js/spec_research_redteam_story7.test.mjs`.
"""

import pytest

import research_helpers as rh
from research_helpers import Claim, RTask, Source, Verdict

URL = "https://example.test/r1/{}"


def _fetch(project, n, *, task="R1", role="researcher", agent="agent-r", response=True):
    return rh.hook(project, "PreToolUse", "WebFetch", URL.format(n), task=task, role=role, agent_id=agent, response=response)


def _search(project, query, *, task="R1", agent="agent-r"):
    return rh.hook(project, "PreToolUse", "WebSearch", query=query, task=task, role="researcher", agent_id=agent)


def _blocked_flags(results):
    return [rh.is_blocked(r) for r in results]


# ----------------------------------------------------------------------------------------------- 7.3: cap boundaries


def test_tc59_redteam_cap_one_allows_first_call_and_blocks_second(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1", cap=1)])
    first = _search(project, "one call")
    second = _search(project, "two calls")
    assert not rh.is_blocked(first), first.output
    assert rh.is_blocked(second), second.output


def test_tc59_redteam_cap_five_mixed_search_and_fetch_allows_exactly_five(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1", cap=5)])
    results = [_search(project, "a"), _fetch(project, 1), _search(project, "b"), _fetch(project, 2), _search(project, "c")]
    assert _blocked_flags(results) == [False] * 5, [r.output for r in results]
    assert rh.is_blocked(_fetch(project, 3))


def test_tc59_redteam_a_fetch_result_is_not_a_second_call(tmp_path):
    # A WebFetch is a PreToolUse plus a PostToolUse (the result). Counting the result as a call would block the 2nd fetch of cap 3.
    project = rh.research_project(tmp_path, tasks=[RTask("R1", cap=3)])
    results = [_fetch(project, i) for i in (1, 2, 3)]
    assert _blocked_flags(results) == [False] * 3, [r.output for r in results]
    assert all(r.post is not None for r in results)
    assert rh.is_blocked(_fetch(project, 4))


def test_tc59_redteam_a_failed_fetch_still_counts_but_does_not_block_early(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1", cap=3)])
    first = rh.hook(project, "PreToolUse", "WebFetch", URL.format(1), task="R1", agent_id="agent-r", code=404)
    rest = [_fetch(project, 2), _fetch(project, 3)]
    assert _blocked_flags([first, *rest]) == [False] * 3
    assert rh.is_blocked(_fetch(project, 4))


def test_tc59_redteam_blocked_calls_do_not_count_toward_the_run_cap(tmp_path):
    # R1 cap 1, R2 cap 3, run cap 3: R1's three over-cap attempts are blocked and leave no count, so R2's two calls fit.
    project = rh.research_project(tmp_path, tasks=[RTask("R1", cap=1), RTask("R2", cap=3)], run_call_cap=3)
    assert not rh.is_blocked(_search(project, "r1 ok", task="R1", agent="agent-1"))
    over = [_search(project, f"r1 over {i}", task="R1", agent="agent-1") for i in range(3)]
    assert _blocked_flags(over) == [True] * 3
    r2 = [_search(project, f"r2 {i}", task="R2", agent="agent-2") for i in range(2)]
    assert _blocked_flags(r2) == [False, False], [r.output for r in r2]
    status = rh.status(project, project.current_run)
    assert status["used"].get("R1") == 1, status
    assert status["used"].get("R2") == 2, status


def test_tc59_redteam_blocked_call_then_allowed_call_of_another_task(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1", cap=1), RTask("R2", cap=1)])
    assert not rh.is_blocked(_search(project, "x", task="R1", agent="agent-1"))
    assert rh.is_blocked(_search(project, "y", task="R1", agent="agent-1"))
    again = _search(project, "z", task="R2", agent="agent-2")
    assert not rh.is_blocked(again), again.output


def test_tc59_redteam_researcher_and_verifier_calls_share_the_cap_at_the_boundary(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1", cap=4)])
    cited = [Source(f"S{i}", URL.format(i), f"quote {i}") for i in (1, 2)]
    claims = [Claim("C1", "claim one", ("S1",)), Claim("C2", "claim two", ("S2",))]
    first = _fetch(project, 1, agent="researcher-1")
    second = _fetch(project, 2, agent="researcher-1")
    rh.write_finding(project, "R1", claims=claims, sources=cited, verdicts=None)
    v1 = _fetch(project, 1, role="verifier", agent="verifier-1")
    v2 = _fetch(project, 2, role="verifier", agent="verifier-1")
    assert _blocked_flags([first, second, v1, v2]) == [False] * 4, [r.output for r in (first, second, v1, v2)]
    # The fifth call is over the cap whichever role makes it.
    assert rh.is_blocked(_fetch(project, 1, role="verifier", agent="verifier-1"))
    assert rh.is_blocked(_search(project, "late", agent="researcher-1"))


def test_tc59_redteam_interleaved_verifier_and_researcher_calls_under_cap_are_all_allowed(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1", cap=6)])
    cited = [Source(f"S{i}", URL.format(i), f"quote {i}") for i in (1, 2, 3)]
    claims = [Claim(f"C{i}", f"claim {i}", (f"S{i}",)) for i in (1, 2, 3)]
    rh.write_finding(project, "R1", claims=claims, sources=cited, verdicts=None)
    order = [("researcher", 1), ("verifier", 1), ("researcher", 2), ("verifier", 2), ("researcher", 3), ("verifier", 3)]
    results = [_fetch(project, n, role=role, agent=f"{role}-1") for role, n in order]
    assert _blocked_flags(results) == [False] * 6, [r.output for r in results]


def test_tc59_redteam_the_same_url_in_other_surface_forms_each_counts_as_a_call(tmp_path):
    # Counting by URL (or by normalised URL) would let a fourth call through; every call is one call.
    project = rh.research_project(tmp_path, tasks=[RTask("R1", cap=3)])
    forms = ["https://Example.test/a", "https://example.test/a#frag", "https://example.test:443/a"]
    results = [rh.hook(project, "PreToolUse", "WebFetch", u, task="R1", agent_id="agent-r") for u in forms]
    assert _blocked_flags(results) == [False] * 3, [r.output for r in results]
    assert rh.is_blocked(rh.hook(project, "PreToolUse", "WebFetch", "https://example.test/a/", task="R1", agent_id="agent-r"))


@pytest.mark.parametrize("query", ["", " ", "日本語 \u2713 \U0001f600", "x" * 5000, "a\nb\tc", "'; DROP TABLE tasks; --"])
def test_tc59_redteam_odd_search_queries_under_cap_are_not_blocked(tmp_path, query):
    project = rh.research_project(tmp_path, tasks=[RTask("R1", cap=2)])
    res = _search(project, query)
    assert not rh.is_blocked(res), res.output


@pytest.mark.parametrize("url", ["https://example.test/a b?x=1&y=\u00e9", "https://example.test/%00", "https://ex\u00e4mple.test/", "http://example.test:8080/p;q"])
def test_tc59_redteam_odd_fetch_urls_under_cap_are_not_blocked(tmp_path, url):
    project = rh.research_project(tmp_path, tasks=[RTask("R1", cap=2)])
    res = rh.hook(project, "PreToolUse", "WebFetch", url, task="R1", agent_id="agent-r")
    assert not rh.is_blocked(res), res.output


def test_tc59_redteam_one_tasks_calls_do_not_use_up_another_tasks_cap(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1", cap=2), RTask("R2", cap=2)])
    r1 = [_search(project, f"a{i}", task="R1", agent="agent-1") for i in range(2)]
    r2 = [_search(project, f"b{i}", task="R2", agent="agent-2") for i in range(2)]
    assert _blocked_flags(r1 + r2) == [False] * 4, [r.output for r in r1 + r2]


# ------------------------------------------------------------------- 7.3: Cap field forms through `ck plan --research`

BAD_CAPS = ["80 calls", "0x50", "-1", "1e2", ""]


@pytest.mark.parametrize("cap", BAD_CAPS)
def test_tc59_redteam_unusual_cap_values_are_never_read_as_a_number_they_do_not_spell(tmp_path, cap):
    # A deep task defaults to 160. An unusual Cap must give that default (shown as defaulted) or be reported as a problem that keeps the
    # task out of `ready`; reading `0x50` as 80, `1e2` as 100 or `-1` as a cap is the break.
    project = rh.research_project(tmp_path, tasks=[RTask("R1", depth="deep", cap=cap)])
    out = project.ck("plan", "--research", project.spec)
    data = rh._json_or_none(out.stdout)
    assert data is not None, f"no JSON on stdout: {out.output}"
    default_used = data["caps"].get("R1") == 160 and "R1" in data["capsDefaulted"]
    reported = bool(data["problems"]) and "R1" not in data["ready"]
    lenient_ok = cap == "80 calls" and data["caps"].get("R1") == 80
    assert default_used or reported or lenient_ok, (cap, data["caps"], data["capsDefaulted"], data["problems"], data["ready"])


def test_tc59_redteam_cap_zero_is_taken_literally_or_reported_never_defaulted(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1", cap=0)])
    out = project.ck("plan", "--research", project.spec)
    data = rh._json_or_none(out.stdout)
    assert data is not None, out.output
    assert data["caps"].get("R1") == 0 or (data["problems"] and "R1" not in data["ready"]), (data["caps"], data["problems"])


def test_tc59_redteam_a_cap_in_the_file_is_never_listed_as_defaulted(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1", cap=7), RTask("R2")])
    out = project.ck("plan", "--research", project.spec)
    data = rh._json_or_none(out.stdout)
    assert data is not None, out.output
    assert data["caps"]["R1"] == 7 and data["capsDefaulted"] == ["R2"], (data["caps"], data["capsDefaulted"])


# ------------------------------------------------------------------------ 7.7: a capped researcher's unproven claims


def _capped_researcher(project, *, fetched=(1,), blocked=(2,), cap_note=None):
    """Researcher calls: the `fetched` URLs go through, the `blocked` ones run into the cap. Returns the blocked results."""
    allowed = [_fetch(project, n) for n in fetched]
    assert _blocked_flags(allowed) == [False] * len(allowed), [r.output for r in allowed]
    over = [_fetch(project, n) for n in blocked]
    assert _blocked_flags(over) == [True] * len(over), [r.output for r in over]
    return over


def _finding(project, claims, sources=None, verdicts=None, text=None):
    srcs = sources if sources is not None else [Source("S1", URL.format(1), "quote 1"), Source("S2", URL.format(2), "quote 2")]
    return rh.write_finding(project, "R1", claims=claims, sources=srcs, verdicts=verdicts, text=text)


def _capped_project(tmp_path, cap=1):
    project = rh.research_project(tmp_path, tasks=[RTask("R1", cap=cap)])
    rh.begin_run(project)
    return project


def test_tc63_redteam_capped_claims_without_verdict_or_proof_fail_the_gate(tmp_path):
    project = _capped_project(tmp_path, cap=1)
    _capped_researcher(project)
    _finding(project, [Claim("C1", "one", ("S1",)), Claim("C2", "two", ("S2",))], verdicts=[])
    code, data = rh.gate(project, "R1")
    assert code == 1, data


def test_tc63_redteam_a_supported_verdict_from_the_researcher_alone_does_not_confirm_a_capped_claim(tmp_path):
    project = _capped_project(tmp_path, cap=1)
    _capped_researcher(project)
    _finding(project, [Claim("C1", "one", ("S1",))], verdicts=[Verdict("C1", "S1", URL.format(1))])
    code, data = rh.gate(project, "R1")
    assert code == 1, data


def test_tc63_redteam_a_verifier_stopped_by_the_cap_leaves_the_claim_unconfirmed(tmp_path):
    # cap 1: the researcher's fetch uses the whole cap, so the verifier's fetch is blocked and proves nothing.
    project = _capped_project(tmp_path, cap=1)
    assert not rh.is_blocked(_fetch(project, 1))
    _finding(project, [Claim("C1", "one", ("S1",))], verdicts=None)
    blocked = _fetch(project, 1, role="verifier", agent="verifier-1")
    assert rh.is_blocked(blocked), blocked.output
    _finding(project, [Claim("C1", "one", ("S1",))], verdicts=[Verdict("C1", "S1", URL.format(1))])
    code, data = rh.gate(project, "R1")
    assert code == 1, data


def test_tc63_redteam_a_source_marked_fetched_whose_call_was_blocked_is_not_proof(tmp_path):
    project = _capped_project(tmp_path, cap=1)
    _capped_researcher(project, fetched=(1,), blocked=(2,))
    _finding(project, [Claim("C2", "two", ("S2",))], verdicts=[])
    code, data = rh.gate(project, "R1")
    assert code == 1, data


def test_tc63_redteam_marking_the_unproven_claims_unverified_passes_and_counts_them(tmp_path):
    project = _capped_project(tmp_path, cap=1)
    _capped_researcher(project)
    _finding(project, [Claim("C1", "one", (), unverified=True), Claim("C2", "two", (), unverified=True)], verdicts=[])
    code, data = rh.gate(project, "R1")
    assert code == 0, data
    assert data["summary"]["unverified"] == 2, data["summary"]
    assert data["summary"]["supported"] == 0, data["summary"]


def test_tc63_redteam_one_unverified_claim_does_not_excuse_its_unproven_neighbour(tmp_path):
    project = _capped_project(tmp_path, cap=1)
    _capped_researcher(project)
    _finding(project, [Claim("C1", "one", (), unverified=True), Claim("C2", "two", ("S2",))], verdicts=[])
    code, data = rh.gate(project, "R1")
    assert code == 1, data
    out = project.ck("gate", "--research", project.spec, "R1")
    assert "C2" in out.output, out.output


def test_tc63_redteam_the_word_unverified_in_the_prose_is_not_the_mark(tmp_path):
    project = _capped_project(tmp_path, cap=1)
    _capped_researcher(project)
    _finding(project, [Claim("C1", "one", ("S1",)), Claim("C2", "two", ("S2",))], verdicts=[],
             text="C1 is unverified [C1] (unverified). C2 is unverified too [C2] (unverified).")
    code, data = rh.gate(project, "R1")
    assert code == 1, data


@pytest.mark.parametrize("mark", ["false", "False", "no", 0, None, "true", "yes", 1, [True], {"v": True}])
def test_tc63_redteam_only_a_real_boolean_true_marks_a_claim_unverified(tmp_path, mark):
    # A string such as "false" is truthy in many languages; "true" as text is not the boolean either. Both must fail closed.
    project = _capped_project(tmp_path, cap=1)
    _capped_researcher(project)
    _finding(project, [Claim("C1", "one", (), unverified=mark)], verdicts=[], text="One thing is not confirmed [C1].")
    code, data = rh.gate(project, "R1")
    assert code == 1, (mark, data)


def test_tc63_redteam_unverified_claims_count_as_unverified_not_supported_even_with_a_forged_supported_verdict(tmp_path):
    project = _capped_project(tmp_path, cap=1)
    _capped_researcher(project)
    _finding(project, [Claim("C1", "one", ("S1",), unverified=True)], verdicts=[Verdict("C1", "S1", URL.format(1))])
    code, data = rh.gate(project, "R1")
    assert data is not None
    summary = data["summary"]
    assert summary["supported"] == 0, summary
    assert summary["unverified"] == 1, summary


def test_tc63_redteam_gate_result_is_the_same_with_and_without_the_task_flag_for_capped_findings(tmp_path):
    project = _capped_project(tmp_path, cap=1)
    _capped_researcher(project)
    _finding(project, [Claim("C1", "one", ("S1",))], verdicts=[])
    a = project.ck("gate", "--research", project.spec, "R1", "--json")
    b = project.ck("gate", "--research", project.spec, "--task", "1", "--json")
    assert a.exit_code == b.exit_code == 1, (a.output, b.output)
    assert a.stdout == b.stdout
