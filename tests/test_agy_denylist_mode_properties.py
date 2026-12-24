"""TC-76, P-29: the always-denied list applies to unattended runs only (PLAN.md D7).

The seam is `handle` in `claude_kiro.antigravity.hook_entry`, where the mode is applied: the same call is made with
`CK_RUN_HEADLESS` set and not set, for the main agent and for a subagent. The domains are those of P-24 (git forms,
alone and surrounded) and P-26 (credential paths in shell text and in file tools), taken from
`tests/test_agy_denylist_properties.py`. The package is imported inside the test bodies, so this file collects before
`hook_entry.py` exists.
"""

import atexit
import shutil
import tempfile
from pathlib import Path

from hypothesis import given, settings, strategies as st

import agy_hooks as K
from test_agy_denylist_properties import CRED, FILE_TOOLS, credential_commands, denied_commands, message_commands, surrounded

PROPERTIES = {
    "P-29": ["test_tc76_p29_git_forms_are_denied_when_unattended_and_left_to_the_guard_otherwise",
             "test_tc76_p29_surrounded_git_forms_follow_the_mode",
             "test_tc76_p29_credential_commands_follow_the_mode",
             "test_tc76_p29_git_messages_that_run_a_command_follow_the_mode",
             "test_tc76_p29_file_tools_on_credential_paths_follow_the_mode"],
}

SETTINGS = dict(derandomize=True, max_examples=200, database=None, deadline=None)

HOME = "/home/agent"
_WORK = Path(tempfile.mkdtemp(prefix="agy-p29-"))
atexit.register(shutil.rmtree, str(_WORK), True)     # a throwaway directory that is no claude-kiro project

SUB = st.booleans()


def _env(unattended):
    # HOME stays the fake agent home so the P-26 credential forms resolve; every directory the guard log or the
    # analytics store could land in is moved under _WORK, so no example touches the developer's real home.
    env = {"HOME": HOME, "PATH": "/usr/bin:/bin", "XDG_DATA_HOME": str(_WORK / "xdg-data"),
           "CK_DATA_HOME": str(_WORK / "ck-data"), "CK_CONFIG_HOME": str(_WORK / "ck-config"),
           "CLAUDE_CONFIG_DIR": str(_WORK / "claude-home")}
    if unattended:
        env["CK_RUN_HEADLESS"] = "1"
    return env


def _answer(name, args, sub, unattended):
    from claude_kiro.antigravity.hook_entry import handle
    payload = K.hook_payload(K.PRE_EVENT, name, args, sub=sub, cwd=_WORK)
    answer = handle("pre-tool", payload, _env(unattended))
    assert isinstance(answer, dict), answer
    return answer


def _check(name, args, sub):
    shown = f"{name} {args!r} sub={sub}"
    unattended = _answer(name, args, sub, True)
    assert unattended.get("decision") == "deny", f"not denied when unattended: {shown}: {unattended}"
    assert unattended.get("reason"), f"denied without a reason: {shown}"
    interactive = _answer(name, args, sub, False)
    # With cwd _WORK outside any checkout and project, pre_tool_guard has no rule for these forms (it only guards
    # test files inside a checkout), so the guard's own decision is to let the call through. Any deny or force_ask
    # here can only come from the always-denied list being applied in an interactive run.
    assert interactive.get("decision") not in ("deny", "force_ask", "ask"), (
        f"the interactive run stopped the call although the guard alone lets it through: {shown}: {interactive}")


@settings(**SETTINGS)
@given(denied_commands(), SUB)
def test_tc76_p29_git_forms_are_denied_when_unattended_and_left_to_the_guard_otherwise(case, sub):
    _rule, command = case
    _check("run_command", {"CommandLine": command}, sub)


@settings(**SETTINGS)
@given(surrounded(), SUB)
def test_tc76_p29_surrounded_git_forms_follow_the_mode(case, sub):
    _rule, command = case
    _check("run_command", {"CommandLine": command}, sub)


@settings(**SETTINGS)
@given(credential_commands(), SUB)
def test_tc76_p29_credential_commands_follow_the_mode(command, sub):
    _check("run_command", {"CommandLine": command}, sub)


@settings(**SETTINGS)
@given(message_commands(), SUB)
def test_tc76_p29_git_messages_that_run_a_command_follow_the_mode(command, sub):
    _check("run_command", {"CommandLine": command}, sub)


@settings(**SETTINGS)
@given(CRED, FILE_TOOLS, SUB)
def test_tc76_p29_file_tools_on_credential_paths_follow_the_mode(path, tool, sub):
    args = {"Path": path}
    if tool == "write_file":
        args["Content"] = "x"
    elif tool == "edit_file":
        args.update({"Target": "a", "Replacement": "b"})
    _check(tool, args, sub)
