"""Shared harness for the research-track tests: the one module that spells the research file formats.

Test-owned code. Every wrapper calls the real `ck` entry point (`python -m claude_kiro.cli` as a subprocess, or
`claude_kiro.cli.runner.execute_hook` in process); nothing in the project is mocked. This module imports nothing from
`claude_kiro` at module level, so it collects before the feature exists, and a helper that needs the feature (begin_run,
hook, gate, plan) fails with ck's own unknown-option / unknown-hook error.

Formats written here (design.md): `research-tasks.md`, `research/R<n>.md` (three fenced JSON blocks), the hook ledger
`research/ledger/<run key>.jsonl`, RESEARCH.md, plus the PLAN.md `## Research` section.

Names that differ from the test plan's Harness Contract follow the design: run activation is
`ck progress begin <spec> --kind research --json`; attribution is ticket binding (a PreToolUse `Read` of a ticket).

Hook events: `hook(project, "PreToolUse", ...)` sends the ticket binds, then the PreToolUse payload and, for a WebFetch
with `response=True` that was not blocked, the PostToolUse of the same `tool_use_id` (Claude Code sends both and
the proof needs the pair). `hook(project, "PostToolUse", ...)` sends only the PostToolUse.

Script mode (for the Node tests): `python tests/research_helpers.py <project|finding|answer|hook|corrupt|transcript|
research-doc> --json-args '<json>'` prints one JSON object. Commands other than `project` take `root` and `spec`.
"""

from __future__ import annotations

import argparse
import hashlib
import http
import json
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import stats_helpers

LEDGER_SCHEMA = "ck-research-ledger/1"
DEFAULT_SESSION = "session-0001"
CORRUPT_KINDS = ("truncate", "bad-json", "wrong-type", "empty", "binary", "unreadable")


# --------------------------------------------------------------------------- data


@dataclass
class RTask:
    id: str
    question: str = "What does the vendor support?"
    informs: Tuple[str, ...] = ("D1",)
    deps: Tuple[str, ...] = ()
    depth: str = "standard"
    cap: Optional[int] = None  # None omits `**Cap:**`, so the default for the depth applies
    status: str = "Not Started"


@dataclass
class Claim:
    id: str
    text: str
    sources: Tuple[str, ...] = ("S1",)
    unverified: bool = False


@dataclass
class Source:
    id: str
    url: str
    quote: str
    fetch: str = "fetched"


@dataclass
class Verdict:
    claim: str
    source: Optional[str]
    url: Optional[str]
    verdict: str = "supported"
    note: str = "quote present in fetched page"


@dataclass
class RunInfo:
    run: str
    ledger: Path
    tickets: Dict[str, Dict[str, str]]
    marker: Path


@dataclass
class HookResult:
    """One hook call. `data` is the parsed JSON output (None when the hook printed nothing)."""

    exit_code: int
    stdout: str
    stderr: str
    data: Optional[dict]
    payload: dict
    post: Optional["HookResult"] = None
    binds: List["HookResult"] = field(default_factory=list)

    @property
    def output(self) -> str:
        return self.stdout + self.stderr


Result = HookResult


class CkFailed(AssertionError):
    """A `ck` call the harness needed answered with a failure; the message is ck's own output."""


@dataclass
class ResearchProject:
    root: Path
    spec: str
    env: Dict[str, str]
    tasks: Dict[str, RTask] = field(default_factory=dict)
    run_info: Optional[RunInfo] = None
    _seq: int = 0

    @property
    def spec_dir(self) -> Path:
        return self.root / "specs" / self.spec

    @property
    def plan_path(self) -> Path:
        return self.spec_dir / "PLAN.md"

    @property
    def tasks_path(self) -> Path:
        return self.spec_dir / "research-tasks.md"

    @property
    def research_dir(self) -> Path:
        return self.spec_dir / "research"

    def ck(self, *args: str, stdin: Optional[str] = None) -> stats_helpers.Result:
        """`python -m claude_kiro.cli <args>` with the repo as cwd and an isolated store."""
        return stats_helpers.ck_sub(*args, env=self.env, cwd=self.root, input=stdin)

    def next_tool_use_id(self) -> str:
        self._seq += 1
        return f"toolu-{self._seq:04d}"

    @property
    def current_run(self) -> Optional[RunInfo]:
        """The run begun through this object, else whatever the active marker on disk says."""
        if self.run_info is None:
            self.run_info = _run_from_marker(self)
        return self.run_info

    @classmethod
    def open(cls, root: Any, spec: str, tasks: Optional[Sequence[RTask]] = None) -> "ResearchProject":
        """Re-attach to a project made by `research_project` (script mode)."""
        root = Path(root)
        proj = cls(root, spec, _env(root.parent / "_env"))
        found = list(tasks) if tasks is not None else _read_rtasks(proj.tasks_path)
        proj.tasks = {t.id: t for t in found}
        return proj


# --------------------------------------------------------------------------- the project factory


def _env(base: Path) -> Dict[str, str]:
    """The isolated store of `stats_helpers.fresh_env`, kept under the test's own directory."""
    dirs = {name: base / name for name in ("claude-home", "xdg-data", "ck-config", "home")}
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    gitconfig = base / "gitconfig"
    if not gitconfig.exists():
        gitconfig.write_text("[user]\n\tname = Test User\n\temail = test@example.com\n")
    return {
        "CLAUDE_CONFIG_DIR": str(dirs["claude-home"]), "XDG_DATA_HOME": str(dirs["xdg-data"]),
        "CK_CONFIG_HOME": str(dirs["ck-config"]), "GIT_CONFIG_GLOBAL": str(gitconfig), "GIT_CONFIG_NOSYSTEM": "1",
        "HOME": str(dirs["home"]),
    }


def _num(task_id: str) -> int:
    m = re.search(r"([0-9]+)$", task_id)
    return int(m.group(1)) if m else 0


def render_plan(spec: str, *, tasks: Sequence[RTask], plan_decisions: Sequence[str], research_questions: Sequence[str],
                research_section: bool, status: str, spend_cap: float) -> str:
    out = [f"# Plan: {spec}", "", f"**Status:** {status}", "**Updated:** 2026-12-19", "", "## Principles", "",
           "- Every claim cites a source that was actually fetched", "", "## Decisions", ""]
    for d in plan_decisions:
        out += [f"### {d}: decision {d}", "**Decision:** choose", "**Why:** because", ""]
    if research_section:
        by_q = {f"Q{_num(t.id)}": t for t in tasks}
        out += ["## Research", "", f"**Spend cap:** ${spend_cap:g}", ""]
        for q in research_questions:
            t = by_q.get(q)
            informs = t.informs if t else tuple(plan_decisions[:1])
            out += [f"### {q}: question {q}"]
            if informs:
                out.append("**Informs:** " + ", ".join(informs))
            if t:
                out.append(f"**Depth:** {t.depth}")
                if t.cap is not None:
                    out.append(f"**Cap:** {t.cap}")
            out += [f"**Scope:** scope of {q}", f"**Question:** {t.question if t else 'What does the vendor support?'}"]
            deps = [f"Q{_num(d)}" for d in (t.deps if t else ())]
            out += ["**Dependencies:** " + (", ".join(deps) if deps else "none"), ""]
    return "\n".join(out)


def render_research_tasks(spec: str, tasks: Sequence[RTask], *, spend_cap: float = 5.0, run_call_cap: Optional[int] = None) -> str:
    out = [f"# Research Tasks: {spec}", "", f"**Plan:** specs/{spec}/PLAN.md", f"**Spend cap:** ${spend_cap:g}"]
    if run_call_cap is not None:
        out.append(f"**Run call cap:** {run_call_cap}")
    out.append("")
    for t in tasks:
        out += [f"### {t.id}: {t.question}", f"**Status:** {t.status}", "**Informs:** " + ", ".join(t.informs),
                "**Dependencies:** " + (", ".join(t.deps) if t.deps else "none"), f"**Depth:** {t.depth}"]
        if t.cap is not None:
            out.append(f"**Cap:** {t.cap}")
        out += [f"**Scope:** scope of {t.id}", f"**Question:** {t.question}", ""]
    return "\n".join(out)


def _read_rtasks(path: Path) -> List[RTask]:
    if not path.is_file():
        return []
    text = path.read_text()
    found: List[RTask] = []
    for block in re.split(r"(?m)^### ", text)[1:]:
        m = re.match(r"(R[0-9]+): (.*)", block)
        if not m:
            continue

        def field_of(name: str) -> str:
            f = re.search(rf"(?m)^\*\*{name}:\*\* (.*)$", block)
            return f.group(1).strip() if f else ""

        deps = tuple(re.findall(r"R[0-9]+", field_of("Dependencies")))
        cap = field_of("Cap")
        found.append(RTask(m.group(1), m.group(2), tuple(re.findall(r"D[0-9]+", field_of("Informs"))), deps,
                           field_of("Depth") or "standard", int(cap) if cap.isdigit() else None, field_of("Status") or "Not Started"))
    return found


def research_project(tmp_path: Any, *, spec: str = "demo", tasks: Optional[Sequence[RTask]] = None,
                     plan_decisions: Sequence[str] = ("D1", "D2", "D3"), research_questions: Sequence[str] = ("Q1",),
                     research_section: bool = True, status: str = "Research planned", spend_cap: float = 5.0,
                     run_call_cap: Optional[int] = None, ck_json: Optional[Mapping[str, Any]] = None,
                     tasks_md: Optional[str] = None) -> ResearchProject:
    """A committed git repo on `main` holding a research spec (PLAN.md, research-tasks.md, optional tasks.md, ck.json)."""
    tmp = Path(tmp_path)
    root = tmp / "project"
    root.mkdir(parents=True)
    tasks = list(tasks) if tasks is not None else [RTask("R1")]
    proj = ResearchProject(root, spec, _env(tmp / "_env"), {t.id: t for t in tasks})
    stats_helpers.git(root, "init", "-q", "-b", "main")
    (root / ".gitignore").write_text(".ck/\n")
    proj.spec_dir.mkdir(parents=True)
    proj.plan_path.write_text(render_plan(spec, tasks=tasks, plan_decisions=plan_decisions, research_questions=research_questions,
                                          research_section=research_section, status=status, spend_cap=spend_cap))
    if tasks:
        proj.tasks_path.write_text(render_research_tasks(spec, tasks, spend_cap=spend_cap, run_call_cap=run_call_cap))
    if tasks_md is not None:
        (proj.spec_dir / "tasks.md").write_text(tasks_md)
    if ck_json is not None:
        (root / "specs" / "ck.json").write_text(json.dumps(ck_json, indent=2) + "\n")
    stats_helpers.git(root, "add", "-A")
    stats_helpers.git(root, "commit", "-qm", "research spec")
    return proj


# --------------------------------------------------------------------------- finding, ledger, research doc files


def _block(info: str, rows: Sequence[Any]) -> str:
    return f"```json {info}\n{json.dumps([asdict(r) if hasattr(r, '__dataclass_fields__') else r for r in rows], indent=2)}\n```"


def write_finding(project: ResearchProject, task: str, *, informs: Optional[Sequence[str]] = None, claims: Sequence[Claim] = (),
                  sources: Sequence[Source] = (), verdicts: Optional[Sequence[Verdict]] = (), text: Optional[str] = None) -> Path:
    """`specs/<spec>/research/R<n>.md` with the claims, sources and verdicts blocks (`verdicts=None` omits Verification)."""
    t = project.tasks.get(task)
    title = t.question if t else task
    if informs is None:
        informs = t.informs if t else ("D1",)
    if text is None:
        text = " ".join(f"{c.text} [{c.id}]" + (" (unverified)" if c.unverified else "") + "." for c in claims) or "No findings."
    parts = [f"# {task}: {title}", "", "**Informs:** " + ", ".join(informs), f"**Task:** {task}", "", "## Finding", text, "",
             "## Claims", _block("ck-research-claims/1", claims), "", "## Sources", _block("ck-research-sources/1", sources), ""]
    if verdicts is not None:
        parts += ["## Verification", _block("ck-research-verdicts/1", verdicts), ""]
    path = project.research_dir / f"{task}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(parts))
    return path


def ledger_path(project: ResearchProject, run: Any) -> Path:
    key = run.run if isinstance(run, RunInfo) else str(run)
    return project.research_dir / "ledger" / f"{key}.jsonl"


def write_ledger(project: ResearchProject, run: Any, events: Sequence[Any]) -> Path:
    """Write hook-ledger lines directly. A dict gets the schema and a 1-based `seq` (unless it sets them); a str is a raw line."""
    path = ledger_path(project, run)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for i, ev in enumerate(events, start=1):
        if isinstance(ev, str):
            lines.append(ev)
        else:
            lines.append(json.dumps({"schema": LEDGER_SCHEMA, "seq": i, **ev}))
    path.write_text("\n".join(lines) + ("\n" if lines else ""))
    return path


def write_research_doc(project: ResearchProject, *, findings: Mapping[str, Sequence[Claim]], theme: str = "Findings",
                       run: str = "run-1", date: str = "2026-12-19", unknown: Sequence[str] = (),
                       source_urls: Optional[Mapping[str, str]] = None) -> Path:
    """A well-formed RESEARCH.md: one bullet per claim, a sources table, the still-unknown list and the decision map."""
    urls = dict(source_urls or {})
    bullets, table, unk, dmap = [], [], list(unknown), {}
    for task, claims in findings.items():
        for c in claims:
            cite = f"[{task}.{c.id}]"
            first = c.sources[0] if c.sources else None
            url = urls.get(f"{task}.{first}", f"https://example.test/{task.lower()}/{(first or 's1').lower()}")
            bullets.append(f"- {c.text}{' (unverified)' if c.unverified else ''} {cite}" + ("" if c.unverified else f" (source: {url})"))
            if not c.unverified:
                table.append(f"| {task}.{first} | {url} | {cite} |")
            else:
                unk.append(f"{task}.{c.id}: {c.text} (unverified)")
            for d in (project.tasks[task].informs if task in project.tasks else ()):
                dmap.setdefault(d, []).append(f"[{task}.{c.id}]" + (" (unverified)" if c.unverified else ""))
    out = [f"# Research: {project.spec}", "", f"**Updated:** {date}", f"**Run:** {run}", "", "## Findings by theme", f"### {theme}",
           *bullets, "", "## Sources", "| Id | URL | Cited by |", "|---|---|---|", *table, "", "## Still unknown",
           *([f"- {u}" for u in unk] or ["- nothing"]), "", "## Decision map", "| Decision | Findings |", "|---|---|",
           *[f"| {d} | {', '.join(v)} |" for d, v in dmap.items()], ""]
    path = project.spec_dir / "RESEARCH.md"
    path.write_text("\n".join(out))
    return path


def corrupt(path: Any, how: str) -> bool:
    """Damage a research file as named. Returns False when it could not (`unreadable` as root)."""
    path = Path(path)
    if how not in CORRUPT_KINDS:
        raise ValueError(f"unknown corruption {how!r}")
    raw = path.read_bytes() if how not in ("empty", "binary", "unreadable") else b""
    if how == "truncate":
        path.write_bytes(raw[: max(1, len(raw) // 2)])
    elif how == "empty":
        path.write_bytes(b"")
    elif how == "binary":
        path.write_bytes(bytes([0, 255, 254, 128, 1, 2]) * 64)
    elif how == "unreadable":
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            return False
        path.chmod(0)
    else:
        text = raw.decode("utf-8", "replace")
        body = r"(?s)(```json[^\n]*\n)(.*?)(\n```)"
        if how == "bad-json":
            if re.search(body, text):
                text = re.sub(body, lambda m: m.group(1) + '[{"id": "C1", ' + m.group(3), text, count=1)
            else:
                text = text + ('' if text.endswith("\n") or not text else "\n") + '{"unterminated": \n'
        else:  # wrong-type: valid JSON of the wrong shape
            if re.search(body, text):
                text = re.sub(body, lambda m: m.group(1) + '{"wrong": "type"}' + m.group(3), text, count=1)
            elif path.suffix == ".jsonl":
                lines = text.splitlines()
                lines = ['"wrong-type"', *lines[1:]] if lines else ['"wrong-type"']
                text = "\n".join(lines) + "\n"
            else:
                text = '"wrong-type"'
        path.write_text(text)
    return True


# --------------------------------------------------------------------------- runs, status, gate, plan


def _run_from_marker(project: ResearchProject) -> Optional[RunInfo]:
    marker = project.root / ".ck" / "research" / "active" / f"{project.spec}.json"
    if not marker.is_file():
        return None
    try:
        data = json.loads(marker.read_text())
    except ValueError:
        return None
    return RunInfo(str(data.get("run", "")), Path(data.get("ledger", "")), data.get("tickets", {}), marker)


def begin_run(project: ResearchProject) -> RunInfo:
    """`ck progress begin <spec> --kind research --json`; raises `CkFailed` with ck's own output when it cannot."""
    out = project.ck("progress", "begin", project.spec, "--kind", "research", "--json")
    if out.exit_code != 0:
        raise CkFailed(f"ck progress begin exited {out.exit_code}: {out.output}")
    try:
        data = json.loads(out.stdout)
    except ValueError as err:
        raise CkFailed(f"ck progress begin printed no JSON: {out.output}") from err
    research = data.get("research") or {}
    if research.get("error") or not research.get("active", True):
        raise CkFailed(f"research run not active: {research.get('error') or research}")
    ledger = Path(research.get("ledger", ""))
    run = ledger.stem
    info = RunInfo(run, ledger, research.get("tickets", {}), Path(research.get("marker", "")))
    project.run_info = info
    return info


def end_run(project: ResearchProject, run: Any = None, outcome: str = "completed") -> stats_helpers.Result:
    out = project.ck("progress", "end", project.spec, "--outcome", outcome, "--json")
    project.run_info = None
    return out


def _jsonl(path: Path) -> List[dict]:
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text().splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def status(project: ResearchProject, run: Any) -> dict:
    """The run's counters, computed from the hook ledger JSONL and the marker (the test plan's status shape)."""
    events = _jsonl(ledger_path(project, run))
    marker = project.root / ".ck" / "research" / "active" / f"{project.spec}.json"
    meta: dict = {}
    if marker.is_file():
        try:
            meta = json.loads(marker.read_text())
        except ValueError:
            meta = {}
    calls = [e for e in events if e.get("event") == "call"]
    used: Dict[str, int] = {}
    for e in calls:
        if e.get("task"):
            used[e["task"]] = used.get(e["task"], 0) + 1
    return {
        "fetches": sum(1 for e in events if e.get("event") == "result" and e.get("ok") is True),
        "used": used,
        "unattributed": sum(1 for e in calls if not e.get("task")),
        "total": len(calls),
        "caps": meta.get("caps", {}),
        "runCap": meta.get("run_call_cap"),
        "ledgerWriteFailures": sum(1 for e in events if e.get("event") == "error"),
    }


def _json_or_none(text: str) -> Optional[dict]:
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def gate(project: ResearchProject, *tasks: str, synthesis: bool = False) -> Tuple[int, Optional[dict]]:
    out = project.ck("gate", "--research", project.spec, *tasks, *(["--synthesis"] if synthesis else []), "--json")
    return out.exit_code, _json_or_none(out.stdout)


def plan(project: ResearchProject) -> Tuple[int, Optional[dict]]:
    out = project.ck("plan", "--research", project.spec)
    return out.exit_code, _json_or_none(out.stdout)


# --------------------------------------------------------------------------- hook payloads and calls


def _payload(project: ResearchProject, event: str, tool: str, tool_input: dict, *, agent_id: str, tool_use_id: str,
             tool_response: Optional[dict] = None, session: str = DEFAULT_SESSION) -> dict:
    """A Workflow-agent hook input with the key set of EXPLORE.md Q1 (plus the fields Claude Code adds)."""
    data: Dict[str, Any] = {
        "agent_id": agent_id, "agent_type": "workflow-subagent", "cwd": str(project.root), "effort": {"level": "medium"},
        "hook_event_name": event, "model": "claude-sonnet-5-5", "permission_mode": "bypassPermissions",
        "prompt_id": "3a04a559-5fb4-4c7e-90db-2c341c409d4d", "session_id": session, "tool_input": tool_input, "tool_name": tool,
        "tool_use_id": tool_use_id, "transcript_path": f"/home/user/.claude/projects/demo/{session}.jsonl",
    }
    if tool_response is not None:
        data["tool_response"] = tool_response
    return data


def fetch_response(url: str, code: int = 200) -> dict:
    try:
        text = http.HTTPStatus(code).phrase
    except ValueError:
        text = "Unknown"
    return {"code": code, "codeText": text, "bytes": 1024, "url": url, "result": "The page says what the quote says.", "durationMs": 120}


def _tool_input(tool: str, url: Optional[str], query: Optional[str]) -> dict:
    if tool == "WebFetch":
        return {"url": url, "prompt": "Quote the passage that answers the question."}
    if tool == "WebSearch":
        return {"query": query or url or ""}
    if tool == "Read":
        return {"file_path": url}
    return {"url": url, "query": query}


def _run_hook_sub(project: ResearchProject, payload: dict) -> HookResult:
    out = project.ck("--hook", "research-ledger", stdin=json.dumps(payload))
    return HookResult(out.exit_code, out.stdout, out.stderr, _json_or_none(out.stdout), payload)


def _run_hook_inproc(project: ResearchProject, payload: dict) -> HookResult:
    from claude_kiro.cli.runner import execute_hook

    data = execute_hook("research-ledger", payload)
    return HookResult(0, json.dumps(data) if data else "", "", data if isinstance(data, dict) else None, payload)


def _hook(runner: Any, project: ResearchProject, event: str, tool: str, url: Optional[str], *, query: Optional[str], task: Optional[str],
          tasks: Sequence[str], role: str, agent_id: str, code: int, response: bool, tool_use_id: Optional[str]) -> HookResult:
    binds: List[HookResult] = []
    for t in (tasks or ([task] if task else [])):
        info = project.current_run or begin_run(project)
        ticket = (info.tickets.get(t) or {}).get(role)
        if ticket is None:
            raise CkFailed(f"no {role} ticket for {t} in the begin output: {info.tickets}")
        binds.append(runner(project, _payload(project, "PreToolUse", "Read", {"file_path": ticket}, agent_id=agent_id,
                                              tool_use_id=project.next_tool_use_id())))
    tuid = tool_use_id or project.next_tool_use_id()
    tool_input = _tool_input(tool, url, query)
    if event == "PostToolUse":
        res = runner(project, _payload(project, "PostToolUse", tool, tool_input, agent_id=agent_id, tool_use_id=tuid,
                                       tool_response=fetch_response(url or "", code)))
        res.binds = binds
        return res
    res = runner(project, _payload(project, "PreToolUse", tool, tool_input, agent_id=agent_id, tool_use_id=tuid))
    res.binds = binds
    if tool == "WebFetch" and response and not is_blocked(res):
        res.post = runner(project, _payload(project, "PostToolUse", tool, tool_input, agent_id=agent_id, tool_use_id=tuid,
                                            tool_response=fetch_response(url or "", code)))
    return res


def hook(project: ResearchProject, event: str, tool: str, url: Optional[str] = None, *, query: Optional[str] = None,
         task: Optional[str] = None, tasks: Sequence[str] = (), role: str = "researcher", agent_id: str = "agent-0001",
         code: int = 200, response: bool = True, tool_use_id: Optional[str] = None) -> HookResult:
    """Bind by reading each ticket, then send the tool payload through `ck --hook research-ledger` (a subprocess)."""
    return _hook(_run_hook_sub, project, event, tool, url, query=query, task=task, tasks=tasks, role=role, agent_id=agent_id,
                 code=code, response=response, tool_use_id=tool_use_id)


def hook_inproc(project: ResearchProject, event: str, tool: str, url: Optional[str] = None, *, query: Optional[str] = None,
                task: Optional[str] = None, tasks: Sequence[str] = (), role: str = "researcher", agent_id: str = "agent-0001",
                code: int = 200, response: bool = True, tool_use_id: Optional[str] = None) -> HookResult:
    """The same through `claude_kiro.cli.runner.execute_hook`, for fast property runs."""
    return _hook(_run_hook_inproc, project, event, tool, url, query=query, task=task, tasks=tasks, role=role, agent_id=agent_id,
                 code=code, response=response, tool_use_id=tool_use_id)


def is_blocked(result: HookResult) -> bool:
    """A deny in the `hookSpecificOutput` shape, or exit code 2."""
    if result.exit_code == 2:
        return True
    out = (result.data or {}).get("hookSpecificOutput") or {}
    return out.get("permissionDecision") == "deny"


def answer(project: ResearchProject, task: str, *, claims: int = 1) -> Path:
    """Make `task` pass its gate: real hook fetches by a researcher and then by a separate verifier, plus a finding."""
    if project.current_run is None:
        begin_run(project)
    cs, ss, vs, urls = [], [], [], []
    for i in range(1, claims + 1):
        url = f"https://example.test/{task.lower()}/s{i}"
        urls.append(url)
        cs.append(Claim(f"C{i}", f"claim {i} of {task}", (f"S{i}",)))
        ss.append(Source(f"S{i}", url, f"quote {i}"))
        vs.append(Verdict(f"C{i}", f"S{i}", url))

    def fetch(role: str, agent: str) -> None:
        for url in urls:
            res = hook(project, "PreToolUse", "WebFetch", url, task=task, role=role, agent_id=agent)
            if is_blocked(res):
                raise CkFailed(f"the hook denied {role} fetch of {url} for {task}: {res.stdout or res.stderr}")

    # The verifier may fetch only URLs cited in the finding, so the finding (claims + sources) exists before it fetches.
    fetch("researcher", f"researcher-{task}")
    write_finding(project, task, claims=cs, sources=ss, verdicts=None)
    fetch("verifier", f"verifier-{task}")
    return write_finding(project, task, claims=cs, sources=ss, verdicts=vs)


# --------------------------------------------------------------------------- transcripts, snapshots, sentinels


def write_transcript(home: Any, *, session: str, agent_id: str, wf: Optional[str] = None, usage: Any = (1000, 500, 2000, 100),
                     slug: str = "-work-acme") -> Path:
    """An agent transcript with usage lines in a `FakeClaudeHome`: `.../subagents/workflows/<wf>/agent-<id>.jsonl`, or
    `.../subagents/agent-<id>.jsonl` without `wf`. `usage` is one (input, output, cache_read, cache_write) tuple or a list of them."""
    rows = [usage] if usage and not isinstance(usage[0], (tuple, list)) else list(usage)
    base = Path(home.projects) / slug / session / "subagents"
    path = (base / "workflows" / wf if wf else base) / f"agent-{agent_id}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    ts0 = stats_helpers.to_ms("2026-10-12T10:00:00Z")
    common = {"cwd": "/work/acme", "gitBranch": "integrate/x", "sessionId": session, "version": "2.1.80"}
    lines = [{**common, "type": "user", "timestamp": stats_helpers.iso_ms(ts0), "message": {"role": "user", "content": "research"}}]
    for i, (inp, out, cread, cwrite) in enumerate(rows, start=1):
        lines.append({**common, "type": "assistant", "requestId": f"req_{agent_id}_{i}", "timestamp": stats_helpers.iso_ms(ts0 + i * 1000),
                      "message": {"id": f"msg_{agent_id}_{i}", "role": "assistant", "model": "claude-sonnet-5-5",
                                  "usage": {"input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": cread,
                                            "cache_creation_input_tokens": cwrite},
                                  "content": [{"type": "text", "text": "working"}]}})
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    return path


def snapshot_tree(*roots: Any) -> Dict[str, Dict[str, str]]:
    """path -> {sha256, mode} of every file under the roots (`.git` internals excluded), for no-write checks."""
    snap: Dict[str, Dict[str, str]] = {}
    for root in roots:
        root = Path(root)
        files = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file() and ".git" not in p.relative_to(root).parts)
        for p in files:
            try:
                digest = hashlib.sha256(p.read_bytes()).hexdigest()
            except OSError:
                digest = "unreadable"
            snap[str(p)] = {"sha256": digest, "mode": oct(p.stat().st_mode & 0o777)}
    return snap


@dataclass
class Sentinel:
    """A ck.json verify command and a tasks.md Verify line that each write a sentinel file: any sentinel on disk means
    ck ran project commands it should not have."""

    ck_json: dict
    tasks_md: str
    verify_sentinel: Path
    task_sentinel: Path

    def ran(self) -> bool:
        return self.verify_sentinel.exists() or self.task_sentinel.exists()


def sentinel_ck_json(path: Any) -> Sentinel:
    d = Path(path)
    d.mkdir(parents=True, exist_ok=True)
    verify, task = d / "verify-ran", d / "task-verify-ran"
    tasks_md = f"# Implementation Tasks: sentinel\n\n### Task 1: step\n**Status:** Not Started\n**Verify:** `touch {task}`\n"
    return Sentinel({"verify": [f"touch {verify}"]}, tasks_md, verify, task)


# --------------------------------------------------------------------------- script mode


def _tasks_arg(raw: Optional[Sequence[Mapping[str, Any]]]) -> Optional[List[RTask]]:
    if raw is None:
        return None
    return [RTask(**{**t, **({"informs": tuple(t["informs"])} if "informs" in t else {}),
                     **({"deps": tuple(t["deps"])} if "deps" in t else {})}) for t in raw]


def _open(a: Mapping[str, Any]) -> ResearchProject:
    return ResearchProject.open(a["root"], a["spec"], _tasks_arg(a.get("tasks")))


def _main(argv: Sequence[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=["project", "finding", "answer", "hook", "corrupt", "transcript", "research-doc"])
    ap.add_argument("--json-args", default="{}")
    ns = ap.parse_args(argv)
    a = json.loads(ns.json_args)
    cmd = ns.command
    if cmd == "project":
        keys = ("spec", "plan_decisions", "research_questions", "research_section", "status", "spend_cap", "run_call_cap", "ck_json", "tasks_md")
        proj = research_project(a["tmp"], tasks=_tasks_arg(a.get("tasks")), **{k: a[k] for k in keys if k in a})
        out: Any = {"root": str(proj.root), "spec": proj.spec, "env": proj.env}
    elif cmd == "finding":
        proj = _open(a)
        out = {"path": str(write_finding(
            proj, a["task"], informs=a.get("informs"), claims=[Claim(**{**c, "sources": tuple(c.get("sources", ("S1",)))}) for c in a.get("claims", [])],
            sources=[Source(**s) for s in a.get("sources", [])],
            verdicts=None if a.get("verdicts") is None else [Verdict(**v) for v in a["verdicts"]], text=a.get("text")))}
    elif cmd == "answer":
        out = {"path": str(answer(_open(a), a["task"], claims=a.get("claims", 1)))}
    elif cmd == "hook":
        proj = _open(a)
        fn = hook_inproc if a.get("inproc") else hook
        res = fn(proj, a.get("event", "PreToolUse"), a["tool"], a.get("url"), query=a.get("query"), task=a.get("task"),
                 tasks=a.get("tasks_bound", ()), role=a.get("role", "researcher"), agent_id=a.get("agent_id", "agent-0001"),
                 code=a.get("code", 200), response=a.get("response", True))
        out = {"exitCode": res.exit_code, "stdout": res.stdout, "stderr": res.stderr, "blocked": is_blocked(res),
               "postExitCode": res.post.exit_code if res.post else None}
    elif cmd == "corrupt":
        out = {"changed": corrupt(a["path"], a["how"])}
    elif cmd == "transcript":
        home = stats_helpers.FakeClaudeHome(Path(a["home"]))
        out = {"path": str(write_transcript(home, session=a["session"], agent_id=a["agent_id"], wf=a.get("wf"),
                                            usage=a.get("usage", (1000, 500, 2000, 100)), slug=a.get("slug", "-work-acme")))}
    else:
        proj = _open(a)
        findings = {t: [Claim(**{**c, "sources": tuple(c.get("sources", ("S1",)))}) for c in cs] for t, cs in a["findings"].items()}
        out = {"path": str(write_research_doc(proj, findings=findings, theme=a.get("theme", "Findings"), run=a.get("run", "run-1"),
                                              unknown=a.get("unknown", ())))}
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
