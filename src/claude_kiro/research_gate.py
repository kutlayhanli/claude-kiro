"""Research evidence gate: finding parser, per-task evidence rules, synthesis line rules, gate runner.

Deterministic and read-only: no test command, no tasks.md, no Verify lines, and no `gate.run_gate`. See
specs/research-track/design.md "research/R<n>.md", "Rule details" and "RESEARCH.md".
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import (Any, Dict, FrozenSet, List, Mapping, Optional, Sequence, Set, Tuple)

from claude_kiro import gate
from claude_kiro.gate import Check
from claude_kiro.research_ledger import normalize_url, proven_urls, read_ledger
from claude_kiro.research_tasks import ResearchTask, ResearchTasksDoc, decision_ids

RULE_NAMES = ("finding-present", "inputs-readable", "claims-sourced", "sources-in-agent-ledger", "sources-fetched",
              "claims-have-verdict", "verdicts-support", "informs-decision")
CHECKS = RULE_NAMES
SYNTHESIS_NAMES = ("synthesis-cites", "synthesis-no-upgrade", "synthesis-unknowns-listed")
FETCH_STATES = ("fetched", "failed", "not-fetched")
RUN_TAG = "_run"


@dataclass(frozen=True)
class Claim:
    id: str
    text: str
    sources: Tuple[str, ...]
    unverified: bool


@dataclass(frozen=True)
class Source:
    id: str
    url: str
    quote: str
    fetch: str


@dataclass(frozen=True)
class Verdict:
    claim: str
    source: Optional[str]
    url: Optional[str]
    verdict: str
    note: str


@dataclass(frozen=True)
class Finding:
    task: str
    informs: Tuple[str, ...]
    claims: Tuple[Claim, ...]
    sources: Tuple[Source, ...]
    verdicts: Tuple[Verdict, ...]


class FindingError(ValueError):
    def __init__(self, message: str, block: str = "file") -> None:
        super().__init__(message)
        self.block = block


ResearchInputError = FindingError


@dataclass(frozen=True)
class TaskEvaluation:
    task: str
    checks: Tuple[Check, ...]
    claims: int
    supported: int
    unverified: int
    ok: bool


# ---------------------------------------------------------------- parser

def _blocks(text: str, info: str) -> List[str]:
    """Bodies of the fenced blocks opened by "```json <info>" (the block ends at the first line that is "```")."""
    lines = text.split("\n")
    out: List[str] = []
    i = 0
    opener = re.compile(r"^```json[ \t]+" + re.escape(info) + r"[ \t\r]*$")
    while i < len(lines):
        if opener.match(lines[i]):
            j = i + 1
            while j < len(lines) and lines[j].rstrip("\r") != "```":
                j += 1
            if j >= len(lines):
                raise FindingError(f"{info} block is not closed", _block_name(info))
            out.append("\n".join(lines[i + 1:j]))
            i = j + 1
        else:
            i += 1
    return out


def _block_name(info: str) -> str:
    return {"ck-research-claims/1": "claims", "ck-research-sources/1": "sources",
            "ck-research-verdicts/1": "verdicts"}[info]


def _rows(text: str, info: str, required: bool) -> Optional[List[Dict[str, Any]]]:
    name = _block_name(info)
    found = _blocks(text, info)
    if not found:
        if required:
            raise FindingError(f"no {info} block", name)
        return None
    if len(found) > 1:
        raise FindingError(f"more than one {info} block", name)
    try:
        data = json.loads(found[0])
    except ValueError as exc:
        raise FindingError(f"{info} block is not valid JSON: {exc}", name)
    if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
        raise FindingError(f"{info} block is not a list of objects", name)
    return data


def _str(row: Mapping[str, Any], key: str, name: str, optional: bool = False) -> Optional[str]:
    value = row.get(key)
    if value is None and optional:
        return None
    if not isinstance(value, str):
        raise FindingError(f"'{key}' is missing or not a string", name)
    return value


def parse_finding(text: str) -> Finding:
    head = re.split(r"(?m)^## ", text, maxsplit=1)[0]
    task_m = re.search(r"(?m)^\*\*Task:\*\*[ \t]*(.*?)[ \t\r]*$", head)
    if not task_m or not task_m.group(1):
        raise FindingError("no **Task:** header", "header")
    informs_m = re.search(r"(?m)^\*\*Informs:\*\*[ \t]*(.*?)[ \t\r]*$", head)
    informs = tuple(p.strip() for p in (informs_m.group(1) if informs_m else "").split(",") if p.strip())

    claims: List[Claim] = []
    for row in _rows(text, "ck-research-claims/1", True) or []:
        sources = row.get("sources")
        if not isinstance(sources, list) or not all(isinstance(s, str) for s in sources):
            raise FindingError("'sources' is not a list of strings", "claims")
        if not isinstance(row.get("unverified"), bool):
            raise FindingError("'unverified' is not a boolean", "claims")
        claims.append(Claim(_str(row, "id", "claims") or "", _str(row, "text", "claims") or "", tuple(sources),
                            row["unverified"]))
    if len({c.id for c in claims}) != len(claims):
        raise FindingError("duplicate claim id", "claims")

    sources_out: List[Source] = []
    for row in _rows(text, "ck-research-sources/1", True) or []:
        fetch = _str(row, "fetch", "sources")
        if fetch not in FETCH_STATES:
            raise FindingError(f"'fetch' is {fetch!r}, not one of {', '.join(FETCH_STATES)}", "sources")
        sources_out.append(Source(_str(row, "id", "sources") or "", _str(row, "url", "sources") or "",
                                  _str(row, "quote", "sources") or "", fetch or ""))
    if len({s.id for s in sources_out}) != len(sources_out):
        raise FindingError("duplicate source id", "sources")

    verdicts: List[Verdict] = []
    for row in _rows(text, "ck-research-verdicts/1", False) or []:
        verdicts.append(Verdict(_str(row, "claim", "verdicts") or "", _str(row, "source", "verdicts", True),
                                _str(row, "url", "verdicts", True), (row.get("verdict") if isinstance(row.get("verdict"), str) else ""),
                                _str(row, "note", "verdicts", True) or ""))
    return Finding(task_m.group(1), informs, tuple(claims), tuple(sources_out), tuple(verdicts))


load_finding = parse_finding


# ---------------------------------------------------------------- per-task evaluation

def _proven(events: Sequence[Mapping[str, Any]], task: str, role: Optional[str]) -> FrozenSet[str]:
    """Union over the ledger files (events tagged with their run) of the URLs proven in each file alone."""
    groups: Dict[Any, List[Mapping[str, Any]]] = {}
    for ev in events:
        groups.setdefault(ev.get(RUN_TAG), []).append(ev)
    out: Set[str] = set()
    for group in groups.values():
        out |= proven_urls(group, task, role) if role else proven_urls(group, task)
    return frozenset(out)


def _join(items: Sequence[str]) -> str:
    return "; ".join(items)


def evaluate_task(task: ResearchTask, finding_text: Optional[str], hook_events: Optional[Sequence[Mapping[str, Any]]],
                  hook_error: Optional[str], decision_ids: FrozenSet[str],
                  finding_error: Optional[str] = None) -> TaskEvaluation:
    tid = task.id

    def name(rule: str) -> str:
        return f"{tid} {rule}"

    def failed_rest(start: int, reason: str) -> List[Check]:
        return [Check(name(r), False, f"not checked: {reason}") for r in RULE_NAMES[start:]]

    if finding_text is None and finding_error is None:
        reason = f"no finding file research/{tid}.md for {tid}"
        checks = [Check(name("finding-present"), False, reason)] + failed_rest(1, reason)
        return TaskEvaluation(tid, tuple(checks), 0, 0, 0, False)
    checks = [Check(name("finding-present"), True, "")]

    problems: List[str] = []
    finding: Optional[Finding] = None
    if finding_error is not None:
        problems.append(finding_error)
    else:
        try:
            finding = parse_finding(finding_text or "")
        except FindingError as exc:
            problems.append(f"research/{tid}.md: malformed {exc.block} block: {exc}")
    if hook_error:
        problems.append(hook_error)
    if problems or finding is None:
        detail = _join(problems)
        checks.append(Check(name("inputs-readable"), False, detail))
        checks += failed_rest(2, f"unreadable input ({detail})")
        return TaskEvaluation(tid, tuple(checks), 0, 0, 0, False)
    checks.append(Check(name("inputs-readable"), True, ""))

    events = list(hook_events or [])
    fetched = _proven(events, tid, "researcher")
    verified = _proven(events, tid, "verifier")
    src_by_id = {s.id: s for s in finding.sources}
    active = [c for c in finding.claims if not c.unverified]

    sourced_bad = [c.id for c in active if not c.sources]
    ledger_bad: List[str] = []
    fetched_bad: List[str] = []
    for c in active:
        for sid in c.sources:
            src = src_by_id.get(sid)
            if src is None:
                ledger_bad.append(f"{c.id}->{sid} (absent from the sources)")
            else:
                if src.fetch != "fetched":
                    ledger_bad.append(f"{c.id}->{sid} (recorded as {src.fetch})")
                if normalize_url(src.url) not in fetched:
                    fetched_bad.append(f"{c.id}->{sid} {src.url}")

    verdict_bad: List[str] = []
    support_bad: List[str] = []
    supported = 0
    for c in active:
        urls = {sid: normalize_url(src_by_id[sid].url) for sid in c.sources if sid in src_by_id}
        matching = [v for v in finding.verdicts
                    if v.claim == c.id and v.source in urls and v.url is not None
                    and normalize_url(v.url) == urls[v.source]]
        counted = [v for v in matching if v.verdict != "supported" or normalize_url(v.url or "") in verified]
        if not counted:
            others = [v for v in finding.verdicts if v.claim == c.id]
            if matching:
                why = "no verifier fetch of " + _join(sorted({v.url or "" for v in matching}))
            elif others:
                why = "mismatched source/URL " + ", ".join(f"{v.source}@{v.url}" for v in others)
            else:
                why = "no verdict"
            verdict_bad.append(f"{c.id} ({why})")
        wrong = [v for v in matching if v.verdict != "supported"]
        if wrong:
            support_bad.append(f"{c.id} ({', '.join(sorted({v.verdict or '?' for v in wrong}))})")
        elif counted:
            supported += 1

    informs_bad = [i for i in finding.informs if i not in decision_ids]
    if not finding.informs:
        informs_detail = "the finding names no decision it informs"
    else:
        informs_detail = "not a decision of PLAN.md: " + ", ".join(informs_bad)

    def add(rule: str, bad: Sequence[str], detail: str) -> None:
        checks.append(Check(name(rule), not bad, "" if not bad else detail))

    add("claims-sourced", sourced_bad, "claims with no cited source: " + ", ".join(sourced_bad))
    add("sources-in-agent-ledger", ledger_bad, "claim->source pairs not fetched in the agent ledger: " + _join(ledger_bad))
    add("sources-fetched", fetched_bad, "no successful hook-ledger fetch attributed to " + tid + ": " + _join(fetched_bad))
    add("claims-have-verdict", verdict_bad, "claims with no counted verifier verdict: " + _join(verdict_bad))
    add("verdicts-support", support_bad, "claims whose verdict does not support them: " + _join(support_bad))
    bad_informs = [informs_detail] if (not finding.informs or informs_bad) else []
    add("informs-decision", bad_informs, informs_detail)
    unverified = sum(1 for c in finding.claims if c.unverified)
    return TaskEvaluation(tid, tuple(checks), len(finding.claims), supported, unverified,
                          all(c.ok for c in checks))


evaluate = evaluate_task


# ---------------------------------------------------------------- synthesis

_CITE = re.compile(r"\[(R[1-9]\d*)\.(C[1-9]\d*)\]")
_ANY_CITE = re.compile(r"(?<![\w.])(R[1-9]\d*)\.(C[1-9]\d*)(?!\w)")


def _sections(md: str) -> Dict[str, List[str]]:
    out: Dict[str, List[str]] = {}
    current: Optional[str] = None
    for line in md.split("\n"):
        if re.match(r"^## (?!#)", line):
            current = line[3:].strip()
            out.setdefault(current, [])
        elif current is not None:
            out[current].append(line.rstrip("\r"))
    return out


_MARK = "(unverified)"
_MASK = re.compile(r"`[^`\n]*`|https?://\S+")
_DM_HEADER = re.compile(r"^\|\s*Decision\s*\|\s*Findings\s*\|$")
_DM_SEP = re.compile(r"^\|\s*:?-+:?\s*\|\s*:?-+:?\s*\|$")
_DM_ROW = re.compile(r"^\|\s*(D[1-9]\d*)\s*\|([^|]*)\|$")
_DM_ITEM = r"(?:\(unverified\)\s*)?\[R[1-9]\d*\.C[1-9]\d*\](?:\s*\(unverified\))?"
_DM_CELL = re.compile(rf"^\s*(?:-|{_DM_ITEM}(?:\s*,\s*{_DM_ITEM})*)\s*$")


def _unmarked(line: str) -> List[Tuple[str, str]]:
    """Citations of `line` (URLs and code spans masked) with no own adjacent (unverified) mark."""
    masked = _MASK.sub(lambda m: "x" * len(m.group(0)), line)
    out: List[Tuple[str, str]] = []
    consumed_until = -1
    for m in _CITE.finditer(masked):
        after = re.match(r" *" + re.escape(_MARK), masked[m.end():])
        if after:
            consumed_until = m.end() + after.end()
            continue
        before = re.search(re.escape(_MARK) + r" *$", masked[:m.start()])
        if before and before.start() >= consumed_until:
            continue
        out.append((m.group(1), m.group(2)))
    return out


def check_synthesis(research_md: str, findings: Mapping[str, Finding], answered: FrozenSet[str],
                    all_tasks: Sequence[str]) -> List[Check]:
    sections = _sections(research_md)
    theme = sections.get("Findings by theme")
    unknown = sections.get("Still unknown")
    claim_of = {(t, c.id): c for t, f in findings.items() if t in answered for c in f.claims}

    cites_bad: List[str] = []
    upgrade_bad: List[str] = []
    for line in theme or []:
        if not line.strip() or line.startswith("### "):
            continue
        cites = _CITE.findall(line)
        if not line.startswith("- ") or not cites:
            cites_bad.append(f"not a heading or cited one-line bullet: {line.strip()}")
            continue
        for t, c in cites:
            claim = claim_of.get((t, c))
            if claim is None:
                cites_bad.append(f"{t}.{c} is not a claim of an answered task: {line.strip()}")
        for t, c in _unmarked(line):
            claim = claim_of.get((t, c))
            if claim is not None and claim.unverified:
                upgrade_bad.append(f"{t}.{c} is unverified but has no (unverified) mark next to its citation")
    if theme is None:
        cites_bad.append("no '## Findings by theme' section")
    for name in ("Decision map", "Sources", "Still unknown"):
        if name not in sections:
            cites_bad.append(f"no '## {name}' section")
    for line in sections.get("Decision map", []):
        row = line.strip()
        if not row or _DM_HEADER.match(row) or _DM_SEP.match(row):
            continue
        m = _DM_ROW.match(row)
        if not m or not _DM_CELL.match(m.group(2)):
            cites_bad.append(f"Decision map line is not a header, separator or '| D<n> | citations or - |' row: {row}")
        for t, c in _CITE.findall(row):
            if claim_of.get((t, c)) is None:
                cites_bad.append(f"{t}.{c} is not a claim of an answered task: {row}")
        for t, c in _unmarked(row):
            claim = claim_of.get((t, c))
            if claim is not None and claim.unverified:
                upgrade_bad.append(f"{t}.{c} is unverified but has no (unverified) mark next to its citation")
    for sec, lines in sections.items():
        if sec == "Still unknown":
            continue
        for t, c in _ANY_CITE.findall("\n".join(lines)):
            if t not in answered:
                upgrade_bad.append(f"{t}.{c} cited outside '## Still unknown' but {t} is not answered")

    body = "\n".join(unknown or [])
    missing: List[str] = []
    for t in sorted(answered, key=lambda x: (len(x), x)):
        f = findings.get(t)
        for c in (f.claims if f else ()):
            if c.unverified and not re.search(rf"(?<![\w.]){t}\.{c.id}(?!\w)", body):
                missing.append(f"{t}.{c.id}")
    for t in all_tasks:
        if t not in answered and not re.search(rf"(?<![\w.]){re.escape(t)}(?!\w)(?!\.C\d)", body):
            missing.append(t)
    if unknown is None and missing:
        missing.append("(no '## Still unknown' section)")

    def mk(rule: str, bad: Sequence[str], label: str) -> Check:
        return Check(rule, not bad, "" if not bad else label + _join(bad))

    return [mk("synthesis-cites", cites_bad, ""), mk("synthesis-no-upgrade", upgrade_bad, ""),
            mk("synthesis-unknowns-listed", missing, "not listed under '## Still unknown': ")]


# ---------------------------------------------------------------- inputs and runner

@dataclass
class ResearchGateResult(gate.GateResult):
    counts: Dict[str, int] = field(default_factory=lambda: {"claims": 0, "supported": 0, "unverified": 0})

    def to_json(self) -> Dict[str, Any]:
        data = super().to_json()
        data["summary"].update(self.counts)
        return data


@dataclass
class _Inputs:
    ledger_events: List[Dict[str, Any]]
    ledger_error: Optional[str]
    decisions: FrozenSet[str]


def _read_inputs(spec_dir: Path, plan_text: Optional[str]) -> _Inputs:
    events: List[Dict[str, Any]] = []
    errors: List[str] = []
    ldir = spec_dir / "research" / "ledger"
    try:
        names = sorted(p.name for p in ldir.iterdir() if p.name.endswith(".jsonl"))
    except OSError:
        names = []
    for n in names:
        evs, err = read_ledger(str(ldir / n))
        events += [dict(e, **{RUN_TAG: n[:-len(".jsonl")]}) for e in evs]
        if err:
            errors.append(err)
    if plan_text is None:
        try:
            plan_text = (spec_dir / "PLAN.md").read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            plan_text = ""
    return _Inputs(events, _join(errors) or None, decision_ids(plan_text))


def _read_finding(spec_dir: Path, tid: str) -> Tuple[Optional[str], Optional[str]]:
    path = spec_dir / "research" / f"{tid}.md"
    if not path.exists():
        return None, None
    try:
        return path.read_text(encoding="utf-8"), None
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"research/{tid}.md: unreadable: {exc}"


def _evaluate(spec_dir: Path, task: ResearchTask, inputs: _Inputs) -> TaskEvaluation:
    text, err = _read_finding(spec_dir, task.id)
    return evaluate_task(task, text, inputs.ledger_events, inputs.ledger_error, inputs.decisions, err)


def answered_tasks(root: Any, spec_dir: Any, doc: ResearchTasksDoc, plan_text: Optional[str]) -> Set[str]:
    sdir = Path(spec_dir)
    inputs = _read_inputs(sdir, plan_text)
    return {t.id for t in doc.tasks if (sdir / "research" / f"{t.id}.md").exists() and _evaluate(sdir, t, inputs).ok}


def run_research_gate(root: Any, spec_dir: Any, doc: ResearchTasksDoc, task_ids: Sequence[str],
                      synthesis: bool) -> gate.GateResult:
    sdir = Path(spec_dir)
    inputs = _read_inputs(sdir, None)
    by_id = {t.id: t for t in doc.tasks}
    result = ResearchGateResult(spec_dir=sdir, tasks=list(task_ids), attribute=False, duration_s=0.0)
    totals = {"claims": 0, "supported": 0, "unverified": 0}
    for tid in task_ids:
        ev = _evaluate(sdir, by_id[tid], inputs)
        result.checks.extend(ev.checks)
        totals["claims"] += ev.claims
        totals["supported"] += ev.supported
        totals["unverified"] += ev.unverified
    result.counts = totals
    if synthesis:
        result.checks.extend(_synthesis_checks(sdir, doc, inputs))
    return result


def _synthesis_checks(sdir: Path, doc: ResearchTasksDoc, inputs: _Inputs) -> List[Check]:
    try:
        md = (sdir / "RESEARCH.md").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [Check(n, False, f"RESEARCH.md unreadable: {exc}") for n in SYNTHESIS_NAMES]
    findings: Dict[str, Finding] = {}
    answered: Set[str] = set()
    for t in doc.tasks:
        text, err = _read_finding(sdir, t.id)
        if text is None:
            continue
        try:
            findings[t.id] = parse_finding(text)
        except FindingError:
            continue
        if _evaluate(sdir, t, inputs).ok:
            answered.add(t.id)
    return check_synthesis(md, findings, frozenset(answered), [t.id for t in doc.tasks])
