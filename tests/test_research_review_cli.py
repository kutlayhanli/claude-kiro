"""Review-finding tests through the real `ck` CLI and hook (research-track Task 60).

TC-116 (default task set of `ck gate --research`), TC-118 (re-run tickets and attribution), TC-106 (a refuted claim marked
`unverified`) and the CLI half of TC-110 (a stale RESEARCH.md rejected). Real `ck gate`, `ck progress begin` and
`research-ledger` hook processes on real files in a temp git repo built by `research_helpers`; nothing is mocked.
"""

import json
from pathlib import Path

import research_helpers as rh
from research_helpers import Claim, RTask, Source, Verdict

GATE_PASSES = 0
GATE_FAILS = 1


def _names(data, ok=None):
    return sorted(c["name"] for c in data["checks"] if ok is None or c["ok"] is ok)


def _need(data, out):
    assert data is not None, f"no ck-gate/1 JSON (exit {out.exit_code}): {out.output}"
    return data


def _gate(project, *args):
    out = project.ck("gate", "--research", project.spec, *args, "--json")
    return out.exit_code, _need(rh._json_or_none(out.stdout), out), out


# --------------------------------------------------------------------------- TC-116


def test_tc116_default_gate_checks_only_tasks_with_a_finding_and_a_named_task_still_fails(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1"), RTask("R2")])
    rh.answer(project, "R1")
    assert not (project.research_dir / "R2.md").exists()

    code, data, out = _gate(project)
    assert code == GATE_PASSES, out.output
    assert data["tasks"] == ["R1"]
    assert not [n for n in _names(data) if n.startswith("R2 ")], _names(data)

    code, data, out = _gate(project, "R2")
    assert code == GATE_FAILS, out.output
    assert "R2 finding-present" in _names(data, ok=False)


# --------------------------------------------------------------------------- TC-118


def test_tc118_a_rerun_gives_tickets_for_every_task_opens_only_unanswered_and_attributes_by_ticket(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1"), RTask("R2")])
    rh.answer(project, "R1")
    rh.end_run(project)

    out = project.ck("progress", "begin", project.spec, "--kind", "research", "--json")
    assert out.exit_code == 0, out.output
    data = json.loads(out.stdout)
    tickets = data["research"]["tickets"]
    assert sorted(tickets) == ["R1", "R2"]
    for task in ("R1", "R2"):
        assert sorted(tickets[task]) == ["researcher", "verifier"]
        assert Path(tickets[task]["researcher"]).is_file()

    start = json.loads(Path(data["file"]).read_text().splitlines()[0])
    assert start["kind"] == "start"
    assert start["open"] == ["R2"]

    info = rh._run_from_marker(project)
    assert info is not None
    project.run_info = info
    res = rh.hook(project, "PreToolUse", "WebFetch", "https://example.test/r1/again", task="R1", agent_id="researcher-R1-rerun")
    assert not rh.is_blocked(res), res.output
    events = [e for e in rh._jsonl(info.ledger) if e.get("event") == "call"]
    assert [e.get("task") for e in events] == ["R1"], events


# --------------------------------------------------------------------------- TC-106


def _refuted_project(tmp_path, *, marked):
    project = rh.research_project(tmp_path, tasks=[RTask("R1")])
    u1, u2 = "https://example.test/r1/s1", "https://example.test/r1/s2"
    c1 = Claim("C1", "claim 1 of R1", ("S1",))
    c2 = Claim("C2", "claim 2 of R1", ("S2",), unverified=marked)
    sources = [Source("S1", u1, "quote 1"), Source("S2", u2, "quote 2")]
    for u in (u1, u2):
        res = rh.hook(project, "PreToolUse", "WebFetch", u, task="R1", role="researcher", agent_id="researcher-R1")
        assert not rh.is_blocked(res), res.output
    verdicts = [Verdict("C1", "S1", u1), Verdict("C2", "S2", u2, "refuted", "page contradicts the claim")]
    rh.write_finding(project, "R1", claims=[c1, c2], sources=sources, verdicts=verdicts)
    res = rh.hook(project, "PreToolUse", "WebFetch", u1, task="R1", role="verifier", agent_id="verifier-R1")
    assert not rh.is_blocked(res), res.output
    return project, c1, c2


def test_tc106_a_refuted_claim_marked_unverified_passes_unmarked_fails_and_synthesis_must_not_upgrade_it(tmp_path):
    project, c1, c2 = _refuted_project(tmp_path / "marked", marked=True)
    code, data, out = _gate(project, "R1")
    assert code == GATE_PASSES, out.output
    assert data["summary"]["supported"] == 1
    assert data["summary"]["unverified"] == 1

    bare, _, _ = _refuted_project(tmp_path / "unmarked", marked=False)
    code, data, out = _gate(bare, "R1")
    assert code == GATE_FAILS, out.output
    support = {c["name"]: c for c in data["checks"]}["R1 verdicts-support"]
    assert not support["ok"] and "C2" in support["detail"], support

    # The synthesis: stating C2 without its (unverified) mark is an upgrade and is rejected.
    doc = rh.write_research_doc(project, findings={"R1": [c1, c2]}, unknown=["R1.C2: claim 2 of R1 (unverified)"])
    doc.write_text("\n".join(l.replace(" (unverified)", "") if "[R1.C2]" in l and l.startswith("- ") else l
                             for l in doc.read_text().split("\n")))
    code, data, out = _gate(project, "R1", "--synthesis", "--reject")
    assert code == GATE_FAILS, out.output
    assert "synthesis-no-upgrade" in _names(data, ok=False)
    assert not doc.exists()
    assert (project.spec_dir / "RESEARCH.rejected.md").is_file()

    rh.write_research_doc(project, findings={"R1": [c1, c2]})
    code, data, out = _gate(project, "R1", "--synthesis", "--reject")
    assert code == GATE_PASSES, out.output
    assert doc.is_file()


# --------------------------------------------------------------------------- TC-110 (CLI half)


def test_tc110_a_research_md_citing_a_task_no_longer_answered_fails_and_is_renamed(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1"), RTask("R2")])
    rh.answer(project, "R1")
    claims = [Claim("C1", "claim 1 of R1", ("S1",))]
    doc = rh.write_research_doc(project, findings={"R1": claims}, unknown=["R2: what does the vendor support? (not started)"])
    code, data, out = _gate(project, "--synthesis")
    assert code == GATE_PASSES, out.output

    # The re-run's R1 no longer passes its gate: its claim lost its source.
    rh.write_finding(project, "R1", claims=[Claim("C1", "claim 1 of R1", ())], sources=[], verdicts=[])
    code, data, out = _gate(project, "--synthesis", "--reject")
    assert code == GATE_FAILS, out.output
    assert not doc.exists()
    assert (project.spec_dir / "RESEARCH.rejected.md").is_file()
    assert "RESEARCH.rejected.md" in str(data["summary"].get("rejectedTo"))
