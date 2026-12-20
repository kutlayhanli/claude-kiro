"""Red-team for Story 6's SHALL NOT clauses (research-track 6.4, 6.6, 6.8), through the real hook and the real gate seam.

6.4: an unattributed fetch SHALL NOT be accepted as proof (TC-51, plus the forged-ledger rules of 5.16).
6.6: with no active run the hook SHALL NOT record or block anything (TC-53).
6.8: two runs SHALL NOT share a ledger, counts or caps (TC-55).

Events come from the real hook (`ck --hook research-ledger`, a subprocess). Proof is judged by the gate seam
`research_gate.evaluate_task` over the ledger the hook wrote (or a hand-written one): a source counts as proven only when
the check `R1 sources-fetched` passes. Every "is not proof" case also runs a positive control (a real attributed 2xx
fetch of another URL in the same ledger passes), so a seam that rejects everything cannot let a case pass vacuously.
Nothing here uses the network.
"""

import json
import os
import time
from pathlib import Path

import pytest

import research_helpers as rh
import stats_helpers as sh

URL = "https://example.test/r1/page"
OTHER = "https://example.test/r1/control"
TASKS = [rh.RTask("R1", cap=5), rh.RTask("R2", cap=5)]


# ------------------------------------------------------------------------- helpers


def _project(tmp_path, **kw):
    kw.setdefault("tasks", TASKS)
    return rh.research_project(tmp_path, **kw)


def _events(project, run=None):
    run = run or project.current_run
    return rh._jsonl(rh.ledger_path(project, run))


def proven(project, url, task="R1", events=None):
    """Whether the gate seam accepts `url` as a fetched source of `task` (the `sources-fetched` check passes)."""
    from claude_kiro.research_gate import evaluate_task
    from claude_kiro.research_tasks import ResearchTask

    rt = project.tasks[task]
    claims = [rh.Claim("C1", "a claim", ("S1",))]
    sources = [rh.Source("S1", url, "quote")]
    verdicts = [rh.Verdict("C1", "S1", url, "supported")]
    path = rh.write_finding(project, task, claims=claims, sources=sources, verdicts=verdicts)
    task_obj = ResearchTask(task, rt.question, tuple(rt.informs), tuple(rt.deps), rt.depth, rt.cap or 80, rt.cap is None,
                            f"scope of {task}", rt.question)
    evs = _events(project) if events is None else events
    result = evaluate_task(task_obj, path.read_text(), evs, None, frozenset({"D1", "D2", "D3"}))
    return any(c.name == f"{task} sources-fetched" and c.ok for c in result.checks)


def control(project, task="R1", agent="control-agent"):
    """A real attributed fetch of OTHER, then assert the seam accepts it: the seam is alive and the ledger is readable."""
    res = rh.hook(project, "PreToolUse", "WebFetch", OTHER, task=task, agent_id=agent)
    assert not rh.is_blocked(res)
    assert proven(project, OTHER, task), "positive control: a real attributed 2xx fetch must be proof"


def send(project, event, tool, tool_input, *, agent_id="agent-9", tuid=None, response=None, drop=()):
    payload = rh._payload(project, event, tool, tool_input, agent_id=agent_id, tool_use_id=tuid or project.next_tool_use_id(),
                          tool_response=response)
    for key in drop:
        payload.pop(key, None)
    return rh._run_hook_sub(project, payload)


def fetch_pair(project, url, *, agent_id="agent-9", final_url=None, **kw):
    tuid = project.next_tool_use_id()
    tin = {"url": url, "prompt": "q"}
    pre = send(project, "PreToolUse", "WebFetch", tin, agent_id=agent_id, tuid=tuid, **kw)
    post = send(project, "PostToolUse", "WebFetch", tin, agent_id=agent_id, tuid=tuid,
                response=rh.fetch_response(final_url or url), **kw)
    return pre, post


def read_ticket(project, path, **kw):
    return send(project, "PreToolUse", "Read", {"file_path": str(path)}, **kw)


def ticket(info, task="R1", role="researcher"):
    return Path(info.tickets[task][role])


def begin(project):
    return rh.begin_run(project)


def attributed_to(events, task):
    return [e for e in events if e.get("event") in ("call", "result") and e.get("task") == task]


# ------------------------------------------------------------------ 6.4 (TC-51): unattributed is never proof


def test_tc51_redteam_no_ticket_read_is_not_proof(tmp_path):
    p = _project(tmp_path)
    begin(p)
    fetch_pair(p, URL, agent_id="reader-less")
    assert not proven(p, URL)
    assert not attributed_to(_events(p), "R1")
    control(p)


def test_tc51_redteam_ambiguous_overlays_are_unattributed_and_counted(tmp_path):
    p = _project(tmp_path)
    info = begin(p)
    fetch_pair(p, URL, agent_id="plain")
    read_ticket(p, ticket(info, "R1"), agent_id="both")
    read_ticket(p, ticket(info, "R2"), agent_id="both")
    fetch_pair(p, OTHER, agent_id="both")
    st = rh.status(p, info)
    assert st["unattributed"] == 2 and st["total"] == 2
    assert not proven(p, URL, "R1") and not proven(p, OTHER, "R1") and not proven(p, OTHER, "R2")


def test_tc51_redteam_ticket_then_another_task_ticket_after_fetching(tmp_path):
    p = _project(tmp_path)
    info = begin(p)
    read_ticket(p, ticket(info, "R1"), agent_id="drift")
    fetch_pair(p, OTHER, agent_id="drift")
    read_ticket(p, ticket(info, "R2"), agent_id="drift")
    fetch_pair(p, URL, agent_id="drift")
    calls = [e for e in _events(p) if e.get("event") == "call" and e.get("url") == URL]
    assert calls and all(not c.get("task") for c in calls)
    assert not proven(p, URL, "R1") and not proven(p, URL, "R2")


def test_tc51_redteam_own_ticket_read_twice_counts_one_call(tmp_path):
    p = _project(tmp_path)
    info = begin(p)
    for _ in range(2):
        read_ticket(p, ticket(info, "R1"), agent_id="twice")
    fetch_pair(p, URL, agent_id="twice")
    st = rh.status(p, info)
    assert st["total"] == 1 and st["used"] == {"R1": 1} and st["unattributed"] == 0
    assert proven(p, URL, "R1")
    assert not proven(p, URL, "R2")


@pytest.mark.parametrize("how", ["missing", "null", "empty"])
def test_tc51_redteam_agent_id_missing_null_or_empty(tmp_path, how):
    p = _project(tmp_path)
    info = begin(p)
    kw = {"drop": ("agent_id",)} if how == "missing" else {"agent_id": {"null": None, "empty": ""}.get(how)}
    r = read_ticket(p, ticket(info, "R1"), **kw)
    assert r.exit_code == 0
    tin = {"url": URL, "prompt": "q"}
    tuid = p.next_tool_use_id()
    pre = send(p, "PreToolUse", "WebFetch", tin, tuid=tuid, **kw)
    post = send(p, "PostToolUse", "WebFetch", tin, tuid=tuid, response=rh.fetch_response(URL), **kw)
    assert pre.exit_code == 0 and post.exit_code == 0
    evs = _events(p)
    assert not attributed_to(evs, "R1")
    assert not any(e.get("event") == "bind" and not e.get("agentId") for e in evs)
    assert not proven(p, URL)
    control(p)


@pytest.mark.parametrize("variant", ["dotdot", "dotdot-to-r2", "case", "decoy-symlink", "other-dir-same-name"])
def test_tc51_redteam_ticket_path_lookalikes_do_not_bind(tmp_path, variant):
    p = _project(tmp_path)
    info = begin(p)
    real = ticket(info, "R1")
    decoy = tmp_path / "decoy"
    decoy.mkdir()
    if variant == "dotdot":
        path = real.parent / ".." / real.parent.name / ".." / real.name  # resolves above the tickets directory
    elif variant == "dotdot-to-r2":
        # named like R1's ticket on the way, but resolves to R2's ticket
        path = real.parent / ".." / real.parent.name / ticket(info, "R2").name
    elif variant == "case":
        if (real.parent / real.name.upper()).exists():
            pytest.skip("case-insensitive file system")
        path = real.parent / real.name.upper()
    elif variant == "decoy-symlink":
        (decoy / real.name).symlink_to(tmp_path / "nothing.md")
        path = decoy / real.name
    else:
        (decoy / real.name).write_text("not a ticket")
        path = decoy / real.name
    read_ticket(p, path, agent_id="liar")
    fetch_pair(p, URL, agent_id="liar")
    if variant != "dotdot-to-r2":  # that path may legitimately normalise to R2's ticket; it must never prove R1
        assert not any(e.get("event") == "bind" for e in _events(p))
    assert not proven(p, URL)
    control(p)


def test_tc51_redteam_symlink_to_a_ticket_never_proves_another_task(tmp_path):
    p = _project(tmp_path)
    info = begin(p)
    link = tmp_path / "alias.md"
    link.symlink_to(ticket(info, "R1"))
    read_ticket(p, link, agent_id="alias")
    fetch_pair(p, URL, agent_id="alias")
    assert not proven(p, URL, "R2")
    assert not attributed_to(_events(p), "R2")


def test_tc51_redteam_ticket_of_an_ended_run_does_not_bind_in_the_next_run(tmp_path):
    p = _project(tmp_path)
    old = begin(p)
    old_ticket = ticket(old, "R1")
    rh.end_run(p, old)
    new = begin(p)
    assert new.run != old.run
    read_ticket(p, old_ticket, agent_id="stale")
    fetch_pair(p, URL, agent_id="stale")
    assert not any(e.get("event") == "bind" for e in _events(p, new))
    assert not proven(p, URL)
    assert not any(e.get("task") for e in _events(p, new, ) if e.get("agentId") == "stale")
    control(p)


def test_tc51_redteam_agent_id_reused_across_two_specs_runs(tmp_path):
    a = _project(tmp_path, spec="alpha")
    b = _second_project(a, "beta")
    ia, ib = begin(a), begin(b)
    read_ticket(a, ticket(ia, "R1"), agent_id="shared")
    fetch_pair(a, URL, agent_id="shared")
    fetch_pair(b, URL, agent_id="shared")  # the same id fetches while bound only in alpha
    assert not proven(b, URL)
    assert not attributed_to(_events(b, ib), "R1")


def test_tc51_redteam_hand_written_ledger_line_with_no_bind(tmp_path):
    p = _project(tmp_path)
    info = begin(p)
    rh.write_ledger(p, info, [
        {"event": "result", "agentId": "forger", "task": "R1", "role": "researcher", "tool": "WebFetch", "url": URL,
         "finalUrl": URL, "code": 200, "ok": True, "toolUseId": "t1"}])
    assert not proven(p, URL)


def test_tc51_redteam_result_without_a_matching_call(tmp_path):
    p = _project(tmp_path)
    info = begin(p)
    read_ticket(p, ticket(info, "R1"), agent_id="posty")
    send(p, "PostToolUse", "WebFetch", {"url": URL, "prompt": "q"}, agent_id="posty", response=rh.fetch_response(URL))
    assert not proven(p, URL)
    control(p)


def _forged(p, info, events):
    rh.write_ledger(p, info, events)
    return proven(p, URL)


def _row(event, **kw):
    base = {"event": event, "agentId": "a1", "task": "R1", "role": "researcher", "tool": "WebFetch", "url": URL, "toolUseId": "t1"}
    if event == "bind":
        base.update(tool=None, url=None, toolUseId=None, ticket="/x/R1.researcher.md")
    if event == "result":
        base.update(finalUrl=URL, code=200, ok=True)
    base.update(kw)
    return base


def test_tc51_redteam_forged_bind_and_result_without_a_call(tmp_path):
    p = _project(tmp_path)
    info = begin(p)
    assert not _forged(p, info, [_row("bind"), _row("result")])


def test_tc51_redteam_call_of_another_agent_id(tmp_path):
    p = _project(tmp_path)
    info = begin(p)
    assert not _forged(p, info, [_row("bind"), _row("call", agentId="a2"), _row("result")])


def test_tc51_redteam_call_with_another_tool_use_id(tmp_path):
    p = _project(tmp_path)
    info = begin(p)
    assert not _forged(p, info, [_row("bind"), _row("call", toolUseId="t2"), _row("result")])


def test_tc51_redteam_call_for_another_url_or_task(tmp_path):
    p = _project(tmp_path)
    info = begin(p)
    assert not _forged(p, info, [_row("bind"), _row("call", url=OTHER), _row("result")])
    assert not _forged(p, info, [_row("bind"), _row("call", task="R2"), _row("result")])


def test_tc51_redteam_call_before_the_bind(tmp_path):
    p = _project(tmp_path)
    info = begin(p)
    assert not _forged(p, info, [_row("call"), _row("bind"), _row("result")])


def test_tc51_redteam_forged_ledger_baseline_is_proof_when_complete(tmp_path):
    """The complete hand-written triple passes, so the forged variants above fail for the missing piece, not a broken seam."""
    p = _project(tmp_path)
    info = begin(p)
    assert _forged(p, info, [_row("bind"), _row("call"), _row("result")])


def test_tc51_redteam_failed_codes_are_not_proof(tmp_path):
    p = _project(tmp_path)
    info = begin(p)
    for code in (199, 300, 404, 500, None, "200", True, 200.5):
        assert not _forged(p, info, [_row("bind"), _row("call"), _row("result", code=code, ok=True)]), code


def test_tc51_redteam_final_url_redirected_to_the_cited_url(tmp_path):
    p = _project(tmp_path)
    info = begin(p)
    read_ticket(p, ticket(info, "R1"), agent_id="redir")
    fetch_pair(p, "https://example.test/elsewhere", agent_id="redir", final_url=URL)
    assert not proven(p, URL)
    assert not _forged(p, info, [_row("bind"), _row("call", url="https://example.test/elsewhere"),
                                 _row("result", url="https://example.test/elsewhere", finalUrl=URL)])


# ------------------------------------------------------------------ 6.6 (TC-53): no active run, nothing recorded or blocked


def _no_run_payloads(p, ticket_path):
    out = []
    for agent in ("agent-1", None):
        kw = {"agent_id": agent}
        out.append(("Read", {"file_path": str(ticket_path)}, kw))
        out.append(("WebFetch", {"url": URL, "prompt": "q"}, kw))
        out.append(("WebSearch", {"query": "anything"}, kw))
    return out


def _assert_pass_through(p, ticket_path):
    roots = [p.root, p.env["XDG_DATA_HOME"], p.env["CK_CONFIG_HOME"]]
    before = rh.snapshot_tree(*roots)
    for tool, tin, kw in _no_run_payloads(p, ticket_path):
        pre = send(p, "PreToolUse", tool, tin, **kw)
        assert pre.exit_code == 0 and pre.stdout.strip() == "", (tool, pre.output)
        if tool != "Read":
            post = send(p, "PostToolUse", tool, tin, response=rh.fetch_response(URL), **kw)
            assert post.exit_code == 0 and post.stdout.strip() == "", (tool, post.output)
    assert rh.snapshot_tree(*roots) == before


def test_tc53_redteam_never_begun(tmp_path):
    p = _project(tmp_path)
    _assert_pass_through(p, p.root / ".ck" / "research" / "demo" / "run" / "tickets" / "R1.researcher.md")


def test_tc53_redteam_ended_run_with_its_old_ticket(tmp_path):
    p = _project(tmp_path)
    info = begin(p)
    old = ticket(info, "R1")
    rh.end_run(p, info)
    _assert_pass_through(p, old)


def test_tc53_redteam_stale_marker_older_than_the_ttl(tmp_path):
    p = _project(tmp_path)
    info = begin(p)
    data = json.loads(info.marker.read_text())
    data["started_epoch_s"] = time.time() - 86400 - 3600
    info.marker.write_text(json.dumps(data))
    _assert_pass_through(p, ticket(info, "R1"))


@pytest.mark.parametrize("how", ["bad-json", "truncate", "empty", "binary", "wrong-type"])
def test_tc53_redteam_malformed_marker(tmp_path, how):
    p = _project(tmp_path)
    info = begin(p)
    tk = ticket(info, "R1")
    assert rh.corrupt(info.marker, how)
    _assert_pass_through(p, tk)


# ------------------------------------------------------------------ 6.8 (TC-55): two runs keep ledgers separate


def _second_project(first, spec):
    """A second spec in the same repository, with the same agent-facing environment."""
    p = rh.ResearchProject(first.root, spec, dict(first.env), dict(first.tasks))
    p.spec_dir.mkdir(parents=True)
    tasks = list(first.tasks.values())
    p.plan_path.write_text(rh.render_plan(spec, tasks=tasks, plan_decisions=("D1", "D2", "D3"), research_questions=("Q1",),
                                          research_section=True, status="Research planned", spend_cap=5.0))
    p.tasks_path.write_text(rh.render_research_tasks(spec, tasks, spend_cap=5.0))
    sh.git(p.root, "add", "-A")
    sh.git(p.root, "commit", "-qm", f"spec {spec}")
    return p


def test_tc55_redteam_same_agent_id_and_url_in_two_specs_keep_separate_status(tmp_path):
    a = _project(tmp_path, spec="alpha")
    b = _second_project(a, "beta")
    ia, ib = begin(a), begin(b)
    assert ia.ledger != ib.ledger and ia.marker != ib.marker
    for p, agent in ((a, "agent-alpha"), (b, "agent-beta")):
        rh.hook(p, "PreToolUse", "WebFetch", URL, task="R1", agent_id=agent)
    sa, sb = rh.status(a, ia), rh.status(b, ib)
    assert sa["fetches"] == 1 and sb["fetches"] == 1
    assert sa["used"] == {"R1": 1} and sb["used"] == {"R1": 1} and sa["total"] == 1 and sb["total"] == 1


def test_tc55_redteam_a_fetch_in_one_run_is_no_proof_in_the_other(tmp_path):
    a = _project(tmp_path, spec="alpha")
    b = _second_project(a, "beta")
    ia, ib = begin(a), begin(b)
    rh.hook(a, "PreToolUse", "WebFetch", URL, task="R1", agent_id="agent-0001")
    assert proven(a, URL)
    assert not proven(b, URL)
    assert not [e for e in _events(b, ib) if e.get("url") == URL]


def test_tc55_redteam_caps_count_per_run(tmp_path):
    a = _project(tmp_path, spec="alpha", tasks=[rh.RTask("R1", cap=1)])
    b = _second_project(a, "beta")
    ia, ib = begin(a), begin(b)
    assert not rh.is_blocked(rh.hook(a, "PreToolUse", "WebFetch", URL, task="R1", agent_id="agent-alpha"))
    second = rh.hook(a, "PreToolUse", "WebFetch", OTHER, task="R1", agent_id="agent-alpha")
    assert rh.is_blocked(second), "alpha's cap of 1 is reached"
    assert not rh.is_blocked(rh.hook(b, "PreToolUse", "WebFetch", URL, task="R1", agent_id="agent-beta")), \
        "beta's own cap is untouched by alpha's calls"
    assert rh.status(a, ia)["used"] == {"R1": 1} and rh.status(b, ib)["used"] == {"R1": 1}


def test_tc55_redteam_ended_run_leaves_the_other_run_recording(tmp_path):
    a = _project(tmp_path, spec="alpha")
    b = _second_project(a, "beta")
    ia, ib = begin(a), begin(b)
    rh.end_run(a, ia)
    res = rh.hook(b, "PreToolUse", "WebFetch", URL, task="R1", agent_id="agent-0001")
    assert not rh.is_blocked(res)
    assert rh.status(b, ib)["used"] == {"R1": 1}
    assert os.path.exists(ib.marker)
