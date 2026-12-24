"""Unit tests of the standalone hook launcher (Task 26): seams, fast path, hanging child, `python3 -I`."""

import json
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from claude_kiro.antigravity import hook_launcher as L
from claude_kiro import handoff

LAUNCHER = Path(L.__file__)


def test_is_headless_agrees_with_handoff():
    envs = [{}, {"CK_RUN_HEADLESS": "1"}, {"CK_RUN_HEADLESS": "0"}, {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"},
            {"CLAUDE_CODE_ENTRYPOINT": "cli"}, {"CLAUDE_CODE_ENTRYPOINT": ""}, {"CK_RUN_HEADLESS": "1", "CLAUDE_CODE_ENTRYPOINT": "cli"}]
    for env in envs:
        assert L.is_headless(env) == handoff.is_headless(env), env


def test_deadlines_keep_ten_seconds():
    for event, timeout in L.HOOK_TIMEOUTS_S.items():
        d = L.deadline_for(event, {})
        assert d.hook_timeout_s == timeout and timeout - d.seconds >= 10


def test_deadline_shortened_only():
    assert L.deadline_for("pre-tool", {"CK_AGY_HOOK_TIMEOUT_S": "20"}).seconds == 10
    for bad in ("99", "abc", "", "-3", "0", "nan", "inf"):
        assert L.deadline_for("pre-tool", {"CK_AGY_HOOK_TIMEOUT_S": bad}) == L.deadline_for("pre-tool", {})
    assert L.deadline_for("post-tool", {"CK_AGY_HOOK_TIMEOUT_S": "20"}).seconds < 20


def test_failure_answers():
    assert L.failure_answer("pre-tool", False, "x") == {}
    a = L.failure_answer("pre-tool", True, "boom")
    assert a["decision"] == "deny" and "ck's guard could not run" in a["reason"] and "boom" in a["reason"]
    for ev in ("post-tool", "post-invocation"):
        assert L.failure_answer(ev, True, "x") == {}


def test_fast_path():
    call = lambda n, **a: {"toolCall": {"name": n, "args": a}}
    assert L.fast_answer("pre-tool", call("read_file", Path="a"), False) == {}
    assert L.fast_answer("pre-tool", call("read_file", Path="a"), True) is None
    assert L.fast_answer("pre-tool", call("wait"), True) == {}
    assert L.fast_answer("pre-tool", call("run_command", CommandLine="ls"), False) is None
    assert L.fast_answer("pre-tool", call("read_file", Content="x"), False) is None
    sub = {"rootConversationId": "r", "conversationId": "s"}
    assert L.fast_answer("post-invocation", sub, False) == {}
    assert L.fast_answer("post-invocation", {"rootConversationId": "r", "conversationId": "r"}, False) is None


def _fake_ck(tmp_path, body):
    ck = tmp_path / "ck"
    ck.write_text("#!/bin/sh\n" + body)
    ck.chmod(ck.stat().st_mode | stat.S_IXUSR)
    return ck


def _run(tmp_path, ck, env_extra, event="pre-tool", payload=None):
    env = {k: v for k, v in os.environ.items() if k not in ("CK_RUN_HEADLESS", "CLAUDE_CODE_ENTRYPOINT")}
    env.update({"CK_BIN": str(ck)}, **env_extra)
    data = json.dumps(payload or {"toolCall": {"name": "run_command", "args": {"CommandLine": "ls"}}})
    t = time.time()
    r = subprocess.run([sys.executable, "-I", str(LAUNCHER), event], input=data.encode(), capture_output=True, env=env,
                       timeout=60)
    return json.loads(r.stdout.decode()), time.time() - t, r


def test_good_child_answer_passes_through(tmp_path):
    ck = _fake_ck(tmp_path, "cat >/dev/null\necho '{\"decision\": \"deny\", \"reason\": \"no\"}'\n")
    out, _, r = _run(tmp_path, ck, {})
    assert out == {"decision": "deny", "reason": "no"} and r.returncode == 0


@pytest.mark.parametrize("body", ["exit 1", "echo nonsense", "echo '{\"decision\": \"approve\"}'"])
def test_bad_child_fails_by_mode(tmp_path, body):
    ck = _fake_ck(tmp_path, body + "\n")
    assert _run(tmp_path, ck, {})[0] == {}
    out = _run(tmp_path, ck, {"CK_RUN_HEADLESS": "1"})[0]
    assert out["decision"] == "deny" and "could not run" in out["reason"]


def test_missing_ck(tmp_path):
    out = _run(tmp_path, tmp_path / "nope", {"CK_RUN_HEADLESS": "1"})[0]
    assert out["decision"] == "deny" and "not found" in out["reason"]
    assert _run(tmp_path, tmp_path / "nope", {}, event="post-tool")[0] == {}


def test_unreadable_input(tmp_path):
    ck = _fake_ck(tmp_path, "echo '{}'\n")
    env = dict(os.environ, CK_BIN=str(ck), CK_RUN_HEADLESS="1")
    r = subprocess.run([sys.executable, "-I", str(LAUNCHER), "pre-tool"], input=b"\xff not json", capture_output=True,
                       env=env, timeout=30)
    assert json.loads(r.stdout)["decision"] == "deny"


def test_hanging_child_group_is_killed(tmp_path):
    marker = tmp_path / "alive"
    ck = _fake_ck(tmp_path, "(sleep 9; touch %s) &\nsleep 60\n" % marker)
    out, took, _ = _run(tmp_path, ck, {"CK_AGY_HOOK_TIMEOUT_S": "12", "CK_RUN_HEADLESS": "1"})
    assert out["decision"] == "deny" and "timed out" in out["reason"]
    assert took < 12
    time.sleep(5.5)
    assert not marker.exists(), "the grandchild was killed with the group"
