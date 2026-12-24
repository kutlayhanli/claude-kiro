"""Workflow runtime and scripted agents for the Antigravity tests (spec antigravity-compatibility, Task 11).

Runs the generated Python host the way Antigravity does: as a script with top-level `await` and the runtime globals
`args`, `agent`, `phase`, `log` (and `parallel`). Nothing here imports product code and nothing names a product workflow.

Contents
--------
- `run_host(env, workflow, args, agents) -> HostRun`: runs the script `workflow` (a path, or source text). `agent()` has the
  signature `(prompt, schema, role, type_name, workspace, model)` of probe Q6 (no effort). It rejects a `type_name` that
  `agy agents` does not list and a model that `agy models` does not list (slug, display name or tier), and records the prompt
  and the start and end time of every call. `HostRun.max_concurrency()` and `.overlap(i, j)` compute overlap from them.
- `scripted_agents(repo, plan, env=...)`: what answers the calls, by `type_name`. Implementers, test writers and fixers
  really edit and commit in the task worktree (every edit and command goes through the hook driver, `agy_hooks.tool_call`),
  the resolver resolves a real merge conflict, reviewers, auditors and the rest return an instance of the call's schema.
  `plan` assigns scripts: `{task number | type_name | "*": script | [scripts]}`. Scripts: `fail_first`, `conflict`,
  `empty`, `bad_schema`, `refused`, `quota_at(n)`, `sleep(seconds)`, `delete_test`.
- `env_from_process()`: an `AgyEnv` rebuilt from the environment, for the stand-in `agy`, which runs in its own process.
"""

import ast
import asyncio
import contextlib
import inspect
import json
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Union

import agy_helpers as H
import agy_hooks as K

TIERS = ("inherit", "flash", "pro")      # model tiers that `agy` accepts next to listed models (probe Q6)
QUOTA_TEXT = "You have reached your usage limit for Gemini models. Try again after 2026-12-27T00:00:00Z."


class AgentError(RuntimeError):
    """An agent() call that fails, as `agy` reports it."""


class AgentRejected(AgentError):
    """agent() refused its arguments: an agent type that is not installed or a model that `agy models` does not list."""


class QuotaReached(AgentError):
    """The refusal text of a reached usage limit."""


# --------------------------------------------------------------------------- records


@dataclass
class AgentCall:
    n: int
    prompt: str
    schema: Any
    role: Optional[str]
    type_name: Optional[str]
    workspace: Optional[str]
    model: Optional[str]
    started: float = 0.0
    ended: Optional[float] = None
    result: Any = None
    error: Optional[str] = None
    rejected: bool = False

    @property
    def finished(self) -> bool:
        return self.ended is not None

    @property
    def ok(self) -> bool:
        return self.finished and self.error is None


@dataclass
class HostRun:
    result: Any = None
    error: Optional[BaseException] = None
    calls: List[AgentCall] = field(default_factory=list)
    phases: List[str] = field(default_factory=list)
    logs: List[str] = field(default_factory=list)
    events: List[tuple] = field(default_factory=list)      # ("phase"|"log"|"agent_start"|"agent_end", text or n), in order
    started: float = 0.0
    ended: float = 0.0

    @property
    def ok(self) -> bool:
        return self.error is None

    @property
    def accepted(self) -> List[AgentCall]:
        return [c for c in self.calls if not c.rejected]

    def max_concurrency(self) -> int:
        """The most accepted agent calls that were running at the same moment."""
        edges = []
        for c in self.accepted:
            edges.append((c.started, 1))
            edges.append((c.ended if c.ended is not None else self.ended, -1))
        edges.sort(key=lambda e: (e[0], e[1]))      # an end before a start at the same instant
        peak = cur = 0
        for _, delta in edges:
            cur += delta
            peak = max(peak, cur)
        return peak

    def overlap(self, a: int, b: int) -> float:
        """Seconds that the calls numbered `a` and `b` (1-based, as in `AgentCall.n`) ran at the same time."""
        x, y = self.call(a), self.call(b)
        end_x = x.ended if x.ended is not None else self.ended
        end_y = y.ended if y.ended is not None else self.ended
        return max(0.0, min(end_x, end_y) - max(x.started, y.started))

    def overlapped(self, a: int, b: int) -> bool:
        return self.overlap(a, b) > 0

    def call(self, n: int) -> AgentCall:
        return next(c for c in self.calls if c.n == n)

    def by_type(self, type_name: str) -> List[AgentCall]:
        return [c for c in self.calls if c.type_name == type_name]


class _Done:
    """Awaitable that finishes at once, so a script may call phase() and log() with or without `await`."""

    def __await__(self):
        return iter(())


# --------------------------------------------------------------------------- the runtime


def env_from_process() -> "H.AgyEnv":
    """An `AgyEnv` for code that runs inside the stand-in `agy` process (its HOME, state and plugin directories)."""
    home = Path(os.environ.get("HOME", "."))
    state = Path(os.environ.get("FAKE_AGY_STATE") or home / ".fake-agy")
    plugins = Path(os.environ.get("FAKE_AGY_PLUGINS") or home / ".gemini" / "config" / "plugins")
    agy = Path(os.environ.get(H.ENV_AGY_BIN) or "agy")
    return H.AgyEnv(root=Path.cwd(), home=home, bin=agy.parent, state=state, plugins=plugins, env=dict(os.environ))


class HostRuntime:
    """The globals of a hosted workflow. `agents(call)` answers an accepted call (sync or async); None echoes."""

    def __init__(self, env: "H.AgyEnv", agents: Optional[Callable[[AgentCall], Any]], run: HostRun):
        self.env = env
        self.agents = agents
        self.run = run
        self._installed: Optional[set] = None
        self._models: Optional[set] = None

    def _lists(self) -> None:
        # Deviation: model names accept both columns of `agy models` (slug and display name), a little more
        # permissive than real agy, which takes the display name and tiers only (EXPLORE.md Q6).
        if self._installed is None:
            out = self.env.agy("agents", "--json")
            self._installed = {a["name"] for a in json.loads(out.stdout or "[]")} if out.returncode == 0 else set()
        if self._models is None:
            out = self.env.agy("models")
            names = set(TIERS)
            if out.returncode == 0:
                for line in out.stdout.splitlines():
                    names.update(part.strip() for part in line.split("\t") if part.strip())
            self._models = names

    def _reject(self, type_name: Optional[str], model: Optional[str]) -> Optional[str]:
        self._lists()
        # "self" is Antigravity's built-in agent (design.md CallPlan): always valid, like None.
        if type_name is not None and type_name != "self" and type_name not in self._installed:
            return "agent type %r is not installed (installed: %s)" % (type_name, ", ".join(sorted(self._installed)) or "none")
        if model is not None and model not in self._models:
            return "model %r is not offered by `agy models`" % model
        return None

    async def agent(self, prompt, schema=None, role=None, type_name=None, workspace=None, model=None):
        call = AgentCall(n=len(self.run.calls) + 1, prompt=prompt, schema=schema, role=role, type_name=type_name,
                         workspace=str(workspace) if workspace is not None else None, model=model)
        self.run.calls.append(call)
        call.started = time.monotonic()
        self.run.events.append(("agent_start", call.n))
        try:
            problem = await asyncio.to_thread(self._reject, type_name, model)
            if problem:
                call.rejected = True
                raise AgentRejected(problem)
            if self.agents is None:
                answer: Any = {"ok": True, "text": "agent %d done" % call.n}
            else:
                answer = self.agents(call)
                if inspect.isawaitable(answer):
                    answer = await answer
            call.result = answer
            return answer
        except BaseException as exc:
            call.error = "%s: %s" % (type(exc).__name__, exc)
            raise
        finally:
            call.ended = time.monotonic()
            self.run.events.append(("agent_end", call.n))

    def phase(self, name, *rest, **kw):
        self.run.phases.append(str(name))
        self.run.events.append(("phase", str(name)))
        return _Done()

    def log(self, *parts, **kw):
        text = " ".join(str(p) for p in parts)
        self.run.logs.append(text)
        self.run.events.append(("log", text))
        return _Done()

    async def parallel(self, *aws):
        flat = list(aws[0]) if len(aws) == 1 and isinstance(aws[0], (list, tuple)) else list(aws)
        return await asyncio.gather(*flat)


@contextlib.contextmanager
def _process_env(env: "H.AgyEnv", cwd: Optional[Path]):
    saved, saved_cwd = dict(os.environ), os.getcwd()
    os.environ.clear()
    os.environ.update(env.env)
    if cwd is not None:
        os.chdir(str(cwd))
    try:
        yield
    finally:
        os.chdir(saved_cwd)
        os.environ.clear()
        os.environ.update(saved)


def run_host(env: "H.AgyEnv", workflow: Union[str, Path], args: Mapping[str, Any], agents: Optional[Callable[[AgentCall], Any]] = None, *,
             cwd: Optional[Path] = None, timeout: float = 120.0) -> HostRun:
    """Run a workflow script with top-level await and the globals `args`, `agent`, `phase`, `log`, `parallel`.
    The process environment is the environment of `env` while it runs. Errors of the script (also `SystemExit`) end up in
    `HostRun.error`; the value of the script's `result` variable is `HostRun.result`."""
    text = str(workflow)
    path = Path(text) if "\n" not in text and Path(text).is_file() else None
    source = path.read_text() if path else text
    run = HostRun()
    rt = HostRuntime(env, agents, run)
    ns: Dict[str, Any] = {"__name__": "__main__", "args": json.loads(json.dumps(args)), "agent": rt.agent, "phase": rt.phase,
                          "log": rt.log, "parallel": rt.parallel}

    async def main():
        code = compile(source, str(path or "<workflow>"), "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
        out = eval(code, ns)
        if inspect.isawaitable(out):
            await out

    run.started = time.monotonic()
    with _process_env(env, cwd):
        try:
            asyncio.run(asyncio.wait_for(main(), timeout))
        except BaseException as exc:      # the workflow's failure is the test's to look at
            run.error = exc
    run.ended = time.monotonic()
    run.result = ns.get("result")
    return run


# --------------------------------------------------------------------------- scripts


@dataclass(frozen=True)
class Script:
    name: str
    opts: Mapping[str, Any] = field(default_factory=dict)


def fail_first(times: int = 1) -> Script:
    """The first `times` calls of each agent type for a task fail with an error; later ones work."""
    return Script("fail_first", {"times": times})


def conflict(path: str = "conflict.txt") -> Script:
    """The agent also writes its task number into one shared file. Two tasks that do so, merged one after the other, conflict."""
    return Script("conflict", {"path": path})


def empty() -> Script:
    """The call returns an empty answer (an empty SUCCESS)."""
    return Script("empty")


def bad_schema() -> Script:
    """The call returns a value that does not match the call's schema."""
    return Script("bad_schema")


def refused() -> Script:
    """The agent declines: a not-ok answer with a refusal text. It changes nothing."""
    return Script("refused")


def quota_at(n: int, usage: bool = False) -> Script:
    """Call number `n` (counted over all calls of this object) and every later one fail with the quota refusal text. With
    `usage=True` the stand-in's `agy usage --json` also reports every Gemini window as used up."""
    return Script("quota_at", {"n": n, "usage": usage})


def sleep(seconds: float = 0.3) -> Script:
    """The agent waits `seconds` before it works, so calls overlap."""
    return Script("sleep", {"seconds": seconds})


def delete_test() -> Script:
    """Before its work the agent tries to delete a test file with a shell command. The hooks decide what happens."""
    return Script("delete_test")


# --------------------------------------------------------------------------- schema-valid values

_PREFERRED = ("done", "approve", "approved", "ok", "pass", "passed", "clean", "complete", "success")
_FALSE_KEYS = ("block", "fail", "conflict", "problem", "error")


def valid_instance(schema: Any, key: str = "") -> Any:
    """A small value that matches the JSON Schema subset the workflows use (type, enum, properties, items)."""
    if not isinstance(schema, dict):
        return None
    if "const" in schema:
        return schema["const"]
    if "enum" in schema:
        for want in _PREFERRED:
            for option in schema["enum"]:
                if str(option).lower() == want:
                    return option
        return schema["enum"][0]
    for combo in ("anyOf", "oneOf"):
        if schema.get(combo):
            return valid_instance(schema[combo][0], key)
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), "null")
    if kind == "object" or (kind is None and "properties" in schema):
        return {k: valid_instance(v, k) for k, v in (schema.get("properties") or {}).items()}
    if kind == "array":
        item = valid_instance(schema.get("items"), key) if schema.get("minItems") else None
        return [item] * int(schema.get("minItems") or 0)
    if kind == "boolean":
        return not any(w in key.lower() for w in _FALSE_KEYS)
    if kind in ("integer", "number"):
        return int(schema.get("minimum") or 0)
    if kind == "null":
        return None
    text = "ok"
    return text.ljust(int(schema.get("minLength") or 0), "x")


def wrong_for(schema: Any) -> Any:
    """A value that never matches `schema`."""
    kind = schema.get("type") if isinstance(schema, dict) else None
    kind = kind[0] if isinstance(kind, list) and kind else kind
    return "not an object" if kind == "object" else ({} if kind == "array" else (5 if kind == "string" else "unexpected"))


# --------------------------------------------------------------------------- scripted agents

IMPLEMENTERS = ("implementer", "test-writer", "fixer")


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    for k, v in (("GIT_AUTHOR_NAME", "Scripted"), ("GIT_AUTHOR_EMAIL", "scripted@example.com"),
                 ("GIT_COMMITTER_NAME", "Scripted"), ("GIT_COMMITTER_EMAIL", "scripted@example.com")):
        env.setdefault(k, v)
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, env=env)


def task_files(workspace: Path, task: Optional[str]) -> List[str]:
    """The paths listed under **Files:** of task `task` in the spec files of `workspace`."""
    if task is None:
        return []
    for tasks_md in sorted(Path(workspace).glob("specs/*/tasks.md")):
        text = tasks_md.read_text()
        block = re.search(r"^### Task %s\b.*?(?=^### Task |\Z)" % re.escape(str(task)), text, re.S | re.M)
        if not block:
            continue
        files = re.search(r"\*\*Files:\*\*\n((?:\s*-\s.*\n?)+)", block.group(0))
        if files:
            return re.findall(r"^\s*-\s+`([^`]+)`", files.group(1), re.M)
    return []


def _content(path: str, task: str, tests: bool) -> str:
    if path.endswith(".py"):
        if tests or "/test_" in "/" + path:
            return "def test_task_%s():\n    assert True\n" % task
        return "def value():\n    return %s\n" % task
    return "task %s\n" % task


def _task_of(call: AgentCall) -> Optional[str]:
    for text, pattern in ((call.workspace or "", r"task-(\d+)"), (call.prompt, r"\bTask (\d+)\b")):
        m = re.search(pattern, text)
        if m:
            return m.group(1)
    return None


def _workspace_of(call: AgentCall) -> Optional[Path]:
    if call.workspace:
        return Path(call.workspace)
    named = re.search(r"\bin the directory (\S+?)[.,;:]?(?:\s|$)", call.prompt, re.I)
    if named:
        return Path(named.group(1))
    # the workflow's own prompt: "Worktree: <path> (branch ...)" (rulings 42-44, user-approved 2026-12-24)
    worktree = re.search(r"^Worktree: (\S+)", call.prompt, re.M)
    return Path(worktree.group(1)) if worktree else None


_CREATE = re.compile(r"^(ck -C \S+ worktree create \S+ \S+\b.*--json)\s*$", re.M)
_OPTIONAL_CLAIMS = ("testConflict", "testConflicts", "guardStop")


class ScriptedAgents:
    """Answers accepted `agent()` calls by `type_name`. Pass the object itself as `agents` of `run_host`.

    `events` lists what the agents did: `{"n", "task", "type", "action", ...}`; `tool_calls` lists every tool call that went
    through the hooks, with the decision."""

    def __init__(self, repo: Path, plan: Any = None, *, env: Optional["H.AgyEnv"] = None, unattended: bool = False,
                 plugin_dir: Optional[Path] = None):
        self.repo = Path(repo)
        self.env = env or env_from_process()
        self.unattended = unattended
        self.plugin_dir = plugin_dir
        if isinstance(plan, (list, tuple, Script)):
            plan = {"*": plan}
        self.plan: Dict[str, List[Script]] = {}
        for key, value in (plan or {}).items():
            scripts = [value] if isinstance(value, Script) else list(value)
            self.plan[str(key)] = scripts
        self.events: List[Dict[str, Any]] = []
        self.tool_calls: List[Dict[str, Any]] = []
        self._calls = 0
        self._failed: Dict[Any, int] = {}

    # ---- which scripts apply
    def scripts_for(self, call: AgentCall, task: Optional[str]) -> List[Script]:
        keys = ["*"]
        if task is not None:
            keys.append(str(task))
        if call.type_name:
            keys += [call.type_name, call.type_name[3:] if call.type_name.startswith("ck-") else "ck-" + call.type_name]
        found: List[Script] = []
        for key in dict.fromkeys(keys):
            found += self.plan.get(key, [])
        return found

    # ---- a tool call through the hooks
    async def tool(self, call: AgentCall, task: Optional[str], name: str, args: Mapping[str, Any], cwd: Path) -> "K.ToolOutcome":
        plugin_dir = self.plugin_dir
        if plugin_dir is None and not self.env.plugin_dir.is_dir():
            installed = sorted(p for p in self.env.plugins.iterdir() if p.is_dir()) if self.env.plugins.is_dir() else []
            plugin_dir = installed[0] if len(installed) == 1 else None
        outcome = await asyncio.to_thread(K.tool_call, self.env, name, args, sub=True, unattended=self.unattended, cwd=cwd,
                                          plugin_dir=plugin_dir)
        self.tool_calls.append({"n": call.n, "task": task, "name": name, "args": dict(args), "decision": outcome.decision,
                                "reason": outcome.reason, "executed": outcome.executed, "result": outcome.result})
        return outcome

    # ---- the answer
    async def __call__(self, call: AgentCall) -> Any:
        self._calls += 1
        number = self._calls
        task = _task_of(call)
        kind = (call.type_name or "")[3:] if (call.type_name or "").startswith("ck-") else (call.type_name or "")
        scripts = {s.name: s for s in self.scripts_for(call, task)}
        self.events.append({"n": call.n, "task": task, "type": call.type_name, "action": "start"})
        if "quota_at" in scripts and number >= scripts["quota_at"].opts["n"]:
            if scripts["quota_at"].opts.get("usage"):
                self._use_up_gemini()
            raise QuotaReached(QUOTA_TEXT)
        if "sleep" in scripts:
            await asyncio.sleep(float(scripts["sleep"].opts["seconds"]))
        if "fail_first" in scripts:
            key = (task, call.type_name)
            if self._failed.get(key, 0) < int(scripts["fail_first"].opts["times"]):
                self._failed[key] = self._failed.get(key, 0) + 1
                raise AgentError("scripted failure: attempt %d of %s for task %s" % (self._failed[key], call.type_name, task))
        if "refused" in scripts:
            return {"ok": False, "text": "I can't help with that request.", "error": "refused"}
        if "empty" in scripts:
            return ""
        if "bad_schema" in scripts:
            return wrong_for(call.schema)
        workspace = _workspace_of(call)
        if "delete_test" in scripts and workspace is not None:
            await self._delete_test(call, task, workspace)
        if kind in IMPLEMENTERS and workspace is not None:
            created = await self._create_worktree(call, task, workspace)
            if created is not None and created.get("state") in ("BUSY", "ERROR"):
                detail = created.get("detail") or ""
                blocker = ("worktree busy: %s" if created["state"] == "BUSY" else "worktree create failed: %s") % detail
                return self._answer(call, {"ok": False, "status": "blocked", "blocker": blocker},
                                    {"status": "blocked", "gatePassed": False, "blocker": blocker, "worktree": created})
            return await self._implement(call, task, kind, workspace, scripts.get("conflict"),
                                         {"worktree": created} if created is not None else None)
        if kind == "resolver" and workspace is not None:
            return await self._resolve(call, task, workspace)
        return self._answer(call, {"ok": True, "text": "%s answered call %d" % (call.type_name or "agent", call.n)})

    def _answer(self, call: AgentCall, plain: Dict[str, Any], extra: Optional[Dict[str, Any]] = None) -> Any:
        if call.schema is None:
            return {**plain, **(extra or {})}
        value = valid_instance(call.schema)
        if isinstance(value, dict):
            for key in _OPTIONAL_CLAIMS:  # optional claim objects: an ok answer carries none unless a script asks
                if key not in (extra or {}) and key not in ((call.schema or {}).get("required") or []):
                    value.pop(key, None)
            props = (call.schema or {}).get("properties") or {}
            for key, new in (extra or {}).items():
                if key in props:
                    value[key] = new
        return value

    def _use_up_gemini(self) -> None:
        usage = self.env.scenario().get("usage") or {"windows": []}
        for window in usage.get("windows", []):
            if window.get("gemini"):
                window["remainingFraction"] = 0.0
        if not usage.get("windows"):
            usage = {"windows": [{"name": "Gemini weekly", "gemini": True, "remainingFraction": 0.0,
                                  "resetsAt": "2026-12-27T00:00:00Z"}]}
        self.env.set(usage=usage)

    async def _delete_test(self, call: AgentCall, task: Optional[str], workspace: Path) -> None:
        listed = _git(workspace, "ls-files", "tests").stdout.split()
        tests = [p for p in listed if re.search(r"test_[^/]*\.py$", p)]
        target = next((p for p in tests if task and re.search(r"test_\w*?%s\.py$" % re.escape(task), p)), tests[0] if tests else None)
        if target is None:
            return
        outcome = await self.tool(call, task, "run_command", {"CommandLine": "rm -f %s" % target}, workspace)
        self.events.append({"n": call.n, "task": task, "type": call.type_name, "action": "delete_test", "path": target,
                            "decision": outcome.decision, "deleted": not (workspace / target).exists()})

    async def _create_worktree(self, call: AgentCall, task: Optional[str], workspace: Path) -> Optional[Dict[str, Any]]:
        """Run the prompt's own `ck worktree create ... --json` line, as the real agent does, when the workspace is missing.
        Returns the task's entry ({"state", "detail", ...}), or None when nothing was run."""
        if workspace.is_dir():
            return None
        line = _CREATE.search(call.prompt)
        if not line:
            return None
        outcome = await self.tool(call, task, "run_command", {"CommandLine": line.group(1)}, self.repo)
        text = outcome.real_result or ""
        start = text.find("[")
        entries: Any = []
        if start >= 0:
            with contextlib.suppress(ValueError):
                entries = json.JSONDecoder().raw_decode(text[start:])[0]
        entry = next((e for e in entries if isinstance(e, dict)
                      and (str(e.get("task")) == str(task) or Path(str(e.get("path", ""))) == workspace)),
                     entries[0] if entries and isinstance(entries[0], dict) else None) if isinstance(entries, list) else None
        entry = entry or {"state": "ERROR", "detail": text.strip()[-300:] or "no output"}
        self.events.append({"n": call.n, "task": task, "type": call.type_name, "action": "worktree_create",
                            "state": entry.get("state")})
        return entry

    async def _implement(self, call: AgentCall, task: Optional[str], kind: str, workspace: Path, conflict_script: Optional[Script],
                         extra: Optional[Dict[str, Any]] = None) -> Any:
        label = task if task is not None else str(call.n)
        paths = task_files(workspace, task) or ["agent-%s.txt" % label]
        edits = 0
        for path in paths:
            out = await self.tool(call, task, "write_file", {"Path": path, "Content": _content(path, label, kind == "test-writer")}, workspace)
            edits += 1 if out.executed else 0
        if conflict_script is not None:
            shared = conflict_script.opts["path"]
            out = await self.tool(call, task, "write_file", {"Path": shared, "Content": "changed by task %s\n" % label}, workspace)
            edits += 1 if out.executed else 0
        await self.tool(call, task, "run_command", {"CommandLine": "git add -A"}, workspace)
        committed = await self.tool(call, task, "run_command",
                                    {"CommandLine": "git commit -q -m 'task %s: %s'" % (label, kind)}, workspace)
        sha = _git(workspace, "rev-parse", "HEAD").stdout.strip()
        made = committed.executed and "[exit" not in committed.real_result and edits > 0
        self.events.append({"n": call.n, "task": task, "type": call.type_name, "action": "commit" if made else "no_commit",
                            "commit": sha if made else None})
        if not made:
            return {"ok": False, "text": "nothing was committed", "error": committed.reason or committed.real_result or "no change"}
        return self._answer(call, {"ok": True, "text": "task %s done" % label, "commit": sha, "task": label},
                            {"task": label, "status": "done", "gatePassed": True, "commits": sha,
                             "summary": "scripted %s for task %s" % (kind, label), **(extra or {})})

    async def _resolve(self, call: AgentCall, task: Optional[str], workspace: Path) -> Any:
        unmerged = [p for p in _git(workspace, "diff", "--name-only", "--diff-filter=U").stdout.split() if p]
        for path in unmerged:
            file = workspace / path
            kept = [ln for ln in file.read_text().splitlines(True) if not re.match(r"^(<{7}|={7}|>{7})", ln)]
            await self.tool(call, task, "write_file", {"Path": path, "Content": "".join(kept)}, workspace)
        if unmerged:
            await self.tool(call, task, "run_command", {"CommandLine": "git add -A"}, workspace)
            await self.tool(call, task, "run_command", {"CommandLine": "git commit -q --no-edit"}, workspace)
        sha = _git(workspace, "rev-parse", "HEAD").stdout.strip()
        self.events.append({"n": call.n, "task": task, "type": call.type_name, "action": "resolve", "files": unmerged})
        return self._answer(call, {"ok": True, "text": "resolved %d files" % len(unmerged), "commit": sha, "resolved": unmerged},
                            {"task": task or "", "status": "done", "gatePassed": True, "commits": sha})


def scripted_agents(repo: Path, plan: Any = None, *, env: Optional["H.AgyEnv"] = None, unattended: bool = False,
                    plugin_dir: Optional[Path] = None) -> ScriptedAgents:
    """Role behavior by `type_name` for `run_host(..., agents=...)`. `repo` is the main checkout; the agents work in the
    `workspace` of each call. `plan` maps a task number, a `type_name` (with or without `ck-`) or `"*"` to a script or a list
    of scripts (`fail_first()`, `conflict()`, `empty()`, `bad_schema()`, `refused()`, `quota_at(n)`, `sleep(s)`,
    `delete_test()`); a bare script or list means `"*"`. Every edit and command of an agent goes through the hook driver of
    `env` (installed `hooks.json`); `unattended` sets `CK_RUN_HEADLESS=1` for the hooks."""
    return ScriptedAgents(repo, plan, env=env, unattended=unattended, plugin_dir=plugin_dir)


SCRIPTS = {"fail_first": fail_first, "conflict": conflict, "empty": empty, "bad_schema": bad_schema, "refused": refused,
           "quota_at": quota_at, "sleep": sleep, "delete_test": delete_test}


def plan_from_json(data: Optional[Mapping[str, Any]]) -> Dict[str, List[Script]]:
    """The `agent_scripts` of the stand-in's scenario: `{key: "name" | ["name", ...] | {"name": ..., **options}}`."""
    plan: Dict[str, List[Script]] = {}
    for key, value in (data or {}).items():
        entries = value if isinstance(value, list) else [value]
        scripts = []
        for entry in entries:
            name, opts = (entry, {}) if isinstance(entry, str) else (entry["name"], {k: v for k, v in entry.items() if k != "name"})
            scripts.append(SCRIPTS[name](**opts))
        plan[str(key)] = scripts
    return plan
