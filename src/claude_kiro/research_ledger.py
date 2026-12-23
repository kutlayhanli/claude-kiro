"""Research hook ledger core: activation, ticket binding, attribution, caps and write scope.

Stdlib only, so the hook path imports fast. Pure seams (no I/O) come first, then the marker, ticket and ledger I/O.
See specs/research-track/design.md "Hook ledger" and "Active-run marker".
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import (Any, Callable, Dict, FrozenSet, List, Mapping, Optional, Sequence, Tuple, TypedDict)
from urllib.parse import urlsplit, urlunsplit

LEDGER_SCHEMA = "ck-research-ledger/1"
ACTIVE_SCHEMA = "ck-research-active/1"
MARKER_TTL_S = 86400

LedgerEvent = TypedDict("LedgerEvent", {
    "schema": str, "seq": int, "event": str, "agentId": Optional[str], "sessionId": Optional[str],
    "task": Optional[str], "role": Optional[str], "tool": Optional[str], "url": Optional[str],
    "query": Optional[str], "finalUrl": Optional[str], "code": Optional[int], "ok": Optional[bool],
    "toolUseId": Optional[str], "reason": Optional[str], "ticket": Optional[str], "at": Optional[str],
    "cited": List[str],
}, total=False)


@dataclass(frozen=True)
class ActiveRun:
    spec: str
    run: str
    spec_dir: str
    ledger: str
    started_epoch_s: float
    caps: Dict[str, int]
    run_call_cap: int
    root: str
    tickets: Dict[str, Dict[str, str]]

    def to_json(self) -> Dict[str, Any]:
        return {"schema": ACTIVE_SCHEMA, "spec": self.spec, "run": self.run, "spec_dir": self.spec_dir,
                "ledger": self.ledger, "started_epoch_s": self.started_epoch_s, "caps": dict(self.caps),
                "run_call_cap": self.run_call_cap, "root": self.root,
                "tickets": {t: dict(r) for t, r in self.tickets.items()}}

    @staticmethod
    def from_json(data: Mapping[str, Any]) -> "ActiveRun":
        return ActiveRun(
            spec=str(data["spec"]), run=str(data["run"]), spec_dir=str(data["spec_dir"]),
            ledger=str(data["ledger"]), started_epoch_s=float(data["started_epoch_s"]),
            caps={str(k): int(v) for k, v in data["caps"].items()}, run_call_cap=int(data["run_call_cap"]),
            root=str(data["root"]),
            tickets={str(t): {str(r): str(p) for r, p in rs.items()} for t, rs in data["tickets"].items()})


@dataclass(frozen=True)
class Binding:
    run: str
    task: str
    role: str


@dataclass(frozen=True)
class Attribution:
    task: Optional[str]
    role: Optional[str]
    reason: str


@dataclass(frozen=True)
class CallAttempt:
    tool: str
    url: Optional[str]
    query: Optional[str]


@dataclass(frozen=True)
class CallCounts:
    by_task: Dict[str, int]
    total: int


@dataclass(frozen=True)
class RunCaps:
    by_task: Dict[str, int]
    run_call_cap: int


@dataclass(frozen=True)
class CallDecision:
    allow: bool
    reason: str


@dataclass(frozen=True)
class WriteDecision:
    allow: bool
    reason: str


# ---------------------------------------------------------------- pure seams

_DEFAULT_PORTS = {"http": 80, "https": 443}


def normalize_url(url: str) -> str:
    """Lowercase scheme and host, drop the fragment and the default port, no trailing "/" on an empty path."""
    try:
        parts = urlsplit(url.strip())
        scheme = parts.scheme.lower()
        host = (parts.hostname or "").lower()
        if ":" in host:
            host = f"[{host}]"
        try:
            port = parts.port
        except ValueError:
            return url.strip()
        netloc = host
        if parts.username is not None:
            auth = parts.username + (f":{parts.password}" if parts.password is not None else "")
            netloc = f"{auth}@{netloc}"
        if port is not None and port != _DEFAULT_PORTS.get(scheme):
            netloc = f"{netloc}:{port}"
        path = parts.path
        if path == "/" and not parts.query:
            path = ""
        elif path == "/" and parts.query:
            path = "/"
        return urlunsplit((scheme, netloc, path, parts.query, ""))
    except Exception:
        return str(url)


def is_success(code: object) -> bool:
    return isinstance(code, int) and not isinstance(code, bool) and 200 <= code <= 299


def attribute_agent(events: Sequence[Mapping[str, Any]], agent_id: Optional[str]) -> Attribution:
    if not agent_id:
        return Attribution(None, None, "no agent id")
    binds = [e for e in events if e.get("event") == "bind" and e.get("agentId") == agent_id and e.get("task")]
    if not binds:
        return Attribution(None, None, "no ticket read")
    tasks = {e["task"] for e in binds}
    if len(tasks) > 1:
        return Attribution(None, None, "bound to more than one task")
    return Attribution(binds[-1]["task"], binds[-1].get("role"), "bound")


def _real(path: str) -> str:
    return os.path.realpath(path)


def decide_bind(marker: ActiveRun, ticket_path: str) -> Optional[Binding]:
    target = _real(ticket_path)
    for task, roles in marker.tickets.items():
        for role, path in roles.items():
            if _real(path) == target:
                return Binding(run=marker.run, task=task, role=role)
    return None


def decide_call(call: CallAttempt, attribution: Attribution, counts: CallCounts, caps: RunCaps,
                cited_urls: FrozenSet[str]) -> CallDecision:
    task = attribution.task
    if task is not None:
        cap = caps.by_task.get(task)
        if cap is None:
            return CallDecision(False, f"research task {task} has no cap")
        if counts.by_task.get(task, 0) >= cap:
            return CallDecision(False, f"research task {task} reached its cap of {cap} calls")
    if counts.total >= caps.run_call_cap:
        return CallDecision(False, f"research run reached its call cap of {caps.run_call_cap}")
    if task is not None and attribution.role == "verifier":
        if call.tool == "WebSearch":
            return CallDecision(False, f"research task {task} verifier may not use WebSearch")
        if call.tool == "WebFetch":
            allowed = {normalize_url(u) for u in cited_urls}
            if call.url is None or normalize_url(call.url) not in allowed:
                return CallDecision(False, f"research task {task} verifier may fetch only URLs cited in its Sources")
    return CallDecision(True, "allowed")


def proven_urls(events: Sequence[Mapping[str, Any]], task: str, role: Optional[str] = None) -> FrozenSet[str]:
    out = set()
    for i, ev in enumerate(events):
        if ev.get("event") != "result" or not is_success(ev.get("code")) or ev.get("task") != task:
            continue
        agent, url, tuid = ev.get("agentId"), ev.get("url"), ev.get("toolUseId")
        if not agent or not url:
            continue
        before = events[:i]
        binds = [(j, b) for j, b in enumerate(before)
                 if b.get("event") == "bind" and b.get("agentId") == agent]
        if not binds or any(b.get("task") != task for _, b in binds):
            continue
        if role is not None:
            roles = {b.get("role") for _, b in events_all_binds(events, agent)}
            if roles != {role}:
                continue
        first_bind = binds[0][0]
        nurl = normalize_url(url)
        if any(c.get("event") == "call" and c.get("toolUseId") == tuid and c.get("agentId") == agent
               and c.get("task") == task and c.get("url") and normalize_url(c["url"]) == nurl
               for c in before[first_bind + 1:]):
            out.add(nurl)
    return frozenset(out)


def events_all_binds(events: Sequence[Mapping[str, Any]], agent: str) -> List[Tuple[int, Mapping[str, Any]]]:
    return [(j, b) for j, b in enumerate(events) if b.get("event") == "bind" and b.get("agentId") == agent]


def _under(path: str, base: str) -> bool:
    base = base.rstrip(os.sep)
    return path == base or path.startswith(base + os.sep)


RESEARCH_AGENT_TYPES = ("spec:researcher", "ck-researcher", "spec:verifier", "ck-verifier")


def decide_write(attribution: Attribution, target: str, run: ActiveRun, agent_type: Optional[str] = None) -> WriteDecision:
    path = _real(target)
    if attribution.reason == "bound to more than one task" or (
        attribution.task is None and agent_type in RESEARCH_AGENT_TYPES
    ):
        return WriteDecision(False, "research agent not bound to one task may not write")
    protected = [_real(os.path.dirname(run.ledger)), _real(os.path.join(run.root, ".ck", "research"))]
    if any(_under(path, p) for p in protected):
        return WriteDecision(False, "the research hook ledger is written by the hook only")
    task = attribution.task
    if task is not None and attribution.role in ("researcher", "verifier"):
        own = _real(os.path.join(run.spec_dir, "research", f"{task}.md"))
        if path != own:
            return WriteDecision(False, f"research task {task} {attribution.role} may touch only research/{task}.md")
    return WriteDecision(True, "allowed")


def marker_is_live(marker: ActiveRun, now_epoch_s: float) -> bool:
    return (now_epoch_s - marker.started_epoch_s) <= MARKER_TTL_S


def counts_from_events(events: Sequence[Mapping[str, Any]]) -> CallCounts:
    by_task: Dict[str, int] = {}
    total = 0
    for e in events:
        if e.get("event") != "call":
            continue
        total += 1
        if e.get("task"):
            by_task[e["task"]] = by_task.get(e["task"], 0) + 1
    return CallCounts(by_task=by_task, total=total)


# ---------------------------------------------------------------- I/O helpers

def checkout_root(path: str) -> str:
    p = os.path.abspath(path)
    cur = p
    while True:
        if os.path.exists(os.path.join(cur, ".git")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return p
        cur = parent


def marker_path(root: str, spec: str) -> str:
    return os.path.join(root, ".ck", "research", "active", f"{spec}.json")


def read_marker(path: str) -> Optional[ActiveRun]:
    try:
        with open(path, encoding="utf-8") as fh:
            return ActiveRun.from_json(json.load(fh))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


_marker_path = marker_path
_read_marker = read_marker


def live_marker(root: str, spec: str, now_epoch_s: Optional[float] = None) -> Optional[ActiveRun]:
    """The live run marker of SPEC under ROOT, or None when there is none or it has expired."""
    m = read_marker(marker_path(root, spec))
    now = time.time() if now_epoch_s is None else now_epoch_s
    return m if m is not None and marker_is_live(m, now) else None


def live_markers(root: str, now_epoch_s: Optional[float] = None) -> List[ActiveRun]:
    now = time.time() if now_epoch_s is None else now_epoch_s
    d = os.path.join(root, ".ck", "research", "active")
    try:
        names = sorted(n for n in os.listdir(d) if n.endswith(".json"))
    except OSError:
        return []
    out = []
    for n in names:
        m = _read_marker(os.path.join(d, n))
        if m is not None and marker_is_live(m, now):
            out.append(m)
    return out


def _field(task: Any, name: str, default: Any = None) -> Any:
    if isinstance(task, Mapping):
        return task.get(name, default)
    return getattr(task, name, default)


def _task_id(task: Any) -> str:
    tid = str(_field(task, "id", None) or _field(task, "task", ""))
    return tid if tid.startswith("R") else f"R{tid}"


def activate(root: str, spec: str, run: str, spec_dir: str, tasks: Sequence[Any], run_call_cap: int) -> ActiveRun:
    root = os.path.abspath(root)
    spec_dir = os.path.abspath(spec_dir)
    active_dir = os.path.join(root, ".ck", "research", "active")
    os.makedirs(active_dir, exist_ok=True)
    mpath = _marker_path(root, spec)
    with open(os.path.join(active_dir, f"{spec}.lock"), "a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        existing = _read_marker(mpath)
        if existing is not None and marker_is_live(existing, time.time()):
            raise RuntimeError(f"a research run is already active for spec {spec} (run {existing.run})")
        tdir = os.path.join(root, ".ck", "research", spec, run, "tickets")
        os.makedirs(tdir, exist_ok=True)
        caps: Dict[str, int] = {}
        tickets: Dict[str, Dict[str, str]] = {}
        for t in tasks:
            tid = _task_id(t)
            cap = int(_field(t, "cap", _field(t, "call_cap", 0)) or 0)
            caps[tid] = cap
            question = _field(t, "question", _field(t, "title", "")) or ""
            informs = _field(t, "informs", ()) or ()
            if not isinstance(informs, str):
                informs = ", ".join(str(i) for i in informs)
            tickets[tid] = {}
            for role in ("researcher", "verifier"):
                body = (f"# Research ticket\n\nRun: {run}\nTask: {tid}\nRole: {role}\nCap: {cap}\n"
                        f"Question: {question}\nInforms: {informs}\n")
                if role == "researcher":
                    body += (f"Verifier reserve: {-(-cap // 3)}\n"
                             "\nRule: leave a verifier reserve: stop searching and fetching while at least one call "
                             "per source you intend to cite, and never less than a third of the cap, remains. "
                             "If a call is still denied for the cap, set capReached, mark what is left unverified "
                             "and return the finding.\n")
                if role == "verifier":
                    body += ("\nRule: fetch only URLs listed in the finding's Sources; "
                             "WebSearch is not available.\n")
                p = os.path.join(tdir, f"{tid}.{role}.md")
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write(body)
                tickets[tid][role] = p
        ldir = os.path.join(spec_dir, "research", "ledger")
        os.makedirs(ldir, exist_ok=True)
        ledger = os.path.join(ldir, f"{run}.jsonl")
        open(ledger, "a", encoding="utf-8").close()
        marker = ActiveRun(spec=spec, run=run, spec_dir=spec_dir, ledger=ledger, started_epoch_s=time.time(),
                           caps=caps, run_call_cap=int(run_call_cap), root=root, tickets=tickets)
        tmp = mpath + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(marker.to_json(), fh, sort_keys=True)
        os.replace(tmp, mpath)
    return marker


def deactivate(root: str, spec: str, run: str) -> bool:
    mpath = _marker_path(os.path.abspath(root), spec)
    m = _read_marker(mpath)
    if m is None or m.run != run:
        return False
    try:
        os.remove(mpath)
    except OSError:
        return False
    return True


def read_ledger(path: str) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().split("\n")
    except FileNotFoundError:
        return [], None
    except (OSError, UnicodeDecodeError) as exc:
        return [], f"{path}: unreadable: {exc}"
    events: List[Dict[str, Any]] = []
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            ev = json.loads(line)
        except ValueError as exc:
            return events, f"{path}: line {n}: malformed JSON: {exc}"
        if not isinstance(ev, dict):
            return events, f"{path}: line {n}: not an object"
        expected = len(events) + 1
        if ev.get("seq") != expected or isinstance(ev.get("seq"), bool):
            return events, f"{path}: line {n}: seq {ev.get('seq')!r}, expected {expected}"
        events.append(ev)
    return events, None


def locked_append(path: str, build_event: Callable[[List[Dict[str, Any]]], Optional[Dict[str, Any]]]
                  ) -> Optional[Dict[str, Any]]:
    """Under an exclusive flock: read the ledger, let build_event(events) return the event (or None to write
    nothing), set its schema and seq (last seq + 1, 1 when empty) and append it as one line."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "a+", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        events, err = read_ledger(path)
        if err:
            raise ValueError(err)
        ev = build_event(events)
        if ev is None:
            return None
        ev = dict(ev)
        ev["schema"] = LEDGER_SCHEMA
        ev["seq"] = len(events) + 1
        fh.seek(0, os.SEEK_END)
        if fh.tell() > 0:
            fh.seek(fh.tell() - 1)
            if fh.read(1) != "\n":
                fh.seek(0, os.SEEK_END)
                fh.write("\n")
        fh.seek(0, os.SEEK_END)
        fh.write(json.dumps(ev, sort_keys=True) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
        return ev


_SOURCES_RE = re.compile(r"```json\s+ck-research-sources/1\s*\n(.*?)```", re.S)


def cited_urls_for(spec_dir: str, task: str) -> Tuple[str, ...]:
    try:
        with open(os.path.join(spec_dir, "research", f"{task}.md"), encoding="utf-8") as fh:
            text = fh.read()
        m = _SOURCES_RE.search(text)
        if not m:
            return ()
        data = json.loads(m.group(1))
        return tuple(normalize_url(s["url"]) for s in data if isinstance(s, dict) and s.get("url"))
    except (OSError, ValueError, TypeError, KeyError):
        return ()


def bind_snapshot(events: Sequence[Mapping[str, Any]], agent_id: Optional[str], task: str) -> Tuple[str, ...]:
    """The cited URLs recorded on this agent's first verifier bind to the task (empty when there is none)."""
    for ev in events:
        if (ev.get("event") == "bind" and ev.get("agentId") == agent_id and ev.get("task") == task
                and ev.get("role") == "verifier"):
            cited = ev.get("cited")
            return tuple(str(u) for u in cited) if isinstance(cited, list) else ()
    return ()
