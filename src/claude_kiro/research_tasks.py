"""research-tasks.md parser, PLAN.md `## Research` readiness check and research planner.

Pure and deterministic: no clock, no randomness, no I/O. Stdlib only.
"""

import re
from dataclasses import dataclass
from typing import AbstractSet, Dict, FrozenSet, List, Optional, Sequence, Set, Tuple

DEFAULT_CAPS: Dict[str, int] = {"brief": 30, "standard": 80, "deep": 160}
DEFAULT_SPEND_CAP_USD: float = 25.0
PLAN_STATUSES_FOR_RESEARCH = ("Research planned", "Decided")
DEPTHS = ("brief", "standard", "deep")


@dataclass(frozen=True)
class ResearchTask:
    id: str
    title: str
    informs: Tuple[str, ...]
    dependencies: Tuple[str, ...]
    depth: str
    cap: int
    cap_defaulted: bool
    scope: str
    question: str


@dataclass(frozen=True)
class ResearchTasksDoc:
    tasks: Tuple[ResearchTask, ...]
    spend_cap_usd: float
    spend_cap_defaulted: bool
    run_call_cap: int
    problems: Tuple[str, ...]


@dataclass(frozen=True)
class ResearchPlan:
    order: Tuple[str, ...]
    deps: Dict[str, Tuple[str, ...]]
    answered: Tuple[str, ...]
    remaining: Tuple[str, ...]
    ready: Tuple[str, ...]
    chain: Dict[str, int]
    cycles: Tuple[Tuple[str, ...], ...]
    unknown_deps: Dict[str, Tuple[str, ...]]


@dataclass(frozen=True)
class Readiness:
    ok: bool
    status: Optional[str]
    reason: str
    problems: Tuple[str, ...]


# ---------------------------------------------------------------- field helpers

def _field(block: str, name: str) -> Optional[str]:
    match = re.search(rf"^\*\*{re.escape(name)}:\*\*[ \t]*(.*)$", block, re.MULTILINE | re.IGNORECASE)
    return match.group(1).strip() if match else None


def _num(task_id: str) -> int:
    match = re.search(r"(\d+)$", task_id)
    return int(match.group(1)) if match else 0


def _dep_items(value: Optional[str]) -> List[str]:
    """Items of a Dependencies value, with the same splitting rules as spec_parser._ref_items.

    Each item keeps its prefix: `R3 (reason)` gives "R3". An item that is not exactly `R<n>` is kept as
    written so the planner reports it as an unknown dependency.
    """
    if not value or value.strip().lower().startswith(("none", "n/a", "-")):
        return []
    depth, current, parts = 0, "", []
    for char in value:
        depth += char == "("
        depth -= char == ")" and depth > 0
        if depth == 0 and char in ",;":
            parts.append(current)
            current = ""
        else:
            current += char
    parts.append(current)
    items: List[str] = []
    for part in parts:
        for piece in re.split(r"\s+and\s+(?=(?:Task\s*)?[A-Za-z]?\d)", part, flags=re.IGNORECASE):
            head = re.sub(r"\([^)]*\)", " ", piece)
            head = re.split(r"\s[-\u2014\u2013:]\s|:\s", head, maxsplit=1)[0].strip()
            if head:
                items.append(head)
    return items


def _fence_stripped(text: str) -> str:
    """Blank out fenced code blocks (keeping line count) so headings inside them are ignored."""
    out, fenced = [], False
    for line in text.split("\n"):
        if re.match(r"^\s*(```|~~~)", line):
            fenced = not fenced
            out.append("")
        else:
            out.append("" if fenced else line)
    return "\n".join(out)


def _split_blocks(text: str, level3_pattern: str) -> Tuple[str, List[Tuple[str, str]]]:
    """(preamble, [(heading line text, block body)]) for each `### ` heading."""
    parts = re.split(r"(?m)^### ", text)
    return parts[0], [(p.split("\n", 1)[0], p) for p in parts[1:]]


def _money(value: Optional[str]) -> Optional[float]:
    if value is None:
        return None
    match = re.match(r"\$?\s*(\d+(?:\.\d+)?)\b", value.strip())
    return float(match.group(1)) if match else None


def _cap_and_depth(block: str, label: str, problems: List[str]) -> Tuple[str, int, bool]:
    depth_raw = _field(block, "Depth")
    depth = "standard"
    if depth_raw:
        d = depth_raw.strip().lower()
        if d in DEPTHS:
            depth = d
        else:
            problems.append(f"{label} has a bad depth '{depth_raw}'")
    cap_raw = _field(block, "Cap")
    if cap_raw is None or cap_raw == "":
        return depth, DEFAULT_CAPS[depth], True
    if re.fullmatch(r"\d+", cap_raw.strip()) and int(cap_raw) > 0:
        return depth, int(cap_raw), False
    problems.append(f"{label} has a bad cap '{cap_raw}'")
    return depth, DEFAULT_CAPS[depth], True


def _informs(value: Optional[str]) -> Tuple[str, ...]:
    return tuple(dict.fromkeys(re.findall(r"\bD[1-9]\d*\b", value or "")))


# ---------------------------------------------------------------- research-tasks.md

def parse_research_tasks_text(text: str) -> ResearchTasksDoc:
    text = _fence_stripped(text)
    preamble, blocks = _split_blocks(text, "R")
    problems: List[str] = []
    tasks: List[ResearchTask] = []
    seen: Set[str] = set()
    for heading, block in blocks:
        match = re.fullmatch(r"(R[1-9]\d*):[ \t]*(.*)", heading.strip())
        if not match:
            problems.append(f"bad task heading '### {heading.strip()}'")
            continue
        tid, title = match.group(1), match.group(2).strip()
        if tid in seen:
            problems.append(f"duplicate task id {tid}")
            continue
        seen.add(tid)
        informs = _informs(_field(block, "Informs"))
        if not informs:
            problems.append(f"task {tid} names no decision it informs")
        depth, cap, defaulted = _cap_and_depth(block, f"task {tid}", problems)
        tasks.append(ResearchTask(
            id=tid, title=title, informs=informs,
            dependencies=tuple(_dep_items(_field(block, "Dependencies"))),
            depth=depth, cap=cap, cap_defaulted=defaulted,
            scope=_field(block, "Scope") or "", question=_field(block, "Question") or title))
    spend_raw = _field(preamble, "Spend cap")
    spend = _money(spend_raw)
    spend_defaulted = spend is None
    if spend_raw and spend is None:
        problems.append(f"bad spend cap '{spend_raw}'")
    run_raw = _field(preamble, "Run call cap")
    total = sum(t.cap for t in tasks)
    if run_raw is None or run_raw == "":
        run_cap = total
    elif re.fullmatch(r"\d+", run_raw.strip()):
        run_cap = int(run_raw)
    else:
        problems.append(f"bad run call cap '{run_raw}'")
        run_cap = total
    return ResearchTasksDoc(tuple(tasks), DEFAULT_SPEND_CAP_USD if spend is None else spend,
                            spend_defaulted, run_cap, tuple(problems))


# ---------------------------------------------------------------- planner

def _cycles(order: List[str], deps: Dict[str, Tuple[str, ...]]) -> Tuple[Tuple[str, ...], ...]:
    """Strongly connected components of size > 1, plus self-loops (Tarjan, iterative)."""
    known = set(order)
    index: Dict[str, int] = {}
    low: Dict[str, int] = {}
    on_stack: Set[str] = set()
    stack: List[str] = []
    found: List[Tuple[str, ...]] = []
    counter = 0
    for root in order:
        if root in index:
            continue
        work = [(root, iter([d for d in deps[root] if d in known]))]
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, it = work[-1]
            advanced = False
            for nxt in it:
                if nxt not in index:
                    index[nxt] = low[nxt] = counter
                    counter += 1
                    stack.append(nxt)
                    on_stack.add(nxt)
                    work.append((nxt, iter([d for d in deps[nxt] if d in known])))
                    advanced = True
                    break
                if nxt in on_stack:
                    low[node] = min(low[node], index[nxt])
            if advanced:
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                comp = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    comp.append(member)
                    if member == node:
                        break
                if len(comp) > 1 or node in deps[node]:
                    found.append(tuple(sorted(comp, key=_num)))
    return tuple(sorted(found, key=lambda c: _num(c[0])))


def plan_research(doc: ResearchTasksDoc, answered: Set[str], exclude: Set[str]) -> ResearchPlan:
    order = [t.id for t in doc.tasks]
    known = set(order)
    deps = {t.id: tuple(t.dependencies) for t in doc.tasks}
    done = tuple(sorted((t for t in order if t in answered), key=_num))
    remaining = tuple(sorted((t for t in order if t not in answered), key=_num))
    unknown = {t: tuple(d for d in ds if d not in known) for t, ds in deps.items()}
    unknown = {t: ds for t, ds in unknown.items() if ds}
    cycles = _cycles(order, deps)

    dependents: Dict[str, List[str]] = {t: [] for t in order}
    for t in order:
        for d in deps[t]:
            if d in dependents and d != t:
                dependents[d].append(t)
    memo: Dict[str, int] = {}
    visiting: Set[str] = set()

    def chain_of(t: str) -> int:
        if t in memo:
            return memo[t]
        if t in visiting:
            return 0
        visiting.add(t)
        value = 1 + max([chain_of(u) for u in dependents[t] if u not in answered], default=0)
        visiting.discard(t)
        memo[t] = value
        return value

    chain = {t: chain_of(t) for t in remaining}
    if cycles or unknown or doc.problems:
        ready: Tuple[str, ...] = ()
    else:
        cands = [t for t in remaining if t not in exclude and all(d in answered for d in deps[t])]
        ready = tuple(sorted(cands, key=lambda t: (-chain[t], _num(t))))
    return ResearchPlan(tuple(order), deps, done, remaining, ready, chain, cycles, unknown)


# ---------------------------------------------------------------- PLAN.md

def _section(plan_text: str, heading: str) -> Optional[str]:
    """Body of `## <heading>` up to the next `## ` heading, ignoring fenced code blocks."""
    lines = _fence_stripped(plan_text).split("\n")
    body: List[str] = []
    inside = False
    for line in lines:
        if re.match(r"^## (?!#)", line):
            if inside:
                break
            inside = line[3:].strip().lower() == heading.lower()
            continue
        if inside:
            body.append(line)
    return "\n".join(body) if inside else None


def _plan_status(plan_text: str) -> Optional[str]:
    return _field(_fence_stripped(plan_text), "Status")


def research_readiness(plan_text: Optional[str]) -> Readiness:
    if plan_text is None:
        return Readiness(False, None, "no PLAN.md for spec <f>", ())
    status = _plan_status(plan_text)
    if status not in PLAN_STATUSES_FOR_RESEARCH:
        shown = status if status is not None else "missing"
        return Readiness(False, status, f"Status is {shown}; research needs Research planned or Decided", ())
    body = _section(plan_text, "Research")
    problems: List[str] = []
    questions = 0
    if body is not None:
        _, blocks = _split_blocks(body, "Q")
        seen: Set[str] = set()
        for heading, block in blocks:
            match = re.fullmatch(r"Q([1-9]\d*):[ \t]*(.*)", heading.strip())
            if not match:
                problems.append(f"bad heading '### {heading.strip()}' in ## Research")
                continue
            n = match.group(1)
            if n in seen:
                problems.append(f"question {n} is duplicated")
                continue
            seen.add(n)
            questions += 1
            if not _informs(_field(block, "Informs")):
                problems.append(f"question {n} names no decision it informs")
            _cap_and_depth(block, f"question {n}", problems)
    if body is None or questions == 0:
        return Readiness(False, status, "PLAN.md has no ## Research section", tuple(problems))
    if problems:
        return Readiness(False, status, problems[0], tuple(problems))
    return Readiness(True, status, "ok", ())


def decision_ids(plan_text: str) -> FrozenSet[str]:
    text = plan_text or ""
    ids: Set[str] = set()
    decisions = _section(text, "Decisions")
    if decisions:
        ids.update(re.findall(r"(?m)^### (D[1-9]\d*)\b", decisions))
    research = _section(text, "Research")
    if research:
        ids.update(re.findall(r"\bD[1-9]\d*\b", research))
    return frozenset(ids)


_ARCHIVED_TOP = ("RESEARCH.md", "RESEARCH.rejected.md", "research-tasks.md")
_FINDING_RE = re.compile(r"research/R[0-9]+\.md")
_LEDGER_RE = re.compile(r"research/ledger/[^/]+\.jsonl")


@dataclass(frozen=True)
class ArchivePlan:
    dest: Optional[str]
    moves: Tuple[Tuple[str, str], ...]


def archive_plan(entries: Sequence[str], run_keys: Sequence[str], existing: AbstractSet[str]) -> ArchivePlan:
    """Which spec-relative files move into research/archive/<run>/ on regenerate (2.11). Overwrites nothing."""
    sources = [
        e for e in dict.fromkeys(entries)
        if e in _ARCHIVED_TOP or _FINDING_RE.fullmatch(e) or _LEDGER_RE.fullmatch(e)
    ]
    if not sources:
        return ArchivePlan(None, ())
    # A run key is `<spec>--<UTC stamp>-<id>` (or just the stamp): the latest run has the greatest stamp.
    base = max(run_keys, key=lambda k: (k.rsplit("--", 1)[-1], k)) if run_keys else "no-run"
    name, n = base, 2
    while name in existing:
        name = f"{base}-{n}"
        n += 1
    dest = f"research/archive/{name}"
    moves = tuple(
        (src, f"{dest}/ledger/{src.rsplit('/', 1)[-1]}" if src.startswith("research/ledger/") else f"{dest}/{src.rsplit('/', 1)[-1]}")
        for src in sources
    )
    return ArchivePlan(dest, moves)
