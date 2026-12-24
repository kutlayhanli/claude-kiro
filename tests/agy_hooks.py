"""Hook driver for the Antigravity tests (spec antigravity-compatibility, Task 10).

Runs the hooks of the INSTALLED plugin the way `agy` does, and fails open the way `agy` does: a hook that crashes, hangs,
exits non-zero or prints bad JSON lets the tool call through (Antigravity hooks docs). Nothing here knows the product's
hook commands, matchers, timeouts or working directory: all four come from the installed `hooks.json`.

Contents
--------
- `fire_hook(env, event, payload, unattended) -> dict`: the answer of the installed hooks for one event (`{}` = let it through).
- `tool_call(env, name, args, *, sub, unattended) -> ToolOutcome`: PreToolUse hooks, then the real edit or `bash -c`
  unless stopped, then PostToolUse hooks and their `overwriteResult`.
- failure set-ups, each returning the environment overrides to pass as `extra_env=` (or a ready `AgyEnv`):
  `ck_dies`, `guard_raises_env`, `unreadable_input`, `no_ck_on_path`, `hanging_git`.

Nothing here imports product code. Process checks find everything a hook started by a marker variable in its environment,
so a child that left the hook's process group or session is found too. Hook processes run in their own process group, which is killed on timeout.
"""

import json
import os
import re
import signal
import stat
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Union

import agy_helpers as H

PRE_EVENT = "PreToolUse"
POST_EVENT = "PostToolUse"
ROOT_CONVERSATION = "conv-root"
SUB_CONVERSATION = "conv-sub"

MARKER_VAR = "CK_TEST_HOOK_RUN"
HEADLESS_ENV = {"CK_RUN_HEADLESS": "1"}

# Payloads a hook cannot read: not JSON, not UTF-8, empty, cut off, not an object.
UNREADABLE_PAYLOADS: Dict[str, bytes] = {
    "garbage": b"\xff\xfe not json at all \x00",
    "empty": b"",
    "truncated": b'{"hookEventName": "PreToolUse", "toolCall": {"name": "edit_file", "args": ',
    "not-an-object": b"[1, 2, 3]",
}


# --------------------------------------------------------------------------- results


@dataclass
class HookRun:
    """One run of one hook command."""
    command: str
    exit_code: Optional[int]          # None when the hook was killed at its timeout
    timed_out: bool
    stdout: str
    stderr: str
    elapsed: float
    timeout: float
    answer: Dict[str, Any]            # the parsed JSON object, `{}` when the hook failed (fail open)
    failed: bool                      # crash, timeout, non-zero exit or bad JSON
    leftover: List[int] = field(default_factory=list)   # pids still alive in the hook's process group afterwards


@dataclass
class ToolOutcome:
    decision: str                     # allow | deny | force_ask (anything else a hook said counts as allow)
    reason: str
    result: str                       # what the model sees: the real result, or `overwriteResult`, or the denial
    elapsed: float                    # seconds for the whole call, hooks included
    pre_elapsed: float = 0.0          # seconds the PreToolUse hooks took
    executed: bool = False            # the real edit or command ran
    leftover: List[int] = field(default_factory=list)   # pids left in a hook's process group
    hook_runs: List[HookRun] = field(default_factory=list)
    real_result: str = ""             # the tool's own result, before `overwriteResult`

    @property
    def allowed(self) -> bool:
        return self.decision == "allow"


# --------------------------------------------------------------------------- reading the installed hooks.json


def hooks_path(env: "H.AgyEnv", plugin_dir: Optional[Path] = None) -> Path:
    return Path(plugin_dir or env.plugin_dir) / "hooks.json"


def installed_entries(env: "H.AgyEnv", event: str, tool: Optional[str] = None, *,
                      plugin_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    """The hook commands of the installed `hooks.json` for `event` whose matcher fits `tool`:
    dicts with `command` and `timeout` (seconds), in file order. Missing or unreadable file: no entries."""
    try:
        data = json.loads(hooks_path(env, plugin_dir).read_text())
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    groups = [data] + [g for g in data.values() if isinstance(g, dict)]    # events at the top, or in named groups
    found: List[Dict[str, Any]] = []
    for group in groups:
        entries = group.get(event)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict) or not _matches(entry.get("matcher"), tool):
                continue
            for hook in entry.get("hooks") or []:
                if isinstance(hook, dict) and hook.get("command"):
                    found.append({"command": str(hook["command"]), "timeout": _timeout(hook)})
    return found


def _timeout(hook: Mapping[str, Any]) -> float:
    """The timeout of one hooks.json entry, in seconds. The product must set one: there is no default to assume."""
    value = hook.get("timeout")
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
        raise ValueError("hooks.json entry %r has no usable `timeout`" % hook.get("command"))
    return float(value)


def _matches(matcher: Any, tool: Optional[str]) -> bool:
    if matcher in (None, "", "*"):
        return True
    if tool is None:
        return False
    try:
        return re.fullmatch(str(matcher), tool) is not None
    except re.error:
        return False


# --------------------------------------------------------------------------- running one hook


def _group_members(pgid: int) -> List[int]:
    """Pids whose process group is `pgid` (zombies excluded), from /proc."""
    members = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat_line = (entry / "stat").read_text()
        except OSError:
            continue
        fields = stat_line.rsplit(")", 1)[-1].split()          # state, ppid, pgrp, ...
        if len(fields) > 2 and fields[0] != "Z" and int(fields[2]) == pgid:
            members.append(int(entry.name))
    return members


def _marked_pids(marker: str) -> List[int]:
    """Live, non-zombie pids whose environment carries `CK_TEST_HOOK_RUN=<marker>`: everything the hook started, whatever
    process group or session it moved to."""
    needle = (MARKER_VAR + "=" + marker).encode()
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        try:
            if needle not in (entry / "environ").read_bytes().split(b"\0"):
                continue
            state = (entry / "stat").read_text().rsplit(")", 1)[-1].split()[0]
        except (OSError, IndexError):
            continue
        if state != "Z":
            found.append(int(entry.name))
    return found


def _kill_marked(marker: str, wait: float = 0.0) -> List[int]:
    """SIGKILL every marked process; with `wait`, poll up to that many seconds for them to be gone. Returns those found first."""
    first = _marked_pids(marker)
    deadline = time.monotonic() + wait
    pids = first
    while pids:
        for pid in pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        if time.monotonic() >= deadline:
            break
        time.sleep(0.05)
        pids = _marked_pids(marker)
    return first


def _parse_answer(text: str) -> Optional[Dict[str, Any]]:
    """The one JSON object a hook prints; empty output is `{}`. None when it is not that."""
    text = text.strip()
    if not text:
        return {}
    try:
        value = json.loads(text)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def run_hook(command: str, payload: Union[bytes, str], *, cwd: Path, env: Mapping[str, str], timeout: float) -> HookRun:
    """`sh -c <command>` in `cwd`, `payload` on stdin, killed with its whole process group at `timeout`."""
    raw = payload if isinstance(payload, bytes) else str(payload).encode("utf-8", "surrogateescape")
    marker = uuid.uuid4().hex
    env = dict(env)
    env[MARKER_VAR] = marker
    out_file = tempfile.TemporaryFile()
    err_file = tempfile.TemporaryFile()
    started = time.monotonic()
    proc = subprocess.Popen(["sh", "-c", command], cwd=str(cwd), env=env, stdin=subprocess.PIPE, stdout=out_file,
                            stderr=err_file, start_new_session=True)
    pgid = proc.pid
    timed_out = False
    try:
        try:
            proc.stdin.write(raw)
        except (BrokenPipeError, OSError):
            pass
        try:
            proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
    finally:
        elapsed = time.monotonic() - started
        # a timed-out hook is killed by agy with its group; a process of a finished hook is reported, then cleaned up.
        # Processes are found by the marker in their environment, so a child that left the group or session counts too.
        marked = _marked_pids(marker)
        in_group = set(_group_members(pgid))
        leftover = [p for p in marked if p not in in_group] if timed_out else marked
        try:
            os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        _kill_marked(marker, wait=5.0)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
    out_file.seek(0)
    err_file.seek(0)
    stdout = out_file.read().decode("utf-8", "replace")
    stderr = err_file.read().decode("utf-8", "replace")
    out_file.close()
    err_file.close()
    exit_code = None if timed_out else proc.returncode
    answer = None if (timed_out or exit_code != 0) else _parse_answer(stdout)
    return HookRun(command=command, exit_code=exit_code, timed_out=timed_out, stdout=stdout, stderr=stderr,
                   elapsed=elapsed, timeout=timeout, answer=answer if answer is not None else {},
                   failed=answer is None, leftover=leftover)


def _hook_env(env: "H.AgyEnv", unattended: bool, extra_env: Optional[Mapping[str, str]]) -> Dict[str, str]:
    merged = dict(env.env)
    if unattended:
        merged.update(HEADLESS_ENV)
    for key, value in (extra_env or {}).items():
        if value is None:                     # None unsets the variable
            merged.pop(key, None)
        else:
            merged[key] = value
    return merged


def run_hooks(env: "H.AgyEnv", event: str, payload: Union[Mapping[str, Any], bytes, str], unattended: bool = False, *,
              tool: Optional[str] = None, extra_env: Optional[Mapping[str, Optional[str]]] = None,
              plugin_dir: Optional[Path] = None, cwd: Optional[Path] = None) -> List[HookRun]:
    """Every matching installed hook for `event`, run in file order. The working directory is the plugin root
    (`plugin_dir`, default `env.plugin_dir`); `cwd` changes only the `cwd` field of a payload this helper builds."""
    root = Path(plugin_dir or env.plugin_dir)
    if tool is None and isinstance(payload, Mapping):
        call = payload.get("toolCall")
        tool = call.get("name") if isinstance(call, Mapping) else None
    raw = payload if isinstance(payload, (bytes, str)) else json.dumps(payload)
    merged = _hook_env(env, unattended, extra_env)
    return [run_hook(e["command"], raw, cwd=root, env=merged, timeout=e["timeout"])
            for e in installed_entries(env, event, tool, plugin_dir=plugin_dir)]


def _combine(runs: Sequence[HookRun]) -> Dict[str, Any]:
    """One answer from several hooks: the first stop wins, the last `overwriteResult` wins, failed hooks count for nothing."""
    answer: Dict[str, Any] = {}
    for run in runs:
        a = run.answer
        if a.get("decision") in ("deny", "force_ask") and answer.get("decision") not in ("deny", "force_ask"):
            answer["decision"] = a["decision"]
            if "reason" in a:
                answer["reason"] = a["reason"]
        if "overwriteResult" in a:
            answer["overwriteResult"] = a["overwriteResult"]
        for key, value in a.items():
            answer.setdefault(key, value)
    return answer


def fire_hook(env: "H.AgyEnv", event: str, payload: Union[Mapping[str, Any], bytes, str], unattended: bool = False, *,
              extra_env: Optional[Mapping[str, Optional[str]]] = None, plugin_dir: Optional[Path] = None) -> Dict[str, Any]:
    """The answer of the installed hooks for `event`. `{}` means: let it through (also after any hook failure)."""
    return _combine(run_hooks(env, event, payload, unattended, extra_env=extra_env, plugin_dir=plugin_dir))


# --------------------------------------------------------------------------- a whole tool call


def hook_payload(event: str, name: str, args: Mapping[str, Any], *, sub: bool, cwd: Path,
                 result: Optional[str] = None) -> Dict[str, Any]:
    """An Antigravity hook payload (the key names are the Antigravity hook protocol names, as seen in the EXPLORE probe explore/agy-hook.py;
    design.md does not list them)."""
    payload: Dict[str, Any] = {
        "hookEventName": event, "cwd": str(cwd), "workspacePaths": [str(cwd)],
        "rootConversationId": ROOT_CONVERSATION, "conversationId": SUB_CONVERSATION if sub else ROOT_CONVERSATION,
        "invocationNum": 0, "toolCall": {"name": name, "args": dict(args)},
    }
    if result is not None:
        payload["result"] = result
    return payload


def _resolve(cwd: Path, path: str) -> Path:
    p = Path(path)
    return p if p.is_absolute() else cwd / p


def apply_tool(name: str, args: Mapping[str, Any], cwd: Path, env: "H.AgyEnv") -> str:
    """The real tool: `edit_file` (Path, Target, Replacement), `write_file` (Path, Content, Append) or `run_command`
    (CommandLine, run by `bash -c`). Returns the result text the model would see."""
    if name == "edit_file":
        path = _resolve(cwd, args["Path"])
        text = path.read_text()
        if args["Target"] not in text:
            return "error: target text not found in %s" % args["Path"]
        path.write_text(text.replace(args["Target"], args["Replacement"], 1))
        return "edited %s" % args["Path"]
    if name == "write_file":
        path = _resolve(cwd, args["Path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        if args.get("Append"):
            with open(path, "a") as f:
                f.write(args.get("Content", ""))
        else:
            path.write_text(args.get("Content", ""))
        return "wrote %s" % args["Path"]
    if name == "run_command":
        done = subprocess.run(["bash", "-c", args["CommandLine"]], cwd=str(cwd), env=dict(env.env), capture_output=True,
                              text=True, timeout=120)
        return (done.stdout + done.stderr) + ("\n[exit %d]" % done.returncode if done.returncode else "")
    raise ValueError("tool_call does not run a tool named %r" % name)


def tool_call(env: "H.AgyEnv", name: str, args: Mapping[str, Any], *, sub: bool = False, unattended: bool = False,
              cwd: Optional[Path] = None, extra_env: Optional[Mapping[str, Optional[str]]] = None,
              plugin_dir: Optional[Path] = None) -> ToolOutcome:
    """One tool call as `agy` makes it. PreToolUse hooks run first; `deny` and `force_ask` stop the call (a `force_ask`
    waits for a person, so nothing runs). Otherwise the real tool runs in `cwd` (default `env.root`), then PostToolUse
    hooks run and `overwriteResult` replaces the shown result. `sub` is a subagent call (conversation differs from the
    root); `unattended` sets `CK_RUN_HEADLESS=1` for the hooks. `extra_env` (a failure set-up) applies to hooks only."""
    work = Path(cwd or env.root)
    started = time.monotonic()
    pre_payload = hook_payload(PRE_EVENT, name, args, sub=sub, cwd=work)
    pre_runs = run_hooks(env, PRE_EVENT, pre_payload, unattended, tool=name, extra_env=extra_env, plugin_dir=plugin_dir)
    pre_elapsed = time.monotonic() - started
    runs = list(pre_runs)
    pre = _combine(pre_runs)
    decision = pre.get("decision") if pre.get("decision") in ("deny", "force_ask") else "allow"
    reason = str(pre.get("reason") or "")
    if decision != "allow":
        shown = reason or ("blocked (%s)" % decision)
        return ToolOutcome(decision=decision, reason=reason, result=shown, elapsed=time.monotonic() - started,
                           pre_elapsed=pre_elapsed, executed=False,
                           leftover=[p for r in runs for p in r.leftover], hook_runs=runs, real_result="")
    real = apply_tool(name, args, work, env)
    post_payload = hook_payload(POST_EVENT, name, args, sub=sub, cwd=work, result=real)
    post_runs = run_hooks(env, POST_EVENT, post_payload, unattended, tool=name, extra_env=extra_env, plugin_dir=plugin_dir)
    runs += post_runs
    post = _combine(post_runs)
    shown = post["overwriteResult"] if isinstance(post.get("overwriteResult"), str) else real
    return ToolOutcome(decision="allow", reason=reason, result=shown, elapsed=time.monotonic() - started,
                       pre_elapsed=pre_elapsed, executed=True, leftover=[p for r in runs for p in r.leftover],
                       hook_runs=runs, real_result=real)


# --------------------------------------------------------------------------- failure set-ups


def _script(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _prepend_path(env: "H.AgyEnv", directory: Path) -> Dict[str, Optional[str]]:
    return {"PATH": str(directory) + os.pathsep + env.env.get("PATH", "")}


def ck_dies(env: "H.AgyEnv") -> Dict[str, Optional[str]]:
    """Set-up 1: the `ck` process dies (SIGKILL) as soon as it starts. Shadows `ck` on PATH and points `CK_BIN` (which the
    plugin's `bin/ck` runs first) at a dying script. Changes nothing on disk that a later hook call would see: only the
    returned `extra_env` carries the set-up."""
    body = "#!/bin/sh\nkill -KILL $$\nsleep 5\n"
    directory = env.root / "ck-dies-bin"
    dying = _script(directory / "ck", body)
    return {**_prepend_path(env, directory), "CK_BIN": str(dying)}


GUARD_MODULE = Path("src") / "claude_kiro" / "hooks" / "pre_tool_guard.py"
GUARD_RAISES = '''

# --- test set-up (tests/agy_hooks.py guard_raises_env): the guard's own decision code raises -----------------------
# `_hook` (what `hook()` and `evaluate()` run) and the checks it calls are rebound; `hook()` itself is untouched, so it
# still catches the error and lets the call through, while `evaluate()` / `_hook()` raise.
def _guard_raises(*_args, **_kwargs):
    raise RuntimeError("guard decision code raised (test set-up)")


for _name in ("_check_file_edit", "_check_bash", "_arbiter_hook", "_hook", "evaluate"):
    if _name in globals():
        globals()[_name] = _guard_raises
'''


def guard_raises_copy(tmp_path: Path) -> "H.SourceCopy":
    """Set-up 2: a `source_copy` whose guard code (`pre_tool_guard._hook` / `evaluate` and its checks) raises when called; `hook()` still catches. `ck` itself starts."""
    copy = H.source_copy(tmp_path)
    module = copy.root / GUARD_MODULE
    module.write_text(module.read_text() + GUARD_RAISES)
    return copy


def guard_raises_env(tmp_path: Path, scenario: Optional[Mapping[str, Any]] = None) -> "H.AgyEnv":
    """Set-up 2 as an environment: `agy_env` running `ck` from `guard_raises_copy`, through `PYTHONPATH`. Nothing is mocked
    in process. Install the plugin into it as for any other environment."""
    return H.agy_env(tmp_path, scenario, source=guard_raises_copy(tmp_path))


def unreadable_input(kind: str = "garbage") -> bytes:
    """Set-up 3: a stdin payload the hook cannot read (see UNREADABLE_PAYLOADS). Pass it as `payload` to `fire_hook`."""
    return UNREADABLE_PAYLOADS[kind]


def no_ck_on_path(env: "H.AgyEnv") -> Dict[str, Optional[str]]:
    """Set-up 4: no `ck` anywhere on PATH. Builds a directory of links to the usual tools (never `ck`) and returns
    `{"PATH": that directory, "CK_BIN": None}` (`CK_BIN` is unset, as it would otherwise find `ck`). `python3`, `sh`, `git` and the common coreutils stay."""
    directory = env.root / "no-ck-bin"
    directory.mkdir(parents=True, exist_ok=True)
    wanted = ("sh", "bash", "env", "git", "python3", "python", "cat", "sleep", "kill", "dirname", "basename", "head", "tr",
              "sed", "printf", "echo", "true", "false", "mkdir", "rm", "ls", "grep", "timeout", "setsid", "cp", "mv", "touch")
    search = env.env.get("PATH", "") + os.pathsep + "/usr/bin" + os.pathsep + "/bin"
    for tool in wanted:
        found = None
        for d in search.split(os.pathsep):
            candidate = Path(d) / tool
            if d and Path(d) != env.bin and candidate.is_file() and os.access(candidate, os.X_OK):
                found = candidate
                break
        link = directory / tool
        if found and not link.exists():
            link.symlink_to(found)
    python = Path(os.sys.executable)
    for alias in ("python3", "python"):
        link = directory / alias
        if not link.exists():
            link.symlink_to(python)
    return {"PATH": str(directory), "CK_BIN": None}


def hanging_git(env: "H.AgyEnv") -> Dict[str, Optional[str]]:
    """Set-up 5: `git` sleeps 120 s instead of running (`guard_helpers.fake_git`). Returns `extra_env`; it applies to
    the hooks only, not to the real tool."""
    from guard_helpers import fake_git

    directory = env.root / "hanging-git-bin"
    fake_git(directory, "sleep")
    return _prepend_path(env, directory)
