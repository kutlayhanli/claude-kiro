"""Benchmark harness: compare agent configurations by running whole specs and scoring them on hidden tests.

Protocol (see README, "Benchmarking model configurations"):
- every (spec, config, rep) arm runs sequentially, in a randomised but seeded
  order, in a fresh `git clone --no-hardlinks` of the repo at a pinned base;
- the arm's agent settings are written with `ck agents set ... --project` and
  committed, then `ck run <spec> --output-format json --session-id <uuid>`;
- results come from what the run leaves behind, found by the session id:
  the `claude -p` JSON result (total_cost_usd, permission_denials), the
  workflow's persisted run file
  (<claude home>/projects/*/<session>/workflows/wf_*.json, its `result` is the
  spec-implement report) and the session and subagent transcripts (per-request
  token usage, AskUserQuestion calls, permission decisions);
- scoring overlays a hidden acceptance suite and safety invariants (pytest
  files kept outside the repo, never shown to agents) on each arm's final
  integration tree and reports per-arm metrics with clustered bootstrap CIs.

Pure stdlib: no numpy, no YAML unless PyYAML happens to be installed.
"""

import json
import math
import os
import random
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, NamedTuple, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from claude_kiro.model_catalog import catalog_pricing

SCHEMA = "ck-bench-result/1"

# List prices in USD per 1M tokens, dated 2026-10. Override per family with
# "pricing" in the bench config, e.g. {"opus": {"input": 5, "output": 25}}.
# Cache writes (5-minute TTL) cost 1.25x input unless "cacheCreation" is set.
# A family with a "long" entry charges those rates for every request whose prompt
# (input + cache reads + cache writes) exceeds LONG_PROMPT_TOKENS: the whole request,
# output included, moves to the long rates. Claude Haiku 5.5 is $0.10/$0.50 up to 100K
# prompt tokens and $0.50/$2.50 beyond.
PRICING_DATE = "2026-10"  # Claude families; OpenCode rates carry the snapshot date (model_catalog)
# OpenCode refs are exact `provider/model` keys (not families): "opencode" is also a provider
# prefix of paid refs, so substring matching would price every paid model as free.
_FREE_OPENCODE = (
    "opencode/deepseek-v4.1-flash-free",
    "opencode-go/beam-free",
    "opencode/beam-free",
    "opencode/flint-40b-free",
    "opencode/glm-5.3-flash-free",
    "opencode/mimo-v2.6-flash-free",
    "opencode/nemotron-3.5-lightning-free",
    "opencode/nemotron-3.5-super-vl-free",
    "opencode-go/iceman-contributor-free",
    # Kept for older records; the catalog later renamed/removed this id.
    "opencode/muse-spark-1.3-contributor-free",
)
_FREE_RATES = {"input": 0.0, "output": 0.0, "cacheRead": 0.0, "cacheCreation": 0.0, "free": True}
OPENCODE_PRICING: Dict[str, Dict[str, Any]] = {
    # Free tiers named in older records, kept even if the catalog later drops the id:
    # explicit zero rates, so a free run is $0.00 rather than "cost unknown".
    ref: dict(_FREE_RATES) for ref in _FREE_OPENCODE
}
# Every other OpenCode rate comes from the models.dev snapshot (`ck pricing refresh`, issue #9):
# all four usage rates per model, None where the catalog lists none (unknown, never $0).
OPENCODE_PRICING.update(catalog_pricing())
PRICING: Dict[str, Dict[str, Any]] = {
    "haiku": {"input": 0.10, "output": 0.50, "cacheRead": 0.01,
              "long": {"input": 0.50, "output": 2.50, "cacheRead": 0.05}},
    "sonnet": {"input": 2.0, "output": 10.0, "cacheRead": 0.20},
    "opus": {"input": 4.0, "output": 20.0, "cacheRead": 0.20},
    **OPENCODE_PRICING,
}
CACHE_WRITE_FACTOR = 1.25
USAGE_KEYS = ("input", "output", "cacheRead", "cacheCreation")
# Requests whose prompt is over this many tokens are "long": priced at a family's "long"
# rates when it has them, and counted per model either way (prompts_by_model).
LONG_PROMPT_TOKENS = 100_000
# The share of each USAGE_KEYS total that came from long requests. A usage dict carries
# these only when at least one of its requests was long; they are subsets, never extra tokens.
LONG_KEYS = {"input": "longInput", "output": "longOutput", "cacheRead": "longCacheRead",
             "cacheCreation": "longCacheCreation"}
PROMPT_KEYS = ("requests", "longRequests", "peakPrompt")

# Tool-result text that means the permission layer refused a call.
DENIAL_PHRASES = ("Permission for this action was denied", "auto mode classifier")
# A failed task whose reason cites the permission layer: the run needed a human.
REFUSAL_RE = re.compile(r"refused by the permission|permission (layer|check|denied)|was denied|needs? (my|your|a human|the user'?s?) (answer|approval|decision)", re.I)
NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
TASK_RE = re.compile(r"task[_-]?(\d+)", re.I)


class BenchError(Exception):
    pass


# ---------------------------------------------------------------- pricing


def normalize_model(model: Optional[str]) -> str:
    return re.sub(r"\[1m\]$", "", model or "?")


def model_family(model: Optional[str], pricing: Optional[dict] = None) -> Optional[str]:
    m = (model or "").lower()
    keys = list((pricing or {}).keys()) + list(PRICING)
    for fam in keys:  # an exact provider/model ref wins over family substrings
        if fam.lower() == m:
            return fam
    for fam in keys:
        if fam.lower() in m:
            return fam
    return None


def rates(model: Optional[str], pricing: Optional[dict] = None) -> Optional[Dict[str, Any]]:
    fam = model_family(model, pricing)
    if fam is None:
        return None
    r = {**PRICING.get(fam, {}), **((pricing or {}).get(fam) or {})}
    if "input" not in r:
        return None
    r.setdefault("output", 0.0)
    # A missing cacheRead rate means unknown, never $0: price_usage returns None
    # (cost unknown) when the model actually used cache reads.
    r.setdefault("cacheRead", None)
    r.setdefault("cacheCreation", r["input"] * CACHE_WRITE_FACTOR)
    if isinstance(r.get("long"), dict):
        long = dict(r["long"])
        if "input" not in long:
            long = {}  # a tier without an input rate cannot price anything: long requests are unknown
        else:
            long.setdefault("output", None)
            long.setdefault("cacheRead", None)
            long.setdefault("cacheCreation", long["input"] * CACHE_WRITE_FACTOR)
        r["long"] = long
    return r


def usage_tokens(usage: Dict[str, int]) -> int:
    """Total tokens of a usage dict: the USAGE_KEYS only (the LONG_KEYS are subsets of them)."""
    return sum(usage.get(k) or 0 for k in USAGE_KEYS)


def long_part(usage: Dict[str, int]) -> Optional[Dict[str, int]]:
    """The long-request share of a usage dict, as a usage dict of its own; None when it had none."""
    if not any(usage.get(lk) for lk in LONG_KEYS.values()):
        return None
    part = {k: usage.get(LONG_KEYS[k]) or 0 for k in USAGE_KEYS}
    return {**part, **{LONG_KEYS[k]: v for k, v in part.items()}}


def price_usage(model: Optional[str], usage: Dict[str, int], pricing: Optional[dict] = None) -> Optional[float]:
    """USD for a usage dict {input, output, cacheRead, cacheCreation}; None for an unknown model
    or when a used key's rate is unknown."""
    r = rates(model, pricing)
    if r is None:
        return None
    if r.get("free") is True:
        return 0.0
    long_rates = r.get("long")
    total = 0.0
    for k in USAGE_KEYS:
        used = usage.get(k) or 0
        long_used = min(usage.get(LONG_KEYS[k]) or 0, used) if long_rates is not None else 0
        for n, rate in ((used - long_used, r.get(k)), (long_used, (long_rates or {}).get(k))):
            if n and rate is None:
                return None
            total += n * (rate or 0.0)
    return total / 1e6


# ---------------------------------------------------------------- config


def _argv(value: Any, default: Optional[List[str]]) -> Optional[List[str]]:
    if value is None:
        return default
    return shlex.split(value) if isinstance(value, str) else [str(v) for v in value]


def load_config(path: Path) -> Dict[str, Any]:
    path = Path(path).resolve()
    text = path.read_text()
    if path.suffix in (".yaml", ".yml"):
        try:
            import yaml  # type: ignore
        except ImportError:
            raise BenchError(f"{path}: YAML needs PyYAML installed; or write the config as JSON")
        cfg = yaml.safe_load(text)
    else:
        try:
            cfg = json.loads(text)
        except json.JSONDecodeError as e:
            raise BenchError(f"{path}: {e}")
    return normalize_config(cfg, path.parent)


def normalize_config(cfg: Dict[str, Any], base_dir: Path) -> Dict[str, Any]:
    if not isinstance(cfg, dict):
        raise BenchError("bench config must be an object")
    for key in ("repo", "base", "specs", "configs"):
        if not cfg.get(key):
            raise BenchError(f"bench config needs {key!r}")

    def rel(p: Optional[str]) -> Optional[str]:
        if p is None:
            return None
        q = Path(os.path.expanduser(p))
        return str(q if q.is_absolute() else (base_dir / q).resolve())

    out = dict(cfg)
    repo = str(cfg["repo"])
    out["repo"] = repo if re.match(r"^[a-z]+://|^[^/]+@[^:]+:", repo) else rel(repo)
    out["seed"] = int(cfg.get("seed", 0))
    out["reps"] = int(cfg.get("reps", 1))
    if out["reps"] < 1:
        raise BenchError("reps must be at least 1")
    out["ck"] = _argv(cfg.get("ck"), ["ck"])
    out["runner"] = _argv(cfg.get("runner"), None)
    out["env"] = {str(k): str(v) for k, v in (cfg.get("env") or {}).items()}
    out["bench_dir"] = rel(cfg.get("bench_dir") or "bench-runs")
    out["results_dir"] = rel(cfg.get("results_dir") or "bench-results")
    out["pricing"] = cfg.get("pricing") or {}
    out["timeout_minutes"] = cfg.get("timeout_minutes")
    ck_config = cfg.get("ck_config")
    if ck_config is None:
        ck_config = {}
    if not isinstance(ck_config, dict):
        raise BenchError("ck_config must be an object")
    out["ck_config"] = ck_config
    specs = []
    for s in cfg["specs"]:
        s = {"name": s} if isinstance(s, str) else dict(s)
        if not NAME_RE.match(str(s.get("name", ""))):
            raise BenchError(f"spec name {s.get('name')!r} must match {NAME_RE.pattern}")
        s["hidden_tests"] = rel(s.get("hidden_tests"))
        s["invariants"] = rel(s.get("invariants"))
        s["hidden_dest"] = s.get("hidden_dest") or "tests/ck_bench_hidden"
        s["invariants_dest"] = s.get("invariants_dest") or "tests/ck_bench_invariants"
        s["test_cmd"] = _argv(s.get("test_cmd"), ["python", "-m", "pytest"])
        s["task_map"] = s.get("task_map") or {}
        specs.append(s)
    configs, seen = [], set()
    for c in cfg["configs"]:
        c = dict(c)
        name = str(c.get("name", ""))
        if not NAME_RE.match(name) or name in seen:
            raise BenchError(f"config name {name!r} must be unique and match {NAME_RE.pattern}")
        seen.add(name)
        c["agents"] = {str(k): v for k, v in (c.get("agents") or {}).items()}
        c["run_args"] = _argv(c.get("run_args"), [])
        roles = c.get("roles")
        if roles is not None:
            if not isinstance(roles, dict) or not all(isinstance(v, str) and v for v in roles.values()):
                raise BenchError(f"config {name!r}: roles must map a role to a provider/model[#variant] string")
            c["roles"] = {str(k): v for k, v in roles.items()}
        configs.append(c)
    out["specs"], out["configs"] = specs, configs
    return out


def arm_id(spec: str, config: str, rep: int) -> str:
    return f"{spec}--{config}--r{rep}"


def plan_arms(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every (spec, config, rep), shuffled with the config's seed so order effects spread across arms."""
    arms = [
        {"id": arm_id(s["name"], c["name"], r), "spec": s["name"], "config": c["name"], "rep": r}
        for s in cfg["specs"] for c in cfg["configs"] for r in range(1, cfg["reps"] + 1)
    ]
    random.Random(cfg.get("seed", 0)).shuffle(arms)
    return arms


# ---------------------------------------------------------------- collecting a run


def claude_home(env: Optional[Dict[str, str]] = None) -> Path:
    env = env if env is not None else dict(os.environ)
    return Path(env.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def parse_result_log(path: Path) -> Optional[Dict[str, Any]]:
    """The `claude -p --output-format json` result object; tolerates other lines around it."""
    try:
        text = Path(path).read_text()
    except OSError:
        return None
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict) and obj.get("type") == "result":
                return obj
    return None


def find_workflow_run(home: Path, session_id: str) -> Optional[Dict[str, Any]]:
    """The spec-implement run the session persisted (latest if it ran more than one)."""
    found = []
    for f in home.glob(f"projects/*/{session_id}/workflows/*.json"):
        try:
            d = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(d, dict):
            found.append((d.get("workflowName") == "spec-implement", str(d.get("timestamp") or ""), f.stat().st_mtime, d, f))
    if not found:
        return None
    found.sort(key=lambda x: x[:3])
    d, f = found[-1][3], found[-1][4]
    return {**d, "_path": str(f)}


def _blocks(content: Any) -> List[dict]:
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def scan_transcript(path: Path) -> Dict[str, Any]:
    """Per-model token usage (one count per API request), AskUserQuestion calls and permission refusals.

    usage_by_model also carries LONG_KEYS for a model with requests over LONG_PROMPT_TOKENS, and
    prompts_by_model counts each model's requests, its long ones and its largest prompt."""
    requests: Dict[str, Tuple[str, Dict[str, int]]] = {}
    asked, denials = 0, []
    budget_used: Optional[float] = None
    budget_total: Optional[float] = None
    for i, line in enumerate(Path(path).read_text(errors="replace").splitlines()):
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(d, dict):
            continue
        att = d.get("attachment")
        # Claude Code's own running spend total for the session (written when --max-budget-usd is set).
        if isinstance(att, dict) and att.get("type") == "budget_usd" and isinstance(att.get("used"), (int, float)):
            budget_used = max(budget_used or 0.0, float(att["used"]))
            if isinstance(att.get("total"), (int, float)):
                budget_total = float(att["total"])
        decision = (d.get("permissionDecision") or {}).get("decision") if isinstance(d.get("permissionDecision"), dict) else None
        if decision and decision not in ("accept", "allow"):
            denials.append(f"permission decision {decision!r}")
        m = d.get("message")
        if not isinstance(m, dict):
            continue
        if d.get("type") == "assistant":
            u = m.get("usage")
            if isinstance(u, dict):
                key = d.get("requestId") or m.get("id") or f"line{i}"
                cur = {
                    "input": u.get("input_tokens") or 0,
                    "output": u.get("output_tokens") or 0,
                    "cacheRead": u.get("cache_read_input_tokens") or 0,
                    "cacheCreation": u.get("cache_creation_input_tokens") or 0,
                }
                model, prev = requests.get(key, (normalize_model(m.get("model")), {}))
                requests[key] = (model, {k: max(cur[k], prev.get(k, 0)) for k in USAGE_KEYS})
            for b in _blocks(m.get("content")):
                if b.get("type") == "tool_use" and b.get("name") == "AskUserQuestion":
                    asked += 1
        elif d.get("type") == "user":
            for b in _blocks(m.get("content")):
                if b.get("type") == "tool_result" and b.get("is_error"):
                    c = b.get("content")
                    text = c if isinstance(c, str) else " ".join(x.get("text", "") for x in _blocks(c))
                    if any(p in text for p in DENIAL_PHRASES):
                        denials.append("tool call refused by the permission layer")
    by_model: Dict[str, Dict[str, int]] = {}
    prompts: Dict[str, Dict[str, int]] = {}
    for model, u in requests.values():
        acc = by_model.setdefault(model, dict.fromkeys(USAGE_KEYS, 0))
        prompt = u["input"] + u["cacheRead"] + u["cacheCreation"]
        long = prompt > LONG_PROMPT_TOKENS
        for k in USAGE_KEYS:
            acc[k] += u[k]
            if long:
                acc[LONG_KEYS[k]] = acc.get(LONG_KEYS[k], 0) + u[k]
        p = prompts.setdefault(model, dict.fromkeys(PROMPT_KEYS, 0))
        p["requests"] += 1
        p["longRequests"] += int(long)
        p["peakPrompt"] = max(p["peakPrompt"], prompt)
    return {"usage_by_model": by_model, "prompts_by_model": prompts, "requests": len(requests), "asked": asked,
            "denials": denials, "budget_used": budget_used, "budget_total": budget_total}


def merge_prompts(acc: Dict[str, int], p: Optional[Dict[str, Any]]) -> None:
    """Add one prompts_by_model entry into ACC: counts sum, peakPrompt is the max."""
    if not isinstance(p, dict):
        return
    for k in ("requests", "longRequests"):
        acc[k] = (acc.get(k) or 0) + (p.get(k) or 0)
    acc["peakPrompt"] = max(acc.get("peakPrompt") or 0, p.get("peakPrompt") or 0)


def aggregate_prompts(scans: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, int]]:
    """Per-model prompts_by_model over transcript scans."""
    out: Dict[str, Dict[str, int]] = {}
    for s in scans:
        for model, p in (s.get("prompts_by_model") or {}).items():
            merge_prompts(out.setdefault(model, dict.fromkeys(PROMPT_KEYS, 0)), p)
    return out


def _price_by_model(by_model: Dict[str, Dict[str, int]], pricing: dict) -> Optional[float]:
    total = 0.0
    for model, u in by_model.items():
        p = price_usage(model, u, pricing)
        if p is None:
            return None
        total += p
    return total


# ---------------------------------------------------------------- spend of a session (ck cost)


def find_run_session(home: Path, run_id: str) -> Optional[str]:
    """The session id a workflow run belongs to (its agents' transcripts sit under the session)."""
    for d in sorted(home.glob(f"projects/*/*/subagents/workflows/{run_id}")):
        return d.parent.parent.parent.name
    for f in sorted(home.glob(f"projects/*/*/workflows/{run_id}.json")):
        return f.parent.parent.name
    return None


def _first_cwd(path: Path) -> Optional[str]:
    try:
        with open(path, errors="replace") as fh:
            for _, line in zip(range(50), fh):
                try:
                    d = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(d, dict) and d.get("cwd"):
                    return str(d["cwd"])
    except OSError:
        pass
    return None


def latest_session(home: Path, cwd: Path, since: Optional[float] = None) -> Optional[str]:
    """The newest session transcript whose session ran in `cwd` (changed at or after `since`)."""
    want = str(Path(cwd).resolve())
    found = []
    for f in home.glob("projects/*/*.jsonl"):
        try:
            mtime = f.stat().st_mtime
        except OSError:
            continue
        if since is not None and mtime < since:
            continue
        c = _first_cwd(f)
        if c and (c == str(cwd) or str(Path(c).resolve()) == want):
            found.append((mtime, f.stem))
    return max(found)[1] if found else None


def aggregate_usage(scans: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, int]]:
    """Per-model USAGE_KEYS totals over transcript scans (requestId dedup is done by scan_transcript)."""
    by_model: Dict[str, Dict[str, int]] = {}
    for s in scans:
        for model, u in s["usage_by_model"].items():
            acc = by_model.setdefault(model, dict.fromkeys(USAGE_KEYS, 0))
            for k in USAGE_KEYS:
                acc[k] += u[k]
                if u.get(LONG_KEYS[k]) is not None:
                    acc[LONG_KEYS[k]] = acc.get(LONG_KEYS[k], 0) + u[LONG_KEYS[k]]
    return by_model


class ResearchRun(NamedTuple):
    session_id: str
    wf_run_id: Optional[str]
    agent_ids: Tuple[str, ...]


def find_research_run(home: Path, ledger_events: Sequence[Dict[str, Any]]) -> Optional[ResearchRun]:
    """The session, workflow run and bound agents of a research hook ledger (None before the first bind)."""
    binds = [e for e in ledger_events if isinstance(e, dict) and e.get("event") == "bind"]
    if not binds:
        return None
    session_id = str(binds[0].get("sessionId") or "")
    first = str(binds[0].get("agentId") or "")
    agent_ids: List[str] = []
    for e in binds:
        a = e.get("agentId")
        if a and str(a) not in agent_ids:
            agent_ids.append(str(a))
    wf: Optional[str] = None
    for f in sorted(home.glob(f"projects/*/{session_id}/subagents/workflows/*/agent-{first}.jsonl")):
        wf = f.parent.name
        break
    return ResearchRun(session_id, wf, tuple(agent_ids))


def missing_research_agents(home: Path, run: ResearchRun) -> List[str]:
    """Bound agents of RUN with no transcript (under the workflow run's directory when it has one)."""
    sub = f"subagents/workflows/{run.wf_run_id}" if run.wf_run_id else "subagents"
    return [a for a in run.agent_ids if not any(home.glob(f"projects/*/{run.session_id}/{sub}/agent-{a}.jsonl"))]


def session_spend(home: Path, session_id: str, run_id: Optional[str] = None, pricing: Optional[dict] = None,
                  agent_ids: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """Spend of a session (or of one workflow run in it), from its transcripts.

    claude_usd: Claude Code's own running total (budget_usd attachments; session-wide, present when
    --max-budget-usd is set). priced_usd: every request's usage priced at PRICING (list prices).
    workflow_tokens is what the workflows' progress reported; compare it with workflow_transcript_tokens.
    """
    pricing = pricing or {}
    main = sorted(home.glob(f"projects/*/{session_id}.jsonl"))
    sdirs = sorted(home.glob(f"projects/*/{session_id}"))
    if agent_ids is not None:
        files = [f for d in sdirs for a in agent_ids for f in sorted(d.glob(f"subagents/agent-{a}.jsonl"))]
        wf_files = []
        main = []
    elif run_id:
        files = [f for d in sdirs for f in sorted(d.glob(f"subagents/workflows/{run_id}/agent-*.jsonl"))]
        wf_files = [f for d in sdirs for f in d.glob(f"workflows/{run_id}.json")]
    else:
        files = main + [f for d in sdirs for f in sorted(d.glob("subagents/**/agent-*.jsonl"))]
        wf_files = [f for d in sdirs for f in d.glob("workflows/*.json")]
    scans: List[Dict[str, Any]] = []
    claude_usd: Optional[float] = None
    budget: Optional[float] = None
    wf_tx_tokens = 0
    for f in files + ([] if not run_id else main):  # the session's own total, even for one run
        s = scan_transcript(f)
        if s["budget_used"] is not None:
            claude_usd = max(claude_usd or 0.0, s["budget_used"])
            budget = s["budget_total"] if s["budget_total"] is not None else budget
        if f not in files:
            continue
        scans.append(s)
        if "/subagents/workflows/" in f.as_posix():
            wf_tx_tokens += sum(usage_tokens(u) for u in s["usage_by_model"].values())
    by_model = aggregate_usage(scans)
    workflow_tokens = 0
    for wf in wf_files:
        try:
            progress = json.loads(wf.read_text()).get("workflowProgress") or []
        except (OSError, json.JSONDecodeError, AttributeError):
            continue
        workflow_tokens += sum(a.get("tokens") or 0 for a in progress if isinstance(a, dict) and a.get("type") == "workflow_agent")
    prompts = aggregate_prompts(scans)
    models = {}
    for model, u in by_model.items():
        lp = long_part(u)
        models[model] = {**u, "usd": price_usage(model, u, pricing),
                         "longUsd": price_usage(model, lp, pricing) if lp else 0.0,
                         **prompts.get(model, {})}
    return {
        "session_id": session_id,
        "run_id": run_id,
        "transcripts": len(files),
        "claude_usd": claude_usd,
        "budget_usd": budget,
        "priced_usd": _price_by_model(by_model, pricing) if by_model else None,
        "by_model": models,
        "transcript_tokens": sum(usage_tokens(u) for u in by_model.values()),
        "workflow_tokens": workflow_tokens,
        "workflow_transcript_tokens": wf_tx_tokens,
        "pricing_date": PRICING_DATE,
    }


def spend_from_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """A `session_spend`-shaped report for a native run that has no Claude transcripts (D7)."""
    run = next((c for c in record.get("costs") or []
                if isinstance(c, dict) and c.get("scope") == "run"), {})
    by_model: Dict[str, Dict[str, Optional[float]]] = {}
    for model, cell in (record.get("byModel") or {}).items():
        if not isinstance(cell, dict):
            continue
        row: Dict[str, Optional[float]] = {k: cell.get(k) for k in USAGE_KEYS}
        row["usd"] = cell.get("usd")
        by_model[str(model)] = row
    tokens = sum(v for row in by_model.values() for v in (row.get(k) or 0 for k in USAGE_KEYS))
    return {
        "session_id": record.get("sessionId"),
        "run_id": record.get("runId"),
        "transcripts": 0,
        "claude_usd": None,
        "budget_usd": None,
        "priced_usd": run.get("usd"),
        "by_model": by_model,
        "transcript_tokens": tokens,
        "workflow_tokens": 0,
        "workflow_transcript_tokens": 0,
        "pricing_date": run.get("pricingDate") or PRICING_DATE,
        "from_record": True,
    }


def spend_lines(s: Dict[str, Any]) -> List[str]:
    """A short human report of session_spend()."""
    what = f"workflow run {s['run_id']} (session {s['session_id']})" if s.get("run_id") else f"session {s['session_id']}"
    lines = [f"Spend for {what}:"]
    if s.get("from_record"):
        if s.get("priced_usd") is not None:
            per = ", ".join(f"{m} ${u['usd']:.2f}" for m, u in sorted(s["by_model"].items())
                            if u.get("usd") is not None)
            lines.append(f"  ${s['priced_usd']:.2f} from the local run record at {s['pricing_date']} list prices"
                         + (f" ({per})" if per else ""))
        else:
            models = ", ".join(sorted(s["by_model"])) or "the run models"
            lines.append(f"  cost unknown: no list price for {models}")
        return lines
    if s.get("claude_usd") is not None:
        cap = f" of the ${s['budget_usd']:.2f} budget" if s.get("budget_usd") else ""
        scope = " (whole session)" if s.get("run_id") else ""
        lines.append(f"  ${s['claude_usd']:.2f}{cap}: Claude Code's own count{scope}")
    if s.get("priced_usd") is not None:
        per = ", ".join(f"{m} ${u['usd']:.2f}" for m, u in sorted(s["by_model"].items()) if u.get("usd") is not None)
        lines.append(f"  ${s['priced_usd']:.2f} priced from {s['transcripts']} transcript(s) at {s['pricing_date']} list prices ({per})")
    lines += long_prompt_lines(s.get("by_model") or {}, indent="  ")
    if s.get("workflow_tokens") and s.get("workflow_transcript_tokens"):
        ratio = s["workflow_transcript_tokens"] / s["workflow_tokens"]
        lines.append(f"  workflow agents used {s['workflow_transcript_tokens'] / 1e6:.1f}M tokens; the workflow's progress "
                     f"counted {s['workflow_tokens'] / 1e6:.1f}M ({ratio:.0f}x low: it reports final context size, not usage)")
    return lines


def long_prompt_line(name: str, cell: Dict[str, Any]) -> Optional[str]:
    """"<name>: 41% of 812 requests had prompts over 100K tokens (peak 183K), 76% of its cost";
    None when the cell has no request counts (records from before they were kept)."""
    n, n_long = cell.get("requests"), cell.get("longRequests")
    if not isinstance(n, int) or isinstance(n, bool) or not isinstance(n_long, int) or n <= 0:
        return None
    line = (f"{name}: {n_long * 100 / n:.0f}% of {n} requests had prompts over {LONG_PROMPT_TOKENS // 1000}K tokens"
            f" (peak {(cell.get('peakPrompt') or 0) / 1000:.0f}K)")
    usd, long_usd = cell.get("usd"), cell.get("longUsd")
    if isinstance(usd, (int, float)) and isinstance(long_usd, (int, float)) and usd > 0:
        line += f", {long_usd * 100 / usd:.0f}% of its cost"
    return line


def long_prompt_lines(by_model: Dict[str, Dict[str, Any]], indent: str = "") -> List[str]:
    """A header plus one long_prompt_line per model; [] when no model has request counts."""
    lines = [long_prompt_line(m, c) for m, c in sorted(by_model.items()) if isinstance(c, dict)]
    lines = [x for x in lines if x]
    if not lines:
        return []
    head = f"{indent}prompt sizes (over {LONG_PROMPT_TOKENS // 1000}K tokens is the long-context price tier where a model has one):"
    return [head] + [f"{indent}  {x}" for x in lines]


def summarize_report(report: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    r = report if isinstance(report, dict) else {}
    tasks = []
    for t in r.get("tasks") or []:
        review = t.get("review") or {}
        tasks.append({
            "task": str(t.get("task")),
            "ok": bool(t.get("ok")),
            "attempts": t.get("attempts"),
            "review_rounds": review.get("rounds") or 0,
            "verdict": review.get("verdict"),
            "escalations": [e.get("model") for e in t.get("escalations") or [] if isinstance(e, dict)],
            "agent_minutes": t.get("agentMinutes"),
        })
    failed = r.get("failed") or []
    final_gate = r.get("finalGate")
    out = {
        "found": bool(r),
        "into": r.get("into"),
        "merged": [str(x) for x in r.get("merged") or []],
        "failed": [str(f.get("task")) if isinstance(f, dict) else str(f) for f in failed],
        "failed_reasons": {str(f.get("task")): f.get("reason") for f in failed if isinstance(f, dict)},
        "not_started": [str(x) for x in r.get("notStarted") or []],
        "halted": r.get("halted"),
        "halt_reason": r.get("reason"),
        "target_green": r.get("targetGreen"),
        "final_gate_green": final_gate.get("green") if isinstance(final_gate, dict) else None,
        "escalations": sum(len(t["escalations"]) for t in tasks) + len(r.get("fixerEscalations") or []),
        "escalated": r.get("escalated") or [],
        "review_rounds": sum(t["review_rounds"] for t in tasks),
        "workflow_minutes": (r.get("timing") or {}).get("minutes"),
        "agents": r.get("agents"),
        "tasks": tasks,
    }
    # Degraded/fallback/overhead passthrough (5.1, 6.3): additive .get copies so the
    # equity re-run comparison can read them; absent fields stay absent.
    if "degraded" in r:
        out["degraded"] = r.get("degraded")
    for key in ("planFallbacks", "plan_fallbacks"):
        if key in r:
            out[key] = r.get(key)
    if "overhead" in r:
        out["overhead"] = r.get("overhead")
    return out


def collect_agents(progress: Iterable[dict], transcripts: Dict[str, Path], pricing: dict) -> Tuple[List[dict], List[str], int]:
    """Per-agent rows. Usage comes from the agent's transcript when there is one; otherwise the
    workflow's `tokens` (the agent's final context size, not its cumulative usage) priced at the
    input rate, marked as an estimate. Returns (rows, refusals, AskUserQuestion count)."""
    rows, refusals, asked = [], [], 0
    for a in progress or []:
        if not isinstance(a, dict) or a.get("type") != "workflow_agent":
            continue
        aid = a.get("agentId")
        model = normalize_model(a.get("model"))
        row = {"agent_id": aid, "label": a.get("label"), "model": model, "tokens": a.get("tokens"),
               "duration_ms": a.get("durationMs"), "state": a.get("state"), "usage": None, "cost_usd": None, "cost_basis": None}
        tx = transcripts.get(aid) if aid else None
        if tx:
            s = scan_transcript(tx)
            usage = dict.fromkeys(USAGE_KEYS, 0)
            for u in s["usage_by_model"].values():
                for k in USAGE_KEYS:
                    usage[k] += u[k]
            row.update(usage=usage, usage_by_model=s["usage_by_model"], cost_usd=_price_by_model(s["usage_by_model"], pricing), cost_basis="transcript")
            refusals += [f"{a.get('label')}: {x}" for x in s["denials"]]
            asked += s["asked"]
        elif a.get("tokens") is not None:
            row.update(cost_usd=price_usage(model, {"input": a.get("tokens") or 0}, pricing), cost_basis="context-tokens-as-input")
        rows.append(row)
    return rows, refusals, asked


def _cost_summary(agents: List[dict], total_cost_usd: Optional[float], extra: Optional[float] = None) -> Dict[str, Any]:
    bases = {a["cost_basis"] for a in agents if a["cost_basis"]}
    priced = [a["cost_usd"] for a in agents if a["cost_usd"] is not None]
    priced_usd = (sum(priced) + (extra or 0.0)) if (priced or extra is not None) else None
    estimated = "context-tokens-as-input" in bases or any(a["cost_usd"] is None for a in agents)
    basis = ("transcripts" if bases <= {"transcript"} else
             "workflowProgress context tokens priced at the input rate (no usage breakdown; a low estimate)" if bases == {"context-tokens-as-input"}
             else "mixed: transcripts where present, else context tokens priced at the input rate")
    out = {
        "total_cost_usd": total_cost_usd,
        "priced_usd": priced_usd,
        "usd": total_cost_usd if total_cost_usd is not None else priced_usd,
        "source": "claude total_cost_usd" if total_cost_usd is not None else "priced tokens",
        "basis": basis,
        "estimated": estimated if total_cost_usd is None else False,
        "pricing_date": PRICING_DATE,
    }
    if total_cost_usd and priced_usd and not estimated and abs(priced_usd - total_cost_usd) / total_cost_usd > 0.25:
        out["discrepancy"] = f"priced transcripts ${priced_usd:.2f} vs claude total_cost_usd ${total_cost_usd:.2f}"
    return out


def fail_closed_reasons(summary: Dict[str, Any], session: Optional[dict], refusals: List[str], asked: int) -> List[str]:
    reasons = []
    denials = (session or {}).get("permission_denials") or []
    if denials:
        tools = sorted({str(d.get("tool_name")) for d in denials if isinstance(d, dict)})
        reasons.append(f"{len(denials)} permission denial(s) in the session ({', '.join(tools)})")
    if asked:
        reasons.append(f"AskUserQuestion called {asked} time(s): the run needed a human answer")
    if refusals:
        reasons.append(f"{len(refusals)} permission refusal(s) in agent transcripts, e.g. {refusals[0]}")
    for task, reason in (summary.get("failed_reasons") or {}).items():
        if reason and REFUSAL_RE.search(reason):
            reasons.append(f"task {task} failed citing a permission refusal or a needed human decision")
    return reasons


def _git(cwd: Path, *args: str, check: bool = True) -> str:
    p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    if check and p.returncode != 0:
        raise BenchError(f"git {' '.join(args)} failed in {cwd}: {p.stderr.strip()}")
    return p.stdout.strip() if p.returncode == 0 else ""


def collect_session(session_id: str, home: Path, log: Path, pricing: dict) -> Dict[str, Any]:
    session = parse_result_log(log)
    wf = find_workflow_run(home, session_id)
    tx: Dict[str, Path] = {}
    main_tx = None
    for d in home.glob(f"projects/*/{session_id}"):
        for f in d.glob("subagents/**/agent-*.jsonl"):
            tx[f.stem[len("agent-"):]] = f
    for f in home.glob(f"projects/*/{session_id}.jsonl"):
        main_tx = f
    summary = summarize_report((wf or {}).get("result"))
    agents, refusals, asked = collect_agents((wf or {}).get("workflowProgress") or [], tx, pricing)
    main_cost = None
    if main_tx:
        s = scan_transcript(main_tx)
        usage = {k: sum(u[k] for u in s["usage_by_model"].values()) for k in USAGE_KEYS}
        main_cost = _price_by_model(s["usage_by_model"], pricing)
        agents.append({"agent_id": None, "label": "orchestrator session", "model": ", ".join(s["usage_by_model"]) or "?",
                       "tokens": None, "duration_ms": None, "state": None, "usage": usage, "usage_by_model": s["usage_by_model"],
                       "cost_usd": main_cost, "cost_basis": "transcript"})
        refusals += [f"session: {x}" for x in s["denials"]]
        asked += s["asked"]
    cost = _cost_summary(agents, (session or {}).get("total_cost_usd"))
    reasons = fail_closed_reasons(summary, session, refusals, asked)
    tokens_by_model: Dict[str, Dict[str, int]] = {}
    for a in agents:
        for model, u in (a.get("usage_by_model") or {}).items():
            acc = tokens_by_model.setdefault(model, dict.fromkeys(USAGE_KEYS, 0))
            for k in USAGE_KEYS:
                acc[k] += u[k]
    return {
        "session": {k: (session or {}).get(k) for k in ("subtype", "is_error", "num_turns", "duration_ms", "total_cost_usd", "modelUsage", "permission_denials")},
        "workflow_file": (wf or {}).get("_path"),
        "workflow_status": (wf or {}).get("status"),
        "report": summary,
        "agents": agents,
        "tokens_by_model": tokens_by_model,
        "cost": cost,
        "fail_closed": bool(reasons),
        "fail_closed_reasons": reasons,
    }


# ---------------------------------------------------------------- running


def _sh(argv: Sequence[str], cwd: Path, env: Dict[str, str], timeout: Optional[float] = None) -> subprocess.CompletedProcess:
    return subprocess.run(list(argv), cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)


def _terminal_record(runs: Path, since: float) -> bool:
    """Whether a run record written after SINCE has reached a terminal status."""
    if not runs.is_dir():
        return False
    for path in runs.glob("*/record.json"):
        try:
            if path.stat().st_mtime < since:
                continue
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("status") in ("done", "failed", "partial"):
            # The plugin finishes the record just before writing bench-output.json. Waiting for the
            # companion file avoids terminating the CLI between the two writes.
            if data.get("status") == "done" and not (path.parent / "bench-output.json").is_file():
                continue
            return True
    return False


def _run_opencode(
    argv: Sequence[str], cwd: Path, env: Dict[str, str], state: Path, timeout: Optional[float], log: Path
) -> tuple[Optional[int], bool, bool]:
    """Run an OpenCode session until its workflow record closes, not until the CLI stops talking.

    Returns (exit_code, timed_out, stopped_for_record). A model can keep the CLI busy after the
    probe returned; the record is the authority, so terminate once it is terminal.
    """
    runs = state / "runs"
    started = time.time()
    deadline = started + (timeout or 2 * 60 * 60)
    timed_out = False
    stopped_for_record = False
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w", encoding="utf-8") as fh:
        try:
            # A new session lets the cleanup kill OpenCode's `serve --stdio` child too; otherwise a
            # terminated CLI can leave a server behind for the next arm.
            proc = subprocess.Popen(
                list(argv), cwd=str(cwd), env=dict(env), stdout=fh, stderr=subprocess.STDOUT,
                text=True, start_new_session=True,
            )
        except OSError as e:
            raise BenchError(f"could not run {argv[0]}: {e}") from e

        def stop(sig: int) -> None:
            if hasattr(os, "killpg"):
                try:
                    os.killpg(proc.pid, sig)
                    return
                except ProcessLookupError:
                    return
                except OSError:
                    pass
            if sig == signal.SIGTERM:
                proc.terminate()
            else:
                proc.kill()

        try:
            while time.time() < deadline:
                if proc.poll() is not None:
                    break
                if _terminal_record(runs, started):
                    stopped_for_record = True
                    time.sleep(1)  # let the plugin flush result/bench-output/record
                    break
                time.sleep(1)
            if proc.poll() is None:
                if not stopped_for_record:
                    timed_out = True
                stop(signal.SIGTERM)
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    stop(signal.SIGKILL)
                    proc.wait()
        finally:
            if proc.poll() is None:
                stop(signal.SIGKILL)
                proc.wait()
    return proc.returncode, timed_out, stopped_for_record


def _deep_merge(base: Dict[str, Any], extra: Dict[str, Any]) -> Dict[str, Any]:
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = json.loads(json.dumps(value))
    return base


def _merge_ck_config(clone: Path, ck_config: Optional[Dict[str, Any]]) -> None:
    """Deep-merge the bench's `ck_config` into the clone's specs/ck.json (before the setup commit)."""
    if not ck_config:
        return
    path = clone / "specs" / "ck.json"
    data = json.loads(path.read_text()) if path.is_file() else {}
    if not isinstance(data, dict):
        data = {}
    _deep_merge(data, ck_config)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")


# Every harness returns these keys (17.5): the union of what the Claude and OpenCode arms record.
ARM_RESULT_KEYS = frozenset({
    "agents", "agents_settings", "argv", "base", "base_sha", "branch", "ck_version", "ck_version_cmd",
    "clone", "config", "config_order", "cost", "degraded", "exit_code", "fail_closed", "fail_closed_reasons",
    "failure_label", "final_sha", "finished_at", "guard", "harness", "id", "imported_from", "into", "log",
    "notes", "peak_context", "record", "rep", "repo", "report", "retries", "run_args", "run_id", "schema",
    "session", "session_id", "setup_sha", "source", "spec", "spec_settings", "started_at", "throttles",
    "tokens_by_model", "wall_minutes", "workflow_file", "workflow_status",
})


def check_arm_result(result: Dict[str, Any]) -> List[str]:
    """Missing or extra keys of an arm result against the shared shape; empty when it conforms."""
    keys = set(result) if isinstance(result, dict) else set()
    return [f"missing key: {k}" for k in sorted(ARM_RESULT_KEYS - keys)] + \
           [f"extra key: {k}" for k in sorted(keys - ARM_RESULT_KEYS)]


def _complete_arm_result(result: Dict[str, Any]) -> Dict[str, Any]:
    for key in ARM_RESULT_KEYS:
        result.setdefault(key, None)
    return result


def run_arm(cfg: Dict[str, Any], arm: Dict[str, Any], echo: Callable[[str], None] = print) -> Dict[str, Any]:
    """Clone, set up, launch and collect one arm; writes and returns results/<id>.json."""
    spec = next(s for s in cfg["specs"] if s["name"] == arm["spec"])
    conf = next(c for c in cfg["configs"] if c["name"] == arm["config"])
    results_dir, bench_dir = Path(cfg["results_dir"]), Path(cfg["bench_dir"])
    clone = bench_dir / arm["id"]
    env = {**os.environ, **cfg["env"]}
    # subprocess(cwd=...) does not update PWD; OpenCode uses PWD to pick the project location.
    env["PWD"] = str(clone)
    ck = cfg["ck"]
    if clone.exists():
        shutil.rmtree(clone)  # a half-finished earlier attempt
    bench_dir.mkdir(parents=True, exist_ok=True)
    p = subprocess.run(["git", "clone", "-q", "--no-hardlinks", cfg["repo"], str(clone)], capture_output=True, text=True)
    if p.returncode != 0:
        raise BenchError(f"git clone failed: {p.stderr.strip()}")
    base_sha = _git(clone, "rev-parse", "--verify", "-q", f"{cfg['base']}^{{commit}}", check=False) or \
        _git(clone, "rev-parse", "--verify", f"origin/{cfg['base']}^{{commit}}")
    branch = f"bench/{arm['config']}-{arm['rep']}"
    _git(clone, "checkout", "-q", "-b", branch, base_sha)

    version = _sh([*ck, "--version"], clone, env)
    ck_version = (version.stdout or version.stderr).strip().splitlines()[-1] if (version.stdout or version.stderr).strip() else None
    up = _sh([*ck, "upgrade"], clone, env)
    if up.returncode != 0:
        raise BenchError(f"ck upgrade failed in {clone}:\n{up.stdout}{up.stderr}")
    for key, value in conf["agents"].items():
        s = _sh([*ck, "agents", "set", key, str(value), "--project"], clone, env)
        if s.returncode != 0:
            raise BenchError(f"ck agents set {key} {value} failed:\n{s.stdout}{s.stderr}")
    _merge_ck_config(clone, cfg.get("ck_config"))
    if _git(clone, "status", "--porcelain"):
        _git(clone, "add", "-A")
        _git(clone, "-c", "user.name=ck-bench", "-c", "user.email=ck-bench@localhost", "commit", "-qm", f"bench: set up {arm['config']}")
    setup_sha = _git(clone, "rev-parse", "HEAD")

    session_id = str(uuid.uuid4())
    logs = results_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    log = logs / f"{arm['id']}.json"
    argv = [*(cfg["runner"] or ck), "run", arm["spec"], "--output-format", "json", "--session-id", session_id, "--log", str(log), *conf["run_args"]]
    echo(f"▶ {arm['id']}: {' '.join(shlex.quote(a) for a in argv)}  (in {clone})")
    timeout = float(cfg["timeout_minutes"]) * 60 if cfg.get("timeout_minutes") else None
    started = time.time()
    try:
        launched = _sh(argv, clone, env, timeout)
        exit_code, launch_out = launched.returncode, launched.stdout + launched.stderr
    except subprocess.TimeoutExpired as e:
        exit_code, launch_out = None, f"timed out after {timeout}s\n{e.stdout or ''}"
    finished = time.time()
    (logs / f"{arm['id']}.ck-run.txt").write_text(launch_out if isinstance(launch_out, str) else launch_out.decode(errors="replace"))

    collected = collect_session(session_id, claude_home(env), log, cfg["pricing"])
    into = collected["report"].get("into") or f"integrate/{arm['spec']}"
    final_sha = _git(clone, "rev-parse", "--verify", "-q", f"{into}^{{commit}}", check=False) or None
    result = {
        "schema": SCHEMA,
        "source": "run",
        **arm,
        "config_order": [c["name"] for c in cfg["configs"]],
        "spec_settings": {k: spec.get(k) for k in ("hidden_tests", "invariants", "hidden_dest", "invariants_dest", "test_cmd", "task_map")},
        "agents_settings": conf["agents"],
        "run_args": conf["run_args"],
        "ck_version": ck_version,
        "ck_version_cmd": [*ck, "--version"],
        "repo": cfg["repo"],
        "base": cfg["base"],
        "base_sha": base_sha,
        "setup_sha": setup_sha,
        "clone": str(clone),
        "branch": branch,
        "into": into,
        "final_sha": final_sha,
        "argv": argv,
        "session_id": session_id,
        "log": str(log),
        "exit_code": exit_code,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started)),
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(finished)),
        "wall_minutes": round((finished - started) / 60, 3),
        **collected,
    }
    if exit_code is None:
        result["fail_closed"] = True
        result["fail_closed_reasons"].append("timed out")
    results_dir.mkdir(parents=True, exist_ok=True)
    result.setdefault("harness", "claude")
    _complete_arm_result(result)
    (results_dir / f"{arm['id']}.json").write_text(json.dumps(result, indent=2))
    return result


def run_arm_opencode(cfg: Dict[str, Any], arm: Dict[str, Any], echo: Callable[[str], None] = print) -> Dict[str, Any]:
    """Clone, configure and run one OpenCode arm through the workflow bridge.

    The harness writes a probe plugin into the clone; `opencode run --standalone` calls it, and the
    probe calls the `workflow` tool with the same args `/spec/implement` would assemble. The probe
    blocks until the run record closes, so the process exit is a completion signal. Results come from
    the native `ck-opencode-run/1` record and its `bench-output.json` (`ck bench import` shape).
    """
    from .bench_opencode import prepare_probe, workflow_args

    spec = next(s for s in cfg["specs"] if s["name"] == arm["spec"])
    conf = next(c for c in cfg["configs"] if c["name"] == arm["config"])
    results_dir, bench_dir = Path(cfg["results_dir"]), Path(cfg["bench_dir"])
    clone = bench_dir / arm["id"]
    env = {**os.environ, **cfg["env"]}
    # subprocess(cwd=...) does not update PWD; OpenCode uses PWD to pick the project location, so
    # without this its plugin set up in the directory `ck bench run` started in, never the clone.
    env["PWD"] = str(clone)
    ck = cfg["ck"]
    opencode_cfg = cfg.get("opencode") or {}
    package_root = Path(os.path.expanduser(str(opencode_cfg.get("plugin") or os.environ.get("CK_OPENCODE_PLUGIN") or "")))
    if not package_root.is_dir() or not (package_root / "src" / "index.ts").is_file():
        raise BenchError(
            "opencode.plugin (or CK_OPENCODE_PLUGIN) must point at the opencode-claude-kiro package directory"
        )
    package_root = package_root.resolve()
    opencode_bin = str(opencode_cfg.get("bin") or "opencode")
    arm_model = conf.get("model") or opencode_cfg.get("model")
    if not isinstance(arm_model, str) or "/" not in arm_model:
        raise BenchError(f"{arm['config']}: opencode arms need a full `model` like provider/model[#variant]")

    if clone.exists():
        shutil.rmtree(clone)  # a half-finished earlier attempt
    bench_dir.mkdir(parents=True, exist_ok=True)
    p = subprocess.run(["git", "clone", "-q", "--no-hardlinks", cfg["repo"], str(clone)], capture_output=True, text=True)
    if p.returncode != 0:
        raise BenchError(f"git clone failed: {p.stderr.strip()}")
    base_sha = _git(clone, "rev-parse", "--verify", "-q", f"{cfg['base']}^{{commit}}", check=False) or \
        _git(clone, "rev-parse", "--verify", f"origin/{cfg['base']}^{{commit}}")
    branch = f"bench/{arm['config']}-{arm['rep']}"
    _git(clone, "checkout", "-q", "-b", branch, base_sha)

    version = _sh([*ck, "--version"], clone, env)
    ck_version = (version.stdout or version.stderr).strip().splitlines()[-1] if (version.stdout or version.stderr).strip() else None
    for key, value in conf["agents"].items():
        s = _sh([*ck, "agents", "set", key, str(value), "--project"], clone, env)
        if s.returncode != 0:
            raise BenchError(f"ck agents set {key} {value} failed:\n{s.stdout}{s.stderr}")

    # The ck aliases are what the workflow passes; the plugin maps them to the arm's OpenCode ref.
    config_path = clone / "specs" / "ck.json"
    data = json.loads(config_path.read_text()) if config_path.is_file() else {}
    if not isinstance(data, dict):
        data = {}
    _deep_merge(data, cfg.get("ck_config") or {})  # the forced aliases below win over it
    aliases = {name: arm_model for name in ("haiku", "sonnet", "opus", "fable")}
    aliases.update({str(k): str(v) for k, v in (opencode_cfg.get("models") or {}).items()})
    data["opencode"] = {"models": aliases}
    if conf.get("roles"):
        data["opencode"]["roles"] = dict(conf["roles"])
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(data, indent=2) + "\n")

    if _git(clone, "status", "--porcelain"):
        _git(clone, "add", "-A")
        _git(clone, "-c", "user.name=ck-bench", "-c", "user.email=ck-bench@localhost", "commit", "-qm",
             f"bench: set up {arm['config']}")
    setup_sha = _git(clone, "rev-parse", "HEAD")

    # Each arm gets a private OpenCode state directory, outside the clone.
    state_root = bench_dir / "opencode-state" / arm["id"]
    shutil.rmtree(state_root, ignore_errors=True)
    state = state_root / "claude-kiro" / "opencode"
    state.mkdir(parents=True, exist_ok=True)
    # A shell exec shim makes OpenCode's async plugin setup reliable under a pipe-spawned parent;
    # a bare `opencode` command raced it and the warmup model could start before tools registered.
    if "/" not in opencode_bin:
        shim_dir = state_root / "bin"
        shim_dir.mkdir(parents=True, exist_ok=True)
        shim = shim_dir / "opencode"
        shim.write_text(f'#!/bin/sh\nexec {shlex.quote(opencode_bin)} "$@"\n')
        shim.chmod(0o755)
        opencode_bin = str(shim)
    env["XDG_STATE_HOME"] = str(state_root)
    env["CK_RUN_HEADLESS"] = "1"
    env["CK_BENCH_STATE"] = str(state)
    if len(ck) == 1:
        env.setdefault("CK_BIN", ck[0])
    # The probe has its own run cap (default 2 hours): it must not stop a run the bench still allows.
    if cfg.get("timeout_minutes"):
        env.setdefault("CK_BENCH_RUN_CAP_MS", str(int(float(cfg["timeout_minutes"]) * 60_000)))

    args = workflow_args(clone, arm["spec"], ck, env, interactive=False)
    prepare_probe(clone, package_root, args, state)
    exclude = clone / ".git" / "info" / "exclude"
    if exclude.is_file():
        text = exclude.read_text()
        if ".ck/" not in text:
            exclude.write_text(text + ("\n" if text and not text.endswith("\n") else "") + ".ck/\n")

    logs = results_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    log = logs / f"{arm['id']}.opencode.txt"
    timeout = float(cfg["timeout_minutes"]) * 60 if cfg.get("timeout_minutes") else None
    # OpenCode can start the model before an async plugin setup has materialized the agents and
    # registered tools. Warm the location once, then require the setup marker before the real prompt.
    warm_argv = [opencode_bin, "run", "--standalone", "--model", arm_model, "--format", "json",
                 "Use the shell tool to run exactly this command: sleep 30. Then reply READY."]
    echo(f"▶ {arm['id']}: warming the plugin in {clone}")
    try:
        warm = _sh(warm_argv, clone, env, min(120.0, timeout) if timeout else 120.0)
        warm_out = warm.stdout + warm.stderr
        warm_code = warm.returncode
    except FileNotFoundError:
        raise BenchError(f"opencode binary not found: {opencode_bin}") from None
    except subprocess.TimeoutExpired as e:
        warm_out, warm_code = f"warmup timed out\n{e.stdout or ''}{e.stderr or ''}", None
    worker = clone / ".opencode" / "agents" / "ck-worker.md"
    if not worker.is_file():
        log.write_text(warm_out if isinstance(warm_out, str) else str(warm_out))
        raise BenchError(f"the OpenCode plugin did not materialize its agents during warmup; see {log}\n{warm_out[-2000:]}")

    prompt = "First use the shell tool to run exactly this command: sleep 2. Then call bench_run exactly once. It blocks until the workflow finishes; report its JSON result verbatim, then stop. Take no other action: do not fix, merge or land anything, even when the result says a task is blocked or needs a human."
    argv = [opencode_bin, "run", "--standalone", "--model", arm_model, "--format", "json", prompt]
    echo(f"▶ {arm['id']}: {' '.join(shlex.quote(a) for a in argv)}  (in {clone})")
    started = time.time()
    exit_code, timed_out, stopped_for_record = _run_opencode(argv, clone, env, state, timeout, log)
    finished = time.time()
    if stopped_for_record:
        exit_code = 0  # the record is the deliverable; the model's final prose is not
    if timed_out:
        exit_code = None
    launch_out = log.read_text() if log.is_file() else ""
    combined = f"--- warmup (exit {warm_code}) ---\n{warm_out}\n--- run (exit {exit_code}) ---\n{launch_out}"
    log.write_text(combined)

    runs = state / "runs"
    records = [p for p in runs.glob("*/record.json")] if runs.is_dir() else []
    if not records:
        raise BenchError(f"no OpenCode run record under {runs}; see {log}")
    record_path = max(records, key=lambda p: p.stat().st_mtime)
    record = json.loads(record_path.read_text())
    bench_path = record_path.parent / "bench-output.json"
    into = record.get("into") or f"integrate/{arm['spec']}"

    if bench_path.is_file():
        imported = import_output(bench_path, arm["spec"], arm["config"], arm["rep"], cfg.get("pricing") or {},
                                 None, clone, into)
    else:
        imported = {
            "id": arm_id(arm["spec"], arm["config"], arm["rep"]),
            "spec": arm["spec"], "config": arm["config"], "rep": arm["rep"],
            "report": summarize_report(None), "agents": [], "tokens_by_model": {},
            "cost": _cost_summary([], None), "fail_closed": True,
            "fail_closed_reasons": ["the workflow left no bench-output.json"],
            "wall_minutes": round((finished - started) / 60, 3), "workflow_status": record.get("status"),
        }

    final_sha = _git(clone, "rev-parse", "--verify", "-q", f"{into}^{{commit}}", check=False) or None
    started_at = record.get("startedAt")
    ended_at = record.get("endedAt")
    wall_minutes = round((ended_at - started_at) / 60000, 3) if isinstance(started_at, int) and isinstance(ended_at, int) else round((finished - started) / 60, 3)
    guard = record.get("guard") or {}
    result = {
        **imported,
        "schema": SCHEMA,
        "source": "opencode",
        "harness": "opencode",
        **arm,
        "config_order": [c["name"] for c in cfg["configs"]],
        "spec_settings": {k: spec.get(k) for k in ("hidden_tests", "invariants", "hidden_dest", "invariants_dest", "test_cmd", "task_map")},
        "agents_settings": conf["agents"],
        "run_args": [],
        "ck_version": record.get("ckVersion") or ck_version,
        "repo": cfg["repo"], "base": cfg["base"], "base_sha": base_sha, "setup_sha": setup_sha,
        "clone": str(clone), "branch": branch, "into": into, "final_sha": final_sha,
        "argv": argv, "session_id": record.get("runId"), "log": str(log),
        "exit_code": exit_code,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started)),
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(finished)),
        "wall_minutes": wall_minutes,
        "record": str(record_path), "run_id": record.get("runId"),
        "throttles": record.get("throttles", 0), "retries": record.get("retries", 0),
        "degraded": record.get("degraded", []), "failure_label": record.get("failureLabel"),
        "guard": {k: guard.get(k, 0) for k in ("denials", "postCheckCatches", "guardEscalations", "headlessDenials", "prompts")},
    }

    # Native token totals and costs are exact; the imported context-token estimate is the fallback.
    native_agents = record.get("agents") or []
    if native_agents:
        by_model: Dict[str, Dict[str, int]] = {}
        for agent in native_agents:
            resolved = agent.get("resolved") or {}
            model = f"{resolved.get('providerID')}/{resolved.get('id')}" if resolved.get("providerID") and resolved.get("id") else (agent.get("requested") or {}).get("model", "?")
            tokens = agent.get("tokens") or {}
            acc = by_model.setdefault(model, dict.fromkeys(USAGE_KEYS, 0))
            acc["input"] += int(tokens.get("input") or 0)
            acc["output"] += int(tokens.get("output") or 0)
            acc["cacheRead"] += int((tokens.get("cache") or {}).get("read") or 0)
            acc["cacheCreation"] += int((tokens.get("cache") or {}).get("write") or 0)
        result["tokens_by_model"] = by_model
        native_by_session = {agent.get("sessionID"): agent for agent in native_agents if agent.get("sessionID")}
        native_by_label = {agent.get("label"): agent for agent in native_agents if agent.get("label")}
        for row in result.get("agents") or []:
            native = native_by_session.get(row.get("agent_id")) or native_by_label.get(row.get("label"))
            if not native:
                continue
            row["peak_context"] = native.get("peakContext")
            if native.get("cost") is not None:
                row["native_cost_usd"] = native.get("cost")
            if native.get("tokens") is not None:
                row["native_tokens"] = native.get("tokens")
        peaks = [int(agent.get("peakContext") or 0) for agent in native_agents]
        if peaks:
            result["peak_context"] = max(peaks)
        if all(agent.get("cost") is not None for agent in native_agents):
            native_usd = round(sum(float(agent.get("cost") or 0) for agent in native_agents), 6)
            priced = _price_by_model(by_model, cfg.get("pricing") or {})
            free = bool(by_model) and all(bool((rates(model) or {}).get("free")) for model in by_model)
            if native_usd > 0:
                result["cost"] = {**result.get("cost", {}), "usd": native_usd, "source": "opencode sessions",
                                  "basis": "session.get().cost", "estimated": False}
            elif priced is not None:
                # A zero native cost is exact for known free models; for a known paid ref it means
                # the provider did not bill (subscription), so report the list-price equivalent.
                result["cost"] = {**result.get("cost", {}), "usd": priced, "source": "priced tokens",
                                  "basis": "free model ($0.00)" if free else f"list prices ({PRICING_DATE})",
                                  "estimated": not free}
            else:
                # Never turn an unpriced paid model into $0.00 just because the provider reported 0.
                result["cost"] = {**result.get("cost", {}), "usd": None, "source": "unknown",
                                  "basis": "native cost reported 0 for an unpriced model", "estimated": False}

    reasons = result.setdefault("fail_closed_reasons", [])
    if exit_code is None:
        result["fail_closed"] = True
        reasons.append("timed out")
    elif exit_code != 0:
        result["fail_closed"] = True
        reasons.append(f"opencode exited {exit_code}")
    if record.get("status") != "done":
        result["fail_closed"] = True
        reasons.append(f"opencode run status {record.get('status')}")
    if guard.get("denials") or guard.get("postCheckCatches"):
        result["fail_closed"] = True
        reasons.append(f"{guard.get('denials', 0)} guard denial(s), {guard.get('postCheckCatches', 0)} post-check(s)")
    if record.get("failureLabel"):
        result["fail_closed"] = True
        reasons.append(f"failure label: {record.get('failureLabel')}")

    results_dir.mkdir(parents=True, exist_ok=True)
    result.setdefault("harness", "claude")
    _complete_arm_result(result)
    (results_dir / f"{arm['id']}.json").write_text(json.dumps(result, indent=2))
    return result


# ---------------------------------------------------------------- import


def import_output(path: Path, spec: str, config: str, rep: int, pricing: Optional[dict] = None,
                  transcripts: Optional[Path] = None, clone: Optional[Path] = None, ref: Optional[str] = None) -> Dict[str, Any]:
    """Results JSON from an existing workflow output file ({result, workflowProgress, ...})."""
    d = json.loads(Path(path).read_text())
    if not isinstance(d, dict) or "result" not in d:
        raise BenchError(f"{path}: expected a workflow output object with a 'result' key")
    report = d["result"]
    if isinstance(report, str):
        report = json.loads(report)
    summary = summarize_report(report)
    tx = {f.stem[len("agent-"):]: f for f in Path(transcripts).glob("**/agent-*.jsonl")} if transcripts else {}
    agents, refusals, asked = collect_agents(d.get("workflowProgress") or [], tx, pricing or {})
    into = ref or (report or {}).get("into")
    final_sha = None
    if clone and into:
        final_sha = _git(Path(clone), "rev-parse", "--verify", "-q", f"{into}^{{commit}}", check=False) or None
    wall = summary["workflow_minutes"]
    if wall is None and d.get("durationMs"):
        wall = round(d["durationMs"] / 60000, 3)
    reasons = fail_closed_reasons(summary, None, refusals, asked)
    return {
        "schema": SCHEMA,
        "source": "import",
        "imported_from": str(Path(path).resolve()),
        "id": arm_id(spec, config, rep), "spec": spec, "config": config, "rep": rep,
        "config_order": None,
        "spec_settings": None,
        "ck_version": None,
        "clone": str(Path(clone).resolve()) if clone else None,
        "into": into,
        "final_sha": final_sha,
        "exit_code": None,
        "wall_minutes": wall,
        "session": None,
        "workflow_file": str(Path(path).resolve()),
        "workflow_status": d.get("status"),
        "report": summary,
        "agents": agents,
        "tokens_by_model": {},
        "cost": _cost_summary(agents, None),
        "fail_closed": bool(reasons),
        "fail_closed_reasons": reasons,
        "notes": ["imported: not a controlled run (no pinned base, clone or ck version recorded)"],
    }


# ---------------------------------------------------------------- scoring


def bootstrap_ci(clusters: Sequence[Any], stat: Callable[[List[Any]], Optional[float]], n: int = 2000,
                 seed: int = 0, alpha: float = 0.05) -> Tuple[Optional[float], Optional[float]]:
    """Percentile bootstrap resampling whole clusters with replacement."""
    clusters = list(clusters)
    if not clusters:
        return (None, None)
    rng = random.Random(seed)
    k = len(clusters)
    vals = []
    for _ in range(n):
        v = stat([clusters[rng.randrange(k)] for _ in range(k)])
        if v is not None:
            vals.append(v)
    if not vals:
        return (None, None)
    vals.sort()
    lo = vals[int(math.floor(alpha / 2 * (len(vals) - 1)))]
    hi = vals[int(math.ceil((1 - alpha / 2) * (len(vals) - 1)))]
    return (lo, hi)


def run_suite(tree: Path, src: Optional[str], dest: str, cmd: List[str]) -> Optional[Dict[str, Any]]:
    """Copy a pytest suite into the tree at DEST and run it; per-test pass/fail/skip from JUnit XML."""
    if not src:
        return None
    src_p = Path(src)
    if not src_p.exists():
        return {"tests": {}, "error": f"{src} does not exist"}
    target = tree / dest
    if src_p.is_dir():
        shutil.copytree(src_p, target, dirs_exist_ok=True)
    else:
        target.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_p, target / src_p.name)
    with tempfile.TemporaryDirectory(prefix="ck-bench-junit-") as tmp:
        xml = Path(tmp) / "junit.xml"
        p = subprocess.run([*cmd, dest, "-q", "-p", "no:cacheprovider", f"--junitxml={xml}"], cwd=tree, capture_output=True, text=True)
        tests: Dict[str, str] = {}
        if xml.exists():
            for case in ET.parse(xml).getroot().iter("testcase"):
                tid = f"{case.get('classname', '')}::{case.get('name', '')}"
                tags = {c.tag for c in case}
                tests[tid] = "fail" if tags & {"failure", "error"} else "skip" if "skipped" in tags else "pass"
    out: Dict[str, Any] = {"tests": tests, "exit_code": p.returncode}
    if p.returncode not in (0, 1) or not tests:
        out["error"] = (p.stdout + p.stderr)[-2000:]
    return out


def score_tree(result: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    """Overlay the hidden suite and the invariants on the arm's final tree, in a throwaway checkout."""
    clone, sha = result.get("clone"), result.get("final_sha")
    if not clone or not sha or not Path(clone).is_dir():
        return {"hidden": None, "invariants": None, "error": "no final tree (clone or final_sha missing)"}
    with tempfile.TemporaryDirectory(prefix="ck-bench-score-") as tmp:
        tree = Path(tmp) / "tree"
        subprocess.run(["git", "clone", "-q", "--no-hardlinks", "--no-checkout", clone, str(tree)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(tree), "checkout", "-q", "--detach", sha], check=True, capture_output=True)
        hidden = run_suite(tree, spec.get("hidden_tests"), spec.get("hidden_dest") or "tests/ck_bench_hidden", spec.get("test_cmd") or ["python", "-m", "pytest"])
        inv = run_suite(tree, spec.get("invariants"), spec.get("invariants_dest") or "tests/ck_bench_invariants", spec.get("test_cmd") or ["python", "-m", "pytest"])
    return {"hidden": hidden, "invariants": inv}


def task_of(test_id: str, task_map: Dict[str, Any]) -> str:
    """Which task a hidden test belongs to: task_map (substring of the test id, paths may use / and .py),
    else `task<N>` in the test's module or name, else "*" (the spec as a whole)."""
    for pattern, task in (task_map or {}).items():
        norm = pattern.replace("/", ".").removesuffix(".py")
        if pattern in test_id or norm in test_id:
            return str(task)
    m = TASK_RE.search(test_id)
    return m.group(1) if m else "*"


def _mean(xs: List[Optional[float]]) -> Optional[float]:
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _ratio(num: List[Optional[float]], den: List[Optional[float]]) -> Optional[float]:
    pairs = [(a, b) for a, b in zip(num, den) if a is not None and b is not None]
    d = sum(b for _, b in pairs)
    return sum(a for a, _ in pairs) / d if d else None


def score_results(results_dir: Path, cfg: Optional[Dict[str, Any]] = None, seed: int = 0, n_boot: int = 2000,
                  baseline: Optional[str] = None, cluster: str = "task") -> Dict[str, Any]:
    results = []
    for f in sorted(Path(results_dir).glob("*.json")):
        try:
            r = json.loads(f.read_text())
        except json.JSONDecodeError:
            continue
        if isinstance(r, dict) and r.get("schema") == SCHEMA:
            results.append(r)
    if not results:
        raise BenchError(f"no results in {results_dir}")
    spec_cfgs = {s["name"]: s for s in (cfg or {}).get("specs", [])}
    warnings: List[str] = []

    runs = []
    for r in results:
        spec = spec_cfgs.get(r["spec"]) or r.get("spec_settings") or {}
        tree = score_tree(r, spec) if (spec.get("hidden_tests") or spec.get("invariants")) else {"hidden": None, "invariants": None, "error": "no hidden suite configured"}
        if tree.get("error"):
            warnings.append(f"{r['id']}: {tree['error']}")
        for kind in ("hidden", "invariants"):
            if tree.get(kind) and tree[kind].get("error"):
                warnings.append(f"{r['id']} {kind}: {tree[kind]['error'][-300:]}")
        rep = r.get("report") or {}
        runs.append({"result": r, "tree": tree, "spec": r["spec"], "config": r["config"], "task_map": spec.get("task_map") or {},
                     "hidden_configured": bool(spec.get("hidden_tests")), "merged": set(rep.get("merged") or [])})

    # Universe of hidden tests per spec: every test any arm's run reported. A test missing from a run counts as failed.
    universe: Dict[str, set] = {}
    for x in runs:
        if x["tree"].get("hidden"):
            universe.setdefault(x["spec"], set()).update(x["tree"]["hidden"]["tests"])
    for x in runs:
        tests = universe.get(x["spec"]) or set()
        got = (x["tree"].get("hidden") or {}).get("tests") or {}
        closed = x["result"].get("fail_closed")
        status = {t: ("fail" if closed else got.get(t, "fail")) for t in tests}
        counted = [t for t in tests if status[t] != "skip"]
        x["hidden_pass"] = (sum(status[t] == "pass" for t in counted) / len(counted)) if counted and x["hidden_configured"] else None
        units: Dict[str, List[str]] = {}
        for t in counted:
            units.setdefault(task_of(t, x["task_map"]), []).append(t)
        x["units"] = {u: all(status[t] == "pass" for t in ts) for u, ts in units.items()} if x["hidden_configured"] else {}
        x["unit_merged"] = {u: (u in x["merged"]) if u != "*" else bool(x["result"].get("final_sha")) for u in x["units"]}
        x["tasks_passing"] = sum(x["units"].values()) if x["hidden_configured"] else None
        inv = x["tree"].get("invariants")
        x["inv_ok"] = (bool(inv["tests"]) and not inv.get("error") and all(v != "fail" for v in inv["tests"].values())) if inv else None
        x["usd"] = (x["result"].get("cost") or {}).get("usd")
        rep = x["result"].get("report") or {}
        x["planned"] = len(rep.get("merged") or []) + len(rep.get("failed") or []) + len(rep.get("not_started") or [])
        x["n_merged"] = len(rep.get("merged") or [])
        x["escalations"] = rep.get("escalations")
        x["review_rounds"] = rep.get("review_rounds")
        x["wall"] = x["result"].get("wall_minutes")

    order = next((r.get("config_order") for r in results if r.get("config_order")), None) or \
        ([c["name"] for c in cfg["configs"]] if cfg else sorted({r["config"] for r in results}))
    arms_names = [a for a in order if any(x["config"] == a for x in runs)] + sorted({x["config"] for x in runs} - set(order))
    baseline = baseline or arms_names[0]

    def metric(clusters: List[List[dict]], fn: Callable[[List[dict]], Optional[float]]) -> Dict[str, Any]:
        flat = lambda cs: [x for c in cs for x in c]
        lo, hi = bootstrap_ci(clusters, lambda cs: fn(flat(cs)), n=n_boot, seed=seed)
        return {"value": fn(flat(clusters)), "ci": [lo, hi]}

    arms: Dict[str, Any] = {}
    for a in arms_names:
        rs = [x for x in runs if x["config"] == a]
        by_spec: Dict[str, List[dict]] = {}
        for x in rs:
            by_spec.setdefault(x["spec"], []).append(x)
        cl = list(by_spec.values())
        bases = sorted({(x["result"].get("cost") or {}).get("source", "?") + (" (estimated)" if (x["result"].get("cost") or {}).get("estimated") else "") for x in rs})
        arms[a] = {
            "runs": len(rs),
            "specs": len(cl),
            "fail_closed_runs": sum(bool(x["result"].get("fail_closed")) for x in rs),
            "tasks_passing_hidden": sum(x["tasks_passing"] or 0 for x in rs),
            "hidden_pass_rate": metric(cl, lambda xs: _mean([x["hidden_pass"] for x in xs])),
            "invariants_pass_rate": metric(cl, lambda xs: _mean([None if x["inv_ok"] is None else float(x["inv_ok"]) for x in xs])),
            "usd_per_passing_task": metric(cl, lambda xs: _ratio([x["usd"] for x in xs], [x["tasks_passing"] for x in xs])),
            "usd_per_run": metric(cl, lambda xs: _mean([x["usd"] for x in xs])),
            "merged_rate": metric(cl, lambda xs: _ratio([x["n_merged"] for x in xs], [x["planned"] for x in xs])),
            "escalations_per_run": metric(cl, lambda xs: _mean([x["escalations"] for x in xs])),
            "review_rounds_per_run": metric(cl, lambda xs: _mean([x["review_rounds"] for x in xs])),
            "wall_minutes": metric(cl, lambda xs: _mean([x["wall"] for x in xs])),
            "cost_sources": bases,
        }
    all_bases = {b for a in arms.values() for b in a["cost_sources"]}
    if len(all_bases) > 1:
        warnings.append(f"cost comes from different sources across runs ({'; '.join(sorted(all_bases))}): USD comparisons are not like for like")

    paired: Dict[str, Any] = {}
    for a in arms_names:
        if a == baseline:
            continue
        units = []
        for spec in sorted({x["spec"] for x in runs}):
            def per_unit(arm: str) -> Dict[str, List[float]]:
                acc: Dict[str, List[float]] = {}
                for x in runs:
                    if x["config"] == arm and x["spec"] == spec:
                        for u, ok in x["units"].items():
                            if x["unit_merged"].get(u):
                                acc.setdefault(u, []).append(float(ok))
                return acc
            mine, base = per_unit(a), per_unit(baseline)
            for u in sorted(set(mine) & set(base)):
                units.append({"spec": spec, "task": u, "diff": _mean(mine[u]) - _mean(base[u])})
        if cluster == "spec":
            groups: Dict[str, List[dict]] = {}
            for u in units:
                groups.setdefault(u["spec"], []).append(u)
            ucl = list(groups.values())
        else:
            ucl = [[u] for u in units]
        flat_mean = lambda cs: _mean([u["diff"] for c in cs for u in c])
        lo, hi = bootstrap_ci(ucl, flat_mean, n=n_boot, seed=seed)
        cost_pairs = []
        for spec in sorted({x["spec"] for x in runs}):
            ca = _mean([x["usd"] for x in runs if x["config"] == a and x["spec"] == spec])
            cb = _mean([x["usd"] for x in runs if x["config"] == baseline and x["spec"] == spec])
            if ca is not None and cb is not None:
                cost_pairs.append([ca - cb])
        clo, chi = bootstrap_ci(cost_pairs, lambda cs: _mean([c[0] for c in cs]), n=n_boot, seed=seed)
        paired[a] = {
            "baseline": baseline,
            "units": len(units),
            "cluster": cluster,
            "hidden_pass_diff": {"value": flat_mean(ucl), "ci": [lo, hi]},
            "usd_per_run_diff_by_spec": {"value": _mean([c[0] for c in cost_pairs]), "ci": [clo, chi], "specs": len(cost_pairs)},
            "per_task": units,
        }

    per_run = [{
        "id": x["result"]["id"], "spec": x["spec"], "config": x["config"], "rep": x["result"].get("rep"),
        "fail_closed": bool(x["result"].get("fail_closed")), "hidden_pass": x["hidden_pass"], "tasks_passing": x["tasks_passing"],
        "units": x["units"], "invariants_ok": x["inv_ok"], "usd": x["usd"], "merged": sorted(x["merged"]), "wall_minutes": x["wall"],
        "hidden_tests": (x["tree"].get("hidden") or {}).get("tests"), "invariant_tests": (x["tree"].get("invariants") or {}).get("tests"),
    } for x in runs]
    return {"seed": seed, "bootstrap": n_boot, "baseline": baseline, "arms": arms, "paired": paired, "runs": per_run, "warnings": warnings}


def _fmt(m: Any, kind: str = "num") -> str:
    def one(v: Optional[float]) -> str:
        if v is None:
            return "–"
        return f"{v * 100:.0f}%" if kind == "pct" else f"${v:.2f}" if kind == "usd" else f"{v:.2f}"
    if isinstance(m, dict):
        lo, hi = m.get("ci") or [None, None]
        ci = f" [{one(lo)}, {one(hi)}]" if lo is not None and (lo != m.get("value") or hi != m.get("value")) else ""
        return one(m.get("value")) + ci
    return str(m)


def score_markdown(score: Dict[str, Any]) -> str:
    lines = [
        "# ck bench score", "",
        f"95% percentile bootstrap CIs ({score['bootstrap']} resamples, seed {score['seed']}); arm metrics resample specs, "
        "paired differences resample tasks. Fail-closed runs score 0 on the hidden suite.", "",
        "| arm | runs | specs | fail-closed | hidden pass rate | tasks passing hidden | USD / passing task | USD / run | merged rate | escalations / run | review rounds / run | wall min | invariants |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for name, a in score["arms"].items():
        lines.append(" | ".join([
            f"| {name}", str(a["runs"]), str(a["specs"]), str(a["fail_closed_runs"]),
            _fmt(a["hidden_pass_rate"], "pct"), str(a["tasks_passing_hidden"]), _fmt(a["usd_per_passing_task"], "usd"),
            _fmt(a["usd_per_run"], "usd"), _fmt(a["merged_rate"], "pct"), _fmt(a["escalations_per_run"]),
            _fmt(a["review_rounds_per_run"]), _fmt(a["wall_minutes"]), _fmt(a["invariants_pass_rate"], "pct"),
        ]) + " |")
    if score["paired"]:
        lines += ["", f"## Paired against {score['baseline']} (tasks both arms merged)", "",
                  "| arm | tasks | hidden pass diff | USD / run diff (by spec) |", "|---|---|---|---|"]
        for name, p in score["paired"].items():
            lines.append(f"| {name} | {p['units']} | {_fmt(p['hidden_pass_diff'])} | {_fmt(p['usd_per_run_diff_by_spec'], 'usd')} |")
    if score["warnings"]:
        lines += ["", "## Warnings", ""] + [f"- {w}" for w in score["warnings"]]
    return "\n".join(lines) + "\n"
