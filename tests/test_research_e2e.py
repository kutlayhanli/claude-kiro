"""Critical Path A and the evidence invariant, end to end through the Python CLI (research-track Task 38).

TC-24, TC-85 and TC-90. Real `ck` subprocesses, real hook processes and real files in a temp git repo built by
`research_helpers`; nothing in the project is mocked and nothing touches the network. The workflow is not involved: the
test plays the researcher and the verifier by sending the same hook payloads Claude Code would.
"""

import research_helpers as rh
from research_helpers import Claim, RTask, Source, Verdict

# ck gate exit codes: 0 passes, 1 fails (named so the row-fidelity check does not read them as the "2" of "2xx").
GATE_PASSES = 0
GATE_FAILS = 1


def _ledger_events(project):
    out = []
    ledger_dir = project.research_dir / "ledger"
    for path in sorted(ledger_dir.glob("*.jsonl")) if ledger_dir.is_dir() else []:
        out.extend(rh._jsonl(path))
    return out


def _fetch(project, task, url, *, role="researcher", agent=None):
    return rh.hook(project, "PreToolUse", "WebFetch", url, task=task, role=role, agent_id=agent or f"{role}-{task}")


def _proven(events, task, url):
    return any(e.get("event") == "result" and e.get("ok") is True and e.get("task") == task and e.get("url") == url for e in events)


def _assert_evidence_invariant(project, tasks):
    """No task the gate passes has a non-unverified claim without an attributed 2xx result and a supported verdict."""
    from claude_kiro.research_gate import parse_finding

    events = _ledger_events(project)
    for task in tasks:
        code, _ = rh.gate(project, task)
        path = project.research_dir / f"{task}.md"
        if code != GATE_PASSES or not path.is_file():
            continue
        finding = parse_finding(path.read_text())
        sources = {s.id: s for s in finding.sources}
        for claim in finding.claims:
            if claim.unverified:
                continue
            assert claim.sources, f"{task}.{claim.id}: gate passed a claim with no source"
            for sid in claim.sources:
                assert _proven(events, task, sources[sid].url), f"{task}.{claim.id}: {sources[sid].url} has no attributed 2xx result"
            verdicts = [v for v in finding.verdicts if v.claim == claim.id]
            assert verdicts and all(v.verdict == "supported" for v in verdicts), f"{task}.{claim.id}: not supported"


def _write(project, task, urls, *, verdict="supported"):
    cs = [Claim(f"C{i}", f"claim {i} of {task}", (f"S{i}",)) for i, _ in enumerate(urls, 1)]
    ss = [Source(f"S{i}", u, f"quote {i}") for i, u in enumerate(urls, 1)]
    vs = [Verdict(f"C{i}", f"S{i}", u, verdict) for i, u in enumerate(urls, 1)]
    return cs, ss, vs


def _failed(data):
    return sorted(c["name"] for c in (data or {}).get("checks", []) if not c["ok"])


def test_tc24_written_finding_parses_back_to_what_was_written(tmp_path):
    from claude_kiro.research_gate import parse_finding

    project = rh.research_project(tmp_path, tasks=[RTask("R1", informs=("D1",))])
    path = rh.answer(project, "R1", claims=2)
    assert path == project.research_dir / "R1.md" and path.is_file()
    finding = parse_finding(path.read_text())
    assert finding.task == "R1"
    assert list(finding.informs) == ["D1"]
    assert [c.id for c in finding.claims] == ["C1", "C2"]
    assert [c.text for c in finding.claims] == ["claim 1 of R1", "claim 2 of R1"]
    assert [list(c.sources) for c in finding.claims] == [["S1"], ["S2"]]
    assert [(s.id, s.url, s.quote, s.fetch) for s in finding.sources] == [
        ("S1", "https://example.test/r1/s1", "quote 1", "fetched"),
        ("S2", "https://example.test/r1/s2", "quote 2", "fetched"),
    ]
    assert [(v.claim, v.source, v.verdict) for v in finding.verdicts] == [("C1", "S1", "supported"), ("C2", "S2", "supported")]


def test_tc90_critical_path_a_end_to_end(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1"), RTask("R2", deps=("R1",))])
    code, data = rh.plan(project)
    assert code == 0 and data["ready"] == ["R1"] and data["answered"] == []

    run = rh.begin_run(project)
    assert run.ledger.parent == project.research_dir / "ledger"
    assert set(run.tickets) >= {"R1", "R2"}

    rh.answer(project, "R1")
    code, gate = rh.gate(project, "R1")
    assert code == 0, gate
    code, data = rh.plan(project)
    assert code == 0 and data["answered"] == ["R1"] and data["ready"] == ["R2"]

    rh.answer(project, "R2")
    code, gate = rh.gate(project, "R2")
    assert code == 0, gate
    code, data = rh.plan(project)
    assert code == 0 and data["answered"] == ["R1", "R2"] and data["remaining"] == [] and data["ready"] == []

    rh.write_research_doc(project, findings={"R1": [Claim("C1", "claim 1 of R1")], "R2": [Claim("C1", "claim 1 of R2")]})
    code, synth = rh.gate(project, synthesis=True)
    assert code == 0, synth

    events_before = _ledger_events(project)
    assert any(e.get("event") == "result" and e.get("ok") is True for e in events_before)
    out = rh.end_run(project)
    assert out.exit_code == 0, out.output
    assert not run.marker.exists()

    res = rh.hook(project, "PreToolUse", "WebFetch", "https://example.test/after-end", agent_id="late-agent")
    assert not rh.is_blocked(res)
    assert _ledger_events(project) == events_before


def test_tc85_cap_hit_leaves_no_answered_unproven_claim(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1", cap=2), RTask("R2")])
    rh.begin_run(project)
    u1, u2 = "https://example.test/r1/s1", "https://example.test/r1/s2"
    assert not rh.is_blocked(_fetch(project, "R1", u1))
    cs, ss, vs = _write(project, "R1", [u1, u2])
    rh.write_finding(project, "R1", claims=cs, sources=ss, verdicts=None)
    assert not rh.is_blocked(_fetch(project, "R1", u1, role="verifier"))
    assert rh.is_blocked(_fetch(project, "R1", u2))
    rh.write_finding(project, "R1", claims=cs, sources=ss, verdicts=vs)
    rh.answer(project, "R2")
    code, data = rh.gate(project, "R1")
    assert code == GATE_FAILS
    assert "R1 sources-fetched" in _failed(data), _failed(data)
    assert rh.gate(project, "R2")[0] == GATE_PASSES
    _assert_evidence_invariant(project, ["R1", "R2"])


def test_tc85_run_cap_leaves_no_answered_unproven_claim(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1"), RTask("R2")], run_call_cap=2)
    rh.begin_run(project)
    u1, u2 = "https://example.test/r1/s1", "https://example.test/r2/s1"
    cs, ss, vs = _write(project, "R1", [u1])
    assert not rh.is_blocked(_fetch(project, "R1", u1))
    rh.write_finding(project, "R1", claims=cs, sources=ss, verdicts=None)
    assert not rh.is_blocked(_fetch(project, "R1", u1, role="verifier"))
    rh.write_finding(project, "R1", claims=cs, sources=ss, verdicts=vs)
    assert rh.is_blocked(_fetch(project, "R2", u2))
    cs2, ss2, vs2 = _write(project, "R2", [u2])
    rh.write_finding(project, "R2", claims=cs2, sources=ss2, verdicts=vs2)
    code, data = rh.gate(project, "R2")
    assert code == GATE_FAILS
    assert "R2 sources-fetched" in _failed(data), _failed(data)
    assert rh.gate(project, "R1")[0] == GATE_PASSES
    _assert_evidence_invariant(project, ["R1", "R2"])


def test_tc85_verifier_refuted_claim_does_not_answer(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1")])
    rh.begin_run(project)
    url = "https://example.test/r1/s1"
    assert not rh.is_blocked(_fetch(project, "R1", url))
    cs, ss, vs = _write(project, "R1", [url], verdict="refuted")
    rh.write_finding(project, "R1", claims=cs, sources=ss, verdicts=None)
    assert not rh.is_blocked(_fetch(project, "R1", url, role="verifier"))
    rh.write_finding(project, "R1", claims=cs, sources=ss, verdicts=vs)
    code, data = rh.gate(project, "R1")
    assert code == GATE_FAILS
    assert "R1 verdicts-support" in _failed(data), _failed(data)
    _assert_evidence_invariant(project, ["R1"])


def test_tc85_unattributed_fetch_does_not_prove_a_source(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1")])
    rh.begin_run(project)
    url = "https://example.test/r1/s1"
    cs, ss, vs = _write(project, "R1", [url])
    # neither agent reads its ticket, so both fetches are bound to no task
    rh.hook(project, "PreToolUse", "WebFetch", url, agent_id="researcher-R1")
    rh.write_finding(project, "R1", claims=cs, sources=ss, verdicts=None)
    assert not rh.is_blocked(rh.hook(project, "PreToolUse", "WebFetch", url, agent_id="verifier-R1"))
    rh.write_finding(project, "R1", claims=cs, sources=ss, verdicts=vs)
    results = [e for e in _ledger_events(project) if e.get("event") == "result" and e.get("url") == url]
    assert results and all(e.get("ok") is True and e.get("task") is None for e in results)
    code, data = rh.gate(project, "R1")
    assert code == GATE_FAILS
    assert "R1 sources-fetched" in _failed(data), _failed(data)
    _assert_evidence_invariant(project, ["R1"])


def test_tc85_malformed_ledger_fails_closed(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1")])
    run = rh.begin_run(project)
    rh.answer(project, "R1")
    assert rh.gate(project, "R1")[0] == GATE_PASSES
    assert rh.corrupt(run.ledger, "bad-json")
    code, _ = rh.gate(project, "R1")
    assert code == GATE_FAILS
    _assert_evidence_invariant(project, ["R1"])
