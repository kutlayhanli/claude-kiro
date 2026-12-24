"""Standalone hook launcher of the Antigravity plugin (design.md, Hooks).

Standard library only, Python 3.8 syntax, no claude_kiro import: the plugin ships a copy that runs with Antigravity's
own Python (`python3 -I hook_launcher.py <event>`). It starts `bin/ck antigravity hook <event>` in its own process
group, passes the payload on, kills the group at the deadline and prints exactly one JSON object.
"""

import json
import os
import signal
import subprocess
import sys

EVENTS = ("pre-tool", "post-tool", "post-invocation")

# Hook timeouts as configured in the plugin's hooks.json, and the margin the launcher keeps before them (NFR-4).
HOOK_TIMEOUTS_S = {"pre-tool": 30, "post-tool": 600, "post-invocation": 30}
LAUNCHER_DEADLINES_S = {"pre-tool": 20, "post-tool": 585, "post-invocation": 20}

ENV_HOOK_TIMEOUT = "CK_AGY_HOOK_TIMEOUT_S"

# Calls answered without starting ck. The first group reads files, so an unattended run still sends it to ck.
READING_TOOLS = frozenset(["read_file", "view_file", "view_file_outline", "list_dir", "grep_search", "find_by_name",
                           "read_url_content", "read_resource", "list_resources"])
OTHER_HARMLESS_TOOLS = frozenset(["search_web", "command_status", "wait", "wait_5_seconds", "manage_task",
                                  "list_permissions", "ask_question", "finish"])
HARMLESS_TOOLS = READING_TOOLS | OTHER_HARMLESS_TOOLS
# Arguments that show a file change or a command; a harmless name carrying one still goes to ck.
CHANGING_ARGS = frozenset(["Content", "CodeContent", "Replacement", "Target", "TargetFile", "CommandLine", "Patch",
                           "NewContent", "Destination", "Insert", "Delete", "Chmod"])


class Deadline(object):
    """Seconds the launcher waits for ck, and the hook timeout that it believes it has."""

    def __init__(self, seconds, hook_timeout_s):
        self.seconds = seconds
        self.hook_timeout_s = hook_timeout_s

    def __eq__(self, other):
        return (isinstance(other, Deadline) and self.seconds == other.seconds
                and self.hook_timeout_s == other.hook_timeout_s)

    def __hash__(self):
        return hash((self.seconds, self.hook_timeout_s))

    def __repr__(self):
        return "Deadline(seconds=%r, hook_timeout_s=%r)" % (self.seconds, self.hook_timeout_s)


def is_headless(env):
    """Same rule as `is_headless` in src/claude_kiro/handoff.py (a test keeps both in step)."""
    try:
        if env.get("CK_RUN_HEADLESS") == "1":
            return True
        entry = env.get("CLAUDE_CODE_ENTRYPOINT")
    except AttributeError:
        return False
    return isinstance(entry, str) and entry.startswith("sdk")


def _shortened_timeout(configured, env):
    """The hook timeout after CK_AGY_HOOK_TIMEOUT_S: it can only shorten; a longer or unreadable value is ignored."""
    raw = env.get(ENV_HOOK_TIMEOUT) if env is not None else None
    if not isinstance(raw, str):
        return configured
    try:
        value = float(raw.strip())
    except ValueError:
        return configured
    if not (0 < value < configured):    # also rejects nan and inf
        return configured
    return value


def deadline_for(event, env=None):
    """When the launcher gives up on ck for `event`, at least 10 s before the hook timeout (6.9, NFR-4)."""
    if env is None:
        env = os.environ
    configured = HOOK_TIMEOUTS_S.get(event, 30)
    base = LAUNCHER_DEADLINES_S.get(event, 20)
    timeout = _shortened_timeout(configured, env)
    if timeout == configured:
        return Deadline(base, configured)
    margin = configured - base
    seconds = max(timeout - margin, timeout / 2.0)
    return Deadline(seconds, timeout)


def failure_answer(event, unattended, cause):
    """The answer when the guard could not run: a denial before a tool when unattended, otherwise `{}` (6.7, 6.8, 7.6)."""
    if event == "pre-tool" and unattended:
        return {"decision": "deny", "reason": "ck's guard could not run: %s" % (cause,)}
    return {}


def accept_answer(event, exit_code, stdout):
    """The child's answer when it is usable, else None: exit code 0 and one JSON object of the expected form."""
    if exit_code != 0:
        return None
    if isinstance(stdout, (bytes, bytearray)):
        try:
            stdout = bytes(stdout).decode("utf-8")
        except UnicodeDecodeError:
            return None
    if not isinstance(stdout, str) or not stdout.strip():
        return None
    try:
        answer = json.loads(stdout)
    except ValueError:
        return None
    if not isinstance(answer, dict):
        return None
    if event == "pre-tool":
        if "decision" in answer and answer["decision"] not in ("deny", "force_ask"):
            return None
        if "decision" in answer and not isinstance(answer.get("reason", ""), str):
            return None
    return answer


def fast_answer(event, payload, unattended):
    """`{}` for a call that needs no ck, else None. A subagent's PostInvocation and harmless tools by name."""
    if not isinstance(payload, dict):
        return None
    if event == "post-invocation":
        root = payload.get("rootConversationId")
        if not root or payload.get("conversationId") != root:
            return {}
        return None
    if event != "pre-tool":
        return None
    call = payload.get("toolCall")
    if not isinstance(call, dict):
        return None
    name = call.get("name")
    args = call.get("args", {})
    if not isinstance(name, str) or name not in HARMLESS_TOOLS:
        return None
    if args is None:
        args = {}
    if not isinstance(args, dict) or any(k in CHANGING_ARGS for k in args):
        return None
    if unattended and name in READING_TOOLS:
        return None
    return {}


def find_ck(env):
    """CK_BIN, else bin/ck of the plugin this file sits in (hooks/hook_launcher.py)."""
    configured = env.get("CK_BIN")
    if configured:
        return configured
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.dirname(here), "bin", "ck")


def _kill_group(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, AttributeError):
        try:
            proc.kill()
        except OSError:
            pass


def run_ck(event, data, env, deadline_s):
    """Run ck for `event`; return (answer or None, cause when None)."""
    ck = find_ck(env)
    if not (os.path.isfile(ck) and os.access(ck, os.X_OK)):
        return None, "ck not found at %s" % ck
    try:
        proc = subprocess.Popen([ck, "antigravity", "hook", event], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as exc:
        return None, "ck could not start: %s" % exc
    try:
        out, _err = proc.communicate(data, timeout=deadline_s)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        try:
            proc.communicate(timeout=5)
        except Exception:
            pass
        return None, "timed out after %g s" % deadline_s
    except Exception as exc:
        _kill_group(proc)
        return None, "ck crashed: %s" % exc
    answer = accept_answer(event, proc.returncode, out)
    if answer is None:
        return None, "exit %s, unusable output" % proc.returncode
    return answer, ""


def main(argv, env, stdin):
    event = argv[1] if len(argv) > 1 else ""
    unattended = is_headless(env)
    if event not in EVENTS:
        return failure_answer("pre-tool", unattended, "unknown hook event %r" % event)
    try:
        data = stdin.read()
        payload = json.loads(data.decode("utf-8"))
    except Exception:
        return failure_answer(event, unattended, "unreadable input")
    fast = fast_answer(event, payload, unattended)
    if fast is not None:
        return fast
    answer, cause = run_ck(event, data, env, deadline_for(event, env).seconds)
    if answer is None:
        return failure_answer(event, unattended, cause)
    return answer


def _run():
    try:
        answer = main(sys.argv, os.environ, sys.stdin.buffer)
    except BaseException as exc:    # a crash is a guard failure, never a traceback
        event = sys.argv[1] if len(sys.argv) > 1 else "pre-tool"
        answer = failure_answer(event, is_headless(os.environ), "launcher crashed: %s" % exc)
    sys.stdout.write(json.dumps(answer))
    sys.stdout.write("\n")
    sys.stdout.flush()


if __name__ == "__main__":
    _run()
