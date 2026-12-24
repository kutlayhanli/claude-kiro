"""`ck stats show`: run list, per-run breakdown, trends and text/JSON renderers.

Pure functions over local records. Records are read with `.get`, so older
schema versions show unknowns (`unknown` in text, `null` in JSON), never zeros.
"""

from dataclasses import dataclass
from statistics import median
from typing import Any, Dict, List, Mapping, Optional, Sequence
from datetime import datetime, timezone

from .. import bench
from ..arbiter_policy import rulings_summary

COVERAGE: Dict[str, str] = {
    "task_minutes": (
        "task started to finished (elapsed); includes waits between its agents; "
        "excludes the landing queue, landing and landing fixes"
    ),
    "wall": "run file durationMs: from workflow start to return; includes plan, final gate and report",
    "task_span": "first task start to last merge or finish; excludes plan, final gate and report",
    "role_phase_minutes": (
        "sum of agent durations; parallel agents overlap, so the sum can exceed wall time; "
        "excludes waits between agents"
    ),
    "idle_before_merge": "task finished to merged; waiting in the landing queue plus landing, resolve and fix time",
    "queue_wait": "queued to started in the runtime slot (queuedAt to startedAt); not recorded for older runs",
    "wait_split": (
        "task finished to merged, split into review (review and revise agents queued or running, overlaps "
        "counted once) and landing (the rest); not recorded for older runs"
    ),
}

UNKNOWN = "unknown"
TOP_N = 5
QUEUE_ORDER = ("task", "review", "revise", "plan", "land", "gate")
# Plan/review/landing share of agent time warns at this fraction (mirrors the
# in-script OVERHEAD_WARN_THRESHOLD in plugin/workflows/spec-implement.js).
OVERHEAD_WARN_THRESHOLD = 0.5
OVERHEAD_ROLES = ("plan", "reviewer", "land")
# per-row and per-task fields that the record keeps for the queue sections but the JSON view does not repeat
ROW_WAIT_KEYS = ("queuedAtMs", "queueMs")
TASK_WAIT_KEYS = ("reviewWaitMs", "landingWaitMs")


@dataclass(frozen=True)
class ShowFilters:
    kind: Optional[str] = None
    since: Optional[str] = None
    until: Optional[str] = None
    project: Optional[str] = None


# ---------------------------------------------------------------- helpers


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _start_ms(rec: Mapping[str, Any]) -> Optional[float]:
    """Epoch ms from the record's ISO `startTime`; a numeric value is accepted as ms."""
    st = rec.get("startTime")
    if _num(st):
        return float(st)
    if isinstance(st, str):
        try:
            dt = datetime.fromisoformat(st.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp() * 1000.0
    return None


def _date(rec: Mapping[str, Any]) -> Optional[str]:
    ms = _start_ms(rec)
    if ms is None:
        return None
    try:
        return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        return None


def _implement_tasks(rec: Mapping[str, Any]) -> Optional[List[Mapping[str, Any]]]:
    tasks = rec.get("tasks")
    if not isinstance(tasks, list):
        return None
    return [t for t in tasks if isinstance(t, Mapping)]


def _landings(rec: Mapping[str, Any]) -> Optional[List[Mapping[str, Any]]]:
    raw = rec.get("landings")
    if not isinstance(raw, list):
        return None
    return [x for x in raw if isinstance(x, Mapping)]


def _merged_ids(rec: Mapping[str, Any]) -> Optional[set]:
    ls = _landings(rec)
    if ls is None:
        return None
    ids = set()
    for x in ls:
        m = x.get("merged")
        if not isinstance(m, list):
            return None  # counts only: which tasks merged is unknown
        ids.update(str(i) for i in m)
    return ids


def _task_counts(rec: Mapping[str, Any]) -> Dict[str, Optional[int]]:
    tasks = _implement_tasks(rec)
    if tasks is None:
        return {"total": None, "merged": None, "failed": None}
    merged_ids = _merged_ids(rec)
    merged = failed = 0
    for t in tasks:
        ok = t.get("ok")
        if isinstance(ok, bool):
            is_merged = ok
        elif merged_ids is not None:
            is_merged = str(t.get("task")) in merged_ids
        elif _num(t.get("idleBeforeMergeMs")) or _num(t.get("toMergedMinutes")):
            is_merged = True
        else:
            return {"total": len(tasks), "merged": None, "failed": None}
        if is_merged:
            merged += 1
        else:
            failed += 1
    return {"total": len(tasks), "merged": merged, "failed": failed}


def _cost(rec: Mapping[str, Any]) -> Dict[str, Any]:
    """The run-scoped figure of `costs`; the session-scoped `claude_total` is ignored."""
    costs = rec.get("costs")
    if isinstance(costs, list):
        for c in costs:
            if isinstance(c, Mapping) and c.get("scope") == "run":
                return {"usd": c.get("usd"), "source": c.get("source")}
    return {"usd": None, "source": None}


def _minutes(ms: Any) -> Optional[float]:
    if _num(ms):
        return ms / 60000.0
    return None


# `--kind research` names the spec-research workflow; other kinds are matched as the workflow name.
_KIND_WORKFLOW = {"research": "spec-research"}


def _filtered(records: Sequence[Mapping[str, Any]], f: ShowFilters) -> List[Mapping[str, Any]]:
    out = []
    for rec in records:
        if f.kind and rec.get("workflow") != _KIND_WORKFLOW.get(f.kind, f.kind):
            continue
        if f.project and rec.get("projectPseudonym") != f.project:
            continue
        if f.since or f.until:
            d = _date(rec)
            if d is None:
                continue
            if f.since and d < f.since:
                continue
            if f.until and d[: len(f.until)] > f.until:
                continue
        out.append(rec)
    out.sort(key=lambda r: (_start_ms(r) if _start_ms(r) is not None else -1), reverse=True)
    return out


def _share(buckets: Any, key: str) -> Dict[str, float]:
    if not isinstance(buckets, Mapping):
        return {}
    vals = {}
    for role, b in buckets.items():
        v = b.get(key) if isinstance(b, Mapping) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            vals[role] = float(v)
    total = sum(vals.values())
    if total <= 0:
        return {}
    return {r: v / total for r, v in sorted(vals.items())}


def _div(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None or not b:
        return None
    return a / b


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


# ------------------------------------------------------- overhead (Story 5)

def overheadShare(byRoleMs: Any) -> Optional[float]:
    """Plan/review/landing share of agent time: `(ms_plan + ms_reviewer + ms_land) / ms_total`.

    Pure seam over `byRole` ms cells; `None` when no ms is recorded (old runs
    render `not recorded`). Non-numeric cells are ignored, never coerced.
    """
    if not isinstance(byRoleMs, Mapping):
        return None
    vals: Dict[str, float] = {}
    for role, ms in byRoleMs.items():
        if isinstance(ms, bool) or not isinstance(ms, (int, float)):
            continue
        if ms != ms:  # NaN: not a recorded duration
            continue
        vals[role] = float(ms)
    total = sum(vals.values())
    if total <= 0:
        return None
    return sum(v for r, v in vals.items() if r in OVERHEAD_ROLES) / total


def overheadWarning(share: Any) -> bool:
    """Warn-only threshold compare: true only for a real numeric share above the threshold.

    Never halts, fails or retries; threshold-shaped strings, bools and None never warn.
    """
    if isinstance(share, bool) or not isinstance(share, (int, float)):
        return False
    return share > OVERHEAD_WARN_THRESHOLD


def _by_role_ms(record: Mapping[str, Any]) -> Dict[str, Any]:
    """The raw `byRole` ms cells of a record (numeric filtering happens in the seam)."""
    roles = record.get("byRole")
    if not isinstance(roles, Mapping):
        return {}
    return {r: c.get("ms") for r, c in roles.items() if isinstance(c, Mapping)}


def _plan_fallbacks_view(record: Mapping[str, Any]) -> Dict[str, Any]:
    """`plan_fallbacks: { recorded, count, entries }`; unrecorded when the run file
    carried no `result.planFallbacks` (pre-change records). All reads use `.get`."""
    result = record.get("result")
    entries = result.get("planFallbacks") if isinstance(result, Mapping) else None
    if isinstance(entries, list):
        return {"recorded": True, "count": len(entries), "entries": list(entries)}
    return {"recorded": False, "count": None, "entries": None}


def _rulings_view(record: Mapping[str, Any]) -> Dict[str, Any]:
    """`rulings: { byTrigger, byOutcome, byTier }` counted over the run's rulings (10.8).
    A run with no rulings, or a record from before rulings were carried, gives empty counts."""
    result = record.get("result")
    entries = result.get("rulings") if isinstance(result, Mapping) else None
    summary = rulings_summary(entries if isinstance(entries, list) else [])
    return {"byTrigger": dict(summary["byTrigger"]), "byOutcome": dict(summary["byOutcome"]),
            "byTier": dict(summary["byTier"])}


def _overhead_view(record: Mapping[str, Any], fb_recorded: bool) -> Dict[str, Any]:
    """`overhead: { recorded, share, threshold, warned }`; share is the seam value
    over the record's `byRole` ms cells, shown only alongside recorded fallback
    data (`not recorded` otherwise). Warn-only: `warned` never halts anything."""
    share = overheadShare(_by_role_ms(record)) if fb_recorded else None
    recorded = fb_recorded and share is not None
    return {
        "recorded": recorded,
        "share": share if recorded else None,
        "threshold": OVERHEAD_WARN_THRESHOLD,
        "warned": overheadWarning(share) if recorded else False,
    }


# ------------------------------------------------------------ queue wait

def agent_kind(row: Mapping[str, Any]) -> str:
    """The queue-wait kind of an agent row: task, revise, review, fix, resolve, or its role."""
    role = row.get("role")
    if role in ("implementer", "test-writer"):
        return "revise" if row.get("round") is not None else "task"
    if role == "reviewer":
        return "review"
    if role == "fixer":
        return "fix"
    if role == "resolver":
        return "resolve"
    return role if isinstance(role, str) and role else "other"


def queue_summary(rows: Sequence[Mapping[str, Any]]) -> Optional[Dict[str, Dict[str, int]]]:
    """Per kind: count, medianMs, p90Ms (nearest rank) and totalMs over the rows with an int queueMs; None when none has one."""
    by_kind: Dict[str, List[int]] = {}
    for r in rows:
        v = r.get("queueMs")
        if _is_int(v):
            by_kind.setdefault(agent_kind(r), []).append(v)
    if not by_kind:
        return None
    out: Dict[str, Dict[str, int]] = {}
    for kind, vals in by_kind.items():
        s = sorted(vals)
        n = len(s)
        out[kind] = {
            "count": n,
            "medianMs": int(round(median(s))),
            "p90Ms": s[(9 * n + 9) // 10 - 1],  # ceil(0.9 n) - 1 without floats
            "totalMs": sum(s),
        }
    return out


def _ms_summary(vals: List[int]) -> Optional[Dict[str, float]]:
    if not vals:
        return None
    return {"median": median(vals), "total": sum(vals)}


def wait_split_summary(tasks: Optional[Sequence[Mapping[str, Any]]]) -> Dict[str, Optional[Dict[str, float]]]:
    """Median and total (ms) of the review and landing parts of the wait before merge, over tasks that have them."""
    rows = [t for t in tasks or [] if isinstance(t, Mapping)]
    return {
        "review": _ms_summary([t["reviewWaitMs"] for t in rows if _is_int(t.get("reviewWaitMs"))]),
        "landing": _ms_summary([t["landingWaitMs"] for t in rows if _is_int(t.get("landingWaitMs"))]),
    }


# ------------------------------------------------------------------- list


def list_runs(
    records: Sequence[Mapping[str, Any]], filters: Optional[ShowFilters] = None, unreadable: int = 0
) -> Dict[str, Any]:
    filters = filters or ShowFilters()
    rows = []
    for rec in _filtered(records, filters):
        counts = _task_counts(rec)
        cost = _cost(rec)
        rows.append(
            {
                "run_id": rec.get("runId"),
                "start_time": rec.get("startTime"),
                "date": _date(rec),
                "workflow": rec.get("workflow"),
                "outcome": rec.get("outcome"),
                "wall_ms": rec.get("wallMs"),
                "wall_minutes": _minutes(rec.get("wallMs")),
                "cost_usd": cost["usd"],
                "cost_source": cost["source"],
                "tasks_total": counts["total"],
                "tasks_merged": counts["merged"],
                "tasks_failed": counts["failed"],
            }
        )
    return {"runs": rows, "trends": trends(records, filters), "unreadable": unreadable}


# ------------------------------------------------------------------ trends


def _run_trend_row(rec: Mapping[str, Any]) -> Dict[str, Any]:
    counts = _task_counts(rec)
    usd = _cost(rec)["usd"]
    wall_min = _minutes(rec.get("wallMs"))
    cost_shares = _share(rec.get("byRole"), "usd")
    time_shares = _share(rec.get("byRole"), "ms")
    roles = sorted(set(cost_shares) | set(time_shares))
    return {
        "run_id": rec.get("runId"),
        "cost_per_merged_task": _div(usd, counts["merged"]),
        "wall_minutes_per_task": _div(wall_min, counts["total"]),
        "role_share": {r: {"cost": cost_shares.get(r), "time": time_shares.get(r)} for r in roles},
    }


def _mean(vals: List[Optional[float]]) -> Optional[float]:
    xs = [v for v in vals if v is not None]
    return sum(xs) / len(xs) if xs else None


def trends(records: Sequence[Mapping[str, Any]], filters: Optional[ShowFilters] = None) -> List[Dict[str, Any]]:
    filters = filters or ShowFilters()
    by_kind: Dict[str, List[Mapping[str, Any]]] = {}
    for rec in _filtered(records, filters):
        kind = rec.get("workflow")
        if isinstance(kind, str):
            by_kind.setdefault(kind, []).append(rec)
    out = []
    for kind in sorted(by_kind):
        recs = by_kind[kind]
        if len(recs) < 2:
            continue
        rows = [_run_trend_row(r) for r in recs]
        roles = sorted({r for row in rows for r in row["role_share"]})
        out.append(
            {
                "workflow": kind,
                "runs": len(recs),
                "cost_per_merged_task": _mean([r["cost_per_merged_task"] for r in rows]),
                "wall_minutes_per_task": _mean([r["wall_minutes_per_task"] for r in rows]),
                "role_cost_share": {
                    r: v for r in roles
                    if (v := _mean([row["role_share"].get(r, {}).get("cost") for row in rows])) is not None
                },
                "role_time_share": {
                    r: v for r in roles
                    if (v := _mean([row["role_share"].get(r, {}).get("time") for row in rows])) is not None
                },
                "run_rows": rows,
            }
        )
    return out


# ------------------------------------------------------------- run detail


def _bucket_view(buckets: Any) -> Dict[str, Dict[str, Any]]:
    """Buckets keep the record's own cell shape ({usd, ms, agents, ...}); `minutes` is added for text."""
    if not isinstance(buckets, Mapping):
        return {}
    out = {}
    for k in sorted(buckets):
        b = buckets[k]
        if not isinstance(b, Mapping):
            continue
        cell = dict(b)
        cell["minutes"] = _minutes(b.get("ms"))
        out[k] = cell
    return out


def _rate(tasks: Optional[List[Mapping[str, Any]]], fn) -> Optional[float]:
    """Mean per task; unknown (None) when there are no tasks or any task's value is unknown."""
    if not tasks:
        return None
    vals = []
    for t in tasks:
        v = fn(t)
        if v is None:
            return None
        vals.append(v)
    return sum(vals) / len(vals)


def _count(v: Any) -> Optional[int]:
    if isinstance(v, list):
        return len(v)
    if _num(v):
        return int(v)
    if isinstance(v, bool):
        return int(v)
    return None


def _field_count(name: str):
    return lambda t: _count(t.get(name))


def _int(v: Any) -> int:
    return _count(v) or 0


def _task_span_minutes(record: Mapping[str, Any]) -> Optional[float]:
    """result.timing.minutes as stored by the collector (`taskSpanMinutes`); unknown when absent.

    Never derived from per-wave `phases`, whose longest entry is one wave, not the span;
    spec-create records carry no task span.
    """
    v = record.get("taskSpanMinutes")
    return float(v) if _num(v) else None


_LADDER_ORDER = ("sonnet", "opus", "fable")


def interruptions_view(record: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The record's interruption counts, or None for a record without them (built before the feature)."""
    block = record.get("interruptions") if isinstance(record, Mapping) else None
    if not isinstance(block, Mapping) or not isinstance(block.get("totals"), Mapping):
        return None
    return dict(block)


def interruptions_line(view: Optional[Mapping[str, Any]]) -> str:
    """One line: prompts and wait, guard denials and escalations, refusals, then any non-zero extra kinds."""
    totals = view.get("totals") if isinstance(view, Mapping) else None
    if not isinstance(totals, Mapping):
        return "interruptions: not recorded"

    def n(key: str) -> int:
        v = totals.get(key)
        return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0

    models_raw = view.get("escalationModels") if isinstance(view.get("escalationModels"), Mapping) else {}
    present = [m for m, c in models_raw.items() if isinstance(m, str) and isinstance(c, int) and c > 0]
    models = [m for m in _LADDER_ORDER if m in present] + sorted(m for m in present if m not in _LADDER_ORDER)
    esc = n("guardEscalations")
    esc_text = f"{esc} escalation{'' if esc == 1 else 's'}" + (f" ({', '.join(models)})" if esc and models else "")
    minutes = int(round(n("waitMs") / 60000))
    line = (f"interruptions: {n('prompts')} prompts ({minutes} min waiting) · {n('guardDenials')} guard denials"
            f" → {esc_text} · {n('isolationRefusals')} refusals")
    for key, word in (("postCheckCatches", "post-check catches"), ("autoModeDenials", "auto-mode denials"),
                      ("headlessDenials", "headless denials"), ("userRejects", "rejections")):
        if n(key):
            line += f" · {n(key)} {word}"
    return line


def run_breakdown(record: Mapping[str, Any]) -> Dict[str, Any]:
    tasks = _implement_tasks(record)
    by_task = record.get("byTask") if isinstance(record.get("byTask"), Mapping) else {}

    slowest: List[Dict[str, Any]] = []
    costliest: List[Dict[str, Any]] = []
    if tasks:
        timed = [t for t in tasks if _num(t.get("agentMinutes"))]
        timed.sort(key=lambda t: t["agentMinutes"], reverse=True)
        slowest = [{"task": t.get("task"), "minutes": t["agentMinutes"]} for t in timed[:TOP_N]]
        priced = []
        for t in tasks:
            b = by_task.get(t.get("task"))
            if b is None:
                b = by_task.get(str(t.get("task")))
            usd = b.get("usd") if isinstance(b, Mapping) else None
            if _num(usd):
                priced.append({"task": t.get("task"), "usd": usd})
        priced.sort(key=lambda x: x["usd"], reverse=True)
        costliest = priced[:TOP_N]

    idles = [t["idleBeforeMergeMs"] for t in (tasks or []) if _num(t.get("idleBeforeMergeMs"))]
    idle = {
        "total": sum(idles) if idles else None,
        "median": median(idles) if idles else None,
        "max": max(idles) if idles else None,
    }

    ls = _landings(record)
    if ls is not None:
        sizes = [x["size"] for x in ls if _num(x.get("size"))]
        landings = {
            "count": len(ls),
            "mean_size": (sum(sizes) / len(sizes)) if sizes else None,
            "bisected": sum(_int(x.get("bisected")) for x in ls),
            "red": sum(_int(x.get("red")) for x in ls),
        }
    else:
        landings = {"count": None, "mean_size": None, "bisected": None, "red": None}

    roles = record.get("byRole")
    if isinstance(roles, Mapping):
        cell = roles.get("other") if isinstance(roles.get("other"), Mapping) else {}
        other = {
            "agents": cell.get("agents", 0),
            "minutes": _minutes(cell.get("ms")) if "ms" in cell else 0,
            "usd": cell.get("usd", 0),
        }
    else:
        other = {"agents": None, "minutes": None, "usd": None}
    agents = record.get("agents")
    queue = queue_summary([a for a in agents if isinstance(a, Mapping)]) if isinstance(agents, list) else None
    counts = _task_counts(record)
    cost = _cost(record)
    impl_span = _task_span_minutes(record)
    plan_fallbacks = _plan_fallbacks_view(record)
    overhead = _overhead_view(record, plan_fallbacks["recorded"])
    result = record.get("result")
    degraded = result.get("degraded") if isinstance(result, Mapping) else record.get("degraded")
    return {
        "record": record,
        "interruptions": interruptions_view(record),
        "run": {
            "run_id": record.get("runId"),
            "date": _date(record),
            "start_time": record.get("startTime"),
            "workflow": record.get("workflow"),
            "outcome": record.get("outcome"),
            "wall_minutes": _minutes(record.get("wallMs")),
            "task_span_minutes": impl_span,
            "cost_usd": cost["usd"],
            "cost_source": cost["source"],
            "tasks_total": counts["total"],
            "tasks_merged": counts["merged"],
            "tasks_failed": counts["failed"],
        },
        "by_role": _bucket_view(record.get("byRole")),
        "by_phase": _bucket_view(record.get("byPhase")),
        "by_model": _bucket_view(record.get("byModel")),
        "slowest_tasks": slowest,
        "costliest_tasks": costliest,
        "rates": {
            "retry": _rate(tasks, _field_count("retries")),
            "escalation": _rate(tasks, _field_count("escalations")),
            "review_round": _rate(tasks, _field_count("reviewRounds")),
            "conflict": _rate(tasks, _field_count("resolves")),
            "fix": _rate(tasks, _field_count("fixes")),
        },
        "idle_before_merge": idle,  # ms; render_run converts to minutes (design.md says minutes)
        "landings": landings,
        "other_role": other,
        "queue_wait": queue,  # ms per kind; None when no agent has a queue time
        "wait_split": wait_split_summary(tasks),  # ms; {"review": None, "landing": None} when not recorded
        "plan_fallbacks": plan_fallbacks,
        "overhead": overhead,
        "rulings": _rulings_view(record),
        "degraded": degraded if isinstance(degraded, bool) else None,
        "coverage": dict(COVERAGE),
        "missing": list(record.get("missing") or []),
    }


# --------------------------------------------------------------- renderers


def _fmt(v: Any, spec: str = "") -> str:
    if v is None:
        return UNKNOWN
    if isinstance(v, bool):
        return str(v).lower()
    if isinstance(v, float) and spec:
        return format(v, spec)
    return str(v)


def _usd(v: Any) -> str:
    return UNKNOWN if v is None else f"${v:.2f}"


def _min(v: Any) -> str:
    return UNKNOWN if v is None else f"{v:.1f} min"


def render_list(view: Mapping[str, Any]) -> List[str]:
    lines: List[str] = []
    runs = view.get("runs") or []
    if not runs:
        return ["no runs match; try: ck stats collect --all"]
    lines.append("date        workflow        outcome   wall (run file)  cost            tasks  run")
    for r in runs:
        src = r.get("cost_source")
        cost = _usd(r.get("cost_usd")) + (f" ({src})" if src else "")
        tasks = (
            f"{_fmt(r.get('tasks_merged'))}/{_fmt(r.get('tasks_total'))} merged, "
            f"{_fmt(r.get('tasks_failed'))} failed"
        )
        lines.append(
            f"{_fmt(r.get('date'))}  {_fmt(r.get('workflow'))}  {_fmt(r.get('outcome'))}  "
            f"{_min(r.get('wall_minutes'))}  {cost}  {tasks}  {_fmt(r.get('run_id'))}"
        )
    lines.append(f"wall: {COVERAGE['wall']}")
    tr = view.get("trends") or []
    if tr:
        lines.append("")
        lines.append("trends (mean per run):")
        for t in tr:
            lines.append(
                f"  {t['workflow']} ({t['runs']} runs): cost per merged task {_usd(t.get('cost_per_merged_task'))}, "
                f"wall minutes per task {_fmt(t.get('wall_minutes_per_task'), '.1f')}"
            )
            for label, key in (("cost share", "role_cost_share"), ("time share", "role_time_share")):
                sh = t.get(key) or {}
                if sh:
                    lines.append("    " + label + ": " + ", ".join(f"{r} {v * 100:.0f}%" for r, v in sh.items()))
        lines.append(f"  role time shares: {COVERAGE['role_phase_minutes']}")
        lines.append(f"  wall minutes per task: run wall time over task count; wall is {COVERAGE['wall']}")
    return lines


def _bucket_lines(title: str, buckets: Mapping[str, Mapping[str, Any]]) -> List[str]:
    if not buckets:
        return [f"{title}: {UNKNOWN}"]
    lines = [f"{title}:"]
    for k, b in buckets.items():
        est = " (estimated)" if b.get("estimated") else ""
        lines.append(f"  {k}: {_fmt(b.get('agents'))} agents, {_min(b.get('minutes'))}, {_usd(b.get('usd'))}{est}")
    return lines


def _prompt_size_lines(view: Mapping[str, Any]) -> List[str]:
    """Per model and per role: the share of requests and of cost over bench.LONG_PROMPT_TOKENS.
    Nothing for records from before request counts were kept."""
    by_model = bench.long_prompt_lines(dict(view.get("by_model") or {}))
    if not by_model:
        return []
    roles = [bench.long_prompt_line(f"role {r}", dict(c)) for r, c in sorted((view.get("by_role") or {}).items())
             if isinstance(c, Mapping)]
    return [""] + by_model + [f"  {x}" for x in roles if x]


def _cost_basis(buckets: Mapping[str, Mapping[str, Any]]) -> str:
    """Show the exact model id and the in/out token arithmetic behind each model's cost."""
    parts = []
    for model, b in buckets.items():
        rate = bench.rates(model)
        if rate is None or rate.get("free") is True:
            continue
        input_tokens = b.get("input") or 0
        output_tokens = b.get("output") or 0
        cache_read = b.get("cacheRead") or 0
        cache_write = b.get("cacheCreation") or 0
        input_usd = input_tokens * rate.get("input", 0.0) / 1e6
        output_usd = output_tokens * rate.get("output", 0.0) / 1e6
        cache_read_rate = rate.get("cacheRead")
        cache_usd = (cache_read * (cache_read_rate or 0.0) + cache_write * (rate.get("cacheCreation") or 0.0)) / 1e6
        cache_part = (
            f"{cache_read / 1e6:.1f}M×${cache_read_rate:.3f}/M"
            if cache_read_rate is not None
            else f"{cache_read / 1e6:.1f}M×unknown rate"
        )
        part = (
            f"{model}: in {input_tokens / 1e6:.2f}M×${rate.get('input', 0.0):.2f}/M"
            f" + out {output_tokens / 1e6:.2f}M×${rate.get('output', 0.0):.2f}/M"
            f" = ${input_usd + output_usd:.2f}; cache {cache_part}"
            f" = ${cache_usd:.2f}"
        )
        long_rates = rate.get("long") or {}
        n_long, usd = b.get("longRequests"), b.get("usd")
        if long_rates.get("input") is not None and isinstance(n_long, int) and n_long > 0 and isinstance(usd, (int, float)):
            extra = usd - (input_usd + output_usd + cache_usd)
            out_rate = long_rates.get("output")
            out_text = f"${out_rate:.2f}" if out_rate is not None else "unknown"
            part += (f"; {n_long} requests over {bench.LONG_PROMPT_TOKENS // 1000}K prompt tokens at the long-context"
                     f" rates (in ${long_rates['input']:.2f}/M, out {out_text}/M) add ${extra:.2f}, total ${usd:.2f}")
        parts.append(part)
    return "; ".join(parts)


def _missing_text(m: Any) -> str:
    if isinstance(m, Mapping):
        return f"{m.get('what')} ({m.get('agentId')})" if m.get("agentId") else str(m.get("what"))
    return str(m)


def _fallback_line(view: Mapping[str, Any]) -> str:
    pf = view.get("plan_fallbacks") or {}
    if not pf.get("recorded"):
        return "plan fallbacks: not recorded"
    entries = pf.get("entries") or []
    steps = [str(e.get("planStep")) for e in entries if isinstance(e, Mapping) and e.get("planStep") is not None]
    sources = [str(e.get("source")) for e in entries if isinstance(e, Mapping) and e.get("source") is not None]
    detail = f" (steps {', '.join(steps) if steps else 'none'}; sources {', '.join(sources) if sources else 'none'})"
    return f"plan fallbacks: {pf.get('count')}{detail}"


def _overhead_line(view: Mapping[str, Any]) -> str:
    oh = view.get("overhead") or {}
    if not oh.get("recorded") or oh.get("share") is None:
        return "overhead (plan/review/land share): not recorded"
    pct = f"{oh['share'] * 100:.0f}%"
    if oh.get("warned"):
        thr = oh.get("threshold", OVERHEAD_WARN_THRESHOLD)
        return f"overhead (plan/review/land share): {pct} (warn: above {thr * 100:.0f}% threshold)"
    return f"overhead (plan/review/land share): {pct}"


def _queue_lines(summary: Optional[Mapping[str, Any]]) -> List[str]:
    if not summary:
        return ["queue wait (runtime slot): not recorded"]
    kinds = [k for k in QUEUE_ORDER if k in summary] + sorted(k for k in summary if k not in QUEUE_ORDER)
    lines = ["queue wait (runtime slot):"]
    for k in kinds:
        b = summary[k]
        n = b["count"]
        lines.append(
            f"  {k}: {n} agent{'' if n == 1 else 's'}, median {b['medianMs'] / 1000:.1f} s, "
            f"p90 {b['p90Ms'] / 1000:.1f} s, total {b['totalMs'] / 60000:.2f} min"
        )
    return lines


def _split_text(split: Mapping[str, Any]) -> str:
    parts = []
    for name in ("review", "landing"):
        b = split.get(name)
        if isinstance(b, Mapping):
            parts.append(f"{name} median {b['median'] / 60000:.2f} min, total {b['total'] / 60000:.2f} min")
        else:
            parts.append(f"{name} {UNKNOWN}")
    if all(split.get(n) is None for n in ("review", "landing")):
        return "not recorded"
    return "; ".join(parts)


def render_run(view: Mapping[str, Any]) -> List[str]:
    run = view.get("run") or {}
    src = run.get("cost_source")
    lines = [
        f"run {_fmt(run.get('run_id'))}: {_fmt(run.get('workflow'))}, outcome {_fmt(run.get('outcome'))}, "
        f"started {_fmt(run.get('date'))}",
        f"wall: {_min(run.get('wall_minutes'))}  [{COVERAGE['wall']}]",
        f"task span: {_min(run.get('task_span_minutes'))}  [{COVERAGE['task_span']}]",
        f"cost: {_usd(run.get('cost_usd'))}" + (f" ({src})" if src else f" ({UNKNOWN} source)"),
    ]
    basis = _cost_basis(view.get("by_model") or {})
    if basis:
        lines.append(f"cost basis: {basis}")
    lines += [
        f"tasks: {_fmt(run.get('tasks_merged'))} merged, {_fmt(run.get('tasks_failed'))} failed, "
        f"{_fmt(run.get('tasks_total'))} total",
        interruptions_line(view.get("interruptions")),
        "",
    ]
    for title, key in (("by role", "by_role"), ("by phase", "by_phase"), ("by model", "by_model")):
        lines += _bucket_lines(title, view.get(key) or {})
    lines.append(f"  minutes: {COVERAGE['role_phase_minutes']}")
    lines += _prompt_size_lines(view)
    lines.append("")
    sl = view.get("slowest_tasks") or []
    lines.append("slowest tasks:" if sl else f"slowest tasks: {UNKNOWN}")
    lines += [f"  {t['task']}: {_min(t['minutes'])}" for t in sl]
    if sl:
        lines.append(f"  minutes: {COVERAGE['task_minutes']}")
    co = view.get("costliest_tasks") or []
    lines.append("costliest tasks:" if co else f"costliest tasks: {UNKNOWN}")
    lines += [f"  {t['task']}: {_usd(t['usd'])}" for t in co]
    rates = view.get("rates") or {}
    lines.append(
        "rates per task: "
        + ", ".join(f"{k.replace('_', ' ')} {_fmt(rates.get(k), '.2f')}" for k in ("retry", "escalation", "review_round", "conflict", "fix"))
    )
    idle = {k: _minutes(v) for k, v in (view.get("idle_before_merge") or {}).items()}
    lines.append(
        f"idle before merge: total {_min(idle.get('total'))}, median {_min(idle.get('median'))}, "
        f"max {_min(idle.get('max'))}  [{COVERAGE['idle_before_merge']}]"
    )
    lines.append(f"wait before merge split: {_split_text(view.get('wait_split') or {})}  [{COVERAGE['wait_split']}]")
    ld = view.get("landings") or {}
    lines.append(
        f"landings: {_fmt(ld.get('count'))}, mean size {_fmt(ld.get('mean_size'), '.1f')}, "
        f"bisected {_fmt(ld.get('bisected'))}, red {_fmt(ld.get('red'))}"
    )
    lines += _queue_lines(view.get("queue_wait"))
    o = view.get("other_role") or {}
    lines.append(f"other: {_fmt(o.get('agents'))} agents, {_min(o.get('minutes'))}, {_usd(o.get('usd'))}")
    lines.append(_fallback_line(view))
    lines.append(_overhead_line(view))
    if view.get("degraded") is True:
        lines.append("degraded: true (planning fallback; run continued from a deterministic ready list)")
    miss = view.get("missing") or []
    if miss:
        lines.append("missing: " + ", ".join(_missing_text(m) for m in miss))
        lines.append(f"figures for the missing items are {UNKNOWN} (shown as {UNKNOWN} or estimated, never zero)")
    return lines


# ------------------------------------------------------------ JSON builders


def list_json(view: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "runs": [
            {
                "runId": r.get("run_id"),
                "startTime": r.get("start_time"),
                "workflow": r.get("workflow"),
                "outcome": r.get("outcome"),
                "wallMs": r.get("wall_ms"),
                "cost": {"usd": r.get("cost_usd"), "source": r.get("cost_source")},
                "tasks": {"total": r.get("tasks_total"), "merged": r.get("tasks_merged"), "failed": r.get("tasks_failed")},
            }
            for r in view.get("runs") or []
        ],
        "trends": trends_json(view.get("trends") or []),
        "unreadable": view.get("unreadable", 0),
    }


def trends_json(items: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    return {
        t["workflow"]: {
            "runs": [
                {
                    "runId": r["run_id"],
                    "costPerMergedTask": r["cost_per_merged_task"],
                    "wallMinutesPerTask": r["wall_minutes_per_task"],
                    "roleShare": r["role_share"],
                }
                for r in t.get("run_rows") or []
            ]
        }
        for t in items
    }


def run_json(view: Mapping[str, Any]) -> Dict[str, Any]:
    """The local record (as stored) plus the breakdown keys."""
    record = view.get("record") if isinstance(view.get("record"), Mapping) else {}
    o = view.get("other_role") or {}
    ld = view.get("landings") or {}
    rates = view.get("rates") or {}
    out: Dict[str, Any] = dict(record)
    out["interruptions"] = view.get("interruptions")
    # the queue and split fields live in the record file and in queueWait / waitSplit; the existing
    # `agents` and `tasks` values keep their pre-change shape here
    if isinstance(record.get("agents"), list):
        out["agents"] = [{k: v for k, v in a.items() if k not in ROW_WAIT_KEYS} if isinstance(a, Mapping) else a
                         for a in record["agents"]]
    if isinstance(record.get("tasks"), list):
        out["tasks"] = [{k: v for k, v in t.items() if k not in TASK_WAIT_KEYS} if isinstance(t, Mapping) else t
                        for t in record["tasks"]]
    queue = view.get("queue_wait")
    split = view.get("wait_split") or {}

    def _pair(b: Any) -> Optional[Dict[str, Any]]:
        return {"medianMs": int(round(b["median"])), "totalMs": b["total"]} if isinstance(b, Mapping) else None

    out.update(
        {
            "queueWait": {"recorded": bool(queue), "byKind": dict(queue or {})},
            "waitSplit": {
                "recorded": split.get("review") is not None or split.get("landing") is not None,
                "review": _pair(split.get("review")),
                "landing": _pair(split.get("landing")),
            },
            "planFallbacks": dict(view.get("plan_fallbacks") or {"recorded": False, "count": None, "entries": None}),
            "rulings": dict(view.get("rulings") or {"byTrigger": {}, "byOutcome": {}, "byTier": {}}),
            "overhead": dict(view.get("overhead") or {"recorded": False, "share": None,
                                                      "threshold": OVERHEAD_WARN_THRESHOLD, "warned": False}),
            "degraded": view.get("degraded"),
        }
    )
    out.update(
        {
            "byRole": {k: {kk: vv for kk, vv in v.items() if kk != "minutes"} for k, v in (view.get("by_role") or {}).items()},
            "byPhase": {k: {kk: vv for kk, vv in v.items() if kk != "minutes"} for k, v in (view.get("by_phase") or {}).items()},
            "byModel": {k: {kk: vv for kk, vv in v.items() if kk != "minutes"} for k, v in (view.get("by_model") or {}).items()},
            "slowestTasks": view.get("slowest_tasks") or [],
            "costliestTasks": view.get("costliest_tasks") or [],
            "rates": {
                "retry": rates.get("retry"),
                "escalation": rates.get("escalation"),
                "reviewRound": rates.get("review_round"),
                "conflict": rates.get("conflict"),
                "fix": rates.get("fix"),
            },
            "idleBeforeMergeMs": dict(view.get("idle_before_merge") or {}),
            "landingSummary": {
                "count": ld.get("count"),
                "meanSize": ld.get("mean_size"),
                "bisected": ld.get("bisected"),
                "red": ld.get("red"),
            },
            "other": {"agents": o.get("agents"), "minutes": o.get("minutes"), "usd": o.get("usd")},
            "coverage": view.get("coverage") or dict(COVERAGE),
        }
    )
    return out
