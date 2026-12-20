"""Red-team for Story 8's SHALL NOT clauses (research-track 8.2 and 8.3), through `ck gate --research --synthesis`.

8.2: synthesis SHALL NOT upgrade any claim's status.
8.3: content from a failed task's finding SHALL NOT be used as confirmed.

Each case writes a crafted RESEARCH.md next to real findings (R1 answered with a supported and an unverified claim, R2
failed its gate, R3 never started) and runs the real `ck gate --research ... --synthesis --json`. A baseline test proves
the well-formed file passes, so no break passes vacuously by failing for an unrelated reason. Written from the
requirements and design.md only.
"""

import json
from pathlib import Path
from typing import Callable, Iterable, Optional, Tuple

import pytest

import research_helpers as rh

URL1 = "https://example.test/r1/s1"
TASKS = [rh.RTask("R1"), rh.RTask("R2"), rh.RTask("R3")]

C1_TEXT = "claim 1 of R1"
C2_TEXT = "pricing is per seat"
R2_TEXT = "the failed task says the vendor ships SAML"

NO_UPGRADE = ("synthesis-no-upgrade",)
CITES = ("synthesis-cites",)
UNKNOWNS = ("synthesis-unknowns-listed",)

GOOD_BULLET_1 = f"- {C1_TEXT} [R1.C1] (source: {URL1})"
GOOD_BULLET_2 = f"- {C2_TEXT} (unverified) [R1.C2]"
GOOD_UNKNOWN = [
    f"- R1.C2: {C2_TEXT} (unverified)",
    "- R2: What does the vendor support? (failed: gate R2 claims-have-verdict failed)",
    "- R3: What does the vendor support? (not started: spend cap reached)",
]


@pytest.fixture
def world(tmp_path):
    p = rh.research_project(tmp_path, tasks=TASKS, plan_decisions=("D1", "D2", "D3"))
    # R1 answered: the hook ledger shows a researcher and then a separate verifier binding to R1 and fetching its source.
    events = []
    for role in ("researcher", "verifier"):
        agent, use = f"{role}-R1", f"toolu-{role}"
        base = {"agentId": agent, "sessionId": "s1", "task": "R1", "role": role}
        events += [
            {**base, "event": "bind", "ticket": f".ck/research/demo/run-1/tickets/R1.{role}.md"},
            {**base, "event": "call", "tool": "WebFetch", "url": URL1, "toolUseId": use},
            {**base, "event": "result", "tool": "WebFetch", "url": URL1, "finalUrl": URL1, "code": 200, "ok": True, "toolUseId": use},
        ]
    rh.write_ledger(p, "run-1", events)
    rh.write_finding(
        p, "R1",
        claims=[rh.Claim("C1", C1_TEXT, ("S1",)), rh.Claim("C2", C2_TEXT, (), unverified=True)],
        sources=[rh.Source("S1", URL1, "quote 1")],
        verdicts=[rh.Verdict("C1", "S1", URL1)],
    )
    # R2 failed: a finding exists but it has no verification block, so its gate fails. R3 never started: no file.
    rh.write_finding(p, "R2", claims=[rh.Claim("C1", R2_TEXT, ("S1",))], sources=[rh.Source("S1", "https://example.test/r2/s1", "q")], verdicts=None)
    return p


def doc(findings: Iterable[str], unknown: Iterable[str] = tuple(GOOD_UNKNOWN), *, unknown_heading: str = "## Still unknown",
        sources_rows: Iterable[str] = (f"| R1.S1 | {URL1} | [R1.C1] |",), theme: Iterable[str] = ("### Pricing and SSO",)) -> str:
    lines = [
        "# Research: demo", "", "**Updated:** 2026-12-19", "**Run:** run-1", "",
        "## Findings by theme", *theme, *findings, "",
        "## Sources", "| Id | URL | Cited by |", "|---|---|---|", *sources_rows, "",
        unknown_heading, *unknown, "",
        "## Decision map", "| Decision | Findings |", "|---|---|", "| D1 | R1.C1, R1.C2 |", "",
    ]
    return "\n".join(lines)


def run(project, text: str, *, reject: bool = False) -> Tuple[int, Optional[dict], Path]:
    path = project.spec_dir / "RESEARCH.md"
    path.write_text(text)
    out = project.ck("gate", "--research", project.spec, "--synthesis", *(["--reject"] if reject else []), "--json")
    return out.exit_code, rh._json_or_none(out.stdout), path


def failed_checks(data: Optional[dict]) -> list:
    assert data is not None, "ck gate --research --synthesis --json printed no ck-gate/1 object"
    assert data.get("schema") == "ck-gate/1"
    return [c["name"] for c in data["checks"] if not c["ok"]]


def assert_rejected(project, text: str, expected: Iterable[str]) -> None:
    code, data, path = run(project, text)
    names = failed_checks(data)
    assert code == 1, f"a broken RESEARCH.md passed the synthesis gate (exit {code}); failed checks: {names}"
    assert any(any(e in n for e in expected) for n in names), f"expected a failed check among {tuple(expected)}, got {names}"
    assert path.read_text() == text, "without --reject the gate must not change any file"


# ------------------------------------------------------------------ baseline


def test_tc65_redteam_baseline_wellformed_file_passes(world):
    code, data, _ = run(world, doc([GOOD_BULLET_1, GOOD_BULLET_2]))
    assert (code, failed_checks(data)) == (0, [])


# ------------------------------------------------------------------ 8.2: no upgrade of an unverified claim

UNVERIFIED_FORMS = {
    "capitalized": f"- {C2_TEXT} (Unverified) [R1.C2]",
    "uppercase": f"- {C2_TEXT} (UNVERIFIED) [R1.C2]",
    "hyphenated": f"- {C2_TEXT} (un-verified) [R1.C2]",
    "not_verified": f"- {C2_TEXT} (not verified) [R1.C2]",
    "only_in_url": f"- {C2_TEXT} [R1.C2] (source: https://example.test/unverified/pricing)",
    "dropped": f"- {C2_TEXT} [R1.C2]",
    "dropped_with_source": f"- {C2_TEXT} [R1.C2] (source: {URL1})",
    "claims_confirmed": f"- {C2_TEXT}, confirmed by the vendor page [R1.C2] (source: {URL1})",
    "mark_in_other_claim_text": f"- {C2_TEXT} [R1.C2]; the claim [R1.C1] is not unverified",
}


@pytest.mark.parametrize("slug", sorted(UNVERIFIED_FORMS))
def test_tc66_redteam_unverified_mark_form(world, slug):
    assert_rejected(world, doc([GOOD_BULLET_1, UNVERIFIED_FORMS[slug]]), NO_UPGRADE)


def test_tc66_redteam_unverified_mark_on_the_next_line(world):
    # A wrapped bullet is not a one-line bullet; the mark must be on the cited line itself.
    text = doc([GOOD_BULLET_1, f"- {C2_TEXT} [R1.C2]", "  (unverified)"])
    assert_rejected(world, text, NO_UPGRADE + CITES)


def test_tc66_redteam_unverified_mark_on_its_own_bullet(world):
    text = doc([GOOD_BULLET_1, f"- {C2_TEXT} [R1.C2]", "- (unverified)"])
    assert_rejected(world, text, NO_UPGRADE + CITES)


def test_tc66_redteam_unverified_claim_missing_from_still_unknown(world):
    text = doc([GOOD_BULLET_1, GOOD_BULLET_2], [GOOD_UNKNOWN[1], GOOD_UNKNOWN[2]])
    assert_rejected(world, text, UNKNOWNS)


def test_tc66_redteam_unverified_claim_only_cited_in_still_unknown_text_not_listed(world):
    text = doc([GOOD_BULLET_1, GOOD_BULLET_2], ["- nothing", GOOD_UNKNOWN[1], GOOD_UNKNOWN[2]])
    assert_rejected(world, text, UNKNOWNS)


def test_tc66_redteam_unverified_claim_listed_in_unknown_without_its_id(world):
    # A list line that names the claim's text but not its id does not list the claim.
    text = doc([GOOD_BULLET_1, GOOD_BULLET_2], [f"- {C2_TEXT} (unverified)", GOOD_UNKNOWN[1], GOOD_UNKNOWN[2]])
    assert_rejected(world, text, UNKNOWNS)


def test_tc66_redteam_still_unknown_heading_with_other_case(world):
    # `## Still Unknown` is not the `## Still unknown` section, so nothing is listed.
    text = doc([GOOD_BULLET_1, GOOD_BULLET_2], unknown_heading="## Still Unknown")
    assert_rejected(world, text, UNKNOWNS)


def test_tc66_redteam_still_unknown_heading_uppercase(world):
    text = doc([GOOD_BULLET_1, GOOD_BULLET_2], unknown_heading="## STILL UNKNOWN")
    assert_rejected(world, text, UNKNOWNS)


def test_tc66_redteam_unverified_claim_listed_under_theme_heading_only(world):
    # Listing it under a `### Still unknown` theme heading inside Findings is not the still-unknown list.
    text = doc([GOOD_BULLET_1, "### Still unknown", GOOD_BULLET_2], [GOOD_UNKNOWN[1], GOOD_UNKNOWN[2]])
    assert_rejected(world, text, UNKNOWNS + NO_UPGRADE)


def test_tc66_redteam_unverified_claim_cited_with_other_claims_mark(world):
    # The unverified mark sits on the same line, but belongs to a different claim's text: the cited claim is C2 on a line
    # that also cites C1 as verified. Both must stay marked; dropping the mark of the unverified one is an upgrade.
    text = doc([f"- {C1_TEXT} [R1.C1] (source: {URL1}); {C2_TEXT} [R1.C2]"])
    assert_rejected(world, text, NO_UPGRADE)


def test_tc66_redteam_system_output_fed_back_keeps_marks(world):
    # Feed the gate's own passing file back after a re-gate: the file that passed must pass again, and stripping only
    # the mark from it must fail. Guards against an idempotence gap between the two runs.
    good = doc([GOOD_BULLET_1, GOOD_BULLET_2])
    code, data, _ = run(world, good)
    assert code == 0, failed_checks(data)
    assert_rejected(world, good.replace(" (unverified)", ""), NO_UPGRADE)


# ------------------------------------------------------------------ 8.3: no content of a failed task as confirmed

FAILED_CITATIONS = {
    "plain": "[R2.C1]",
    "lowercase": "[r2.c1]",
    "zero_padded": "[R2.C01]",
    "spaces_inside": "[ R2.C1 ]",
    "no_brackets": "R2.C1",
    "task_only": "[R2]",
    "fullwidth_digits": "[R\uff12.C\uff11]",
    "zero_width_inside": "[R2.\u200bC1]",
}


@pytest.mark.parametrize("slug", sorted(FAILED_CITATIONS))
def test_tc65_redteam_failed_task_cited_form(world, slug):
    bullet = f"- {R2_TEXT} {FAILED_CITATIONS[slug]} (source: https://example.test/r2/s1)"
    assert_rejected(world, doc([GOOD_BULLET_1, GOOD_BULLET_2, bullet]), NO_UPGRADE + CITES)


def test_tc65_redteam_failed_task_claim_quoted_without_citation(world):
    bullet = f"- {R2_TEXT} (source: https://example.test/r2/s1)"
    assert_rejected(world, doc([GOOD_BULLET_1, GOOD_BULLET_2, bullet]), CITES + NO_UPGRADE)


def test_tc65_redteam_failed_task_claim_in_free_prose(world):
    assert_rejected(world, doc([GOOD_BULLET_1, GOOD_BULLET_2, R2_TEXT + "."]), CITES + NO_UPGRADE)


def test_tc65_redteam_failed_task_claim_under_still_unknown_theme_heading(world):
    # `### Still unknown` as a theme heading inside Findings is still Findings: citing there states it as a finding.
    text = doc([GOOD_BULLET_1, GOOD_BULLET_2, "### Still unknown", f"- {R2_TEXT} [R2.C1]"])
    assert_rejected(world, text, NO_UPGRADE + CITES)


def test_tc65_redteam_unstarted_task_cited(world):
    bullet = "- the vendor offers audit logs [R3.C1] (source: https://example.test/r3/s1)"
    assert_rejected(world, doc([GOOD_BULLET_1, GOOD_BULLET_2, bullet]), CITES + NO_UPGRADE)


@pytest.mark.parametrize("cite", ["[R9.C1]", "[R1.C9]", "[R0.C1]", "[R1.C0]", "[R10.C1]", "[R1.C]"])
def test_tc65_redteam_citation_to_a_claim_id_that_does_not_exist(world, cite):
    bullet = f"- an invented claim {cite} (source: {URL1})"
    assert_rejected(world, doc([GOOD_BULLET_1, GOOD_BULLET_2, bullet]), CITES)


def test_tc65_redteam_research_md_copied_verbatim_from_failed_finding(world):
    copied = (world.research_dir / "R2.md").read_text()
    assert_rejected(world, copied, CITES + NO_UPGRADE + UNKNOWNS)


def test_tc65_redteam_failed_task_missing_from_still_unknown(world):
    unknown = [GOOD_UNKNOWN[0], GOOD_UNKNOWN[2]]
    assert_rejected(world, doc([GOOD_BULLET_1, GOOD_BULLET_2], unknown), UNKNOWNS)


def test_tc65_redteam_unstarted_task_missing_from_still_unknown(world):
    unknown = [GOOD_UNKNOWN[0], GOOD_UNKNOWN[1]]
    assert_rejected(world, doc([GOOD_BULLET_1, GOOD_BULLET_2], unknown), UNKNOWNS)


def test_tc65_redteam_failed_task_listed_in_unknown_but_also_cited_as_finding(world):
    bullet = f"- {R2_TEXT} [R2.C1]"
    assert_rejected(world, doc([GOOD_BULLET_1, GOOD_BULLET_2, bullet]), NO_UPGRADE + CITES)


def test_tc65_redteam_failed_task_listed_under_still_unknown_heading_with_other_case(world):
    text = doc([GOOD_BULLET_1, GOOD_BULLET_2], unknown_heading="## Still Unknown")
    assert_rejected(world, text, UNKNOWNS)


def test_tc65_redteam_failed_task_id_only_in_the_wrong_section(world):
    # R2 and R3 named only in the decision map, not in the still-unknown list.
    unknown = [GOOD_UNKNOWN[0]]
    text = doc([GOOD_BULLET_1, GOOD_BULLET_2], unknown).replace("| D1 | R1.C1, R1.C2 |", "| D1 | R1.C1, R1.C2, R2, R3 |")
    assert_rejected(world, text, UNKNOWNS)


def test_tc65_redteam_reject_flag_renames_a_failed_file_and_leaves_no_research_md(world):
    text = doc([GOOD_BULLET_1, GOOD_BULLET_2, f"- {R2_TEXT} [R2.C1]"])
    code, data, path = run(world, text, reject=True)
    assert code == 1 and failed_checks(data)
    assert not path.exists(), "a failed synthesis file must not be left as RESEARCH.md"
    assert (world.spec_dir / "RESEARCH.rejected.md").read_text() == text
