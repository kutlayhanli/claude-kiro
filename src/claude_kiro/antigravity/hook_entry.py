"""`ck antigravity hook pre-tool|post-tool|post-invocation`: the Antigravity hook entry (design.md, Hooks).

The payload comes on stdin, one JSON object goes to stdout, and any failure of the guard's own code is a non-zero exit,
so that the launcher applies its failure rule (deny when unattended, pass when interactive; 6.7, 6.8). Imports are lazy:
a call that needs no guard code does not load it (NFR-3).
"""

import contextlib
import json
import os
import signal
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import click

EVENTS = ("pre-tool", "post-tool", "post-invocation")
ARBITER_LINE = "[ck-role: ck-arbiter]"
ARBITER_ROLE = "ck-arbiter"
DONE_RUN_VAR = "CK_AGY_DONE_RUN"
DONE_MARGIN_S = 15.0           # the Done check answers this long before the launcher gives up on ck
KILL_WAIT_S = 5.0


class GuardFailure(Exception):
    """The guard could not decide: the entry exits non-zero and the launcher applies 6.7 or 6.8."""


# --------------------------------------------------------------------------- reading the payload


def _no_repeated_key(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    found: Dict[str, Any] = {}
    for key, value in pairs:
        if key in found:
            raise GuardFailure("the payload repeats the key %r" % key)
        found[key] = value
    return found


def parse_payload(raw: bytes) -> Dict[str, Any]:
    """The payload as an object. A repeated key at any depth is unreadable input: neither value is ever kept."""
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_repeated_key)
    except GuardFailure:
        raise
    except (UnicodeDecodeError, ValueError) as exc:
        raise GuardFailure("unreadable payload: %s" % type(exc).__name__)
    if not isinstance(value, dict):
        raise GuardFailure("the payload is not an object")
    return value


def _call(payload: Mapping[str, Any]) -> Tuple[Any, Dict[str, Any]]:
    call = payload.get("toolCall")
    if not isinstance(call, dict):
        raise GuardFailure("the payload has no toolCall")
    name = call.get("name")
    if not isinstance(name, str) or not name:
        raise GuardFailure("the toolCall has no name")
    args = call.get("args")
    return name, args if isinstance(args, dict) else {}


def _cwd(payload: Mapping[str, Any]) -> str:
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd:
        return cwd
    spaces = payload.get("workspacePaths")
    if isinstance(spaces, list) and spaces and isinstance(spaces[0], str) and spaces[0]:
        return spaces[0]
    return os.getcwd()


def _conversations(payload: Mapping[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    root, conv = payload.get("rootConversationId"), payload.get("conversationId")
    return (root if isinstance(root, str) and root else None, conv if isinstance(conv, str) and conv else None)


def _is_subagent(payload: Mapping[str, Any]) -> bool:
    root, conv = _conversations(payload)
    return root is None or conv != root


@contextlib.contextmanager
def _environment(env: Mapping[str, str]):
    """The guard reads `os.environ` for the unattended rule; make it see the `env` this call was given."""
    if env is os.environ:
        yield
        return
    saved = {}
    for key in ("CK_RUN_HEADLESS", "CLAUDE_CODE_ENTRYPOINT"):
        saved[key] = os.environ.get(key)
        value = env.get(key)
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


# --------------------------------------------------------------------------- the arbiter lane


def _role(payload: Mapping[str, Any], store: bool) -> Optional[str]:
    """The role of a subagent, read from its first input only and then kept by conversation ID (design.md, Caller identity)."""
    if not _is_subagent(payload):
        return None
    from claude_kiro.hooks._shared.cache_manager import CacheManager

    _root, conv = _conversations(payload)
    cache = CacheManager()
    key = "agy-role-%s" % (conv or "unknown-subagent")
    record = cache.load(key)
    if isinstance(record, dict):
        role = record.get("role")
        return role if isinstance(role, str) and role else None
    if not store:
        return None
    text = payload.get("lastUserInput")
    first = text.split("\n", 1)[0].rstrip("\r") if isinstance(text, str) else ""
    role = ARBITER_ROLE if first == ARBITER_LINE else ""
    cache.save(key, {"role": role})
    return role or None


# --------------------------------------------------------------------------- pre-tool


def _find_project(cwd: str) -> Optional[Path]:
    """The nearest parent of `cwd` (itself included) that is a claude-kiro project."""
    from claude_kiro.paths import CONFIG_FILE, spec_roots

    start = Path(os.path.abspath(cwd))
    for directory in [start, *start.parents]:
        if (directory / CONFIG_FILE).is_file() or spec_roots(directory):
            return directory
    return None


def _probe_git(cwd: str, env: Mapping[str, str]) -> None:
    """The guard's checks rest on git. If git does not answer before the launcher's deadline, the guard cannot decide:
    a guard failure, whatever the call (6.7, 6.8, 7.6). A repository that is absent or an error exit is not a failure."""
    import subprocess

    from claude_kiro.antigravity.hook_launcher import deadline_for

    wait = max(deadline_for("pre-tool", env).seconds - 5.0, 1.0)
    directory = cwd if os.path.isdir(cwd) else os.getcwd()
    try:
        proc = subprocess.Popen(["git", "rev-parse", "--git-dir"], cwd=directory, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return
    try:
        proc.wait(timeout=wait)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()
        proc.wait()
        raise GuardFailure("git did not answer within %g s" % wait)


def _resolved_paths(args: Mapping[str, Any], cwd: str) -> Tuple[str, ...]:
    from claude_kiro.antigravity.denylist import PATH_KEYS

    found = []
    for key in PATH_KEYS:
        value = args.get(key)
        if isinstance(value, str) and value:
            path = value if os.path.isabs(value) else os.path.join(cwd, value)
            found.append(os.path.realpath(path))
    return tuple(found)


def _appended_text(name: str, args: Mapping[str, Any], cwd: str) -> Optional[str]:
    if name != "write_file" or not args.get("Append"):
        return None
    path = args.get("Path")
    if not isinstance(path, str) or not path:
        return None
    full = path if os.path.isabs(path) else os.path.join(cwd, path)
    try:
        with open(full, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except FileNotFoundError:
        return None


def _pre_tool(payload: Mapping[str, Any], env: Mapping[str, str]) -> Dict[str, Any]:
    from claude_kiro.handoff import is_headless

    unattended = is_headless(env)
    cwd = _cwd(payload)
    name, args = _call(payload)
    if unattended:
        from claude_kiro.antigravity.denylist import DeniedFacts, decide_denied

        home = env.get("HOME") or os.path.expanduser("~")
        denial = decide_denied(DeniedFacts(tool=name, args=args, paths=_resolved_paths(args, cwd), cwd=cwd, home=home))
        if denial is not None:
            return {"decision": "deny", "reason": denial.reason}
    if _find_project(cwd) is None:
        return {}
    _probe_git(cwd, env)
    from claude_kiro.antigravity.payload import classify_tool, pre_tool_answer, to_claude

    kind = classify_tool(name, payload["toolCall"].get("args"))
    if kind.unrecognized:
        raise GuardFailure("unrecognized tool call: %s" % kind.reason)
    claude_input = to_claude(payload, _role(payload, store=True), _appended_text(name, args, cwd))
    from claude_kiro.hooks import pre_tool_guard

    with _environment(env):
        guard_output = pre_tool_guard.evaluate(claude_input)
        answer = pre_tool_answer(guard_output, unattended)
        if answer.get("decision") == "deny":
            return answer
        ledger = _research_pre(claude_input, payload)
    if ledger is not None:
        return ledger
    return answer


def _research_pre(claude_input: Dict[str, Any], payload: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The research ledger before a call (antigravity/fetch.py): a denial, or None to let the guard's answer stand."""
    from claude_kiro.antigravity.fetch import ledger_input, refusal_reason
    from claude_kiro.hooks import research_ledger

    kind, ledger_in = ledger_input(claude_input, payload)
    if kind == "refuse":
        return {"decision": "deny", "reason": refusal_reason()} if research_ledger.active(claude_input) else None
    if kind != "call":
        return None
    output = research_ledger.hook(ledger_in)
    inner = output.get("hookSpecificOutput") if isinstance(output, Mapping) else None
    if isinstance(inner, Mapping) and inner.get("permissionDecision") == "deny":
        return {"decision": "deny", "reason": str(inner.get("permissionDecisionReason") or "research ledger")}
    return None


def _research_post(claude_input: Dict[str, Any], payload: Mapping[str, Any], env: Mapping[str, str]) -> Optional[str]:
    """The research ledger after a fetch: records its result; returns a ledger write error to show, else None."""
    from claude_kiro.antigravity.fetch import ledger_input
    from claude_kiro.hooks import research_ledger

    kind, ledger_in = ledger_input(claude_input, payload)
    if kind != "call" or ledger_in.get("tool_name") != "WebFetch":
        return None
    with _environment(env):
        output = research_ledger.hook(ledger_in)
    inner = output.get("hookSpecificOutput") if isinstance(output, Mapping) else None
    text = inner.get("additionalContext") if isinstance(inner, Mapping) else None
    return text if isinstance(text, str) and text.strip() else None


# --------------------------------------------------------------------------- post-tool: the Done check


def _marked_pids(marker: str) -> List[int]:
    """Live pids whose environment carries `CK_AGY_DONE_RUN=<marker>`, whatever group or session they moved to."""
    needle = ("%s=%s" % (DONE_RUN_VAR, marker)).encode()
    found = []
    me = os.getpid()
    try:
        entries = os.listdir("/proc")
    except OSError:
        return found
    for entry in entries:
        if not entry.isdigit() or int(entry) == me:
            continue
        try:
            with open("/proc/%s/environ" % entry, "rb") as handle:
                if needle not in handle.read().split(b"\0"):
                    continue
            with open("/proc/%s/stat" % entry) as handle:
                state = handle.read().rsplit(")", 1)[-1].split()[0]
        except (OSError, IndexError):
            continue
        if state != "Z":
            found.append(int(entry))
    return found


def _kill_everything(pgid: int, marker: str) -> None:
    """Kill the child's group, then every process that carries the marker (user decision 2026-12-23)."""
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    until = time.monotonic() + KILL_WAIT_S
    while True:
        pids = _marked_pids(marker)
        for pid in pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        if not pids or time.monotonic() >= until:
            return
        time.sleep(0.05)


def _write_all(fd: int, data: bytes) -> None:
    while data:
        data = data[os.write(fd, data):]


def _child_done_check(claude_input: Dict[str, Any], write_fd: int) -> None:
    """Runs in the forked child, its own process group. Never returns."""
    code = 1
    try:
        os.dup2(2, 1)                                   # nothing but the answer may reach our stdout
        from claude_kiro.hooks import done_verify

        try:
            record = {"ok": True, "output": done_verify.hook(claude_input)}
        except BaseException as exc:
            record = {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}
        _write_all(write_fd, json.dumps(record).encode("utf-8"))
        code = 0
    finally:
        os._exit(code)


def _run_done_check(claude_input: Dict[str, Any], budget_s: float) -> Tuple[Optional[Dict[str, Any]], bool]:
    """`done_verify.hook` in a child process group. Returns (its output, False), or (None, True) when it ran out of time."""
    import selectors

    run_id = uuid.uuid4().hex
    read_fd, write_fd = os.pipe()
    os.environ[DONE_RUN_VAR] = run_id
    sys.stdout.flush()
    sys.stderr.flush()
    try:
        pid = os.fork()
    except OSError:
        os.close(read_fd)
        os.close(write_fd)
        os.environ.pop(DONE_RUN_VAR, None)
        raise
    if pid == 0:
        try:
            os.setpgid(0, 0)
            os.close(read_fd)
        finally:
            _child_done_check(claude_input, write_fd)
    os.environ.pop(DONE_RUN_VAR, None)
    os.close(write_fd)
    try:
        os.setpgid(pid, pid)
    except OSError:
        pass
    chunks: List[bytes] = []
    timed_out = False
    deadline = time.monotonic() + budget_s
    selector = selectors.DefaultSelector()
    try:
        selector.register(read_fd, selectors.EVENT_READ)
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                timed_out = True
                break
            if not selector.select(timeout=left):
                continue
            data = os.read(read_fd, 65536)
            if not data:
                break
            chunks.append(data)
    finally:
        selector.close()
        os.close(read_fd)
        if timed_out or not chunks:
            _kill_everything(pid, run_id)
        else:
            try:
                os.killpg(pid, signal.SIGKILL)          # a finished check leaves nothing in its group
            except (ProcessLookupError, PermissionError, OSError):
                pass
        try:
            os.waitpid(pid, 0)
        except ChildProcessError:
            pass
    if timed_out:
        return None, True
    try:
        record = json.loads(b"".join(chunks).decode("utf-8"))
    except ValueError:
        raise GuardFailure("the Done check ended without an answer")
    if not isinstance(record, dict) or not record.get("ok"):
        raise GuardFailure("the Done check failed: %s" % (record.get("error") if isinstance(record, dict) else "?"))
    output = record.get("output")
    return (output if isinstance(output, dict) else None), False


def _budget(env: Mapping[str, str]) -> float:
    """570 s of the 585 s the launcher waits; shortened in step when `CK_AGY_HOOK_TIMEOUT_S` shortens the hook timeout."""
    from claude_kiro.antigravity.hook_launcher import deadline_for

    seconds = deadline_for("post-tool", env).seconds
    return seconds - DONE_MARGIN_S if seconds >= 2 * DONE_MARGIN_S else seconds * 0.6


def _timeout_claims(session_id: str) -> Dict[str, Path]:
    """Spec dir text -> spec dir, for every task whose gate is recorded as not finished in this session."""
    from claude_kiro.hooks._shared.cache_manager import CacheManager
    from claude_kiro.hooks._shared.claims import claims
    from claude_kiro.hooks._shared.session_tracker import SessionTracker

    state = SessionTracker(session_id, CacheManager()).gate_state()
    found: Dict[str, List[str]] = {}
    for key, value in claims(state).items():
        if value == "timeout":
            spec_dir, _, num = key.rpartition(":")
            found.setdefault(spec_dir, []).append(num)
    return found  # type: ignore[return-value]


def _unverified_text(claude_input: Mapping[str, Any], budget_s: float) -> Optional[str]:
    from claude_kiro.hooks._shared import claims as cl

    cwd = Path(str(claude_input.get("cwd") or os.getcwd()))
    lines = []
    for spec_dir_text, nums in sorted(_timeout_claims(str(claude_input.get("session_id") or "unknown")).items()):
        spec_dir = Path(spec_dir_text)
        root = cl.checkout_of(spec_dir / "tasks.md", cwd)
        ck = "ck" if root is None or root == cwd else "ck -C %s" % root
        order = cl.task_order(set(nums))
        for n in order:
            lines.append("Task %s of %s is unverified: its gate did not finish in %d s. Run `%s gate %s --task %s` to check it."
                         % (n, spec_dir.name, int(budget_s), ck, spec_dir.name, n))
    return "\n".join(lines) if lines else None


def _post_tool(payload: Mapping[str, Any], env: Mapping[str, str]) -> Dict[str, Any]:
    from claude_kiro.antigravity.payload import post_tool_answer, to_claude

    name, args = _call(payload)
    original = payload.get("result")
    original = original if isinstance(original, str) else None
    claude_input = to_claude(payload, _role(payload, store=False), None)
    if claude_input.get("tool_name") not in ("Edit", "Write", "Bash"):
        return {}
    ledger_error = _research_post(claude_input, payload, env) if name == "run_command" else None
    if ledger_error is not None:
        return post_tool_answer({"decision": "block", "reason": ledger_error}, original)
    budget = _budget(env)
    output, timed_out = _run_done_check(claude_input, budget)
    if not timed_out:
        return post_tool_answer(output, original)
    from claude_kiro.hooks import done_verify, post_bash_check

    done_verify.record_unfinished(claude_input)
    parts = [text for text in (_unverified_text(claude_input, budget),
                               post_bash_check.check(claude_input) if claude_input.get("tool_name") == "Bash" else None)
             if text]
    if not parts:
        return {}
    return post_tool_answer({"decision": "block", "reason": "\n\n".join(parts)}, original)


# --------------------------------------------------------------------------- post-invocation: the Stop check


def _post_invocation(payload: Mapping[str, Any], env: Mapping[str, str]) -> Dict[str, Any]:
    if _is_subagent(payload):
        return {}
    from claude_kiro.antigravity.payload import stop_notice
    from claude_kiro.hooks import stop_verify
    from claude_kiro.hooks._shared.cache_manager import CacheManager
    from claude_kiro.hooks._shared.session_tracker import SessionTracker

    root, _conv = _conversations(payload)
    cwd = _cwd(payload)
    claude_input = {"hook_event_name": payload.get("hookEventName"), "session_id": root, "cwd": cwd}
    cache = CacheManager()
    tracker = SessionTracker(root or "unknown", cache)
    unverified = stop_verify._unverified(Path(cwd), tracker)
    now = ["%s:%s" % (spec_dir, num) for spec_dir, (_root, nums) in unverified.items() for num in nums]
    key = "agy-announced-%s" % root
    record = cache.load(key)
    before = record.get("tasks", []) if isinstance(record, dict) and isinstance(record.get("tasks"), list) else []
    number = payload.get("invocationNum")
    notice = stop_notice(now, before, number if isinstance(number, int) and not isinstance(number, bool) else 0)
    cache.save(key, {"tasks": sorted(notice.announced)})
    if notice.message is None:
        return {}
    output = stop_verify.hook(claude_input)
    text = output.get("systemMessage") if isinstance(output, dict) else None
    return {"systemMessage": text if isinstance(text, str) and text else notice.message}


# --------------------------------------------------------------------------- the entry


def _normalized(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Conversation IDs that are not text cannot name the main agent: the call counts as a subagent's (6.3)."""
    root, conv = payload.get("rootConversationId"), payload.get("conversationId")
    clean = dict(payload)
    if not (isinstance(root, str) and root):
        clean.pop("rootConversationId", None)
    if not (isinstance(conv, str) and conv):
        clean["conversationId"] = "unknown-subagent"
    return clean


def handle(event: str, payload: object, env: Mapping[str, str]) -> Dict[str, Any]:
    """The answer for one hook call. Raises when the guard could not decide (a guard failure for the launcher)."""
    if not isinstance(payload, dict):
        raise GuardFailure("the payload is not an object")
    payload = _normalized(payload)
    if event == "pre-tool":
        return _pre_tool(payload, env)
    if event == "post-tool":
        return _post_tool(payload, env)
    if event == "post-invocation":
        return _post_invocation(payload, env)
    raise GuardFailure("unknown hook event %r" % (event,))


def _scope_cache(env: Mapping[str, str]) -> None:
    """Keep the hook cache (session claims, roles) of Antigravity under the user's own home, apart from Claude Code's
    and from another user's or test's HOME, since a conversation ID alone does not tell sessions of two homes apart."""
    import tempfile

    home = env.get("HOME")
    if not home or not os.path.isabs(home):
        return
    directory = os.path.join(home, ".cache", "claude-kiro", "antigravity-hooks")
    try:
        os.makedirs(directory, exist_ok=True)
    except OSError:
        return
    tempfile.tempdir = directory


@click.command("hook", hidden=True)
@click.argument("event", type=click.Choice(EVENTS))
def hook_command(event: str) -> None:
    """Hook entry of the Antigravity plugin: payload on stdin, one JSON object on stdout."""
    try:
        _scope_cache(os.environ)
        payload = parse_payload(sys.stdin.buffer.read())
        answer = handle(event, payload, os.environ)
    except BaseException as exc:
        if isinstance(exc, (KeyboardInterrupt, SystemExit)) and not isinstance(exc, SystemExit):
            raise
        sys.stderr.write("ck antigravity hook %s: %s: %s\n" % (event, type(exc).__name__, str(exc)[:200]))
        sys.exit(1)
    sys.stdout.write(json.dumps(answer))
    sys.stdout.write("\n")
    sys.stdout.flush()
