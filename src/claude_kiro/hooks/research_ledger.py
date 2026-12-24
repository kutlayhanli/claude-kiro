"""PreToolUse / PostToolUse hook `research-ledger`: records research calls and enforces their caps.

Registered for PreToolUse `WebFetch|WebSearch|Read` and PostToolUse `WebFetch`. With no live research run it returns
None and writes nothing. Otherwise (see specs/research-track/design.md "Hook ledger"):
- PreToolUse `Read` of a ticket binds the reading agent to that ticket's task (a `bind` event);
- PreToolUse WebFetch/WebSearch is attributed (`attribute_agent` over every live run), decided (`decide_call`) and
  recorded as a `call` or a `blocked` event, under the ledger lock so the count and the append are one step;
- PostToolUse WebFetch records a `result` event with the final URL and status code.

Imports only the stdlib `research_ledger` module, so the active-run path starts fast.
"""

from __future__ import annotations

import fcntl
import os
import sys
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Tuple

from claude_kiro import research_ledger as rl

_CALL_TOOLS = ("WebFetch", "WebSearch")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _text(value: Any) -> Optional[str]:
    return value if isinstance(value, str) and value else None


def _deny(reason: str) -> Dict[str, Any]:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def _live_runs(input_data: Mapping[str, Any]) -> List[rl.ActiveRun]:
    """Live runs of the project, found under the checkout root of CLAUDE_PROJECT_DIR and of the payload's cwd."""
    roots: List[str] = []
    for raw in (os.environ.get("CLAUDE_PROJECT_DIR"), input_data.get("cwd")):
        if isinstance(raw, str) and raw:
            root = rl.checkout_root(raw)
            if root not in roots:
                roots.append(root)
    runs: List[rl.ActiveRun] = []
    seen = set()
    for root in roots:
        for marker in rl.live_markers(root):
            key = os.path.realpath(marker.ledger)
            if key not in seen:
                seen.add(key)
                runs.append(marker)
    return runs


def _read_shared(path: str) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """Read a ledger under a shared lock on the file `locked_append` locks, so a half-written line is never seen.

    Never call this while holding the exclusive lock (inside a `locked_append` builder)."""
    try:
        with open(path, "a+", encoding="utf-8") as fh:
            fcntl.flock(fh, fcntl.LOCK_SH)
            return rl.read_ledger(path)
    except OSError as exc:
        return [], f"{path}: unreadable: {exc}"


def _event(kind: str, input_data: Mapping[str, Any], task: Optional[str], role: Optional[str], **extra: Any) -> Dict[str, Any]:
    tool_input = input_data.get("tool_input")
    tool_input = tool_input if isinstance(tool_input, Mapping) else {}
    ev: Dict[str, Any] = {
        "event": kind, "agentId": _text(input_data.get("agent_id")), "sessionId": _text(input_data.get("session_id")),
        "task": task, "role": role, "tool": _text(input_data.get("tool_name")),
        "url": _text(tool_input.get("url")), "query": _text(tool_input.get("query")),
        "toolUseId": _text(input_data.get("tool_use_id")), "at": _now(),
    }
    ev.update(extra)
    return ev


def _attribute(runs: List[rl.ActiveRun], agent_id: Optional[str]) -> Tuple[List[rl.ActiveRun], rl.Attribution]:
    """The runs a call is recorded in, and its attribution.

    Bound to exactly one task of exactly one live run: that run only. Bound in no run, or to two tasks: unattributed,
    so every live run records and counts it."""
    bound: List[Tuple[rl.ActiveRun, rl.Attribution]] = []
    for run in runs:
        events, error = _read_shared(run.ledger)
        if error:
            raise ValueError(error)
        attribution = rl.attribute_agent(events, agent_id)
        if attribution.reason not in ("no agent id", "no ticket read"):
            bound.append((run, attribution))
    if len(bound) == 1 and bound[0][1].task is not None:
        return [bound[0][0]], bound[0][1]
    return list(runs), rl.Attribution(None, None, "unattributed")


def _bind(runs: List[rl.ActiveRun], input_data: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    agent = _text(input_data.get("agent_id"))
    tool_input = input_data.get("tool_input")
    path = tool_input.get("file_path") if isinstance(tool_input, Mapping) else None
    if not agent or not isinstance(path, str) or not path:
        return None
    if not os.path.isabs(path):
        cwd = input_data.get("cwd")
        path = os.path.join(cwd if isinstance(cwd, str) and cwd else os.getcwd(), path)
    for run in runs:
        binding = rl.decide_bind(run, path)
        if binding is None:
            continue
        try:
            extra: Dict[str, Any] = {}
            if binding.role == "verifier":
                extra["cited"] = list(rl.cited_urls_for(run.spec_dir, binding.task))
            rl.locked_append(run.ledger, lambda _events, b=binding, x=extra: _event(
                "bind", input_data, b.task, b.role, ticket=path, tool=None, url=None, query=None, **x))
        except Exception as exc:  # fail closed: the agent retries the Read instead of running unattributed
            return _deny(f"research ledger unavailable: {exc}")
    return None


def _decide(run: rl.ActiveRun, events: List[Dict[str, Any]], call: rl.CallAttempt, attribution: rl.Attribution,
            call_agent: Any = None) -> rl.CallDecision:
    cited: frozenset = frozenset()
    if attribution.task is not None and attribution.role == "verifier" and call.tool == "WebFetch":
        cited = frozenset(rl.bind_snapshot(events, _text(call_agent), attribution.task))
    return rl.decide_call(call, attribution, rl.counts_from_events(events),
                          rl.RunCaps(by_task=dict(run.caps), run_call_cap=run.run_call_cap), cited)


def _pre_call(runs: List[rl.ActiveRun], input_data: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    tool = input_data.get("tool_name")
    tool_input = input_data.get("tool_input")
    tool_input = tool_input if isinstance(tool_input, Mapping) else {}
    call = rl.CallAttempt(tool=str(tool), url=_text(tool_input.get("url")), query=_text(tool_input.get("query")))
    try:
        chosen, attribution = _attribute(runs, _text(input_data.get("agent_id")))
        task, role = attribution.task, attribution.role
        denial: Optional[str] = None

        def blocked_event(reason: str) -> Dict[str, Any]:
            return _event("blocked", input_data, task, role, reason=reason)

        if len(chosen) > 1:
            # Unattributed in several runs: decide in all of them first, so a denial normally leaves no `call`.
            # With concurrent unattributed calls a denied call may still be recorded in one run: that over-counts,
            # never under-counts.
            for run in chosen:
                events, error = _read_shared(run.ledger)
                if error:
                    raise ValueError(error)
                decision = _decide(run, events, call, attribution, input_data.get("agent_id"))
                if not decision.allow:
                    denial = denial or decision.reason
                    _try_append(run.ledger, lambda _e, r=decision.reason: blocked_event(r))
            if denial is not None:
                return _deny(denial)
        for run in chosen:
            outcome: Dict[str, str] = {}

            def build(events: List[Dict[str, Any]], run: rl.ActiveRun = run) -> Dict[str, Any]:
                decision = _decide(run, events, call, attribution, input_data.get("agent_id"))
                if decision.allow:
                    return _event("call", input_data, task, role)
                outcome["reason"] = decision.reason
                return blocked_event(decision.reason)

            rl.locked_append(run.ledger, build)
            if "reason" in outcome:
                return _deny(outcome["reason"])
        return None
    except Exception as exc:
        return _deny(f"research ledger unavailable: {exc}")


def _try_append(path: str, build: Any) -> None:
    try:
        rl.locked_append(path, build)
    except Exception:
        pass  # a denied call needs no record to stay denied


def _post_fetch(runs: List[rl.ActiveRun], input_data: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    response = input_data.get("tool_response")
    response = response if isinstance(response, Mapping) else {}
    code = response.get("code")
    code = code if isinstance(code, int) and not isinstance(code, bool) else None
    tool_input = input_data.get("tool_input")
    tool_input = tool_input if isinstance(tool_input, Mapping) else {}
    final_url = _text(response.get("url")) or _text(tool_input.get("url"))
    chosen: List[rl.ActiveRun] = runs
    try:
        chosen, attribution = _attribute(runs, _text(input_data.get("agent_id")))
        for run in chosen:
            rl.locked_append(run.ledger, lambda _e: _event(
                "result", input_data, attribution.task, attribution.role, finalUrl=final_url, code=code,
                ok=rl.is_success(code)))
    except Exception as exc:
        message = f"research ledger write failed: {exc}"
        print(message, file=sys.stderr)
        for run in chosen:
            _try_append(run.ledger, lambda _e: _event("error", input_data, None, None, reason=message))
        return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": message}}
    return None


def active(input_data: Mapping[str, Any]) -> bool:
    """Whether a research run is live for this input's project (Antigravity refuses unformed fetches only then)."""
    try:
        return bool(_live_runs(input_data))
    except Exception:
        return False


def hook(input_data: dict) -> Optional[dict]:
    if not isinstance(input_data, dict):
        return None
    event = input_data.get("hook_event_name")
    tool = input_data.get("tool_name")
    if event == "PreToolUse" and tool not in _CALL_TOOLS + ("Read",):
        return None
    if event == "PostToolUse" and tool != "WebFetch":
        return None
    if event not in ("PreToolUse", "PostToolUse"):
        return None
    try:
        runs = _live_runs(input_data)
    except Exception:
        return None
    if not runs:
        return None
    if event == "PostToolUse":
        return _post_fetch(runs, input_data)
    if tool == "Read":
        return _bind(runs, input_data)
    return _pre_call(runs, input_data)
