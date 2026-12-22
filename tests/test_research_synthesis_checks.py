"""Synthesis checks over the Decision map, the four sections and the per-claim unverified mark (research-track 8.1, 8.2, 8.4, NFR-1).

TC-108: the Decision map is a table of citations only, the four sections are all present.
TC-121 and P-26: an unverified claim carries `(unverified)` directly next to its own citation, nowhere else.

Everything goes through the real `ck gate demo --research --synthesis --json` on real files. The expected verdicts are
written by hand here from design.md's RESEARCH.md rules, never taken from `check_synthesis`.
"""

import tempfile
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

import research_helpers as rh

URL1 = "https://example.test/r1/s1"
TASKS = [rh.RTask("R1"), rh.RTask("R2"), rh.RTask("R3")]
C1_TEXT, C2_TEXT, C3_TEXT = "claim 1 of R1", "pricing is per seat", "support is by email only"
R2_TEXT = "the failed task says the vendor ships SAML"

NO_UPGRADE = "synthesis-no-upgrade"
CITES = "synthesis-cites"

BULLETS = [
    f"- {C1_TEXT} [R1.C1] (source: {URL1})",
    f"- {C2_TEXT} (unverified) [R1.C2]",
    f"- {C3_TEXT} [R1.C3] (unverified)",
]
UNKNOWN = [
    f"- R1.C2: {C2_TEXT} (unverified)",
    f"- R1.C3: {C3_TEXT} (unverified)",
    "- R2: What does the vendor support? (failed: gate R2 claims-have-verdict failed)",
    "- R3: What does the vendor support? (not started: spend cap reached)",
]
DMAP_ROW = "| D1 | [R1.C1], [R1.C2] (unverified), [R1.C3] (unverified) |"


def build_world(tmp_path):
    p = rh.research_project(Path(tmp_path), tasks=TASKS, plan_decisions=("D1", "D2", "D3"))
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
        claims=[rh.Claim("C1", C1_TEXT, ("S1",)), rh.Claim("C2", C2_TEXT, (), unverified=True),
                rh.Claim("C3", C3_TEXT, (), unverified=True)],
        sources=[rh.Source("S1", URL1, "quote 1")],
        verdicts=[rh.Verdict("C1", "S1", URL1)],
    )
    # R2 failed (no verification block), R3 never started.
    rh.write_finding(p, "R2", claims=[rh.Claim("C1", R2_TEXT, ("S1",))],
                     sources=[rh.Source("S1", "https://example.test/r2/s1", "q")], verdicts=None)
    return p


@pytest.fixture
def world(tmp_path):
    return build_world(tmp_path)


def doc(*, bullets: Iterable[str] = tuple(BULLETS), dmap: Iterable[str] = (DMAP_ROW,), unknown: Iterable[str] = tuple(UNKNOWN),
        sources: Optional[Iterable[str]] = (f"| R1.S1 | {URL1} | [R1.C1] |",), with_dmap: bool = True) -> str:
    lines = ["# Research: demo", "", "## Findings by theme", "### Pricing and SSO", *bullets, ""]
    if sources is not None:
        lines += ["## Sources", "| Id | URL | Cited by |", "|---|---|---|", *sources, ""]
    lines += ["## Still unknown", *unknown, ""]
    if with_dmap:
        lines += ["## Decision map", "| Decision | Findings |", "|---|---|", *dmap, ""]
    return "\n".join(lines)


def run(project, text: str) -> Tuple[int, list]:
    path = project.spec_dir / "RESEARCH.md"
    path.write_text(text)
    out = project.ck("gate", "--research", project.spec, "--synthesis", "--json")
    data = rh._json_or_none(out.stdout)
    assert data is not None and data.get("schema") == "ck-gate/1", "ck gate --research --synthesis --json printed no ck-gate/1 object"
    return out.exit_code, [c for c in data["checks"] if not c["ok"]]


def text_of(check: dict) -> str:
    return " ".join(str(v) for v in check.values())


def assert_fails(project, text: str, rule: str, naming: Optional[str] = None) -> None:
    code, failed = run(project, text)
    names = [c["name"] for c in failed]
    assert code == 1, f"a broken RESEARCH.md passed the synthesis gate; failed checks: {names}"
    hits = [c for c in failed if rule in c["name"]]
    assert hits, f"expected {rule} to fail, got {names}"
    if naming:
        assert any(naming in text_of(c) for c in hits), f"{rule} does not name {naming}: {hits}"


def assert_passes(project, text: str) -> None:
    code, failed = run(project, text)
    assert (code, [c["name"] for c in failed]) == (0, []), failed


# ------------------------------------------------------------------ TC-108: Decision map and sections


def test_tc108_untouched_file_passes(world):
    assert_passes(world, doc())


def test_tc108_row_for_an_uninformed_decision_passes(world):
    assert_passes(world, doc(dmap=[DMAP_ROW, "| D3 | - |"]))


DMAP_BREAKS = {
    "prose_line": [DMAP_ROW, "D1 is mostly settled by the findings above."],
    "third_cell": ["| D1 | [R1.C1], [R1.C2] (unverified), [R1.C3] (unverified) | extra |"],
    "worded_cell": ["| D1 | pricing and support matter here |"],
    "empty_cell": ["| D1 |  |"],
    "worded_cell_with_citation": ["| D1 | see [R1.C1], [R1.C2] (unverified), [R1.C3] (unverified) |"],
    "no_decision_id": ["| decision one | [R1.C1], [R1.C2] (unverified), [R1.C3] (unverified) |"],
}


@pytest.mark.parametrize("slug", sorted(DMAP_BREAKS))
def test_tc108_decision_map_break_fails_cites(world, slug):
    assert_fails(world, doc(dmap=DMAP_BREAKS[slug]), CITES)


@pytest.mark.parametrize("cite", ["[R2.C1]", "[R3.C1]", "[R9.C1]"])
def test_tc108_row_citing_a_claim_of_an_unanswered_task_fails(world, cite):
    text = doc(dmap=[DMAP_ROW, f"| D2 | {cite} |"])
    assert_fails(world, text, CITES)
    if cite != "[R9.C1]":  # R9 is no task at all; R2 (failed) and R3 (unstarted) also fail no-upgrade (design)
        assert_fails(world, text, NO_UPGRADE)


def test_tc108_row_citing_unverified_claim_without_its_mark_fails_no_upgrade(world):
    assert_fails(world, doc(dmap=["| D1 | [R1.C1], [R1.C2], [R1.C3] (unverified) |"]), NO_UPGRADE, "R1.C2")


def test_tc108_missing_decision_map_section_fails_cites_naming_it(world):
    assert_fails(world, doc(with_dmap=False), CITES, "Decision map")


def test_tc108_missing_sources_section_fails_cites_naming_it(world):
    assert_fails(world, doc(sources=None), CITES, "Sources")


# ------------------------------------------------------------------ TC-121: the mark sits next to its own claim



def one_unverified_world(tmp_path):
    """R1.C1 unverified, R1.C2 verified, as the task text states it."""
    p = rh.research_project(Path(tmp_path), tasks=[rh.RTask("R1")], plan_decisions=("D1",))
    events = []
    for role in ("researcher", "verifier"):
        base = {"agentId": f"{role}-R1", "sessionId": "s1", "task": "R1", "role": role}
        use = f"toolu-{role}"
        events += [
            {**base, "event": "bind", "ticket": f".ck/research/demo/run-1/tickets/R1.{role}.md"},
            {**base, "event": "call", "tool": "WebFetch", "url": URL1, "toolUseId": use},
            {**base, "event": "result", "tool": "WebFetch", "url": URL1, "finalUrl": URL1, "code": 200, "ok": True, "toolUseId": use},
        ]
    rh.write_ledger(p, "run-1", events)
    rh.write_finding(p, "R1", claims=[rh.Claim("C1", "pricing is per seat", (), unverified=True), rh.Claim("C2", "claim 2", ("S1",))],
                     sources=[rh.Source("S1", URL1, "quote 1")], verdicts=[rh.Verdict("C2", "S1", URL1)])
    return p


def doc121(bullet: str = "- X (unverified) [R1.C1]; Y [R1.C2]", row: str = "| D1 | [R1.C1] (unverified), [R1.C2] |") -> str:
    return "\n".join([
        "# Research: demo", "", "## Findings by theme", "### T", bullet, "",
        "## Sources", "| Id | URL | Cited by |", "|---|---|---|", f"| R1.S1 | {URL1} | [R1.C2] |", "",
        "## Still unknown", "- R1.C1: pricing is per seat (unverified)", "",
        "## Decision map", "| Decision | Findings |", "|---|---|", row, "",
    ])


@pytest.fixture
def world121(tmp_path):
    return one_unverified_world(tmp_path)


def test_tc121_baseline_passes(world121):
    assert_passes(world121, doc121())


TC121_FAIL_BULLETS = {
    "mark_next_to_the_other_claim": "- X [R1.C1]; Y (unverified) [R1.C2]",
    "mark_inside_a_url": "- X [R1.C1] (https://h/(unverified))",
    "mark_in_backticks": "- X [R1.C1] `(unverified)`",
}


@pytest.mark.parametrize("slug", sorted(TC121_FAIL_BULLETS))
def test_tc121_redteam_bullet_without_own_mark_fails(world121, slug):
    assert_fails(world121, doc121(bullet=TC121_FAIL_BULLETS[slug]), NO_UPGRADE, "R1.C1")


def test_tc121_redteam_decision_map_row_with_mark_on_the_other_claim_fails(world121):
    assert_fails(world121, doc121(row="| D1 | [R1.C1], [R1.C2] (unverified) |"), NO_UPGRADE, "R1.C1")


@pytest.mark.parametrize("bullet", ["- X [R1.C1] (unverified); Y [R1.C2]", "- X (unverified) [R1.C1]"])
def test_tc121_redteam_own_adjacent_mark_passes(world121, bullet):
    assert_passes(world121, doc121(bullet=bullet))


# ------------------------------------------------------------------ P-26 (host TC-121)

PROPERTIES = {"P-26": "test_tc121_p26_the_mark_counts_only_next_to_its_own_citation"}

UNVERIFIED = {"C1": False, "C2": True, "C3": True}  # claim -> is it unverified in the finding

# Placement of an unverified claim's mark; the first two are the only ones that count.
PLACEMENTS = ["after", "before", "missing", "decoy", "elsewhere", "in_url", "bare_url", "in_backticks", "other_case", "upper_case", "no_parens"]
COUNTS = {"after", "before"}


def segment(claim: str, placement: str) -> List[str]:
    cite = f"[R1.{claim}]"
    if not UNVERIFIED[claim]:
        return [cite]
    return {
        "after": [f"{cite} (unverified)"],
        "before": [f"(unverified) {cite}"],
        "missing": [cite],
        "decoy": ["[R1.C1] (unverified)", cite],  # the mark sits next to another claim's citation
        "elsewhere": [cite],
        "in_url": [f"{cite} (https://h/(unverified))"],
        "in_backticks": [f"{cite} `(unverified)`"],
        "bare_url": [f"{cite} https://h/(unverified)/p"],
        "other_case": [f"{cite} (Unverified)"],
        "upper_case": [f"{cite} (UNVERIFIED)"],
        "no_parens": [f"{cite} unverified"],
    }[placement]


@st.composite
def lines(draw):
    claims = sorted(draw(st.sets(st.sampled_from(["C1", "C2", "C3"]), min_size=1, max_size=3)))
    places = {c: draw(st.sampled_from(PLACEMENTS)) for c in claims}
    as_row = draw(st.booleans())
    return claims, places, as_row


def render(claims, places, as_row) -> str:
    parts: List[str] = []
    for c in claims:
        parts += segment(c, places[c])
    if as_row:
        return "| D2 | " + ", ".join(parts) + " |"
    text = "- note " + "; ".join(parts)
    if any(places[c] == "elsewhere" and UNVERIFIED[c] for c in claims):
        text += " and some more words (unverified)"
    return text


def expected_pass(claims, places) -> bool:
    # Hand-written rule: every unverified cited claim has its own mark directly before or after its own citation.
    return all(places[c] in COUNTS for c in claims if UNVERIFIED[c])


@settings(max_examples=25, derandomize=True, database=None, deadline=None,
          suppress_health_check=list(HealthCheck))
@given(lines())
def test_tc121_p26_the_mark_counts_only_next_to_its_own_citation(case):
    claims, places, as_row = case
    line = render(claims, places, as_row)
    with tempfile.TemporaryDirectory() as tmp:
        project = build_world(tmp)
        if as_row:
            text = doc(dmap=[DMAP_ROW, line])
        else:
            text = doc(bullets=[*BULLETS, line])
        code, failed = run(project, text)
    names = [c["name"] for c in failed]
    if expected_pass(claims, places):
        assert (code, names) == (0, []), f"line {line!r} should pass"
    else:
        assert code == 1, f"line {line!r} passed the gate but an unverified claim lacks its own adjacent mark"
        assert NO_UPGRADE in names, f"line {line!r}: expected {NO_UPGRADE}, got {names}"
