"""Properties P-11, P-12, P-13, P-14, P-15, P-17 of the research evidence gate seam (`research_gate`).

Pure seams: `evaluate_task` and `parse_finding` are called directly, no server and no CLI. Every property draws a
finding and a hook-ledger event list, and decides the expected answer with a reference oracle written here. URL
equality in the oracle comes from the hand-written table below (TC-101's pairs: scheme/host case and a fragment do not
matter; an added query, a trailing slash on a non-empty path, http vs https and another claim's URL do), never from
`normalize_url` or `proven_urls`.

Project modules are imported inside the test bodies, so this file collects before `claude_kiro.research_gate` exists.
"""

from __future__ import annotations

import dataclasses
import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from hypothesis import HealthCheck, given, settings, strategies as st

import research_helpers as rh

PROPERTIES = {
    "P-11": "test_tc39_p11_gate_ok_iff_the_evidence_conjunction_holds",
    "P-12": "test_tc49_p12_a_fetch_that_is_not_int_2xx_and_attributed_to_this_task_never_proves",
    "P-13": "test_tc30_p13_marking_claims_unverified_keeps_a_passing_finding_passing",
    "P-14": "test_tc96_p14_one_bad_verdict_turns_pass_into_fail",
    "P-14b": "test_tc96_p14_fail_to_pass_only_by_proof_or_unverified_or_dropped",
    "P-15": "test_tc41_p15_informs_passes_only_for_ids_in_plan_decisions_or_research",
    "P-17": "test_tc24_p17_parse_finding_of_write_finding_is_the_model",
}

PURE = dict(
    max_examples=200, derandomize=True, database=None, deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large, HealthCheck.filter_too_much],
)

TASK = "R1"
DECISIONS = frozenset({"D1", "D2", "D3", "D7"})  # D1-D3 in Decisions, D7 named only in `## Research`


# --------------------------------------------------------------------------- URL table (TC-101, hand-written)

BASE_CLASS = frozenset({"exact", "hostcase", "frag"})  # the same URL once normalized
GOOD_FORMS = ["exact", "hostcase", "frag"]
BAD_FORMS = ["trail", "http", "query", "other"]  # "other" = another claim's URL
ALL_FORMS = GOOD_FORMS * 3 + BAD_FORMS

Ref = Tuple[int, str]  # (owner claim number, surface form); the owner 99 is a claim that is not in the finding


def url_of(ref: Ref) -> str:
    owner, form = ref
    host, path = f"site{owner}.example", f"/docs/p{owner}"
    return {
        "exact": f"https://{host}{path}",
        "hostcase": f"https://SITE{owner}.Example{path}",
        "frag": f"https://{host}{path}#sec",
        "trail": f"https://{host}{path}/",
        "http": f"http://{host}{path}",
        "query": f"https://{host}{path}?v=1",
    }[form]


def same_url(a: Ref, b: Ref) -> bool:
    return a[0] == b[0] and (a[1] == b[1] or (a[1] in BASE_CLASS and b[1] in BASE_CLASS))


def test_the_url_table_itself_is_the_tc101_table():
    base = (1, "exact")
    assert all(same_url(base, (1, f)) for f in GOOD_FORMS)
    assert not any(same_url(base, (1, f)) for f in ("trail", "http", "query"))
    assert not same_url(base, (2, "exact"))


# --------------------------------------------------------------------------- scenario model

VERDICT_VALS = ["supported", "Supported", "SUPPORTED ", "refuted", "unreachable", "partially supported", "", None]
MODES = ["full", "no_bind", "no_call", "other_call"]
ROLES = ["researcher_only", "verifier_only", "both", "one_agent_both", "none"]
VERIFIER_ROLES = ("verifier_only", "both")  # a fetch by an agent bound as verifier only (5.17)


@dataclass
class Verdict:
    src: str  # own | other | missing
    url: Optional[str]  # a form, or None for a missing URL
    val: Any
    note: str = "checked"


@dataclass
class Cl:
    idx: int
    other: int = 99  # owner of "another claim's" URL / source
    text: str = ""
    unverified: bool = False
    cite: str = "own"  # own | none | missing_src (cites an id that is not in the Sources block)
    fetch: str = "fetched"
    roles: str = "both"
    rmode: str = "full"
    xmode: str = "full"
    rform: str = "exact"
    xform: str = "exact"
    verdict: Optional[Verdict] = None
    extras: List[Verdict] = field(default_factory=list)

    def ref(self, form: str) -> Ref:
        return (self.other, "exact") if form == "other" else (self.idx, form)

    def all_verdicts(self) -> List[Verdict]:
        return ([self.verdict] if self.verdict else []) + list(self.extras)

    def source_id(self, which: str) -> Optional[str]:
        if which == "own":
            return f"S{self.idx}"
        if which == "other":
            return f"S{self.other}"
        return None


@dataclass
class Scn:
    claims: List[Cl]
    informs: Tuple[str, ...] = ("D1",)


def chains(c: Cl) -> List[Tuple[str, Ref, str, bool]]:
    """The fetch chains of one claim: (kind, url ref, mode, may prove a verifier fetch)."""
    out = []
    if c.roles in ("researcher_only", "both", "one_agent_both"):
        out.append(("r", c.ref(c.rform), c.rmode, False))
    if c.roles in ("verifier_only", "both", "one_agent_both"):
        mode = c.rmode if c.roles == "one_agent_both" else c.xmode
        out.append(("v", c.ref(c.xform), mode, c.roles in VERIFIER_ROLES))
    return out


def informs_ok(informs: Sequence[str], allowed=DECISIONS) -> bool:
    return len(informs) > 0 and all(i in allowed for i in informs)


def claim_ok(c: Cl, proven: List[Ref], vproven: List[Ref]) -> bool:
    if c.unverified:
        return True
    if c.cite != "own" or c.fetch != "fetched":
        return False
    own = (c.idx, "exact")
    if not any(same_url(r, own) for r in proven):
        return False
    matching = [v for v in c.all_verdicts() if v.src == "own" and v.url is not None and same_url(c.ref(v.url), own)]
    if not matching or any(v.val != "supported" for v in matching):
        return False
    return any(any(same_url(r, c.ref(v.url)) for r in vproven) for v in matching)


def researcher_proven(scn: Scn) -> List[Ref]:
    """URLs fetched in full by an agent bound as the task's researcher only (5.18): a verifier's fetch, and a fetch by
    one agent bound as both researcher and verifier, prove nothing."""
    return [ref for c in scn.claims if c.roles in ("researcher_only", "both")
            for kind, ref, mode, _ in chains(c) if kind == "r" and mode == "full"]


def expected_ok(scn: Scn) -> bool:
    proven = researcher_proven(scn)
    vproven = [ref for c in scn.claims for _, ref, mode, vcap in chains(c) if mode == "full" and vcap]
    return informs_ok(scn.informs) and all(claim_ok(c, proven, vproven) for c in scn.claims)


def failing_claims(scn: Scn) -> List[Cl]:
    proven = researcher_proven(scn)
    vproven = [ref for c in scn.claims for _, ref, mode, vcap in chains(c) if mode == "full" and vcap]
    return [c for c in scn.claims if not claim_ok(c, proven, vproven)]


# --------------------------------------------------------------------------- building the finding text and events


class Ledger:
    def __init__(self) -> None:
        self.events: List[dict] = []

    def add(self, event: str, *, agent: Optional[str], task: Optional[str], role: Optional[str], url: Optional[str] = None,
            tuid: Optional[str] = None, code: Any = 200, with_code: bool = True) -> None:
        ev = {
            "schema": rh.LEDGER_SCHEMA, "seq": len(self.events) + 1, "event": event, "agentId": agent,
            "sessionId": rh.DEFAULT_SESSION, "task": task, "role": role,
            "tool": "WebFetch" if event in ("call", "result") else None, "url": url, "query": None,
            "finalUrl": url if event == "result" else None, "reason": None, "ticket": None, "at": None,
            "toolUseId": tuid,
        }
        if event == "result":
            ev["ok"] = type(code) is int and 200 <= code < 300
            if with_code:
                ev["code"] = code
        self.events.append(ev)


def add_chain(led: Ledger, *, agent: str, role: str, url: str, mode: str, tuid: str, task: Optional[str] = TASK,
              code: Any = 200, with_code: bool = True) -> None:
    if mode != "no_bind":
        led.add("bind", agent=agent, task=task, role=role)
    if mode != "no_call":
        caller = f"stranger-{tuid}" if mode == "other_call" else agent
        led.add("call", agent=caller, task=task, role=role, url=url, tuid=tuid)
    led.add("result", agent=agent, task=task, role=role, url=url, tuid=tuid, code=code, with_code=with_code)


def render_finding(claims, sources, verdicts, informs: Sequence[str], strip_informs: bool = False) -> str:
    with tempfile.TemporaryDirectory() as d:
        proj = rh.ResearchProject(Path(d), "demo", {}, {TASK: rh.RTask(TASK)})
        path = rh.write_finding(proj, TASK, informs=informs, claims=claims, sources=sources, verdicts=verdicts, text="Findings.")
        text = path.read_text()
    if strip_informs:
        text = "\n".join(line for line in text.split("\n") if not line.startswith("**Informs:**"))
    return text


def build(scn: Scn, strip_informs: bool = False) -> Tuple[str, List[dict]]:
    claims, sources, verdicts, led = [], [], [], Ledger()
    for c in scn.claims:
        cite = {"own": (f"S{c.idx}",), "none": (), "missing_src": (f"S{50 + c.idx}",)}[c.cite]
        claims.append(rh.Claim(f"C{c.idx}", c.text or f"claim {c.idx}", cite, c.unverified))
        sources.append(rh.Source(f"S{c.idx}", url_of((c.idx, "exact")), "quote", c.fetch))
        for v in c.all_verdicts():
            verdicts.append(rh.Verdict(f"C{c.idx}", c.source_id(v.src), None if v.url is None else url_of(c.ref(v.url)), v.val, v.note))
        agents = {"r": f"agent-r{c.idx}", "v": f"agent-r{c.idx}" if c.roles == "one_agent_both" else f"agent-v{c.idx}"}
        for kind, ref, mode, _ in chains(c):
            role = "researcher" if kind == "r" else "verifier"
            add_chain(led, agent=agents[kind], role=role, url=url_of(ref), mode=mode, tuid=f"tu-{c.idx}-{kind}")
    return render_finding(claims, sources, verdicts, scn.informs, strip_informs), led.events


def evaluate(text: Optional[str], events: Optional[list], informs=("D1",), decisions=DECISIONS):
    from claude_kiro.research_gate import evaluate_task
    from claude_kiro.research_tasks import ResearchTask

    task = ResearchTask(TASK, "question", tuple(informs), (), "standard", 80, True, "scope", "question")
    return evaluate_task(task, text, events, None, frozenset(decisions))


def evaluate_scn(scn: Scn, strip_informs: bool = False):
    text, events = build(scn, strip_informs)
    return evaluate(text, events)


# --------------------------------------------------------------------------- strategies


def weighted(good: Sequence[Any], bad: Sequence[Any], weight: int = 4) -> st.SearchStrategy:
    return st.sampled_from(list(good) * weight + list(bad))


@st.composite
def clean_claim(draw) -> Cl:
    c = Cl(0)
    c.roles = "both"  # 5.18: only a researcher-bound fetch proves a source, so a passing finding needs a researcher chain
    c.rform, c.xform = draw(st.sampled_from(GOOD_FORMS)), draw(st.sampled_from(GOOD_FORMS))
    c.verdict = Verdict("own", draw(st.sampled_from(GOOD_FORMS)), "supported")
    c.extras = draw(st.lists(extra_verdict(), max_size=2))
    # the verifier must have fetched the verdict URL: make the verifier chain's URL the verdict's
    c.xform = c.verdict.url
    return c


@st.composite
def extra_verdict(draw) -> Verdict:
    """A verdict that is not the claim's own: another claim's source, another URL, or a missing source/URL."""
    kind = draw(st.sampled_from(["other_source", "other_url", "missing_src", "missing_url"]))
    val = draw(st.sampled_from(VERDICT_VALS))
    if kind == "other_source":
        return Verdict("other", "exact", val)
    if kind == "other_url":
        return Verdict("own", draw(st.sampled_from(BAD_FORMS)), val)
    if kind == "missing_src":
        return Verdict("missing", "exact", val)
    return Verdict("own", None, val)


@st.composite
def messy_claim(draw) -> Cl:
    c = Cl(0)
    c.unverified = draw(weighted([False], [True], 4))
    c.cite = draw(weighted(["own"], ["none", "missing_src"], 6))
    c.fetch = draw(weighted(["fetched"], ["failed", "not-fetched"], 8))
    c.roles = draw(weighted(["verifier_only", "both"], ["researcher_only", "one_agent_both", "none"], 3))
    c.rmode, c.xmode = draw(weighted(["full"], MODES[1:], 8)), draw(weighted(["full"], MODES[1:], 8))
    c.rform, c.xform = draw(st.sampled_from(ALL_FORMS)), draw(st.sampled_from(ALL_FORMS))
    if draw(weighted([True], [False], 6)):
        src = draw(weighted(["own"], ["other", "missing"], 6))
        url = draw(st.one_of(st.sampled_from(ALL_FORMS), st.none()))
        c.verdict = Verdict(src, url, draw(weighted(["supported"], VERDICT_VALS[1:], 4)))
        if draw(st.booleans()):
            c.xform = c.verdict.url or c.xform  # often the verifier fetched what the verdict names
    c.extras = draw(st.lists(extra_verdict(), max_size=2))
    return c


def finalize(claims: List[Cl], informs: Sequence[str]) -> Scn:
    n = len(claims)
    for i, c in enumerate(claims, start=1):
        c.idx, c.other = i, (i % n + 1 if n > 1 else 99)
        c.text = c.text or f"claim {i}"
    return Scn(claims, tuple(informs))


INFORMS_CHOICES = [["D1"], ["D1"], ["D2", "D3"], ["D7"], ["D1", "D9"], ["d1"], ["Q1"], ["D0"], ["D8"], ["D1.1"], []]


@st.composite
def scenarios(draw, max_claims: int = 12) -> Scn:
    n = draw(st.integers(0, max_claims))
    mode = draw(st.sampled_from(["clean", "clean", "mixed", "mixed", "messy"]))
    claims = []
    for _ in range(n):
        use_clean = mode == "clean" or (mode == "mixed" and draw(st.booleans()))
        claims.append(draw(clean_claim() if use_clean else messy_claim()))
    return finalize(claims, draw(weighted([["D1"]], INFORMS_CHOICES, 4)))


@st.composite
def clean_scenarios(draw, min_claims: int = 1, max_claims: int = 12) -> Scn:
    claims = draw(st.lists(clean_claim(), min_size=min_claims, max_size=max_claims))
    return finalize(claims, ["D1"])


def copy_scn(scn: Scn) -> Scn:
    return Scn([dataclasses.replace(c, verdict=dataclasses.replace(c.verdict) if c.verdict else None,
                                    extras=[dataclasses.replace(v) for v in c.extras]) for c in scn.claims], scn.informs)


# --------------------------------------------------------------------------- P-11


@settings(**PURE)
@given(scenarios())
def test_tc39_p11_gate_ok_iff_the_evidence_conjunction_holds(scn):
    res = evaluate_scn(scn)
    assert res.ok is expected_ok(scn)


# --------------------------------------------------------------------------- P-12

CODES = [100, 199, 200, 204, 299, 300, 301, 304, 399, 404, 500, 0, -1, "200", 200.0, True, None, "MISSING"]
ATTRIBUTIONS = ["this", "other_task", "other_spec", "none", "ambiguous"]


def good_code(code: Any) -> bool:
    return type(code) is int and 200 <= code <= 299


@settings(**PURE)
@given(st.lists(st.tuples(st.sampled_from(CODES), st.sampled_from(ATTRIBUTIONS)), min_size=1, max_size=4),
       st.sampled_from(GOOD_FORMS))
def test_tc49_p12_a_fetch_that_is_not_int_2xx_and_attributed_to_this_task_never_proves(fetches, form):
    # Baseline: the source is proven by a researcher fetch and the verdict is `supported`, but the verifier fetched nothing.
    c = Cl(1, roles="researcher_only", verdict=Verdict("own", form, "supported"))
    scn = finalize([c], ["D1"])
    text, events = build(scn)
    before = evaluate(text, events)
    assert before.ok is False  # the verifier's fetch is missing (5.17)
    led = Ledger()
    led.events = list(events)
    for k, (code, attr) in enumerate(fetches):
        agent, tuid, url = f"agent-x{k}", f"tu-x{k}", url_of(c.ref(form))
        with_code = code != "MISSING"
        if attr == "this":
            add_chain(led, agent=agent, role="verifier", url=url, mode="full", tuid=tuid, code=code, with_code=with_code)
        elif attr == "other_task":
            add_chain(led, agent=agent, role="verifier", url=url, mode="full", tuid=tuid, task="R2", code=code, with_code=with_code)
        elif attr == "other_spec":
            add_chain(led, agent=agent, role="verifier", url=url, mode="full", tuid=tuid, task="other-spec:R1", code=code,
                      with_code=with_code)
        elif attr == "none":
            add_chain(led, agent=agent, role="verifier", url=url, mode="full", tuid=tuid, task=None, code=code, with_code=with_code)
        else:  # the agent is bound to two tasks, so its calls are unattributed
            led.add("bind", agent=agent, task=TASK, role="verifier")
            led.add("bind", agent=agent, task="R2", role="verifier")
            led.add("call", agent=agent, task=None, role="verifier", url=url, tuid=tuid)
            led.add("result", agent=agent, task=None, role="verifier", url=url, tuid=tuid, code=code, with_code=with_code)
    after = evaluate(text, led.events)
    proves = any(good_code(code) and attr == "this" for code, attr in fetches)
    assert after.ok is proves
    if not proves:
        assert after.ok is before.ok


# --------------------------------------------------------------------------- P-13


@settings(**PURE)
@given(clean_scenarios(), st.data(), st.booleans())
def test_tc30_p13_marking_claims_unverified_keeps_a_passing_finding_passing(scn, data, drop_sources):
    base = evaluate_scn(scn)
    assert base.ok is True
    subset = data.draw(st.sets(st.sampled_from([c.idx for c in scn.claims])))
    mutated = copy_scn(scn)
    for c in mutated.claims:
        if c.idx in subset:
            c.unverified, c.cite, c.verdict, c.extras = True, "none", None, []
            if drop_sources:
                c.fetch = "not-fetched"
    after = evaluate_scn(mutated)
    assert after.ok is True
    assert after.unverified == base.unverified + len(subset)


# --------------------------------------------------------------------------- P-14

STRUCTURAL = ["unverify_failing", "drop_failing", "drop_passing", "edit_text", "edit_note"]


@settings(**PURE)
@given(clean_scenarios(min_claims=2), st.data())
def test_tc96_p14_one_bad_verdict_turns_pass_into_fail(scn, data):
    # Part 1: a passing finding with one verdict changed turns failing.
    assert evaluate_scn(scn).ok is True
    target = data.draw(st.sampled_from([c.idx for c in scn.claims]))
    how = data.draw(st.sampled_from(["refuted", "unreachable", "other_source"]))
    bad = copy_scn(scn)
    c = next(x for x in bad.claims if x.idx == target)
    if how == "other_source":
        c.verdict.src = "other"  # the only verdict now names another claim's source (5.15)
    else:
        c.verdict.val = how
    assert evaluate_scn(bad).ok is False


@settings(**PURE)
@given(scenarios(max_claims=8), st.data())
def test_tc96_p14_fail_to_pass_only_by_proof_or_unverified_or_dropped(scn, data):
    before = evaluate_scn(scn)
    assert before.ok is expected_ok(scn)
    how = data.draw(st.sampled_from(STRUCTURAL))
    mutated = copy_scn(scn)
    failing = {c.idx for c in failing_claims(scn)}
    if how == "unverify_failing":
        for c in mutated.claims:
            if c.idx in failing:
                c.unverified, c.cite, c.verdict, c.extras = True, "none", None, []
    elif how == "drop_failing":
        mutated.claims = [c for c in mutated.claims if c.idx not in failing]
    elif how == "drop_passing":
        mutated.claims = [c for c in mutated.claims if c.idx in failing]
    elif how == "edit_text":
        for c in mutated.claims:
            c.text = c.text + " (edited)"
    else:
        for c in mutated.claims:
            for v in c.all_verdicts():
                v.note = "another note"
    after = evaluate_scn(mutated)
    assert after.ok is expected_ok(mutated)
    if how in ("edit_text", "edit_note"):
        assert after.ok is before.ok  # nothing that proves anything changed
    elif how == "drop_passing":
        assert after.ok is (before.ok or (informs_ok(scn.informs) and not failing))
        if failing:
            assert after.ok is False  # the unproven claims are still there
    else:
        # dropping or unverifying claims can only fail it through the informs line or proof that
        # lived in a dropped claim's chains (proof is pooled across claims), so the oracle decides
        if not informs_ok(scn.informs):
            assert after.ok is False
    if before.ok is False and after.ok is True:
        assert how in ("unverify_failing", "drop_failing", "drop_passing")


# --------------------------------------------------------------------------- P-15

VALID_IDS = ["D1", "D2", "D3", "D7"]
NEGATIVE_IDS = ["D0", "D8", "d1", "D1.1", "D11", "D12", "Q1", "Q2", "Task 1", "1.1"]


@st.composite
def informs_values(draw):
    kind = draw(st.sampled_from(["list", "list", "list", "empty", "missing"]))
    if kind == "empty":
        return "empty", []
    if kind == "missing":
        return "missing", []
    items = draw(st.lists(st.sampled_from(VALID_IDS + NEGATIVE_IDS), min_size=1, max_size=3))
    return "list", items


@settings(**PURE)
@given(informs_values())
def test_tc41_p15_informs_passes_only_for_ids_in_plan_decisions_or_research(value):
    kind, items = value
    scn = finalize([dataclasses.replace(clean_claim_fixed())], items if kind == "list" else [])
    text, events = build(scn, strip_informs=(kind == "missing"))
    res = evaluate(text, events, informs=("D1",))
    assert res.ok is (kind == "list" and informs_ok(items))


def clean_claim_fixed() -> Cl:
    return Cl(1, roles="both", verdict=Verdict("own", "exact", "supported"))


# --------------------------------------------------------------------------- P-17

TEXT = st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=40)
TRICKY = st.sampled_from(["", "a|b", "`x`", "key: value", "line1\nline2", "caf\u00e9 \u2603 \U0001f600", "```", "| a | b |", "\r\n"])
TEXTS = st.one_of(TEXT, TRICKY, st.tuples(TEXT, TRICKY, TEXT).map("".join))


@st.composite
def finding_models(draw):
    n_src = draw(st.integers(0, 4))
    src_ids = [f"S{i}" for i in range(1, n_src + 1)]
    sources = [{"id": s, "url": f"https://h{k}.example/p?q={draw(TEXTS)}&r=a|b#{draw(TEXT)}", "quote": draw(TEXTS),
                "fetch": draw(st.sampled_from(["fetched", "failed", "not-fetched"]))} for k, s in enumerate(src_ids)]
    n_cl = draw(st.integers(0, 5))
    claims = [{"id": f"C{i}", "text": draw(TEXTS),
               "sources": draw(st.lists(st.sampled_from(src_ids), max_size=2)) if src_ids else [],
               "unverified": draw(st.booleans())} for i in range(1, n_cl + 1)]
    verdicts = [{"claim": f"C{draw(st.integers(1, 5))}", "source": draw(st.one_of(st.none(), st.sampled_from(src_ids or ["S1"]))),
                 "url": draw(st.one_of(st.none(), st.just("https://v.example/a?x=1&y=|"), TEXTS)),
                 "verdict": draw(st.sampled_from(["supported", "refuted", "unreachable"])), "note": draw(TEXTS)}
                for _ in range(draw(st.integers(0, 4)))]
    informs = draw(st.lists(st.sampled_from(["D1", "D2", "D3"]), min_size=1, max_size=3, unique=True))
    return {"task": TASK, "informs": informs, "claims": claims, "sources": sources, "verdicts": verdicts}


def plain(obj: Any) -> Any:
    if dataclasses.is_dataclass(obj):
        obj = dataclasses.asdict(obj)
    return json.loads(json.dumps(obj, ensure_ascii=False, sort_keys=True))


@settings(**PURE)
@given(finding_models())
def test_tc24_p17_parse_finding_of_write_finding_is_the_model(model):
    from claude_kiro.research_gate import parse_finding

    text = render_finding([rh.Claim(**c) for c in [dict(c, sources=tuple(c["sources"])) for c in model["claims"]]],
                          [rh.Source(**s) for s in model["sources"]], [rh.Verdict(**v) for v in model["verdicts"]],
                          model["informs"])
    parsed = parse_finding(text)
    assert plain(parsed) == plain(model)
