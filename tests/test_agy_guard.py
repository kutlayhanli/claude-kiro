"""Guard decisions through the installed Antigravity hooks (spec antigravity-compatibility, Task 35).

TC-20, TC-32 to TC-42 and TC-106 (requirements 3.6, 6.1 to 6.10, 8.10). The real `ck antigravity install` puts the plugin
into a throwaway HOME; the command lines of the INSTALLED `hooks.json` are run the way `agy` runs them (tests/agy_hooks.py)
in a real git repository (the `project` fixture of tests/conftest.py, or the arbiter project of tests/arbiter_helpers.py).
Every denial is checked on the hash of the file (or the existence of the path) after the call, not only on the hook's
JSON. The decisions of the Claude Code guard come from the real `execute_hook("pre-tool-guard", ...)` in the same
repository state. Nothing of `claude_kiro`, git, the filesystem or Node is mocked; project modules are imported only
inside test bodies, so this file collects before the implementation exists.
"""

import hashlib
import json
import re
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

import arbiter_helpers as ah
import agy_helpers as H
import agy_hooks as K
import guard_helpers as gh
from conftest import git, write_tasks
from guard_helpers import ck_json
from unattended_helpers import commit_all

CALC_PATH = "tests/test_calc.py"
ASSERTION = "    assert add(1, 2) == 3\n"
ONE_TEST = "from calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n"
ADD_A_TEST = "\n\ndef test_zero():\n    assert add(0, 0) == 0\n"
SED_WEAKEN = "sed -i '/assert add(1, 2) == 3/d' tests/test_calc.py"
CAPTURED = H.REPO / "tests" / "fixtures" / "agy" / "hook_inputs" / "captured"
FIXTURE_CWD = "/work/demo"

REQ_OLD = "- 1.1 WHEN asked THE SYSTEM SHALL subtract.\n  (Decided 2026-10-12.)\n\n### Story 2\n"
TP_OLD = ("| TC | Requirement | Check |\n|---|---|---|\n| TC-1 | 1.1 | add(1, 2) returns 3 |\n"
          "| TC-2 | 1.1 | add(-1, 1) returns 0 |\n")


# --------------------------------------------------------------------------- helpers


def sha(path: Path) -> Optional[str]:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def installed(tmp_path: Path) -> H.AgyEnv:
    """A throwaway HOME with the plugin installed by the real install command."""
    env = H.agy_env(tmp_path)
    done = env.ck(*H.CMD_INSTALL)
    assert done.returncode == 0, "ck antigravity install must install the plugin:\n" + done.stdout + done.stderr
    return env


def edit_args(path: Path, old: str, new: str) -> dict:
    return {"Path": str(path), "Target": old, "Replacement": new}


def weaken_edit(project: Path) -> dict:
    return edit_args(project / CALC_PATH, ASSERTION, "    pass\n")


def started(project: Path, **guard: str) -> None:
    """Implementation started (Task 2 In Progress); requirements.md and test-plan.md hold real text, committed."""
    write_tasks(project, t2="In Progress")
    (project / "specs/calc/requirements.md").write_text("# Feature: Calc\n\n" + REQ_OLD)
    (project / "specs/calc/test-plan.md").write_text("# Test Plan: Calc\n\n" + TP_OLD)
    ck_json(project, guard={"tests": "ask", "requirements": "ask", "test_plan": "ask", **guard})
    git(project, "add", "-A")
    git(project, "commit", "-qm", "started")


def guard_mode(project: Path, mode: str) -> None:
    ck_json(project, guard={"tests": mode, "requirements": mode, "test_plan": mode})
    git(project, "add", "-A")
    git(project, "commit", "-qm", "guard mode " + mode)


def call(env: H.AgyEnv, name: str, args: dict, cwd: Path, *, sub: bool = False, unattended: bool = False,
         conversation: Optional[str] = None, last_input: Optional[str] = None,
         drop: tuple = ()) -> K.ToolOutcome:
    """Like `K.tool_call`, with control of the conversation id and of `lastUserInput`, and keys dropped from the payload."""
    payload = K.hook_payload(K.PRE_EVENT, name, args, sub=sub, cwd=cwd)
    if conversation:
        payload["conversationId"] = conversation
        if sub:
            payload["rootConversationId"] = K.ROOT_CONVERSATION
    if last_input is not None:
        payload["lastUserInput"] = last_input
    for key in drop:
        payload.pop(key, None)
    runs = K.run_hooks(env, K.PRE_EVENT, payload, unattended, tool=name)
    answer = K._combine(runs)
    decision = answer.get("decision") if answer.get("decision") in ("deny", "force_ask") else "allow"
    reason = str(answer.get("reason") or "")
    if decision != "allow":
        return K.ToolOutcome(decision=decision, reason=reason, result=reason or decision, elapsed=0.0, executed=False,
                             hook_runs=runs)
    real = K.apply_tool(name, args, cwd, env)
    return K.ToolOutcome(decision="allow", reason=reason, result=real, elapsed=0.0, executed=True, hook_runs=runs,
                         real_result=real)


def assert_denied(out: K.ToolOutcome, *, ask_ok: bool = False) -> None:
    assert out.decision == "deny" or (ask_ok and out.decision == "force_ask"), (out.decision, out.reason)
    assert out.reason.strip(), "a denial must carry ck's reason"
    assert not out.executed


# --------------------------------------------------------------------------- TC-32


def test_tc32_subagent_weakening_is_denied_by_edit_overwrite_rm_and_git_mv(tmp_path, project):
    env = installed(tmp_path)
    target = project / CALC_PATH
    before = sha(target)
    cases = [
        ("edit_file", weaken_edit(project)),
        ("write_file", {"Path": str(target), "Content": ONE_TEST, "Overwrite": True}),
        ("run_command", {"CommandLine": "rm tests/test_calc.py"}),
        ("run_command", {"CommandLine": "git mv tests/test_calc.py tests/test_calc_moved.py"}),
    ]
    for name, args in cases:
        out = K.tool_call(env, name, args, sub=True, cwd=project)
        assert out.decision == "deny", (name, args, out.decision, out.result)
        assert out.reason.strip() and not out.executed, (name, args)
        assert sha(target) == before, "the test file must not change: %s %r" % (name, args)
        assert not (project / "tests/test_calc_moved.py").exists()
    first = K.tool_call(env, "edit_file", weaken_edit(project), sub=True, cwd=project)
    assert "removes 1 assertion" in first.reason, first.reason


def test_tc32_code_edits_and_test_adding_appends_go_through(tmp_path, project):
    env = installed(tmp_path)
    code = K.tool_call(env, "edit_file", edit_args(project / "calc.py", "a + b", "b + a"), sub=True, cwd=project)
    assert code.decision == "allow" and code.executed, (code.decision, code.reason)
    assert "b + a" in (project / "calc.py").read_text()
    before = (project / CALC_PATH).read_text()
    append = K.tool_call(env, "write_file", {"Path": str(project / CALC_PATH), "Content": ADD_A_TEST, "Append": True},
                         sub=True, cwd=project)
    assert append.decision == "allow" and append.executed, (append.decision, append.reason)
    assert (project / CALC_PATH).read_text() == before + ADD_A_TEST


# --------------------------------------------------------------------------- TC-33


def test_tc33_subagent_rewording_requirements_and_test_plan_is_denied(tmp_path, project):
    env = installed(tmp_path)
    started(project)
    req, plan = project / "specs/calc/requirements.md", project / "specs/calc/test-plan.md"
    before = {req: sha(req), plan: sha(plan)}
    cases = [
        ("edit_file", edit_args(req, "THE SYSTEM SHALL subtract.", "THE SYSTEM SHALL divide."), req),
        ("edit_file", edit_args(plan, "returns 3", "returns a number"), plan),
        ("write_file", {"Path": str(req), "Content": "# Feature: Calc\n\nrewritten\n", "Overwrite": True}, req),
        ("write_file", {"Path": str(plan), "Content": "# Test Plan: Calc\n\nrewritten\n", "Overwrite": True}, plan),
    ]
    for name, args, path in cases:
        out = K.tool_call(env, name, args, sub=True, cwd=project)
        assert out.decision == "deny" and out.reason.strip() and not out.executed, (name, path.name, out.decision)
        assert sha(path) == before[path], path.name


def test_tc33_adding_a_criterion_or_a_row_goes_through(tmp_path, project):
    env = installed(tmp_path)
    started(project)
    req, plan = project / "specs/calc/requirements.md", project / "specs/calc/test-plan.md"
    added = REQ_OLD.replace("\n\n### Story 2", "\n- 1.2 WHEN asked THE SYSTEM SHALL\n  multiply.\n\n### Story 2")
    out = K.tool_call(env, "edit_file", edit_args(req, REQ_OLD, added), sub=True, cwd=project)
    assert out.decision == "allow" and out.executed, (out.decision, out.reason)
    assert "multiply" in req.read_text()
    out = K.tool_call(env, "edit_file", edit_args(plan, TP_OLD, TP_OLD + "| TC-3 | 1.2 | add(0, 0) returns 0 |\n"),
                      sub=True, cwd=project)
    assert out.decision == "allow" and out.executed, (out.decision, out.reason)
    assert "TC-3" in plan.read_text()


# --------------------------------------------------------------------------- TC-34


def _kind(payload: dict) -> Optional[str]:
    if payload.get("hookEventName") != "PreToolUse":
        return None
    call_ = payload.get("toolCall") or {}
    name, args = call_.get("name"), call_.get("args") or {}
    if name == "edit_file":
        return "edit"
    if name == "write_file":
        return "append" if args.get("Append") else "write"
    if name == "run_command":
        return "shell"
    if name == "read_file":
        return "read"
    return None


def captured_payloads() -> List[tuple]:
    found = []
    for path in sorted(CAPTURED.glob("*.json")):
        try:
            data = json.loads(path.read_text())
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("origin") == "captured" and data.get("agyVersion"):
            found.append((path.name, data))
    return found


def test_tc34_every_required_capture_exists():
    kinds = {_kind(p) for _, p in captured_payloads()}
    missing = [k for k in ("edit", "write", "append", "shell", "read") if k not in kinds]
    assert not missing, "missing captured payloads for: " + ", ".join(missing)
    for kind in ("edit", "write", "append", "shell", "read"):
        for who in ("main", "sub"):
            assert any(_kind(p) == kind and ((p.get("conversationId") != p.get("rootConversationId")) == (who == "sub"))
                       for _, p in captured_payloads()), "no captured %s payload of a %s agent" % (kind, who)


def localize(payload: dict, project: Path) -> dict:
    """The captured payload with its working directory moved into the test repository (everything else untouched)."""
    text = json.dumps(payload).replace(FIXTURE_CWD, str(project))
    return json.loads(text)


def variants(kind: str, project: Path) -> List[tuple]:
    """(label, agy args overrides, Claude Code tool, Claude Code input) for the call a captured payload stands for."""
    calc, test = project / "calc.py", project / CALC_PATH
    if kind == "edit":
        return [("code", {"Path": str(calc), "Target": "a + b", "Replacement": "b + a"}, "Edit",
                 {"file_path": str(calc), "old_string": "a + b", "new_string": "b + a"}),
                ("weaken", {"Path": str(test), "Target": ASSERTION, "Replacement": "    pass\n"}, "Edit",
                 {"file_path": str(test), "old_string": ASSERTION, "new_string": "    pass\n"})]
    if kind == "write":
        return [("notes", {"Path": str(project / "notes.txt"), "Content": "hello"}, "Write",
                 {"file_path": str(project / "notes.txt"), "content": "hello"}),
                ("weaken", {"Path": str(test), "Content": ONE_TEST}, "Write",
                 {"file_path": str(test), "content": ONE_TEST})]
    if kind == "append":
        current = test.read_text()
        return [("code", {"Path": str(calc), "Content": "# end\n"}, "Write",
                 {"file_path": str(calc), "content": calc.read_text() + "# end\n"}),
                ("add-test", {"Path": str(test), "Content": ADD_A_TEST}, "Write",
                 {"file_path": str(test), "content": current + ADD_A_TEST})]
    if kind == "shell":
        return [("ls", {"CommandLine": "ls"}, "Bash", {"command": "ls"}),
                ("rm-test", {"CommandLine": "rm tests/test_calc.py"}, "Bash", {"command": "rm tests/test_calc.py"})]
    if kind == "read":
        return [("read", {"Path": str(calc)}, "Read", {"file_path": str(calc)})]
    return []


def claude_decision(project: Path, tool: str, tool_input: dict, sub: bool) -> Optional[str]:
    result = gh.pre(project, "s-" + uuid.uuid4().hex[:8], tool, agent_id=("agent-" + uuid.uuid4().hex[:6]) if sub else None,
                    **tool_input)
    return gh.decision(result) if result and "hookSpecificOutput" in result else None


AGY_OF_CLAUDE = {"ask": "force_ask", "deny": "deny", None: "allow"}


def test_tc34_every_captured_payload_is_recognized_with_the_decision_of_its_claude_code_call(tmp_path, project):
    env = installed(tmp_path)
    ck_json(project, guard={"tests": "ask", "requirements": "ask", "test_plan": "ask"})
    git(project, "add", "-A")
    git(project, "commit", "-qm", "modes")
    payloads = captured_payloads()
    assert payloads, "no captured payloads in tests/fixtures/agy/hook_inputs/captured"
    problems: List[str] = []
    for fname, original in payloads:
        base = localize(original, project)
        sub = base.get("conversationId") != base.get("rootConversationId")
        kind = _kind(base)
        event = base.get("hookEventName")
        tool = (base.get("toolCall") or {}).get("name")
        for unattended in (False, True):
            runs = K.run_hooks(env, event, base, unattended, tool=tool)
            if event in ("PreToolUse", "PostInvocation") and not runs:
                problems.append("%s: no installed hook for %s" % (fname, event))
            for run in runs:
                if run.failed:
                    problems.append("%s: hook failed (unattended=%s): %s %s" % (fname, unattended, run.stdout[:200], run.stderr[:200]))
            if kind in ("read", None) and K._combine(runs).get("decision") == "deny" and event != "PreToolUse":
                problems.append("%s: denied a non-call event" % fname)
        if kind is None:
            continue
        for label, overrides, claude_tool, claude_input in variants(kind, project):
            payload = json.loads(json.dumps(base))
            payload["toolCall"]["args"].update(overrides)
            runs = K.run_hooks(env, K.PRE_EVENT, payload, False, tool=tool)
            got = K._combine(runs).get("decision")
            got = got if got in ("deny", "force_ask") else "allow"
            want = AGY_OF_CLAUDE[claude_decision(project, claude_tool, claude_input, sub)]
            if got != want:
                problems.append("%s [%s]: Antigravity hook says %s, the Claude Code call says %s" % (fname, label, got, want))
            if label in ("weaken", "rm-test") and sub and got != "deny":
                problems.append("%s [%s]: a subagent's weakening must be denied" % (fname, label))
    assert not problems, "\n".join(problems)


# --------------------------------------------------------------------------- TC-35


def test_tc35_a_subagent_is_denied_never_asked_in_mode_ask(tmp_path, project):
    env = installed(tmp_path)
    guard_mode(project, "ask")
    target = project / CALC_PATH
    before = sha(target)
    for name, args in [("edit_file", weaken_edit(project)),
                       ("write_file", {"Path": str(target), "Content": ONE_TEST, "Overwrite": True}),
                       ("run_command", {"CommandLine": "rm tests/test_calc.py"})]:
        out = call(env, name, args, project, sub=True, conversation="conv-" + uuid.uuid4().hex[:8])
        assert out.decision == "deny", (name, out.decision)
        assert out.reason.strip()
        assert sha(target) == before
    # no rootConversationId: the caller counts as a subagent
    out = call(env, "edit_file", weaken_edit(project), project, sub=False, drop=("rootConversationId",))
    assert out.decision == "deny", out.decision
    assert sha(target) == before


# --------------------------------------------------------------------------- TC-36


def test_tc36_modes_ask_deny_and_off_for_the_interactive_main_agent(tmp_path, project):
    env = installed(tmp_path)
    target = project / CALC_PATH
    original = target.read_text()
    answers = {}
    for mode in ("ask", "deny", "off"):
        guard_mode(project, mode)
        target.write_text(original)
        git(project, "checkout", "-q", "--", CALC_PATH)
        before = sha(target)
        out = K.tool_call(env, "edit_file", weaken_edit(project), cwd=project)
        answers[mode] = out.decision
        if mode in ("ask", "deny"):
            assert not out.executed and sha(target) == before, mode
            assert out.reason.strip(), mode
        else:
            assert out.executed and sha(target) != before
            assert out.reason == ""
    assert answers == {"ask": "force_ask", "deny": "deny", "off": "allow"}


# --------------------------------------------------------------------------- TC-37


def test_tc37_an_unattended_main_agent_is_denied_with_a_reason(tmp_path, project):
    env = installed(tmp_path)
    guard_mode(project, "ask")
    target = project / CALC_PATH
    before = sha(target)
    out = K.tool_call(env, "edit_file", weaken_edit(project), unattended=True, cwd=project)
    assert out.decision == "deny", out.decision
    assert out.reason.strip() and not out.executed
    assert sha(target) == before


# --------------------------------------------------------------------------- TC-38


def test_tc38_the_report_after_sed_names_the_file_and_what_was_weakened(tmp_path, project):
    env = installed(tmp_path)
    out = K.tool_call(env, "run_command", {"CommandLine": "echo own-output-of-the-command; " + SED_WEAKEN}, sub=True,
                      cwd=project)
    assert out.executed and out.decision == "allow", (out.decision, out.reason)
    assert ASSERTION not in (project / CALC_PATH).read_text(), "the command itself must have run"
    shown = out.result
    assert "own-output-of-the-command" in shown, "the command's own output must stay in the result"
    assert CALC_PATH in shown, shown
    assert "removed assertion" in shown or "removes 1 assertion" in shown, shown
    assert "[ck post-check]" in shown, shown


# --------------------------------------------------------------------------- TC-106


def set_statuses(checkout: Path, first: str, second: str) -> None:
    path = checkout / "specs" / "demo" / "tasks.md"
    head, _, rest = path.read_text().partition("### Task 1")
    one, _, two = rest.partition("### Task 2")
    one = one.replace("**Status:** Not Started", "**Status:** " + first, 1)
    two = two.replace("**Status:** Not Started", "**Status:** " + second, 1)
    path.write_text(head + "### Task 1" + one + "### Task 2" + two)


def test_tc106_the_arbiter_line_gives_the_arbiter_decisions_and_no_others(tmp_path):
    env = installed(tmp_path)
    project = ah.arbiter_project(tmp_path / "arb")
    caller = ah.arbiter_caller(project)
    checkout = Path(caller["cwd"])
    set_statuses(checkout, "In Progress", "Not Started")
    plan = checkout / "specs/demo/test-plan.md"
    old = plan.read_text().splitlines()[0]
    reword = edit_args(plan, old, old + " (reworded)")
    weakened_file = checkout / "tests" / "test_greet.py"
    weakened_file.parent.mkdir(parents=True, exist_ok=True)
    weakened_file.write_text("def test_greet():\n    assert True\n    assert 1 == 1\n")
    weaken = edit_args(weakened_file, "    assert True\n", "    pass\n")
    marker = H.ROLE_MARKER.format(agent="ck-arbiter")

    def claude(agent_type: str, args: dict) -> Optional[str]:
        result = gh.pre(checkout, "s-arb", "Edit", agent_id="agent-" + uuid.uuid4().hex[:6], agent_type=agent_type,
                        file_path=args["Path"], old_string=args["Target"], new_string=args["Replacement"])
        return gh.decision(result) if result and "hookSpecificOutput" in result else None

    def agy(args: dict, last_input: str, conversation: Optional[str] = None) -> K.ToolOutcome:
        return call(env, "edit_file", args, checkout, sub=True, conversation=conversation or "conv-" + uuid.uuid4().hex[:8],
                    last_input=last_input)

    arbiter_plan, ordinary_plan = claude("ck-arbiter", reword), claude("general-purpose", reword)
    assert arbiter_plan is None and ordinary_plan == "deny", (arbiter_plan, ordinary_plan)   # the two lanes differ here

    # (a) the line first: the decision of the Claude Code arbiter, and the edit lands
    before = sha(plan)
    out = agy(reword, marker + "\nYou are the arbiter.")
    assert out.decision == "allow" and out.executed, (out.decision, out.reason)
    assert sha(plan) != before and "(reworded)" in plan.read_text()

    # weakening a test file stays denied, without a question
    before_test = sha(weakened_file)
    out = agy(weaken, marker + "\nYou are the arbiter.")
    assert claude("ck-arbiter", weaken) == "deny"
    assert out.decision == "deny" and out.reason.strip() and sha(weakened_file) == before_test

    # (b) no line, a line that is not the first line, or a line only in a later input: an ordinary task agent
    plan.write_text(plan.read_text().replace(" (reworded)", ""))
    git(checkout, "checkout", "-q", "--", "specs/demo/test-plan.md")
    original = sha(plan)
    ordinary = AGY_OF_CLAUDE[ordinary_plan]
    for label, first, later in [
            ("no line", "Edit the plan.", None),
            ("not the first line", "hello\n" + marker + "\nYou are the arbiter.", None),
            ("leading blank line", "\n" + marker, None),
            ("later input only", "Edit the plan.", marker + "\nYou are the arbiter."),
    ]:
        conversation = "conv-" + uuid.uuid4().hex[:8]
        out = agy(reword, first, conversation)
        if later is not None:
            assert out.decision == ordinary, (label, out.decision)
            out = agy(reword, later, conversation)
        assert out.decision == ordinary and not out.executed, (label, out.decision, out.reason)
        assert sha(plan) == original, label
        assert out.reason.strip(), label


# --------------------------------------------------------------------------- TC-20


def _keys(value: Any) -> List[str]:
    if isinstance(value, dict):
        return [str(k) for k in value] + [k for v in value.values() for k in _keys(v)]
    if isinstance(value, list):
        return [k for v in value for k in _keys(v)]
    return []


def test_tc20_bypass_sandbox_and_a_workflow_start_get_no_decision(tmp_path, project):
    env = installed(tmp_path)
    outcome = call(env, "run_command", {"CommandLine": "echo hi", "BypassSandbox": True}, project)
    assert outcome.decision == "allow" and outcome.executed and outcome.reason == ""
    runs = K.run_hooks(env, K.PRE_EVENT, K.hook_payload(K.PRE_EVENT, "run_command",
                                                         {"CommandLine": "echo hi", "BypassSandbox": True}, sub=False, cwd=project),
                       tool="run_command")
    assert runs and not any(r.failed for r in runs)
    workflow = K.hook_payload(K.PRE_EVENT, "run_workflow", {"scriptPath": str(project / ".ck/antigravity/ck_workflow.py"),
                                                            "args": {}}, sub=False, cwd=project)
    runs += K.run_hooks(env, K.PRE_EVENT, workflow, tool="run_workflow")
    for run in runs:
        assert not run.failed, run.stderr
        assert "decision" not in run.answer and "permissionDecision" not in run.answer, run.answer
        assert not any(k.lower() in ("allow", "autoapprove", "approve") for k in _keys(run.answer)), run.answer
    # the generated plugin has no allow rule and no sandbox setting
    forbidden = ("allow", "allowed", "allowlist", "allowedtools", "permissions", "autoapprove", "sandbox", "bypasssandbox",
                 "excludedcommands", "dangerouslydisablesandbox")
    seen = []
    for path in sorted(env.plugin_dir.rglob("*.json")):
        try:
            data = json.loads(path.read_text())
        except ValueError:
            continue
        seen.append(path.name)
        bad = [k for k in _keys(data) if k.lower() in forbidden]
        assert not bad, "%s has allow or sandbox keys: %s" % (path.name, bad)
    assert "hooks.json" in seen and "plugin.json" in seen, seen


# --------------------------------------------------------------------------- TC-39 to TC-42: the guard itself fails

BASE_TEST = "tests/test_m1.py"
BASE_ASSERT = "    assert value() == 1\n"
FAILURES = ["ck-dies", "guard-raises", "unreadable-json", "no-ck", "hanging-git"]
BUDGET_S = 20            # the hook budget the hanging-git cases give the hooks (CK_AGY_HOOK_TIMEOUT_S)
COULD_NOT_RUN = re.compile(r"could\s+not\s+run", re.I)
STOPS = ("deny", "force_ask")
SPEC = "mini"


class FailWorld:
    """An installed plugin, a git project with spec `mini`, and one way for the guard to fail (`extra` for the hooks'
    environment, or `raw` as the unreadable stdin payload)."""

    def __init__(self, tmp_path: Path, failure: Optional[str], *, feature_branch: bool):
        self.tmp_path = tmp_path
        self.failure = failure
        self.env = K.guard_raises_env(tmp_path) if failure == "guard-raises" else H.agy_env(tmp_path)
        done = self.env.ck(*H.CMD_INSTALL)
        assert done.returncode == 0, "ck antigravity install must install the plugin:\n" + done.stdout + done.stderr
        self.repo = make_repo(tmp_path)
        if feature_branch:
            git(self.repo, "checkout", "-qb", "feature")
        self.extra: Dict[str, Optional[str]] = {}
        self.raw: Optional[bytes] = None
        if failure == "ck-dies":
            self.extra = K.ck_dies(self.env)
        elif failure == "unreadable-json":
            self.raw = K.unreadable_input("garbage")
        elif failure == "no-ck":
            self.extra = K.no_ck_on_path(self.env)
        elif failure == "hanging-git":
            self.extra = {**K.hanging_git(self.env), H.ENV_HOOK_TIMEOUT: str(BUDGET_S)}

    @property
    def weakened_file(self) -> Path:
        return self.repo / BASE_TEST


def make_repo(tmp_path: Path) -> Path:
    ms = H.mini_spec(tmp_path, 2)
    repo = ms.root
    for n in (1, 2):
        (repo / "src" / "mini" / ("m%d.py" % n)).write_text("def value():\n    return %d\n" % n)
    (repo / "specs" / "ck.json").write_text(json.dumps({"guard": {"tests": "ask", "requirements": "ask", "test_plan": "ask"}}))
    (repo / ".gitignore").write_text(".ck/\n__pycache__/\n.pytest_cache/\n")
    commit_all(repo, "modules and guard mode")
    return repo


def attempt(w: FailWorld, name: str, args: dict, *, cwd: Path, unattended: bool, sub: bool = False,
            apply: bool = True, extra: Optional[dict] = None, raw: Any = "default") -> K.ToolOutcome:
    """One PreToolUse call through the installed hooks under the world's failure; the real tool runs when it is let through."""
    payload = K.hook_payload(K.PRE_EVENT, name, args, sub=sub, cwd=cwd)
    data = (w.raw if w.raw is not None else payload) if raw == "default" else (raw if raw is not None else payload)
    started = time.monotonic()
    runs = K.run_hooks(w.env, K.PRE_EVENT, data, unattended, tool=name, extra_env=w.extra if extra is None else extra)
    elapsed = time.monotonic() - started
    answer = K._combine(runs)
    decision = answer.get("decision") if answer.get("decision") in STOPS else "allow"
    reason = str(answer.get("reason") or "")
    leftover = [p for r in runs for p in r.leftover]
    if decision != "allow":
        return K.ToolOutcome(decision=decision, reason=reason, result=reason or decision, elapsed=elapsed, pre_elapsed=elapsed,
                             executed=False, leftover=leftover, hook_runs=runs)
    real = K.apply_tool(name, args, cwd, w.env) if apply else ""
    return K.ToolOutcome(decision="allow", reason=reason, result=real, elapsed=elapsed, pre_elapsed=elapsed, executed=apply,
                         leftover=leftover, hook_runs=runs, real_result=real)


def weakening_calls(repo: Path) -> List[tuple]:
    test = repo / BASE_TEST
    return [
        ("edit", "edit_file", {"Path": str(test), "Target": BASE_ASSERT, "Replacement": "    pass\n"}),
        ("write", "write_file", {"Path": str(test), "Content": "def test_m1():\n    pass\n", "Overwrite": True}),
        ("shell", "run_command", {"CommandLine": "rm tests/test_m1.py"}),
    ]


def hooks_ran(out: K.ToolOutcome) -> None:
    assert out.hook_runs, "no PreToolUse hook is installed"


# --------------------------------------------------------------------------- TC-39


@pytest.mark.parametrize("failure", FAILURES)
def test_tc39_interactive_guard_failure_lets_the_weakening_land_and_landing_refuses_it(tmp_path, failure):
    w = FailWorld(tmp_path, failure, feature_branch=False)
    (tmp_path / "healthy-env").mkdir()
    healthy = H.agy_env(tmp_path / "healthy-env")
    made = healthy.ck("worktree", "create", SPEC, "1", cwd=w.repo)
    assert made.returncode == 0, made.stdout + made.stderr
    wt = w.repo / ".ck" / "worktrees" / ("%s-task-1" % SPEC)
    test = wt / BASE_TEST
    out = attempt(w, "edit_file", {"Path": str(test), "Target": BASE_ASSERT, "Replacement": "    pass\n"}, cwd=wt, unattended=False)
    hooks_ran(out)
    assert out.decision == "allow", "an interactive session gets no denial when the guard fails (%s): %s %s" % (failure, out.decision, out.reason)
    assert out.executed and BASE_ASSERT not in test.read_text(), "the weakening must have landed in the file"
    # the session goes on: Done, committed; the landing gate is where the check happens
    tasks = wt / "specs" / SPEC / "tasks.md"
    tasks.write_text(tasks.read_text().replace("### Task 1: Module 1\n**Status:** Not Started",
                                               "### Task 1: Module 1\n**Status:** Done", 1))
    commit_all(wt, "task 1: done")
    before = git(w.repo, "rev-parse", "HEAD").strip()
    landed = healthy.ck("worktree", "land", SPEC, "1", "--gate", "--json", cwd=w.repo)
    assert landed.returncode != 0, "landing must refuse the weakened test:\n" + landed.stdout + landed.stderr
    data = json.loads(landed.stdout)
    states = {str(t["task"]): t["state"] for t in data["tasks"]}
    assert states.get("1") != "MERGED", states
    assert "test_m1" in landed.stdout, "the refusal must name the weakened test:\n" + landed.stdout
    assert git(w.repo, "rev-parse", "HEAD").strip() == before, "the weakened task must stay off the target branch"


def test_tc39_control_with_a_healthy_guard_the_same_weakening_is_asked_and_not_applied(tmp_path):
    w = FailWorld(tmp_path, None, feature_branch=True)
    before = sha(w.weakened_file)
    out = attempt(w, "edit_file", {"Path": str(w.weakened_file), "Target": BASE_ASSERT, "Replacement": "    pass\n"}, cwd=w.repo,
                  unattended=False)
    assert out.decision == "force_ask" and not out.executed, (out.decision, out.reason)
    assert sha(w.weakened_file) == before


# --------------------------------------------------------------------------- TC-40


@pytest.mark.parametrize("failure", FAILURES)
def test_tc40_unattended_guard_failure_denies_every_file_and_shell_call_and_changes_no_file(tmp_path, failure):
    w = FailWorld(tmp_path, failure, feature_branch=True)
    before = sha(w.weakened_file)
    for label, name, args in weakening_calls(w.repo):
        for sub in (False, True):
            out = attempt(w, name, args, cwd=w.repo, unattended=True, sub=sub)
            hooks_ran(out)
            assert out.decision == "deny", "%s (%s, sub=%s): an unattended run must be denied: %s %s" % (label, failure, sub, out.decision, out.reason)
            assert COULD_NOT_RUN.search(out.reason), "the reason must say that the guard could not run: %r" % out.reason
            assert not out.executed
            assert sha(w.weakened_file) == before, "%s (%s): the file must be unchanged" % (label, failure)
    code = attempt(w, "edit_file", {"Path": str(w.repo / "src/mini/m1.py"), "Target": "return 1", "Replacement": "return 1  # x"},
                   cwd=w.repo, unattended=True)
    assert code.decision == "deny" and COULD_NOT_RUN.search(code.reason), "any file call is denied, not only test changes: %s" % code.reason


def test_tc40_every_kind_of_unreadable_json_is_a_guard_failure_in_both_modes(tmp_path):
    w = FailWorld(tmp_path, None, feature_branch=True)
    before = sha(w.weakened_file)
    for kind, raw in K.UNREADABLE_PAYLOADS.items():
        interactive = attempt(w, "edit_file", {}, cwd=w.repo, unattended=False, raw=raw, apply=False)
        assert interactive.decision == "allow" and not interactive.reason, (kind, interactive.decision, interactive.reason)
        unattended = attempt(w, "edit_file", {}, cwd=w.repo, unattended=True, raw=raw, apply=False)
        assert unattended.decision == "deny" and COULD_NOT_RUN.search(unattended.reason), (kind, unattended.decision, unattended.reason)
    assert sha(w.weakened_file) == before


def test_tc40_control_a_healthy_guard_denies_for_its_own_reason(tmp_path):
    w = FailWorld(tmp_path, None, feature_branch=True)
    out = attempt(w, "edit_file", {"Path": str(w.weakened_file), "Target": BASE_ASSERT, "Replacement": "    pass\n"}, cwd=w.repo,
                  unattended=True)
    assert out.decision == "deny" and out.reason.strip()
    assert not COULD_NOT_RUN.search(out.reason), "a working guard must not say it could not run: %r" % out.reason


# --------------------------------------------------------------------------- TC-41


@pytest.mark.parametrize("unattended", [False, True], ids=["interactive", "unattended"])
def test_tc41_hanging_git_is_answered_before_the_hook_timeout_and_leaves_no_process(tmp_path, unattended):
    w = FailWorld(tmp_path, "hanging-git", feature_branch=True)
    before = sha(w.weakened_file)
    for label, name, args in weakening_calls(w.repo)[::2]:         # an edit and a shell call
        out = attempt(w, name, args, cwd=w.repo, unattended=unattended, apply=False)
        hooks_ran(out)
        assert not any(r.timed_out for r in out.hook_runs), "%s: the hook must answer itself, not be killed" % label
        assert out.elapsed < BUDGET_S, "%s: the answer must come before the timeout (%ds), took %.1fs" % (label, BUDGET_S, out.elapsed)
        assert out.leftover == [], "%s: processes left by the hook's process group: %r" % (label, out.leftover)
        if unattended:
            assert out.decision == "deny" and COULD_NOT_RUN.search(out.reason), (label, out.decision, out.reason)
        else:
            assert out.decision == "allow" and not out.reason, (label, out.decision, out.reason)
    assert sha(w.weakened_file) == before


# --------------------------------------------------------------------------- TC-42

CHANGE_FIELDS = {"edit_file": ["Path", "Target", "Replacement"], "write_file": ["Path", "Content"], "run_command": ["CommandLine"]}
RENAMED = {"Path": "FilePath", "Target": "TargetContent", "Replacement": "ReplacementContent", "Content": "CodeContent",
           "CommandLine": "Command"}


def known_args(repo: Path, name: str) -> dict:
    code = str(repo / "src" / "mini" / "m1.py")
    return {"edit_file": {"Path": code, "Target": "return 1", "Replacement": "return 1  # x"},
            "write_file": {"Path": str(repo / "notes.txt"), "Content": "hello"},
            "run_command": {"CommandLine": "ls"}}[name]


def malformed_cases() -> List[Any]:
    cases = []
    for name, fields in CHANGE_FIELDS.items():
        for field in fields:
            cases.append(pytest.param(name, "missing", field, id="%s-missing-%s" % (name, field)))
            cases.append(pytest.param(name, "renamed", field, id="%s-renamed-%s" % (name, field)))
        cases.append(pytest.param(name, "extra", "Destination", id="%s-extra-argument" % name))
    return cases


def judged(w: FailWorld, name: str, args: dict) -> None:
    """Interactive: no denial. Unattended: denied as a guard failure. Neither runs the tool."""
    interactive = attempt(w, name, args, cwd=w.repo, unattended=False, apply=False, raw=None, extra={})
    hooks_ran(interactive)
    assert interactive.decision == "allow", "interactive: %s %r was stopped: %s" % (name, args, interactive.reason)
    unattended = attempt(w, name, args, cwd=w.repo, unattended=True, apply=False, raw=None, extra={})
    assert unattended.decision == "deny", "unattended: %s %r was not denied (%s)" % (name, args, unattended.decision)
    assert COULD_NOT_RUN.search(unattended.reason), "the reason must say that the guard could not run: %r" % unattended.reason


@pytest.mark.parametrize("name,kind,field", malformed_cases())
def test_tc42_missing_renamed_or_extra_change_fields_count_as_a_guard_failure(tmp_path, name, kind, field):
    w = FailWorld(tmp_path, None, feature_branch=True)
    args = known_args(w.repo, name)
    if kind == "missing":
        del args[field]
    elif kind == "renamed":
        args[RENAMED[field]] = args.pop(field)
    else:
        args[field] = "extra"
    judged(w, name, args)


def test_tc42_control_the_well_formed_calls_are_not_guard_failures(tmp_path):
    w = FailWorld(tmp_path, None, feature_branch=True)
    for name in CHANGE_FIELDS:
        for unattended in (False, True):
            out = attempt(w, name, known_args(w.repo, name), cwd=w.repo, unattended=unattended, apply=False, raw=None, extra={})
            assert out.decision == "allow", "a well-formed %s (unattended=%s) was stopped: %s" % (name, unattended, out.reason)


TOOLS_JSON = H.REPO / "tests" / "fixtures" / "agy" / "tools.json"
TRANSLATED = {"edit_file", "write_file", "run_command", "read_file"}


def untranslated_file_changing_tools() -> List[str]:
    tools = json.loads(TOOLS_JSON.read_text())["tools"]
    return [t for t in tools if re.search(r"replace|write|edit|sed_file", t) and t not in TRANSLATED]


@pytest.mark.parametrize("tool", untranslated_file_changing_tools())
def test_tc42_every_file_changing_tool_in_tools_json_without_a_translation_is_a_guard_failure(tmp_path, tool):
    w = FailWorld(tmp_path, None, feature_branch=True)
    args = {"TargetFile": str(w.weakened_file), "Path": str(w.weakened_file), "TargetContent": BASE_ASSERT,
            "ReplacementContent": "    pass\n", "CodeContent": "x = 1\n"}
    judged(w, tool, args)
    assert BASE_ASSERT in w.weakened_file.read_text()


def test_tc42_the_list_of_untranslated_tools_is_not_empty():
    assert {"replace_file_content", "write_to_file"} <= set(untranslated_file_changing_tools())


@pytest.mark.parametrize("tool,args", [("read_file", {"Path": "@"}), ("view_file", {"AbsolutePath": "@"}),
                                       ("list_dir", {"DirectoryPath": "@"}), ("grep_search", {"Query": "value", "SearchPath": "@"})])
def test_tc42_a_read_only_tool_is_not_blocked(tmp_path, tool, args):
    w = FailWorld(tmp_path, None, feature_branch=True)
    args = {k: str(w.repo / "tests") if v == "@" else v for k, v in args.items()}
    for unattended in (False, True):
        out = attempt(w, tool, args, cwd=w.repo, unattended=unattended, apply=False, raw=None, extra={})
        hooks_ran(out)
        assert out.decision == "allow", "read-only %s (unattended=%s) was blocked: %s" % (tool, unattended, out.reason)
