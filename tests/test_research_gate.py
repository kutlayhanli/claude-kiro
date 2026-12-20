"""`ck gate --research` through the real CLI (research-track Task 36).

TC-29, TC-30, TC-35, TC-36, TC-37, TC-38, TC-40, TC-41, TC-42, TC-44, TC-63, TC-94, TC-96, TC-104, TC-105 and the gate
half of TC-86 (NFR-2). Every test runs the real `ck gate --research` subprocess in a temp git repo built by
`research_helpers`; proof fetches go through the real `research-ledger` hook (`research_helpers.hook`). Nothing in the
project is mocked. Project modules are imported inside the one test that needs the seam (TC-36).
"""

import json
import re
from pathlib import Path

import research_helpers as rh
from research_helpers import Claim, RTask, Source, Verdict

RULES = (
    "finding-present", "inputs-readable", "claims-sourced", "sources-in-agent-ledger", "sources-fetched",
    "claims-have-verdict", "verdicts-support", "informs-decision",
)
SYNTHESIS = ("synthesis-cites", "synthesis-no-upgrade", "synthesis-unknowns-listed")


def url(task, n=1):
    return f"https://example.test/{task.lower()}/s{n}"


# --------------------------------------------------------------------------- helpers


def run_gate(project, *args):
    """`ck gate --research <spec> <args> --json`; returns (exit code, parsed JSON or None, the process result)."""
    out = project.ck("gate", "--research", project.spec, *args, "--json")
    return out.exit_code, rh._json_or_none(out.stdout), out


def need(data, out):
    assert data is not None, f"ck gate --research printed no ck-gate/1 JSON (exit {out.exit_code}): {out.output}"
    return data


def check(data, task, rule):
    by_name = {c["name"]: c for c in data["checks"]}
    assert f"{task} {rule}" in by_name, f"no check '{task} {rule}' in {sorted(by_name)}"
    return by_name[f"{task} {rule}"]


def failed_names(data):
    return sorted(c["name"] for c in data["checks"] if not c["ok"])


def fetch(project, task, role, agent, target, code=200):
    """One real hook fetch (the binds, the PreToolUse and the PostToolUse), bound to `task` as `role`."""
    return rh.hook(project, "PreToolUse", "WebFetch", target, task=task, role=role, agent_id=agent, code=code)


def claim(n, task="R1", sources=None, unverified=False):
    return Claim(f"C{n}", f"claim {n} of {task}", tuple(sources) if sources is not None else (f"S{n}",), unverified)


def source(n, task="R1", fetch_state="fetched"):
    return Source(f"S{n}", url(task, n), f"quote {n}", fetch_state)


def verdict(n, task="R1", kind="supported", src=..., target=...):
    return Verdict(f"C{n}", f"S{n}" if src is ... else src, url(task, n) if target is ... else target, kind)


def proven(project, task="R1", claims=1):
    """A passing finding for `task` with `claims` proven claims (real researcher and verifier fetches)."""
    return rh.answer(project, task, claims=claims)


def project_of(tmp_path, *tasks, **kw):
    return rh.research_project(tmp_path, tasks=list(tasks) or [RTask("R1")], **kw)


# --------------------------------------------------------------------------- TC-29, TC-30


def test_tc29_refuted_and_unreachable_claims_fail_verdicts_support_naming_both(tmp_path):
    project = project_of(tmp_path)
    rh.write_finding(project, "R1", claims=[claim(1), claim(2)], sources=[source(1), source(2)],
                     verdicts=[verdict(1, kind="refuted"), verdict(2, kind="unreachable")])
    fetch(project, "R1", "researcher", "researcher-1", url("R1", 1))
    fetch(project, "R1", "researcher", "researcher-1", url("R1", 2))
    code, data, out = run_gate(project, "--task", "R1")
    data = need(data, out)
    assert code == 1, out.output
    support = check(data, "R1", "verdicts-support")
    assert not support["ok"]
    assert "C1" in support["detail"] and "C2" in support["detail"], support["detail"]


def test_tc30_unverified_claim_needs_no_source_or_verdict_and_is_counted(tmp_path):
    project = project_of(tmp_path)
    c1 = claim(1, sources=(), unverified=True)
    c2 = claim(2)
    rh.write_finding(project, "R1", claims=[c1, c2], sources=[source(2)], verdicts=[verdict(2)])
    fetch(project, "R1", "researcher", "researcher-1", url("R1", 2))
    fetch(project, "R1", "verifier", "verifier-1", url("R1", 2))
    code, data, out = run_gate(project, "--task", "R1")
    data = need(data, out)
    assert code == 0, out.output
    assert data["ok"] is True
    assert data["summary"]["unverified"] == 1
    assert data["summary"]["supported"] == 1


# --------------------------------------------------------------------------- TC-35, TC-36


def _r1_fails_r2_passes(tmp_path):
    project = project_of(tmp_path, RTask("R1"), RTask("R2"))
    proven(project, "R2")
    rh.write_finding(project, "R1", claims=[claim(1, sources=())], sources=[], verdicts=[])
    return project


def test_tc35_every_task_is_checked_one_check_per_rule_and_a_named_task_alone(tmp_path):
    project = _r1_fails_r2_passes(tmp_path)
    code, data, out = run_gate(project)
    data = need(data, out)
    assert code == 1, out.output
    assert data["schema"] == "ck-gate/1"
    assert data["tasks"] == ["R1", "R2"]
    names = [c["name"] for c in data["checks"]]
    for task in ("R1", "R2"):
        mine = [n[len(task) + 1:] for n in names if n.startswith(f"{task} ")]
        assert sorted(mine) == sorted(RULES), f"{task}: {mine}"
    assert not check(data, "R1", "claims-sourced")["ok"]
    assert all(check(data, "R2", rule)["ok"] for rule in RULES)

    code2, data2, out2 = run_gate(project, "--task", "R2")
    data2 = need(data2, out2)
    assert code2 == 0, out2.output
    assert data2["tasks"] == ["R2"]
    assert all(n.startswith("R2 ") for n in (c["name"] for c in data2["checks"]))

    out3 = project.ck("gate", "--research", project.spec, "R2", "--json")
    assert out3.exit_code == 0, out3.output
    assert rh._json_or_none(out3.stdout)["tasks"] == ["R2"]


def test_tc36_cli_checks_equal_the_evaluate_task_seam(tmp_path):
    from claude_kiro import research_gate, research_tasks

    project = project_of(tmp_path)
    # C1 proven by both roles, C2 sourced and fetched but with no verdict: a mixed result, so the comparison is not trivial.
    rh.write_finding(project, "R1", claims=[claim(1), claim(2)], sources=[source(1), source(2)], verdicts=[verdict(1)])
    for n in (1, 2):
        fetch(project, "R1", "researcher", "researcher-1", url("R1", n))
    fetch(project, "R1", "verifier", "verifier-1", url("R1", 1))
    code, data, out = run_gate(project, "--task", "R1")
    data = need(data, out)
    assert code == 1, out.output

    doc = research_tasks.parse_research_tasks_text(project.tasks_path.read_text())
    task = next(t for t in doc.tasks if t.id == "R1")
    finding_text = (project.research_dir / "R1.md").read_text()
    events = rh._jsonl(rh.ledger_path(project, project.current_run))
    evaluation = research_gate.evaluate_task(task, finding_text, events, None, frozenset({"D1", "D2", "D3"}))

    def plain(name):
        return name[len("R1 "):] if name.startswith("R1 ") else name

    via_seam = [(plain(c.name), c.ok) for c in evaluation.checks]
    via_cli = [(plain(c["name"]), c["ok"]) for c in data["checks"]]
    assert via_cli == via_seam
    assert any(not ok for _, ok in via_seam) and any(ok for _, ok in via_seam)


# --------------------------------------------------------------------------- TC-37 .. TC-42


def test_tc37_claim_with_empty_sources_fails_claims_sourced(tmp_path):
    project = project_of(tmp_path)
    rh.write_finding(project, "R1", claims=[claim(1, sources=()), claim(2)], sources=[source(2)], verdicts=[verdict(2)])
    code, data, out = run_gate(project, "--task", "R1")
    data = need(data, out)
    assert code == 1, out.output
    sourced = check(data, "R1", "claims-sourced")
    assert not sourced["ok"]
    assert "C1" in sourced["detail"]


def test_tc38_source_missing_from_or_failed_in_the_agent_ledger_fails_naming_both(tmp_path):
    project = project_of(tmp_path)
    rh.write_finding(project, "R1", claims=[claim(1, sources=("S9",)), claim(2, sources=("S2",))],
                     sources=[source(2, fetch_state="failed")], verdicts=[])
    code, data, out = run_gate(project, "--task", "R1")
    data = need(data, out)
    assert code == 1, out.output
    ledger = check(data, "R1", "sources-in-agent-ledger")
    assert not ledger["ok"]
    assert "C1" in ledger["detail"] and "C2" in ledger["detail"], ledger["detail"]


def test_tc40_claim_without_verdict_fails_unless_marked_unverified(tmp_path):
    project = project_of(tmp_path)
    rh.write_finding(project, "R1", claims=[claim(1)], sources=[source(1)], verdicts=[])
    fetch(project, "R1", "researcher", "researcher-1", url("R1", 1))
    code, data, out = run_gate(project, "--task", "R1")
    data = need(data, out)
    assert code == 1, out.output
    have = check(data, "R1", "claims-have-verdict")
    assert not have["ok"] and "C1" in have["detail"]

    rh.write_finding(project, "R1", claims=[claim(1, unverified=True)], sources=[source(1)], verdicts=[])
    code, data, out = run_gate(project, "--task", "R1")
    data = need(data, out)
    assert check(data, "R1", "claims-have-verdict")["ok"], data["checks"]
    assert code == 0, out.output


def _set_informs(project, value):
    path = project.research_dir / "R1.md"
    text = path.read_text()
    line = r"(?m)^\*\*Informs:\*\*.*\n"
    assert re.search(line, text), text
    path.write_text(re.sub(line, "" if value is None else f"**Informs:** {value}\n", text, count=1))


def test_tc41_informs_must_name_a_decision_of_plan_md(tmp_path):
    project = project_of(tmp_path, RTask("R1", informs=("D4",)), plan_decisions=("D1", "D2", "D3"))
    proven(project, "R1")

    _set_informs(project, "D4")  # named only in PLAN.md's ## Research
    code, data, out = run_gate(project, "--task", "R1")
    data = need(data, out)
    assert check(data, "R1", "informs-decision")["ok"], data["checks"]
    assert code == 0, out.output

    for value, needle in ((None, None), ("D9", "D9"), ("Q2", "Q2")):
        _set_informs(project, value) if value is not None else _set_informs(project, None)
        code, data, out = run_gate(project, "--task", "R1")
        data = need(data, out)
        informs = check(data, "R1", "informs-decision")
        assert code == 1, f"{value}: {out.output}"
        assert not informs["ok"], f"{value}: {informs}"
        if needle:
            assert needle in informs["detail"], informs["detail"]
        # restore a valid line for the next variant
        path = project.research_dir / "R1.md"
        text = path.read_text()
        if "**Informs:**" not in text:
            path.write_text(text.replace("**Task:** R1", "**Informs:** D4\n**Task:** R1", 1))


def test_tc42_task_without_a_finding_fails_finding_present(tmp_path):
    project = project_of(tmp_path, RTask("R1"), RTask("R2"))
    proven(project, "R1")
    code, data, out = run_gate(project, "--task", "R2")
    data = need(data, out)
    assert code == 1, out.output
    present = check(data, "R2", "finding-present")
    assert not present["ok"]
    assert "R2" in present["detail"]


# --------------------------------------------------------------------------- TC-44


def test_tc44_usage_errors_exit_2_naming_the_file_or_the_task(tmp_path):
    bare = rh.research_project(tmp_path / "none", tasks=[])
    assert not bare.tasks_path.exists()
    out = bare.ck("gate", "--research", bare.spec, "--json")
    assert out.exit_code == 2, out.output
    assert "research-tasks.md" in out.output

    project = project_of(tmp_path / "some")
    proven(project, "R1")
    out = project.ck("gate", "--research", project.spec, "--task", "R7", "--json")
    assert out.exit_code == 2, out.output
    assert "R7" in out.output

    out = project.ck("gate", "--research", project.spec, "--task", "1", "--json")
    assert out.exit_code == 0, out.output
    assert rh._json_or_none(out.stdout)["tasks"] == ["R1"]


# --------------------------------------------------------------------------- TC-63


def test_tc63_claims_without_verdict_or_hook_proof_fail_unless_marked_unverified(tmp_path):
    project = project_of(tmp_path)
    # The researcher was stopped by its cap: sourced claims, no hook ledger, no verdicts, not marked unverified.
    rh.write_finding(project, "R1", claims=[claim(1), claim(2)], sources=[source(1), source(2)], verdicts=None)
    code, data, out = run_gate(project, "--task", "R1")
    data = need(data, out)
    assert code == 1, out.output
    assert not check(data, "R1", "sources-fetched")["ok"]
    assert not check(data, "R1", "claims-have-verdict")["ok"]

    rh.write_finding(project, "R1", claims=[claim(1, unverified=True), claim(2, unverified=True)],
                     sources=[source(1), source(2)], verdicts=None)
    code, data, out = run_gate(project, "--task", "R1")
    data = need(data, out)
    assert code == 0, out.output
    assert data["summary"]["unverified"] == 2
    assert data["summary"]["supported"] == 0


# --------------------------------------------------------------------------- TC-86 (gate half)


def test_tc86_gate_output_is_identical_between_runs(tmp_path):
    project = project_of(tmp_path, RTask("R1"), RTask("R2"))
    proven(project, "R2")
    rh.write_finding(project, "R1", claims=[claim(1, sources=())], sources=[], verdicts=[])
    seen = []
    for _ in range(2):
        code, data, out = run_gate(project)
        data = need(data, out)
        data.pop("durationS", None)
        seen.append((code, json.dumps(data, sort_keys=True)))
    assert seen[0] == seen[1]
    assert seen[0][0] == 1


# --------------------------------------------------------------------------- TC-94, TC-105 (synthesis)


def _synthesis_project(tmp_path):
    """R1 answered (C1 proven, C2 unverified), R2 failed, R3 not started, and a well-formed RESEARCH.md for them."""
    project = project_of(tmp_path, RTask("R1"), RTask("R2"), RTask("R3"))
    proven(project, "R1")
    c1 = claim(1)
    c2 = claim(2, sources=(), unverified=True)
    rh.write_finding(project, "R1", claims=[c1, c2], sources=[source(1)], verdicts=[verdict(1)])
    rh.write_finding(project, "R2", claims=[claim(1, "R2", sources=())], sources=[], verdicts=[])
    rh.write_research_doc(project, findings={"R1": [c1, c2]},
                          unknown=["R2: what does the vendor support? (failed)", "R3: what does the vendor support? (not started)"])
    return project


def _edit_doc(project, fn):
    path = project.spec_dir / "RESEARCH.md"
    path.write_text(fn(path.read_text()))


def _synthesis(project, *extra):
    code, data, out = run_gate(project, "--synthesis", *extra)
    return code, need(data, out), out


def test_tc94_a_well_formed_research_md_passes_and_each_minimal_change_fails_one_check(tmp_path):
    project = _synthesis_project(tmp_path)
    code, data, out = _synthesis(project)
    assert code == 0, out.output
    for name in SYNTHESIS:
        assert {c["name"]: c["ok"] for c in data["checks"]}.get(name) is True, data["checks"]

    def uncited(text):
        return text.replace("\n\n## Sources", "\n- A bullet with no citation\n\n## Sources", 1)

    def prose(text):
        return text.replace("\n\n## Sources", "\nThis line is free prose, not a bullet.\n\n## Sources", 1)

    def unmarked(text):
        return "\n".join(line.replace(" (unverified)", "") if "[R1.C2]" in line else line for line in text.split("\n"))

    def unlisted(text):
        return "\n".join(line for line in text.split("\n") if not line.startswith("- R1.C2:"))

    for label, mutate, failing in (
        ("uncited bullet", uncited, "synthesis-cites"),
        ("prose line", prose, "synthesis-cites"),
        ("unverified without its mark", unmarked, "synthesis-no-upgrade"),
        ("unverified missing from Still unknown", unlisted, "synthesis-unknowns-listed"),
    ):
        project = _synthesis_project(tmp_path / label.replace(" ", "-"))
        _edit_doc(project, mutate)
        code, data, out = _synthesis(project)
        assert code == 1, f"{label}: {out.output}"
        assert failed_names(data) == [failing], f"{label}: {data['checks']}"


def test_tc105_reject_renames_a_failing_research_md_and_nothing_else(tmp_path):
    project = _synthesis_project(tmp_path / "fail")
    _edit_doc(project, lambda t: t.replace("\n\n## Sources", "\n- A bullet with no citation\n\n## Sources", 1))
    doc, rejected = project.spec_dir / "RESEARCH.md", project.spec_dir / "RESEARCH.rejected.md"
    original = doc.read_bytes()

    before = rh.snapshot_tree(project.spec_dir)
    code, data, out = _synthesis(project)
    assert code == 1, out.output
    assert rh.snapshot_tree(project.spec_dir) == before, "the gate changed a file without --reject"

    rejected.write_text("an older rejected file")
    code, data, out = _synthesis(project, "--reject")
    assert code == 1, out.output
    assert not doc.exists()
    assert rejected.read_bytes() == original
    assert "RESEARCH.rejected.md" in str(data["summary"].get("rejectedTo"))

    passing = _synthesis_project(tmp_path / "pass")
    kept = (passing.spec_dir / "RESEARCH.md").read_bytes()
    code, data, out = _synthesis(passing, "--reject")
    assert code == 0, out.output
    assert (passing.spec_dir / "RESEARCH.md").read_bytes() == kept
    assert not (passing.spec_dir / "RESEARCH.rejected.md").exists()

    out = passing.ck("gate", "--research", passing.spec, "--reject", "--json")
    assert out.exit_code == 2, out.output


# --------------------------------------------------------------------------- TC-96


def test_tc96_a_verdict_counts_only_for_the_source_and_url_the_claim_cites(tmp_path):
    project = project_of(tmp_path)
    claims = [claim(1), claim(2)]
    sources = [source(1), source(2)]
    for n in (1, 2):
        fetch(project, "R1", "researcher", "researcher-1", url("R1", n))
    rh.write_finding(project, "R1", claims=claims, sources=sources, verdicts=[verdict(1), verdict(2)])
    for n in (1, 2):
        fetch(project, "R1", "verifier", "verifier-1", url("R1", n))

    def gate_with(verdicts):
        rh.write_finding(project, "R1", claims=claims, sources=sources, verdicts=verdicts)
        code, data, out = run_gate(project, "--task", "R1")
        return code, need(data, out), out

    matching2 = verdict(2)
    for label, bad in (
        ("source S2", verdict(1, src="S2", target=url("R1", 2))),
        ("source S1 with S2's URL", verdict(1, target=url("R1", 2))),
        ("no source", verdict(1, src=None)),
    ):
        code, data, out = gate_with([bad, matching2])
        assert code == 1, f"{label}: {out.output}"
        have = check(data, "R1", "claims-have-verdict")
        assert not have["ok"] and "C1" in have["detail"], f"{label}: {have}"

    code, data, out = gate_with([verdict(1), matching2])
    assert code == 0, out.output
    assert check(data, "R1", "claims-have-verdict")["ok"]

    mismatched_refuted = verdict(1, kind="refuted", src="S2", target=url("R1", 2))
    code, data, out = gate_with([verdict(1), mismatched_refuted, matching2])
    assert code == 0, out.output
    assert check(data, "R1", "verdicts-support")["ok"]

    code, data, out = gate_with([verdict(1), verdict(1, kind="refuted"), matching2])
    assert code == 1, out.output
    assert not check(data, "R1", "verdicts-support")["ok"]


# --------------------------------------------------------------------------- TC-104


def _supported_on_s1(project):
    rh.write_finding(project, "R1", claims=[claim(1)], sources=[source(1)], verdicts=[verdict(1)])


def _assert_verdict_fails(project, label):
    code, data, out = run_gate(project, "--task", "R1")
    data = need(data, out)
    assert code == 1, f"{label}: {out.output}"
    have = check(data, "R1", "claims-have-verdict")
    assert not have["ok"] and "C1" in have["detail"], f"{label}: {have}"
    return data


def test_tc104_a_supported_verdict_needs_a_2xx_fetch_by_this_tasks_verifier(tmp_path):
    target = url("R1", 1)

    researcher_only = project_of(tmp_path / "researcher-only")
    _supported_on_s1(researcher_only)
    fetch(researcher_only, "R1", "researcher", "researcher-1", target)
    data = _assert_verdict_fails(researcher_only, "researcher only")
    assert check(data, "R1", "sources-fetched")["ok"]
    fetch(researcher_only, "R1", "verifier", "verifier-1", target)  # a 200 by R1's verifier
    code, data, out = run_gate(researcher_only, "--task", "R1")
    assert code == 0, out.output
    assert check(need(data, out), "R1", "claims-have-verdict")["ok"]

    not_found = project_of(tmp_path / "verifier-404")
    _supported_on_s1(not_found)
    fetch(not_found, "R1", "researcher", "researcher-1", target)
    fetch(not_found, "R1", "verifier", "verifier-1", target, code=404)
    _assert_verdict_fails(not_found, "verifier 404")

    other_task = project_of(tmp_path / "other-task", RTask("R1"), RTask("R2"))
    _supported_on_s1(other_task)
    rh.write_finding(other_task, "R2", claims=[claim(1, "R2", sources=("S1",))],
                     sources=[Source("S1", target, "quote", "fetched")], verdicts=[Verdict("C1", "S1", target)])
    fetch(other_task, "R1", "researcher", "researcher-1", target)
    fetch(other_task, "R2", "verifier", "verifier-2", target)
    _assert_verdict_fails(other_task, "R2's verifier")

    both_roles = project_of(tmp_path / "both-roles")
    _supported_on_s1(both_roles)
    fetch(both_roles, "R1", "researcher", "agent-both", target)
    fetch(both_roles, "R1", "verifier", "agent-both", target)
    _assert_verdict_fails(both_roles, "one agent bound as both roles")
