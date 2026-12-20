"""Research gate proof, fail-closed inputs and isolation from the code gate (research-track 5.4, 5.10, 5.12, 5.13, 5.16, NFR-4).

TC-39: only a 2xx hook record attributed to the claim's own task proves a source was fetched.
TC-43: every research input x every corruption fails closed (exit 1, no traceback, a check names the input).
TC-45: `ck gate --research` never runs a project test command and never reads tasks.md Tracks.
TC-46: research files beside a spec leave the code gate's output unchanged.
TC-97: a hand-appended hook-ledger line cannot forge proof; a `seq` gap or repeat is a malformed ledger.

TC-89 (the whole existing suite stays green) is the project's full verify in specs/ck.json, not a file here.
Everything goes through the real `ck` entry point and real hook subprocesses; nothing in the project is mocked.
"""

import json
import re

import pytest

import research_helpers as rh
import stats_helpers as sh

URL = "https://example.test/r1/s1"
CORRUPTIONS = ("truncate", "bad-json", "wrong-type", "empty", "binary", "unreadable")


# --------------------------------------------------------------------------- helpers


def run_gate(p, *tasks):
    """`ck gate --research <spec> <tasks> --json`: (exit code, parsed JSON or None, raw output)."""
    out = p.ck("gate", "--research", p.spec, *tasks, "--json")
    return out.exit_code, rh._json_or_none(out.stdout), out.stdout + out.stderr


def check(data, task, name):
    """The check `<task> <name>` of a gate JSON object."""
    assert data is not None, "ck gate --research printed no JSON object"
    found = [c for c in data.get("checks", []) if c.get("name") == f"{task} {name}"]
    assert found, f"no check {task} {name!r}; checks: {[c.get('name') for c in data.get('checks', [])]}"
    return found[0]


def assert_fails_closed(code, out):
    assert code == 1, f"expected exit 1, got {code}: {out}"
    assert "Traceback" not in out, out


def write_r1_finding(p, url=URL, verdicts=True):
    cs = [rh.Claim("C1", "claim 1 of R1", ("S1",))]
    ss = [rh.Source("S1", url, "quote 1")]
    vs = [rh.Verdict("C1", "S1", url)] if verdicts else None
    return rh.write_finding(p, "R1", claims=cs, sources=ss, verdicts=vs)


def answered(tmp_path, tasks=None):
    """A project whose R1 was answered through real hook calls (a run, researcher and verifier fetches, a finding)."""
    p = rh.research_project(tmp_path, tasks=tasks)
    rh.answer(p, "R1")
    return p


def ledger_lines(p):
    return p.current_run.ledger.read_text().splitlines()


def append_events(p, events):
    """Append hand-written ledger lines, numbered after the last real line (a dict may set its own `seq`)."""
    path = p.current_run.ledger
    lines = path.read_text().splitlines()
    last = max(json.loads(x)["seq"] for x in lines)
    extra = []
    for i, ev in enumerate(events, start=1):
        extra.append(json.dumps({"schema": rh.LEDGER_SCHEMA, "seq": last + i, "sessionId": rh.DEFAULT_SESSION, **ev}))
    path.write_text("\n".join(lines + extra) + "\n")
    return len(lines)


# --------------------------------------------------------------------------- TC-39


def tc39_project(tmp_path, variant):
    p = rh.research_project(tmp_path, tasks=[rh.RTask("R1"), rh.RTask("R2", informs=("D2",))])
    rh.begin_run(p)
    if variant == "no-record":
        # a real hook call for another URL, so the ledger is real but holds nothing for S1
        rh.hook(p, "PreToolUse", "WebFetch", "https://example.test/other", task="R1")
    elif variant == "404":
        rh.hook(p, "PreToolUse", "WebFetch", URL, task="R1", code=404)
    elif variant == "other-task":
        rh.hook(p, "PreToolUse", "WebFetch", URL, task="R2", agent_id="agent-r2")
        rh.hook(p, "PreToolUse", "WebFetch", "https://example.test/other", task="R1")
    elif variant == "unattributed":
        rh.hook(p, "PreToolUse", "WebFetch", URL, agent_id="agent-nobody")  # read no ticket
    elif variant == "attributed-200":
        rh.hook(p, "PreToolUse", "WebFetch", URL, task="R1")
    else:
        raise AssertionError(variant)
    write_r1_finding(p)  # the agent ledger says S1 was fetched
    return p


@pytest.mark.parametrize("variant", ["no-record", "404", "other-task", "unattributed"])
def test_tc39_unproven_fetch_fails_sources_fetched(tmp_path, variant):
    p = tc39_project(tmp_path, variant)
    code, data, out = run_gate(p, "R1")
    assert_fails_closed(code, out)
    assert check(data, "R1", "sources-fetched")["ok"] is False
    assert URL in check(data, "R1", "sources-fetched")["detail"]


def test_tc39_only_a_2xx_attributed_to_the_task_passes(tmp_path):
    p = tc39_project(tmp_path, "attributed-200")
    code, data, out = run_gate(p, "R1")
    assert "Traceback" not in out, out
    assert check(data, "R1", "sources-fetched")["ok"] is True, check(data, "R1", "sources-fetched")


# --------------------------------------------------------------------------- TC-43

BLOCKS = {"claims": "ck-research-claims/1", "sources": "ck-research-sources/1", "verdicts": "ck-research-verdicts/1"}


def damage_block(path, info, how):
    text = path.read_text()
    body = rf"(?s)(```json {re.escape(info)}\n)(.*?)(\n```)"
    new = '[{"id": "C1", ' if how == "bad-json" else '{"wrong": "type"}'
    text, n = re.subn(body, lambda m: m.group(1) + new + m.group(3), text, count=1)
    assert n == 1, f"no {info} block in {path}"
    path.write_text(text)


def inputs_readable_failed(data, out):
    c = check(data, "R1", "inputs-readable")
    assert c["ok"] is False, out
    return c["detail"]


@pytest.mark.parametrize("how", CORRUPTIONS)
def test_tc43_finding_file_corruption_fails_closed(tmp_path, how):
    p = answered(tmp_path)
    if not rh.corrupt(p.research_dir / "R1.md", how):
        pytest.skip("cannot make a file unreadable as root")
    code, data, out = run_gate(p, "R1")
    assert_fails_closed(code, out)
    assert "R1.md" in inputs_readable_failed(data, out)


@pytest.mark.parametrize("how", ["bad-json", "wrong-type"])
@pytest.mark.parametrize("block", sorted(BLOCKS))
def test_tc43_finding_block_corruption_names_the_block(tmp_path, block, how):
    p = answered(tmp_path)
    damage_block(p.research_dir / "R1.md", BLOCKS[block], how)
    code, data, out = run_gate(p, "R1")
    assert_fails_closed(code, out)
    detail = inputs_readable_failed(data, out)
    assert "R1.md" in detail and block in detail


@pytest.mark.parametrize("how", CORRUPTIONS)
def test_tc43_hook_ledger_corruption_fails_closed(tmp_path, how):
    p = answered(tmp_path)
    ledger = p.current_run.ledger
    assert len(ledger_lines(p)) > 2
    if not rh.corrupt(ledger, how):
        pytest.skip("cannot make a file unreadable as root")
    code, data, out = run_gate(p, "R1")
    assert_fails_closed(code, out)
    if how == "empty":
        # an emptied ledger is valid (every run starts with one): the claim's URL is simply unproven
        assert check(data, "R1", "sources-fetched")["ok"] is False
        assert URL in check(data, "R1", "sources-fetched")["detail"] or "example.test" in check(data, "R1", "sources-fetched")["detail"]
    else:
        detail = inputs_readable_failed(data, out)
        assert ledger.name in detail or "ledger" in detail.lower()


# --------------------------------------------------------------------------- TC-45


def test_tc45_research_gate_runs_no_project_command_and_reads_no_tracks(tmp_path):
    s = rh.sentinel_ck_json(tmp_path / "sentinels")
    tasks_md = s.tasks_md + f"\n### Task 2: odd\n**Status:** Not Started\n**Track:** bogus\n**Verify:** `touch {s.task_sentinel}`\n"
    # passing findings
    good = rh.research_project(tmp_path / "good", ck_json=s.ck_json, tasks_md=tasks_md)
    rh.answer(good, "R1")
    code, data, out = run_gate(good, "R1")
    assert code == 0, out
    assert not s.ran(), "ck gate --research ran a project test command"
    assert "track" not in out.lower() and "bogus" not in out.lower(), out
    # failing findings (R1 answered by nobody)
    bad = rh.research_project(tmp_path / "bad", ck_json=s.ck_json, tasks_md=tasks_md)
    write_r1_finding(bad)
    code, data, out = run_gate(bad, "R1")
    assert code == 1, out
    assert not s.ran(), "ck gate --research ran a project test command"
    assert "track" not in out.lower() and "bogus" not in out.lower(), out


# --------------------------------------------------------------------------- TC-46


def code_gate(root, env):
    out = sh.ck_sub("gate", "calc", "--task", "1", "--json", env=env, cwd=root)
    data = json.loads(out.stdout)
    data.pop("durationS", None)
    return out.exit_code, data


def test_tc46_research_files_leave_the_code_gate_output_unchanged(project, tmp_path):
    env = rh._env(tmp_path / "_env")
    before = code_gate(project, env)
    spec = project / "specs" / "calc"
    spec.joinpath("research-tasks.md").write_text(rh.render_research_tasks("calc", [rh.RTask("R1")]))
    (spec / "research").mkdir()
    (spec / "research" / "R1.md").write_text("# R1: not a finding the code gate should read\n")
    (spec / "research" / "ledger").mkdir()
    (spec / "research" / "ledger" / "run-1.jsonl").write_text("not json\n")
    after = code_gate(project, env)
    assert after == before


# --------------------------------------------------------------------------- TC-97


def forged_project(tmp_path):
    """A ledger made by a real hook call for an unrelated URL, and an R1 finding citing S1 that nobody really fetched."""
    p = rh.research_project(tmp_path)
    rh.begin_run(p)
    rh.hook(p, "PreToolUse", "WebFetch", "https://example.test/other", task="R1", agent_id="agent-real")
    write_r1_finding(p)
    return p


def forged_bind(p, agent):
    return {"event": "bind", "agentId": agent, "task": "R1", "role": "researcher", "ticket": p.current_run.tickets["R1"]["researcher"]}


def forged_call(agent, tuid, task="R1"):
    return {"event": "call", "agentId": agent, "task": task, "role": "researcher", "tool": "WebFetch", "url": URL, "toolUseId": tuid}


def forged_result(agent, tuid):
    return {"event": "result", "agentId": agent, "task": "R1", "role": "researcher", "tool": "WebFetch", "url": URL, "finalUrl": URL,
            "code": 200, "ok": True, "toolUseId": tuid}


@pytest.mark.parametrize("variant", ["no-bind", "bind-no-call", "call-other-agent", "call-other-tool-use-id"])
def test_tc97_forged_result_is_not_proof(tmp_path, variant):
    p = forged_project(tmp_path)
    if variant == "no-bind":
        events = [forged_call("forger", "toolu-9001"), forged_result("forger", "toolu-9001")]
    elif variant == "bind-no-call":
        events = [forged_bind(p, "forger"), forged_result("forger", "toolu-9001")]
    elif variant == "call-other-agent":
        events = [forged_bind(p, "forger"), forged_call("someone-else", "toolu-9001"), forged_result("forger", "toolu-9001")]
    else:
        events = [forged_bind(p, "forger"), forged_call("forger", "toolu-9001"), forged_result("forger", "toolu-9002")]
    append_events(p, events)
    code, data, out = run_gate(p, "R1")
    assert_fails_closed(code, out)
    assert check(data, "R1", "sources-fetched")["ok"] is False
    assert check(data, "R1", "inputs-readable")["ok"] is True, "a forged but well-numbered ledger is readable"


@pytest.mark.parametrize("variant", ["gap", "repeat"])
def test_tc97_seq_gap_or_repeat_fails_inputs_readable_naming_the_line(tmp_path, variant):
    p = answered(tmp_path)
    last = max(json.loads(x)["seq"] for x in ledger_lines(p))
    seq = last + 2 if variant == "gap" else last
    n_before = append_events(p, [{"event": "blocked", "agentId": "agent-x", "task": None, "tool": "WebSearch", "query": "q", "reason": "x", "seq": seq}])
    code, data, out = run_gate(p, "R1")
    assert_fails_closed(code, out)
    assert str(n_before + 1) in inputs_readable_failed(data, out)


def test_tc97_untouched_ledger_of_a_fetched_source_passes(tmp_path):
    p = answered(tmp_path)
    code, data, out = run_gate(p, "R1")
    assert code == 0, out
    assert check(data, "R1", "sources-fetched")["ok"] is True
    assert check(data, "R1", "inputs-readable")["ok"] is True
