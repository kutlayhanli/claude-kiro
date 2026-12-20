"""P-5, P-16, P-24: properties of `ck plan --research` and `ck gate --research` through the real CLI subprocess.

P-5  (host TC-21): tasks.md never read by `ck plan --research` (metamorphic: output byte-identical for any tasks.md).
P-16 (host TC-43): any one-file corruption fails the gate closed (exit 1, no traceback, names the input).
P-24 (host TC-86): two runs of `ck gate --research --json` and `ck plan --research` are byte-identical.
"""
from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path

from hypothesis import HealthCheck, given, settings, strategies as st

import research_helpers as rh

PROPERTIES = {
    "P-5": "test_tc21_p5_plan_ignores_tasks_md",
    "P-16": "test_tc43_p16_gate_fails_closed",
    "P-24": "test_tc86_p24_deterministic_output",
}

CLI = dict(derandomize=True, max_examples=25, database=None, deadline=None,
           suppress_health_check=[HealthCheck.function_scoped_fixture])

VALID_TASKS_MD = (
    "# Implementation Tasks: demo\n\n## Tasks\n\n### Task 1: Something\n**Status:** Not Started\n**Track:** impl\n"
    "**Description:** d\n\n**Dependencies:** None\n\n---\n"
)
UNKNOWN_TRACK_MD = VALID_TASKS_MD.replace("**Track:** impl", "**Track:** research")
OTHER_TASKS_MD = "### R9: not a research task\n**Dependencies:** R42\n### Task 7: x\n**Track:** spike\n"


def _tasks_md_bytes():
    text = st.one_of(st.just(b""), st.just(VALID_TASKS_MD.encode()), st.just(UNKNOWN_TRACK_MD.encode()),
                     st.just(OTHER_TASKS_MD.encode()), st.text(max_size=200).map(lambda s: s.encode("utf-8", "replace")))
    return st.one_of(st.none(), text, st.binary(max_size=200))


# --------------------------------------------------------------------------- P-5


@settings(**CLI)
@given(tasks_md=_tasks_md_bytes(), second=_tasks_md_bytes())
def test_tc21_p5_plan_ignores_tasks_md(tasks_md, second):
    tasks = [rh.RTask("R1"), rh.RTask("R2", deps=("R1",)), rh.RTask("R3")]
    with tempfile.TemporaryDirectory(prefix="ck-p5-") as td:
        proj = rh.research_project(Path(td), tasks=tasks, research_questions=("Q1", "Q2", "Q3"))
        base = proj.ck("plan", "--research", proj.spec)
        assert base.exit_code == 0, base.output
        outs = []
        for content in (tasks_md, second):
            target = proj.spec_dir / "tasks.md"
            if content is None:
                if target.exists():
                    target.unlink()
            else:
                target.write_bytes(content)
            outs.append(proj.ck("plan", "--research", proj.spec))
        for out in outs:
            assert out.exit_code == base.exit_code, out.output
            assert out.stdout == base.stdout
            assert "Traceback" not in out.stderr


# --------------------------------------------------------------------------- P-16

TARGETS = ("finding", "claims", "sources", "verdicts", "ledger")
KINDS = ("truncate", "invalid-utf8", "type-swap", "empty", "missing-keys")
SWAPS = ('{"wrong": "type"}', '"wrong-type"', "[1, 2]", "null", "42")
REQUIRED = {"claims": ("id", "text"), "sources": ("id", "url"), "verdicts": ("claim", "verdict"), "ledger": ("event", "schema")}
BLOCK_RE = re.compile(r"(```json ck-research-(claims|sources|verdicts)/1\n)(.*?)(\n```)", re.S)


def _block_span(text: str, name: str):
    for m in BLOCK_RE.finditer(text):
        if m.group(2) == name:
            return m.start(3), m.end(3)
    raise AssertionError(f"no {name} block in finding")


def _fraction(n: int, frac: float, lo: int = 1) -> int:
    """An offset in [lo, n - 1] picked by `frac` in [0, 1)."""
    hi = max(lo, n - 1)
    return min(hi, lo + int(frac * (hi - lo + 1)))


def _corrupt_finding(path: Path, target: str, kind: str, frac: float, pick: int):
    """Apply one corruption; return (expected, input_name) where expected is 'broken' or the check that must fail."""
    data = path.read_bytes()
    text = data.decode("utf-8")
    if target == "finding":
        if kind == "empty":
            path.write_bytes(b"")
        elif kind == "truncate":
            idx = text.index("## Verification")
            off = _fraction(idx, frac)
            path.write_bytes(text[:off].encode())
            if text[:off].count("```") >= 4 and "## Verification" not in text[:off]:
                return "claims-have-verdict", "R1.md"
        elif kind == "invalid-utf8":
            off = _fraction(len(data), frac)
            path.write_bytes(data[:off] + b"\xff" + data[off + 1:])
        elif kind == "type-swap":
            name = ("claims", "sources", "verdicts")[pick % 3]
            a, b = _block_span(text, name)
            path.write_text(text[:a] + SWAPS[pick % len(SWAPS)] + text[b:])
        else:
            name = ("claims", "sources", "verdicts")[pick % 3]
            a, b = _block_span(text, name)
            path.write_text(text[:a] + _drop_key(text[a:b], REQUIRED[name][pick % 2]) + text[b:])
        return "broken", "R1.md"
    a, b = _block_span(text, target)
    body = text[a:b]
    if kind == "empty":
        new = ""
    elif kind == "truncate":
        new = body[: _fraction(len(body), frac)]
    elif kind == "invalid-utf8":
        off = _fraction(len(body), frac, lo=0)
        path.write_bytes(text[:a].encode() + body[:off].encode() + b"\xff" + body[off + 1:].encode() + text[b:].encode())
        return "broken", "R1.md"
    elif kind == "type-swap":
        new = SWAPS[pick % len(SWAPS)]
    else:
        new = _drop_key(body, REQUIRED[target][pick % 2])
    path.write_text(text[:a] + new + text[b:])
    return "broken", "R1.md"


def _drop_key(body: str, key: str) -> str:
    rows = json.loads(body)
    rows[0].pop(key, None)
    return json.dumps(rows, indent=2)


def _corrupt_ledger(path: Path, kind: str, frac: float, pick: int):
    data = path.read_bytes()
    lines = data.decode("utf-8").splitlines()
    if kind == "empty":
        path.write_bytes(b"")
        return "sources-fetched", path.name
    if kind == "truncate":
        body_len = len(data.rstrip(b"\n"))
        off = _fraction(body_len, frac)
        kept = data[:off]
        path.write_bytes(kept)
        rows = [ln for ln in kept.decode("utf-8", "replace").split("\n") if ln]
        if not all(_is_json(ln) for ln in rows):
            return "broken", path.name
        # Whole lines survive: the failing check depends on which proof records the cut kept.
        proof = any(isinstance(r, dict) and r.get("event") == "result" and str(r.get("agentId", "")).startswith("researcher")
                    for r in map(json.loads, rows))
        return ("claims-have-verdict" if proof else "sources-fetched"), path.name
    if kind == "invalid-utf8":
        off = _fraction(len(data), frac, lo=0)
        path.write_bytes(data[:off] + b"\xff" + data[off + 1:])
        return "broken", path.name
    i = pick % len(lines)
    if kind == "type-swap":
        lines[i] = SWAPS[pick % len(SWAPS)]
    else:
        row = json.loads(lines[i])
        row.pop("seq", None)
        lines[i] = json.dumps(row)
    path.write_text("\n".join(lines) + "\n")
    return "broken", path.name


def _is_json(line: str) -> bool:
    try:
        json.loads(line)
        return True
    except ValueError:
        return False


def _check_failed(out, name: str) -> bool:
    try:
        checks = json.loads(out.stdout).get("checks", [])
    except ValueError:
        return name in out.output
    return any(name in str(c.get("name", "")) and c.get("ok") is False for c in checks if isinstance(c, dict))


@settings(**CLI)
@given(target=st.sampled_from(TARGETS), kind=st.sampled_from(KINDS), frac=st.floats(0, 0.999), pick=st.integers(0, 50))
def test_tc43_p16_gate_fails_closed(target, kind, frac, pick):
    with tempfile.TemporaryDirectory(prefix="ck-p16-") as td:
        proj = rh.research_project(Path(td))
        run = rh.begin_run(proj)
        rh.answer(proj, "R1", claims=2)
        ok = proj.ck("gate", proj.spec, "--research", "--json")
        assert ok.exit_code == 0, ok.output
        if target == "ledger":
            expected, name = _corrupt_ledger(run.ledger, kind, frac, pick)
        else:
            expected, name = _corrupt_finding(proj.research_dir / "R1.md", target, kind, frac, pick)
        out = proj.ck("gate", proj.spec, "--research", "--json")
        assert out.exit_code == 1, (target, kind, expected, out.output)
        assert "Traceback" not in out.output, out.output
        if expected == "broken":
            assert name in out.output or (target == "ledger" and "line " in out.output), (target, kind, out.output)
        else:
            assert _check_failed(out, expected), (target, kind, expected, out.output)


# --------------------------------------------------------------------------- P-24


@st.composite
def _specs(draw):
    n = draw(st.integers(1, 3))
    tasks = []
    for i in range(1, n + 1):
        deps = tuple(f"R{j}" for j in range(1, i) if draw(st.booleans()))
        tasks.append(rh.RTask(f"R{i}", question=draw(st.sampled_from(["What?", "Which API supports x?", "Pricing | tiers"])),
                              deps=deps, depth=draw(st.sampled_from(["brief", "standard", "deep"]))))
    answered = [t.id for t in tasks if draw(st.booleans())]
    corrupt_one = draw(st.booleans())
    return tasks, answered, corrupt_one


def _strip(value):
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items() if k != "durationS"}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value


@settings(**CLI)
@given(_specs())
def test_tc86_p24_deterministic_output(spec):
    tasks, answered, corrupt_one = spec
    with tempfile.TemporaryDirectory(prefix="ck-p24-") as td:
        proj = rh.research_project(Path(td), tasks=tasks, research_questions=tuple(f"Q{rh._num(t.id)}" for t in tasks))
        for t in answered:
            rh.answer(proj, t)
        if corrupt_one and answered:
            rh.corrupt(proj.research_dir / f"{answered[0]}.md", "truncate")
        plans = [proj.ck("plan", "--research", proj.spec) for _ in range(2)]
        assert plans[0].stdout == plans[1].stdout and plans[0].exit_code == plans[1].exit_code, plans[0].output
        assert plans[0].stdout.strip(), plans[0].output
        gates = [proj.ck("gate", proj.spec, "--research", "--json") for _ in range(2)]
        assert gates[0].exit_code == gates[1].exit_code, gates[0].output
        assert "Traceback" not in gates[0].output
        docs = [_strip(json.loads(g.stdout)) for g in gates]
        assert docs[0] == docs[1]
        assert json.dumps(docs[0], sort_keys=True) == json.dumps(docs[1], sort_keys=True)
