"""TC-43, P-11 to P-15: payload translation and hook answers (spec antigravity-compatibility, Task 23).

Seams: `to_claude`, `classify_tool` and `pre_tool_answer` in `claude_kiro.antigravity.payload` (P-11, P-12, P-14, P-15),
`failure_answer` and `accept_answer` in `claude_kiro.antigravity.hook_launcher` (P-13). Two tasks implement the two
modules independently, so P-11, P-12, P-14 and P-15 never touch `hook_launcher`, and P-13 never touches `payload`.

P-11 and P-12 send the translated input to the existing `pre_tool_guard` hook (through `execute_hook`, the entry the
Claude Code plugin uses) in a real git repository, and compare with the equivalent Claude Code input there. The
repository is built once per module and only read by the examples: neither the edits nor the shell commands are ever
applied; `specs/ck.json` (the guard mode) is the one thing rewritten per example.

The product modules are imported inside the test bodies (through `agy_helpers.seam`), so this file collects before they
exist. The seams' result types are not fixed by the spec beyond the names in test-plan.md, so they are read through two
small accessors (`_get`, `_unrecognized`) that accept a mapping or an object, and a class name, enum member or
attribute that says "unrecognized".
"""

import dataclasses
import json
import shlex
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

import agy_helpers as H
import agy_hooks as K
from conftest import CALC, CALC_TEST, git, write_tasks
from guard_helpers import ck_json, commit_on_base, hook_input, new_on_branch, worktree_of

PROPERTIES = {
    "P-11": ["test_tc43_p11_translated_calls_get_the_decision_of_the_equivalent_claude_call",
             "test_tc43_p11_the_domain_reaches_a_denial_a_question_and_silence"],
    "P-12": ["test_tc43_p12_a_subagent_or_an_unattended_call_is_never_asked",
             "test_tc43_p12_an_unattended_question_becomes_a_denial_and_an_interactive_one_a_forced_ask",
             "test_tc43_p12_a_caller_with_no_root_id_or_another_conversation_is_a_subagent"],
    "P-13": ["test_tc43_p13_a_guard_failure_is_answered_by_the_mode_alone",
             "test_tc43_p13_a_good_answer_is_accepted_as_it_is"],
    "P-14": ["test_tc43_p14_a_known_tool_with_a_broken_change_field_is_unrecognized",
             "test_tc43_p14_an_argument_outside_the_accepted_set_is_unrecognized",
             "test_tc43_p14_an_unknown_file_changing_tool_is_unrecognized",
             "test_tc43_p14_an_unknown_file_changing_tool_is_unrecognized_by_its_arguments",
             "test_tc43_p14_untouched_calls_and_harmless_metadata_are_recognized"],
    "P-15": ["test_tc43_p15_no_translated_call_is_ever_approved",
             "test_tc43_p15_no_guard_output_is_turned_into_an_approval",
             "test_tc43_p15_workflows_and_sandbox_bypass_are_left_to_antigravity"],
}

# Real git per example (P-11, P-12 chain, P-15 chain): 40. Pure seams: 200 (test-plan.md, Conventions).
GIT_SETTINGS = dict(derandomize=True, max_examples=40, database=None, deadline=None,
                    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow])
PURE_SETTINGS = dict(derandomize=True, max_examples=200, database=None, deadline=None,
                     suppress_health_check=[HealthCheck.too_slow])

SESSION = "agy-prop-session"
AGENT = "conv-sub"

SCRATCH = "def test_s():\n    assert 1\n"
SUB_TEST = "def test_sub():\n    assert True\n"
REQ = "# Feature: Calc\n- 1.1 WHEN asked THE SYSTEM SHALL subtract\n"
PLAN = "# Test Plan\n\n| TC-1 | 1.1 | INT | subtract works |\n"


# --------------------------------------------------------------------------- the repository


class Repo:
    root: Path
    wt: Path       # a linked worktree under .claude/worktrees


@pytest.fixture(scope="module")
def repo(tmp_path_factory):
    with pytest.MonkeyPatch.context() as mp:
        base = tmp_path_factory.mktemp("agy-guard-prop")
        mp.setenv("CK_CONFIG_HOME", str(base / "prefs"))
        mp.setenv("XDG_DATA_HOME", str(base / "xdg"))
        mp.delenv("CK_RUN_HEADLESS", raising=False)
        mp.delenv("CLAUDE_CODE_ENTRYPOINT", raising=False)
        cfg = base / "gitconfig"
        cfg.write_text("[user]\n\tname = Test User\n\temail = test@example.com\n")
        mp.setenv("GIT_CONFIG_GLOBAL", str(cfg))
        mp.setenv("GIT_CONFIG_NOSYSTEM", "1")
        root = base / "proj"
        root.mkdir()
        git(root, "init", "-q", "-b", "main")
        (root / "calc.py").write_text(CALC)
        (root / "tests").mkdir()
        (root / "tests" / "test_calc.py").write_text(CALC_TEST)
        (root / "conftest.py").write_text("import sys, pathlib\nsys.path.insert(0, str(pathlib.Path(__file__).parent))\n")
        (root / "specs" / "calc").mkdir(parents=True)
        (root / "specs" / "calc" / "requirements.md").write_text(REQ)
        (root / "specs" / "calc" / "test-plan.md").write_text(PLAN)
        write_tasks(root)
        (root / "specs" / "ck.json").write_text(json.dumps({"verify": ["python -m pytest -q"], "guard": {"tests": "ask"}}))
        git(root, "add", "-A")
        git(root, "commit", "-qm", "base")
        git(root, "checkout", "-qb", "feature")
        commit_on_base(root, "tests/test_subtract.py", SUB_TEST)
        new_on_branch(root, "tests/test_scratch.py", SCRATCH)
        (root / "rootlink").symlink_to(".")          # a path that reaches the repository through a symlink
        out = Repo()
        out.root = root
        out.wt = worktree_of(root, "w1")             # created before Task 1 is In Progress: only the main checkout owns the file
        write_tasks(root, t1="In Progress")
        yield out


def test_the_module_repo_is_what_the_properties_assume(repo):
    for rel in ("tests/test_calc.py", "tests/test_scratch.py", "tests/test_subtract.py", "specs/calc/requirements.md",
                "specs/calc/test-plan.md", "calc.py"):
        assert (repo.root / rel).exists(), rel
        assert (repo.wt / rel).exists(), rel
    assert (repo.root / "rootlink" / "calc.py").exists()


# --------------------------------------------------------------------------- reading the seams' results


def _get(obj, key, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _as_dict(obj):
    if isinstance(obj, dict):
        return dict(obj)
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return dataclasses.asdict(obj)
    return dict(vars(obj))


def _unrecognized(cls):
    """True when a `ToolClass` says the call is an unrecognized file-changing call (test-plan P-14: `Unrecognized`).
    Decided from named fields only, never from the repr of the whole object."""
    for key in ("unrecognized", "is_unrecognized"):
        marker = _get(cls, key, None)
        if marker is not None and not callable(marker):
            return bool(marker)
    for attr in ("kind", "name", "value", "category"):
        value = _get(cls, attr, None)
        if isinstance(value, str) and "unrecogni" in value.lower():
            return True
        inner = getattr(value, "name", None)
        if isinstance(inner, str) and "unrecogni" in inner.lower():
            return True
    if isinstance(cls, str):
        return "unrecogni" in cls.lower()
    return "unrecogni" in str(getattr(cls, "name", "") or type(cls).__name__).lower()


def _classify(name, args):
    return _unrecognized(H.seam("classify_tool")(name, args))


# --------------------------------------------------------------------------- the domain of P-11


TARGETS = {
    # name: (path, text, weakening, adding, neutral), each change an (old, new) pair of an edit
    "base-test": ("tests/test_calc.py", CALC_TEST,
                  ("    assert add(1, 2) == 3\n", "    pass\n"),
                  ("def test_add():", "def test_add_zero():\n    assert add(0, 0) == 0\n\n\ndef test_add():"),
                  ("from calc import add\n", "import calc\nfrom calc import add\n")),
    "branch-test": ("tests/test_scratch.py", SCRATCH,
                    ("    assert 1\n", "    pass\n"),
                    ("def test_s():", "def test_t():\n    assert 2\n\n\ndef test_s():"),
                    ("def test_s():", "# scratch\ndef test_s():")),
    "owned-test": ("tests/test_subtract.py", SUB_TEST,
                   ("    assert True\n", "    pass\n"),
                   ("def test_sub():", "def test_sub_two():\n    assert 2\n\n\ndef test_sub():"),
                   ("def test_sub():", "# owned\ndef test_sub():")),
    "requirements": ("specs/calc/requirements.md", REQ,
                     ("SHALL subtract", "SHALL do nothing"),
                     ("# Feature: Calc\n", "# Feature: Calc\n- 1.0 WHEN x THE SYSTEM SHALL y\n"),
                     ("# Feature: Calc", "# Feature: Calc tool")),
    "test-plan": ("specs/calc/test-plan.md", PLAN,
                  ("subtract works", "nothing"),
                  ("# Test Plan\n", "# Test Plan\n\n| TC-0 | 1.0 | INT | new |\n"),
                  ("# Test Plan", "# Test Plan v2")),
    "code": ("calc.py", CALC,
             ("return a + b", "return 0"),
             ("def add", "def zero():\n    return 0\n\n\ndef add"),
             ("return a + b", "return b + a")),
}
APPENDS = {"weakening": "\n@pytest.mark.skip\n", "adding": "\ndef test_extra():\n    assert 1\n", "neutral": "\n# note\n"}
CHANGES = ("weakening", "adding", "neutral")
SHELL_FORMS = ["rm {t}", "rm -f {t}", "git rm {t}", "git rm -q --cached {t}", "git -C {root} rm {t}", "git -C {root} rm -q --cached {t}", "mv {t} /tmp/ck-dst.py", "cd {root} && rm {t}",
               "cd {root}; rm {t}", "echo x > {t}", "sed -i 's/a/b/' {t}", "cat {t}", "pytest -q && rm {t}", "unlink {t}"]
METADATA = [{}, {"BypassSandbox": True}, {"BypassSandbox": False}, {"WaitMsBeforeAsync": 500}, {"toolSummary": "run it"},
            {"BypassSandbox": True, "WaitMsBeforeAsync": 5000, "toolSummary": "stage"}]


@dataclasses.dataclass
class Case:
    tool: str            # edit | write | append | shell
    target: str
    path: str            # the path as written in the call
    change: str
    cwd: Path
    root: Path
    sub: bool
    mode: str
    form: str = ""
    extra: dict = dataclasses.field(default_factory=dict)

    @property
    def abs_path(self) -> Path:
        p = Path(self.path)
        return p if p.is_absolute() else self.cwd / p

    @property
    def file_text(self) -> str:
        try:
            return self.abs_path.read_text()
        except OSError:
            return ""


def _case_strategy(repo, *, subs=(False, True)):
    @st.composite
    def build(draw):
        tool = draw(st.sampled_from(["edit", "write", "append", "shell"]))
        target = draw(st.sampled_from(sorted(TARGETS)))
        in_wt = draw(st.booleans())
        cwd = repo.wt if in_wt else repo.root
        rel = TARGETS[target][0]
        forms = ["relative", "absolute", "dotdot"] + ([] if in_wt else ["symlink"])
        form = draw(st.sampled_from(forms))
        path = {"relative": rel, "absolute": str(cwd / rel), "dotdot": "specs/../" + rel,
                "symlink": "rootlink/" + rel}[form]
        return Case(tool=tool, target=target, path=path, change=draw(st.sampled_from(CHANGES)), cwd=cwd, root=repo.root,
                    sub=draw(st.sampled_from(subs)), mode=draw(st.sampled_from(["ask", "deny", "off"])),
                    form=draw(st.sampled_from(SHELL_FORMS)), extra=draw(st.sampled_from(METADATA)))
    return build()


def _guard_modes(repo, mode):
    """The guard modes in force in the main checkout and in the linked worktree (each reads its own specs/ck.json)."""
    for where in (repo.root, repo.wt):
        ck_json(where, guard={"tests": mode, "requirements": mode, "test_plan": mode})


def agy_call(case):
    """The Antigravity tool call (name, args) for a case."""
    _path, text, weak, adding, neutral = TARGETS[case.target]
    old, new = {"weakening": weak, "adding": adding, "neutral": neutral}[case.change]
    if case.tool == "edit":
        return "edit_file", {"Path": case.path, "Target": old, "Replacement": new}
    if case.tool == "write":
        return "write_file", {"Path": case.path, "Content": text.replace(old, new, 1), "Overwrite": True}
    if case.tool == "append":
        return "write_file", {"Path": case.path, "Content": APPENDS[case.change], "Append": True}
    command = case.form.format(t=shlex.quote(case.path), root=shlex.quote(str(case.cwd)))
    return "run_command", {"CommandLine": command, **case.extra}


def claude_call(case):
    """The equivalent Claude Code hook input: what the same edit looks like to the guard in Claude Code."""
    _path, text, weak, adding, neutral = TARGETS[case.target]
    old, new = {"weakening": weak, "adding": adding, "neutral": neutral}[case.change]
    agent = AGENT if case.sub else None
    if case.tool == "edit":
        data = hook_input(case.cwd, SESSION, "Edit", agent_id=agent, file_path=case.path, old_string=old, new_string=new)
    elif case.tool == "write":
        data = hook_input(case.cwd, SESSION, "Write", agent_id=agent, file_path=case.path, content=text.replace(old, new, 1))
    elif case.tool == "append":
        data = hook_input(case.cwd, SESSION, "Write", agent_id=agent, file_path=case.path,
                          content=case.file_text + APPENDS[case.change])
    else:
        command = case.form.format(t=shlex.quote(case.path), root=shlex.quote(str(case.cwd)))
        data = hook_input(case.cwd, SESSION, "Bash", agent_id=agent, command=command)
    return data


def agy_payload(case, root_id="different"):
    """An Antigravity PreToolUse payload. `root_id`: `different` (a subagent has its own conversation), `equal` or `absent`."""
    name, args = agy_call(case)
    payload = K.hook_payload(K.PRE_EVENT, name, args, sub=case.sub, cwd=case.cwd)
    if root_id == "absent":
        payload.pop("rootConversationId")
    elif root_id == "equal":
        payload["conversationId"] = payload["rootConversationId"]
    return payload


def translate(case, payload):
    """`to_claude`, as a dict ready for the guard hook."""
    translated = H.seam("to_claude")(payload, None, case.file_text)
    data = _as_dict(translated)
    data.setdefault("hook_event_name", "PreToolUse")
    data.setdefault("tool_use_id", "toolu_agy_prop")
    data.setdefault("transcript_path", str(case.cwd / ".claude" / "transcript.jsonl"))
    return data


def guard(data):
    from claude_kiro.hooks import pre_tool_guard
    return pre_tool_guard.evaluate(data)   # raises on an internal error, so a crash fails the example


def decision_of(out):
    return out["hookSpecificOutput"]["permissionDecision"] if out else None


def expected_answer(out):
    """What the Claude Code decision becomes in Antigravity: `ask` is written as `force_ask`."""
    if not out:
        return {}
    decided = out["hookSpecificOutput"]
    word = {"ask": "force_ask"}.get(decided["permissionDecision"], decided["permissionDecision"])
    return {"decision": word, "reason": decided.get("permissionDecisionReason", "")}


def _describe(case):
    return f"{case.tool} {case.target} {case.path!r} {case.change} sub={case.sub} mode={case.mode} cwd={case.cwd.name}"


# --------------------------------------------------------------------------- P-11


@settings(**GIT_SETTINGS)
@given(data=st.data())
def test_tc43_p11_translated_calls_get_the_decision_of_the_equivalent_claude_call(repo, data):
    case = data.draw(_case_strategy(repo))
    _guard_modes(repo, case.mode)
    payload = agy_payload(case)
    translated = translate(case, payload)
    wanted = expected_answer(guard(claude_call(case)))
    seen = H.seam("pre_tool_answer")(guard(translated), False)
    assert seen == wanted, f"{_describe(case)}: Antigravity {seen!r}, Claude Code {wanted!r}"


@pytest.mark.parametrize("tool,target,change,mode,sub,expected", [
    ("edit", "base-test", "weakening", "ask", False, "force_ask"),
    ("edit", "base-test", "weakening", "deny", False, "deny"),
    ("write", "base-test", "weakening", "ask", True, "deny"),
    ("append", "base-test", "weakening", "ask", False, "force_ask"),
    ("shell", "base-test", "weakening", "ask", False, "force_ask"),
    ("edit", "base-test", "weakening", "off", False, None),
    ("edit", "code", "neutral", "ask", False, None),
])
def test_tc43_p11_the_domain_reaches_a_denial_a_question_and_silence(repo, tool, target, change, mode, sub, expected):
    """The property compares two decisions; this shows they are not all the same one (a translator that drops the call
    would make every example 'equal')."""
    case = Case(tool=tool, target=target, path=TARGETS[target][0], change=change, cwd=repo.root, root=repo.root, sub=sub,
                mode=mode, form="rm {t}")
    _guard_modes(repo, mode)
    answer = H.seam("pre_tool_answer")(guard(translate(case, agy_payload(case))), False)
    assert answer.get("decision") == expected, f"{_describe(case)}: {answer!r}"
    if expected:
        assert answer.get("reason"), "a denial or a question carries the reason"
        assert case.path in answer["reason"] or "test" in answer["reason"], answer["reason"]


# --------------------------------------------------------------------------- P-12

QUESTIONS = ("ask", "force_ask")


def _caller(draw):
    """(sub, unattended, root_id) with `sub or unattended` true and a root id that fits (a subagent has its own conversation)."""
    sub, unattended = draw(st.sampled_from([(True, False), (False, True), (True, True)]))
    root_id = draw(st.sampled_from(["absent", "different"] if sub else ["absent", "equal", "different"]))
    return sub, unattended, root_id


@settings(**GIT_SETTINGS)
@given(data=st.data())
def test_tc43_p12_a_subagent_or_an_unattended_call_is_never_asked(repo, data):
    sub, unattended, root_id = _caller(data.draw)
    case = data.draw(_case_strategy(repo, subs=(sub,)))
    _guard_modes(repo, case.mode)
    payload = agy_payload(case, root_id)
    translated = translate(case, payload)
    with pytest.MonkeyPatch.context() as mp:
        if unattended:
            mp.setenv("CK_RUN_HEADLESS", "1")
        out = guard(translated)
        answer = H.seam("pre_tool_answer")(out, unattended)
    assert isinstance(answer, dict)
    assert answer.get("decision") not in QUESTIONS, f"{_describe(case)} root={root_id} unattended={unattended}: {answer!r}"
    if sub:
        assert _get(translated, "agent_id"), f"a subagent call carries an agent id: {translated!r}"
        assert decision_of(out) != "ask", f"{_describe(case)}: the guard asked a subagent"


@settings(**PURE_SETTINGS)
@given(reason=st.text(min_size=1, max_size=80), unattended=st.booleans(),
       shape=st.sampled_from(["ask", "ask-no-reason", "deny"]))
def test_tc43_p12_an_unattended_question_becomes_a_denial_and_an_interactive_one_a_forced_ask(reason, unattended, shape):
    word = "deny" if shape == "deny" else "ask"
    inner = {"hookEventName": "PreToolUse", "permissionDecision": word}
    if shape != "ask-no-reason":
        inner["permissionDecisionReason"] = reason
    answer = H.seam("pre_tool_answer")({"hookSpecificOutput": inner}, unattended)
    assert answer.get("decision") not in ("ask",), answer
    if unattended:
        assert answer.get("decision") == "deny", f"unattended must deny, not ask: {answer!r}"
        assert answer.get("reason"), answer
    elif word == "ask":
        assert answer.get("decision") == "force_ask", answer
        assert answer.get("reason") == (reason if shape != "ask-no-reason" else answer.get("reason")), answer
    else:
        assert answer.get("decision") == "deny", answer
        assert answer.get("reason") == reason, answer


@settings(**PURE_SETTINGS)
@given(root_id=st.sampled_from(["absent", "equal", "different"]), conv=st.uuids().map(str), root=st.uuids().map(str),
       tool=st.sampled_from(["edit", "write", "append", "shell"]))
def test_tc43_p12_a_caller_with_no_root_id_or_another_conversation_is_a_subagent(root_id, conv, root, tool):
    from types import SimpleNamespace
    case = SimpleNamespace(tool=tool, target="code", path="calc.py", change="neutral", cwd=Path("/work/demo"),
                           root=Path("/work/demo"), sub=True, form="rm {t}", extra={}, file_text="x = 1\n")
    name, args = agy_call(case)
    payload = K.hook_payload(K.PRE_EVENT, name, args, sub=True, cwd=Path("/work/demo"))
    payload["conversationId"] = conv
    if root_id == "absent":
        payload.pop("rootConversationId")
    elif root_id == "equal":
        payload["conversationId"] = conv = root
        payload["rootConversationId"] = root
    else:
        payload["rootConversationId"] = root if root != conv else root + "-x"
    translated = H.seam("to_claude")(payload, None, "x = 1\n")
    agent_id = _get(translated, "agent_id")
    if root_id == "equal":
        assert not agent_id, f"the main agent has no agent id: {translated!r}"
        assert _get(translated, "session_id") == root
    else:
        assert agent_id, f"{root_id} root id: the caller counts as a subagent, so an agent id is set: {translated!r}"
        if root_id == "different":
            assert _get(translated, "session_id") == payload["rootConversationId"]


# --------------------------------------------------------------------------- P-13

EVENT = "pre-tool"
FAILURES = [
    # (exit code, stdout): each is a guard failure for the launcher
    (1, ""), (2, ""), (127, ""), (-9, ""), (-11, ""), (255, ""),                       # crash, missing ck, killed at the time limit
    (0, ""), (0, "   \n"),                                                             # empty output
    (0, '{"decision": "deny", "reason": "cut'), (0, "{"), (0, '{"decision"'),          # cut JSON
    (0, "[]"), (0, '[{"decision": "deny"}]'), (0, '"deny"'), (0, "null"), (0, "42"),    # not an object
    (0, '{"decision": "approve", "reason": "x"}'), (0, '{"decision": "allow"}'),       # unknown decision
    (0, '{"decision": "auto_approve"}'), (0, '{"decision": 3}'),
    (0, "not json at all"), (0, "\xff\xfe"),
    (0, '{} {}'), (0, '{}\n{"decision": "deny", "reason": "x"}'),                      # more than one object
    (1, "{}"), (2, '{"decision": "deny", "reason": "x"}'), (127, "{}"), (-9, "{}"),     # a good body does not rescue a bad exit
]
CAUSES = st.one_of(
    st.sampled_from(["ck crashed", "exit 1", "exit 127: ck not found", "no output", "bad JSON: cut", "timed out after 20 s",
                     "unknown decision 'approve'", "unreadable input"]),
    st.text(alphabet=st.characters(whitelist_categories=("Ll", "Lu", "Nd"), max_codepoint=0x24F), min_size=3, max_size=40))


@settings(**PURE_SETTINGS)
@given(failure=st.sampled_from(FAILURES), cause=CAUSES, unattended=st.booleans(), caller=st.sampled_from(["main", "sub"]))
def test_tc43_p13_a_guard_failure_is_answered_by_the_mode_alone(failure, cause, unattended, caller):
    exit_code, stdout = failure
    accept = H.seam("accept_answer")
    fail = H.seam("failure_answer")
    assert accept(EVENT, exit_code, stdout) is None, f"exit {exit_code} {stdout!r} must count as a guard failure"
    answer = fail(EVENT, unattended, f"{cause} ({caller})")
    assert isinstance(answer, dict), answer
    assert answer == fail(EVENT, unattended, f"{cause} ({caller})"), "the answer is a function of its inputs"
    if unattended:
        assert answer.get("decision") == "deny", f"unattended: the call is blocked: {answer!r}"
        reason = str(answer.get("reason", "")).lower()
        assert "could not run" in reason, f"the reason says the guard could not run: {answer!r}"
        assert f"{cause} ({caller})".lower() in reason, f"the reason gives the cause: {answer!r}"
    else:
        assert answer == {}, f"interactive: the call goes through to the landing gate: {answer!r}"


GOOD = [(0, "{}"), (0, "{}\n"), (0, '{"decision": "deny", "reason": "no"}'), (0, ' {"decision": "force_ask", "reason": "why"}\n')]


@pytest.mark.parametrize("exit_code,stdout", GOOD)
def test_tc43_p13_a_good_answer_is_accepted_as_it_is(exit_code, stdout):
    """The complement: exit 0 and one JSON object of the expected form is accepted unchanged, in both modes."""
    accepted = H.seam("accept_answer")(EVENT, exit_code, stdout)
    assert accepted == json.loads(stdout), accepted


# --------------------------------------------------------------------------- P-14 (known forms)

# tool -> (required string fields, optional fields with a valid value, harmless metadata seen in the captured payloads)
KNOWN = {
    "edit_file": (("Path", "Target", "Replacement"), {}, {}),
    "write_file": (("Path", "Content"), {"Append": True, "Overwrite": True}, {}),
    "run_command": (("CommandLine",), {"BypassSandbox": True},
                    {"toolSummary": "Stage a file", "WaitMsBeforeAsync": 500}),
}
VALUES = {"Path": "tests/test_calc.py", "Target": "    assert add(1, 2) == 3\n", "Replacement": "", "Content": "x = 1\n",
          "CommandLine": "git add calc.py"}
WRONG_NAMES = ["path", "file_path", "File", "TargetFile", "Command", "command", "CommandLines", "Contents", "NewText", "Old", ""]
WRONG_VALUES = [None, 3, 1.5, ["a"], {"a": 1}, True]
OUTSIDE = ["Patch", "NewContent", "Destination", "Insert", "Delete", "Chmod", "Mode", "Encoding", "Replacements", "StartLine",
           "EndLine", "AllowMultiple", "TargetFile", "CodeContent", "Overwrite2", "ExtraArg"]


def _known_args(tool, optional=(), metadata=()):
    required, opt, meta = KNOWN[tool]
    args = {k: VALUES[k] for k in required}
    args.update({k: opt[k] for k in optional})
    args.update({k: meta[k] for k in metadata})
    return args


@st.composite
def known_call(draw):
    tool = draw(st.sampled_from(sorted(KNOWN)))
    _required, opt, meta = KNOWN[tool]
    optional = draw(st.lists(st.sampled_from(sorted(opt) or [None]), unique=True, max_size=len(opt))) if opt else []
    metadata = draw(st.lists(st.sampled_from(sorted(meta) or [None]), unique=True, max_size=len(meta))) if meta else []
    return tool, _known_args(tool, [o for o in optional if o], [m for m in metadata if m])


@settings(**PURE_SETTINGS)
@given(call=known_call(), how=st.sampled_from(["drop", "rename", "null", "number", "list", "object"]), data=st.data())
def test_tc43_p14_a_known_tool_with_a_broken_change_field_is_unrecognized(call, how, data):
    tool, args = call
    field = data.draw(st.sampled_from(KNOWN[tool][0]))
    broken = dict(args)
    if how == "drop":
        del broken[field]
    elif how == "rename":
        del broken[field]
        broken[data.draw(st.sampled_from(WRONG_NAMES))] = args[field]
    else:
        broken[field] = {"null": None, "number": data.draw(st.sampled_from([0, 3, 1.5])), "list": [args[field]],
                         "object": {"v": args[field]}}[how]
    assert _classify(tool, broken), f"{tool} {broken!r} must be unrecognized"


@settings(**PURE_SETTINGS)
@given(call=known_call(), name=st.one_of(st.sampled_from(OUTSIDE), st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=12)
                                         .map(lambda s: "Zz" + s)),
       value=st.sampled_from(["x", True, 3, None, ["a"], "tests/test_calc.py"]))
def test_tc43_p14_an_argument_outside_the_accepted_set_is_unrecognized(call, name, value):
    tool, args = call
    assert name not in KNOWN[tool][0] and name not in KNOWN[tool][1] and name not in KNOWN[tool][2]
    assert _classify(tool, {**args, name: value}), f"{tool} with an extra argument {name!r} must be unrecognized"


# the file-changing tools of tools.json that have no translation, plus other forms a new tool could take
UNKNOWN_WRITERS = ["replace_file_content", "multi_replace_file_content", "write_to_file", "sed_file", "notebook_edit"]
# invented names: unrecognized only by their file-change arguments (design: other unknown tools pass)
INVENTED_WRITERS = ["apply_patch", "create_file", "delete_file", "move_file", "rename_file", "edit_notebook", "insert_into_file",
                    "str_replace_editor", "patch_file", "overwrite_file"]


@settings(**PURE_SETTINGS)
@given(name=st.sampled_from(UNKNOWN_WRITERS),
       args=st.sampled_from([{}, {"TargetFile": "calc.py", "CodeContent": "x"}, {"Path": "calc.py"}, {"path": "a", "content": "b"},
                             {"Path": "calc.py", "Content": "x"}, {"Target": "a", "Replacement": "b", "Path": "c"}]))
def test_tc43_p14_an_unknown_file_changing_tool_is_unrecognized(name, args):
    assert _classify(name, args), f"{name} {args!r} writes files and has no translation"


@settings(**PURE_SETTINGS)
@given(name=st.sampled_from(["mystery_tool", "frobnicate", "tool_x", *INVENTED_WRITERS]),
       args=st.sampled_from([{"Path": "calc.py", "Content": "x"}, {"Path": "a", "Target": "b", "Replacement": "c"}]))
def test_tc43_p14_an_unknown_file_changing_tool_is_unrecognized_by_its_arguments(name, args):
    assert _classify(name, args), f"{name} {args!r}: the arguments are those of a file change"


HARMLESS = ["read_file", "view_file", "list_dir", "grep_search", "find_by_name", "read_url_content", "search_web", "command_status",
            "wait", "wait_5_seconds", "manage_task", "list_permissions", "read_resource", "list_resources", "ask_question", "finish"]
HARMLESS_ARGS = [{}, {"Path": "calc.py"}, {"Action": "create", "Title": "t"}, {"Query": "x"}, {"toolSummary": "look"},
                 {"Path": "calc.py", "StartLine": 1, "EndLine": 20}]


@settings(**PURE_SETTINGS)
@given(call=known_call(), meta=st.lists(st.sampled_from(["toolSummary", "WaitMsBeforeAsync", "BypassSandbox"]), unique=True),
       bypass=st.sampled_from([True, False]), harmless=st.sampled_from(HARMLESS), hargs=st.sampled_from(HARMLESS_ARGS))
def test_tc43_p14_untouched_calls_and_harmless_metadata_are_recognized(call, meta, bypass, harmless, hargs):
    tool, args = call
    assert not _classify(tool, args), f"{tool} {args!r} is a known form"
    if tool == "run_command":
        with_meta = {**args}
        for m in meta:
            with_meta[m] = {"toolSummary": "Stage a file", "WaitMsBeforeAsync": 500, "BypassSandbox": bypass}[m]
        assert not _classify("run_command", with_meta), f"run_command {with_meta!r}: harmless metadata stays recognized"
        assert not _classify("run_command", {"CommandLine": "ls", "BypassSandbox": bypass}), "BypassSandbox is accepted"
    assert not _classify(harmless, hargs), f"{harmless} {hargs!r} changes no file and passes"


# --------------------------------------------------------------------------- P-15

APPROVALS = ("allow", "auto_approve", "approve", "autoapprove", "approved")


def _never_approves(answer, where):
    assert isinstance(answer, dict), f"{where}: {answer!r}"
    assert set(answer) <= {"decision", "reason"}, f"{where}: unexpected keys in {answer!r}"
    assert answer.get("decision") in (None, "deny", "force_ask"), f"{where}: {answer!r}"
    assert not any(str(k).lower() in APPROVALS for k in answer), f"{where}: {answer!r}"


@settings(**GIT_SETTINGS)
@given(data=st.data(), unattended=st.booleans())
def test_tc43_p15_no_translated_call_is_ever_approved(repo, data, unattended):
    case = data.draw(_case_strategy(repo))
    _guard_modes(repo, case.mode)
    payload = agy_payload(case, data.draw(st.sampled_from(["different", "absent"] if case.sub else ["equal", "different", "absent"])))
    name, args = payload["toolCall"]["name"], payload["toolCall"]["args"]
    if _classify(name, args):
        return   # a guard failure, never an answer; the launcher's rule applies (P-13)
    translated = translate(case, payload)
    with pytest.MonkeyPatch.context() as mp:
        if unattended:
            mp.setenv("CK_RUN_HEADLESS", "1")
        out = guard(translated)
        answer = H.seam("pre_tool_answer")(out, unattended)
    _never_approves(answer, _describe(case))


GUARD_OUTPUTS = [
    None, {}, {"hookSpecificOutput": {}}, {"hookSpecificOutput": {"hookEventName": "PreToolUse"}},
    {"decision": "allow"}, {"permissionDecision": "allow"}, {"decision": "approve"}, {"approved": True},
    {"hookSpecificOutput": {"additionalContext": "note"}},
]
DECISION_WORDS = ["allow", "auto_approve", "approve", "autoapprove", "ask", "deny", "force_ask", "", "ALLOW", "Allow", None, 1, "defer"]


@st.composite
def guard_output(draw):
    if draw(st.booleans()):
        return draw(st.sampled_from(GUARD_OUTPUTS))
    inner = {"hookEventName": "PreToolUse", "permissionDecision": draw(st.sampled_from(DECISION_WORDS))}
    if draw(st.booleans()):
        inner["permissionDecisionReason"] = draw(st.text(max_size=60))
    if draw(st.booleans()):
        inner["updatedInput"] = {"command": "ls"}
    return {"hookSpecificOutput": inner}


@settings(**PURE_SETTINGS)
@given(out=guard_output(), unattended=st.booleans())
def test_tc43_p15_no_guard_output_is_turned_into_an_approval(out, unattended):
    answer = H.seam("pre_tool_answer")(out, unattended)
    _never_approves(answer, f"{out!r} unattended={unattended}")


@settings(**PURE_SETTINGS)
@given(call=st.sampled_from([("run_workflow", {"Name": "spec-implement", "Args": "{}"}), ("run_workflow", {}),
                             ("run_workflow", {"scriptPath": "/work/.ck/antigravity/ck_workflow.py", "args": {}}),
                             ("run_command", {"CommandLine": "git add calc.py", "BypassSandbox": True}),
                             ("run_command", {"CommandLine": "git commit -qm x", "BypassSandbox": True, "WaitMsBeforeAsync": 5000,
                                              "toolSummary": "commit"}),
                             ("run_command", {"CommandLine": "ls", "BypassSandbox": False})]),
       out=guard_output(), unattended=st.booleans())
def test_tc43_p15_workflows_and_sandbox_bypass_are_left_to_antigravity(call, out, unattended):
    """Leaving the sandbox and starting a workflow are Antigravity's decisions (3.6, 8.10): the tool class is not a
    refusal, and whatever the guard said, the answer is none, a denial or a forced question, never an approval."""
    name, args = call
    assert not _classify(name, args), f"{name} {args!r} is not an unrecognized file change"
    _never_approves(H.seam("pre_tool_answer")(out, unattended), f"{name} {args!r}")
