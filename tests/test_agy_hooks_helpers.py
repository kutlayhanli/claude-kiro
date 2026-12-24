"""Self-tests of the hook driver (tests/agy_hooks.py). A tiny hand-built plugin with its own hook script; no product
code from this spec, no real `agy`."""

import json
import os
import sys
import textwrap
import time
from pathlib import Path

import agy_helpers as H
import agy_hooks as K

HOOK_SCRIPT = textwrap.dedent('''\
    import json, os, subprocess, sys, time
    raw = sys.stdin.buffer.read()
    mode = os.environ.get("HOOK_MODE", "allow")
    with open(os.environ.get("HOOK_LOG", "/dev/null"), "a") as f:
        f.write(json.dumps({"cwd": os.getcwd(), "head": os.environ.get("CK_RUN_HEADLESS"), "stdin": raw.decode("utf-8", "replace")}) + "\\n")
    if mode == "deny":
        print(json.dumps({"decision": "deny", "reason": "no way"}))
    elif mode == "ask":
        print(json.dumps({"decision": "force_ask", "reason": "ask first"}))
    elif mode == "crash":
        raise RuntimeError("boom")
    elif mode == "exit2":
        print(json.dumps({"decision": "deny", "reason": "ignored"}))
        sys.exit(2)
    elif mode == "badjson":
        print("{not json")
    elif mode == "array":
        print("[1]")
    elif mode == "hang":
        time.sleep(60)
    elif mode == "leftover":
        subprocess.Popen(["sleep", "30"])
        print("{}")
    elif mode == "overwrite":
        print(json.dumps({"overwriteResult": json.loads(raw)["result"] + " +note"}))
    else:
        print("{}")
''')


def plugin(env, *, matcher="*", post_matcher="edit_file|write_file|run_command", timeout=5, command="python3 ./hooks/h.py"):
    root = env.plugin_dir
    (root / "hooks").mkdir(parents=True, exist_ok=True)
    (root / "hooks" / "h.py").write_text(HOOK_SCRIPT)
    (root / "plugin.json").write_text(json.dumps({"name": H.PLUGIN_NAME, "version": "1"}))
    entry = lambda m: [{"matcher": m, "hooks": [{"type": "command", "command": command, "timeout": timeout}]}]
    (root / "hooks.json").write_text(json.dumps({"mini": {"PreToolUse": entry(matcher), "PostToolUse": entry(post_matcher)}}))
    return root


def setup(tmp_path, **kw):
    env = H.agy_env(tmp_path)
    plugin(env, **kw)
    work = env.root / "work"
    work.mkdir()
    (work / "t.txt").write_text("old\n")
    return env, work


def edit(work):
    return {"Path": "t.txt", "Target": "old", "Replacement": "new"}


def test_deny_leaves_file_unchanged(tmp_path):
    env, work = setup(tmp_path)
    out = K.tool_call(env, "edit_file", edit(work), sub=True, unattended=True, cwd=work, extra_env={"HOOK_MODE": "deny"})
    assert out.decision == "deny" and out.reason == "no way" and not out.executed
    assert (work / "t.txt").read_text() == "old\n"
    assert "no way" in out.result


def test_force_ask_stops_the_call(tmp_path):
    env, work = setup(tmp_path)
    out = K.tool_call(env, "edit_file", edit(work), cwd=work, extra_env={"HOOK_MODE": "ask"})
    assert out.decision == "force_ask" and (work / "t.txt").read_text() == "old\n"


def test_allow_applies_edit_and_write_and_command(tmp_path):
    env, work = setup(tmp_path)
    assert K.tool_call(env, "edit_file", edit(work), cwd=work).executed
    assert (work / "t.txt").read_text() == "new\n"
    K.tool_call(env, "write_file", {"Path": "t.txt", "Content": "more\n", "Append": True}, cwd=work)
    assert (work / "t.txt").read_text() == "new\nmore\n"
    out = K.tool_call(env, "run_command", {"CommandLine": "echo hi; rm t.txt"}, cwd=work)
    assert out.result.startswith("hi") and not (work / "t.txt").exists()


def test_failures_let_the_edit_land(tmp_path):
    for mode in ("crash", "exit2", "badjson", "array"):
        env, work = setup(tmp_path / mode)
        out = K.tool_call(env, "edit_file", edit(work), cwd=work, extra_env={"HOOK_MODE": mode})
        assert out.decision == "allow" and out.executed, mode
        assert (work / "t.txt").read_text() == "new\n", mode
        assert out.hook_runs[0].failed


def test_hang_lets_edit_land_after_the_configured_timeout(tmp_path):
    env, work = setup(tmp_path, timeout=1)
    started = time.monotonic()
    out = K.tool_call(env, "edit_file", edit(work), cwd=work, extra_env={"HOOK_MODE": "hang"})
    assert 0.9 <= time.monotonic() - started < 15
    assert out.hook_runs[0].timed_out and out.hook_runs[0].timeout == 1
    assert (work / "t.txt").read_text() == "new\n"
    assert out.leftover == []


def test_timeout_comes_from_hooks_json(tmp_path):
    env, work = setup(tmp_path, timeout=3)
    runs = K.run_hooks(env, K.PRE_EVENT, K.hook_payload(K.PRE_EVENT, "edit_file", edit(work), sub=False, cwd=work),
                       extra_env={"HOOK_MODE": "allow"})
    assert [r.timeout for r in runs] == [3]
    data = json.loads(K.hooks_path(env).read_text())
    data["mini"]["PreToolUse"][0]["hooks"][0]["timeout"] = 7
    K.hooks_path(env).write_text(json.dumps(data))
    assert K.installed_entries(env, K.PRE_EVENT, "edit_file")[0]["timeout"] == 7


def test_matchers_come_from_hooks_json(tmp_path):
    env, work = setup(tmp_path, matcher="run_command", post_matcher="write_file")
    # Pre matcher is run_command only: a deny hook does not see edit_file.
    out = K.tool_call(env, "edit_file", edit(work), cwd=work, extra_env={"HOOK_MODE": "deny"})
    assert out.decision == "allow" and out.executed
    out = K.tool_call(env, "run_command", {"CommandLine": "true"}, cwd=work, extra_env={"HOOK_MODE": "deny"})
    assert out.decision == "deny"
    # Post matcher: overwrite applies to write_file, not to edit_file.
    out = K.tool_call(env, "write_file", {"Path": "u.txt", "Content": "x"}, cwd=work, extra_env={"HOOK_MODE": "overwrite"})
    assert out.result.endswith("+note") and out.real_result == "wrote u.txt"
    # (pre matcher excludes write_file, so overwrite mode there never denies)
    out = K.tool_call(env, "edit_file", edit(work), cwd=work, extra_env={"HOOK_MODE": "overwrite"})
    assert not out.result.endswith("+note")


def test_working_directory_is_the_plugin_root(tmp_path):
    env, work = setup(tmp_path)
    log = tmp_path / "hook.log"
    K.tool_call(env, "edit_file", edit(work), cwd=work, extra_env={"HOOK_MODE": "allow", "HOOK_LOG": str(log)})
    rows = [json.loads(l) for l in log.read_text().splitlines()]
    assert rows and all(Path(r["cwd"]).resolve() == env.plugin_dir.resolve() for r in rows)


def test_payload_and_unattended_flag(tmp_path):
    env, work = setup(tmp_path)
    log = tmp_path / "hook.log"
    ex = {"HOOK_MODE": "allow", "HOOK_LOG": str(log)}
    K.tool_call(env, "edit_file", edit(work), sub=True, unattended=True, cwd=work, extra_env=ex)
    row = json.loads(log.read_text().splitlines()[0])
    payload = json.loads(row["stdin"])
    assert row["head"] == "1"
    assert payload["hookEventName"] == "PreToolUse" and payload["toolCall"]["name"] == "edit_file"
    assert payload["conversationId"] != payload["rootConversationId"]
    log.unlink()
    K.tool_call(env, "edit_file", {"Path": "t.txt", "Target": "new", "Replacement": "x"}, sub=False, cwd=work, extra_env=ex)
    row = json.loads(log.read_text().splitlines()[0])
    payload = json.loads(row["stdin"])
    assert row["head"] is None and payload["conversationId"] == payload["rootConversationId"]


def test_fire_hook_answers(tmp_path):
    env, work = setup(tmp_path)
    p = K.hook_payload(K.PRE_EVENT, "edit_file", edit(work), sub=True, cwd=work)
    assert K.fire_hook(env, K.PRE_EVENT, p, True, extra_env={"HOOK_MODE": "deny"})["decision"] == "deny"
    assert K.fire_hook(env, K.PRE_EVENT, p, True, extra_env={"HOOK_MODE": "crash"}) == {}
    assert K.fire_hook(env, "NoSuchEvent", p, True) == {}


def test_overwrite_result_is_shown(tmp_path):
    env, work = setup(tmp_path)
    out = K.tool_call(env, "edit_file", edit(work), cwd=work, extra_env={"HOOK_MODE": "overwrite"})
    assert out.result == "edited t.txt +note"


def test_leftover_process_is_reported(tmp_path):
    env, work = setup(tmp_path)
    out = K.tool_call(env, "edit_file", edit(work), cwd=work, extra_env={"HOOK_MODE": "leftover"})
    assert out.leftover
    time.sleep(0.2)
    for pid in out.leftover:
        assert not Path("/proc/%d" % pid).exists() or "(sleep)" not in Path("/proc/%d/stat" % pid).read_text() \
            or Path("/proc/%d/stat" % pid).read_text().split()[2] == "Z"


def test_unreadable_input_reaches_the_hook(tmp_path):
    env, work = setup(tmp_path, command="python3 -c \"import json,sys; json.loads(sys.stdin.buffer.read().decode('utf-8'))\"")
    for kind in K.UNREADABLE_PAYLOADS:
        runs = K.run_hooks(env, K.PRE_EVENT, K.unreadable_input(kind), tool="edit_file")
        if kind == "not-an-object":
            continue
        assert runs[0].failed and runs[0].exit_code != 0, kind
        assert K.fire_hook(env, K.PRE_EVENT, K.unreadable_input(kind), extra_env={}) == {}


def test_ck_dies_setup(tmp_path):
    env, work = setup(tmp_path, command="ck --version")
    assert K.fire_hook(env, K.PRE_EVENT, {"toolCall": {"name": "x", "args": {}}}) == {}
    run = K.run_hooks(env, K.PRE_EVENT, {"toolCall": {"name": "x", "args": {}}}, extra_env=K.ck_dies(env))[0]
    assert run.failed and run.exit_code not in (0, None)


def test_no_ck_on_path_setup(tmp_path):
    env, work = setup(tmp_path, command="command -v ck >/dev/null && echo '{\"decision\":\"deny\"}' || echo '{}'")
    p = {"toolCall": {"name": "x", "args": {}}}
    assert K.fire_hook(env, K.PRE_EVENT, p)["decision"] == "deny"
    assert K.fire_hook(env, K.PRE_EVENT, p, extra_env=K.no_ck_on_path(env)) == {}


def test_hanging_git_setup(tmp_path):
    env, work = setup(tmp_path, timeout=1, command="git --version")
    run = K.run_hooks(env, K.PRE_EVENT, {"toolCall": {"name": "x", "args": {}}}, extra_env=K.hanging_git(env))[0]
    assert run.timed_out


def test_guard_raises_setup_is_separate_from_ck_dying(tmp_path):
    def script(call):
        return ("python3 -c \"import json,sys; sys.stdin.read(); "
                "from claude_kiro.hooks import pre_tool_guard as g; "
                "inp={'tool_name':'Bash','tool_input':{'command':'true'},'cwd':'.','session_id':'s'}; "
                + call + "; print(json.dumps({'decision':'deny','reason':'guard ran'}))\"")
    evaluate = "getattr(g,'evaluate',g._hook)(inp)"
    p = {"toolCall": {"name": "x", "args": {}}}
    broken = K.guard_raises_env(tmp_path / "broken")
    assert broken.source is not None and str(broken.source.src) in broken.env["PYTHONPATH"]
    plugin(broken, command=script(evaluate))
    run = K.run_hooks(broken, K.PRE_EVENT, p)[0]
    assert run.failed and "guard decision code raised" in run.stderr       # evaluate raised inside a started process
    assert K.fire_hook(broken, K.PRE_EVENT, p) == {}
    plugin(broken, command=script("g.hook(inp)"))
    run = K.run_hooks(broken, K.PRE_EVENT, p)[0]
    assert not run.failed and run.answer["decision"] == "deny"             # hook() catches: no exception
    plugin(broken, command=script("g.hook({})"))
    assert K.run_hooks(broken, K.PRE_EVENT, p)[0].answer["decision"] == "deny"
    # the repo's own source is untouched
    assert "_guard_raises" not in (H.REPO / K.GUARD_MODULE).read_text()


def test_leftover_found_after_leaving_the_process_group(tmp_path):
    env, work = setup(tmp_path, command="setsid sleep 30 </dev/null >/dev/null 2>&1 & echo '{}'")
    runs = K.run_hooks(env, K.PRE_EVENT, {"toolCall": {"name": "x", "args": {}}})
    assert runs[0].leftover
    time.sleep(0.3)
    assert K._marked_pids("nonexistent") == []


def test_ck_dies_does_not_change_later_calls(tmp_path):
    env, work = setup(tmp_path, command="ck --version")
    before = (env.plugin_dir / "bin" / "ck").read_bytes() if (env.plugin_dir / "bin" / "ck").exists() else None
    extra = K.ck_dies(env)
    after = (env.plugin_dir / "bin" / "ck").read_bytes() if (env.plugin_dir / "bin" / "ck").exists() else None
    assert before == after and "CK_BIN" in extra


def test_no_ck_on_path_unsets_ck_bin(tmp_path):
    env, work = setup(tmp_path, command="echo \"{\\\"x\\\": \\\"$CK_BIN\\\"}\"")
    run = K.run_hooks(env, K.PRE_EVENT, {"toolCall": {"name": "x", "args": {}}},
                      extra_env={**K.no_ck_on_path(env), "CK_BIN": None})[0]
    assert run.answer == {"x": ""}
