"""Self-tests of the research test harness (tests/research_helpers.py). They need no research implementation."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import research_helpers as rh
import stats_helpers as sh

FIXTURES = Path(__file__).parent / "fixtures" / "hook_inputs"
Q1_KEYS = {"session_id", "agent_id", "agent_type", "cwd", "tool_name", "tool_input", "tool_response", "tool_use_id"}


def _blocks(text):
    return re.findall(r"```json (ck-research-[a-z]+/1)\n(.*?)\n```", text, re.S)


def test_harness_project_is_a_committed_repo_on_main(tmp_path):
    p = rh.research_project(tmp_path, ck_json={"verify": []}, tasks_md="# Implementation Tasks: demo\n")
    assert sh.git(p.root, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert sh.git(p.root, "status", "--porcelain") == ""
    plan = p.plan_path.read_text()
    assert "**Status:** Research planned" in plan and "## Principles" in plan and "### D3:" in plan and "## Research" in plan
    assert "### Q1:" in plan and "**Informs:** D1" in plan
    tasks = p.tasks_path.read_text()
    assert "### R1:" in tasks and "**Dependencies:** none" in tasks and "**Cap:**" not in tasks
    assert json.loads((p.root / "specs" / "ck.json").read_text()) == {"verify": []}
    assert (p.spec_dir / "tasks.md").is_file()


def test_harness_project_options_shape_the_files(tmp_path):
    t = [rh.RTask("R1", "first", ("D1",), cap=7), rh.RTask("R2", "second", ("D2", "D3"), ("R1",), depth="deep")]
    p = rh.research_project(tmp_path, tasks=t, research_questions=("Q1", "Q2"), research_section=False, status="Decided",
                            spend_cap=12.5, run_call_cap=40)
    assert "## Research" not in p.plan_path.read_text() and "**Status:** Decided" in p.plan_path.read_text()
    text = p.tasks_path.read_text()
    assert "**Spend cap:** $12.5" in text and "**Run call cap:** 40" in text and "**Cap:** 7" in text
    assert "**Dependencies:** R1" in text and "**Informs:** D2, D3" in text and "**Depth:** deep" in text
    q = rh.research_project(tmp_path / "b", tasks=t, research_questions=("Q1", "Q2"))
    assert q.plan_path.read_text().count("### Q") == 2 and "**Dependencies:** Q1" in q.plan_path.read_text()
    assert [x.id for x in rh.ResearchProject.open(q.root, "demo").tasks.values()] == ["R1", "R2"]


def test_harness_write_finding_has_three_parseable_blocks(tmp_path):
    p = rh.research_project(tmp_path)
    path = rh.write_finding(p, "R1", informs=("D1",), claims=[rh.Claim("C1", "x works", ("S1",)), rh.Claim("C2", "y", (), True)],
                            sources=[rh.Source("S1", "https://x.example/a", "quote")],
                            verdicts=[rh.Verdict("C1", "S1", "https://x.example/a", "supported", "ok")])
    assert path == p.root / "specs" / "demo" / "research" / "R1.md"
    blocks = _blocks(path.read_text())
    assert [b[0] for b in blocks] == ["ck-research-claims/1", "ck-research-sources/1", "ck-research-verdicts/1"]
    claims, sources, verdicts = (json.loads(b[1]) for b in blocks)
    assert claims[1] == {"id": "C2", "text": "y", "sources": [], "unverified": True}
    assert sources[0]["fetch"] == "fetched" and verdicts[0]["verdict"] == "supported"
    assert "**Task:** R1" in path.read_text() and "**Informs:** D1" in path.read_text()
    bare = rh.write_finding(p, "R1", claims=[], sources=[], verdicts=None)
    assert len(_blocks(bare.read_text())) == 2


def test_harness_write_ledger_numbers_lines_and_keeps_raw_ones(tmp_path):
    p = rh.research_project(tmp_path)
    path = rh.write_ledger(p, "run-1", [{"event": "bind", "agentId": "a", "task": "R1"}, {"event": "call"}, "not json"])
    lines = path.read_text().splitlines()
    assert path == p.research_dir / "ledger" / "run-1.jsonl"
    assert [json.loads(x)["seq"] for x in lines[:2]] == [1, 2] and json.loads(lines[0])["schema"] == "ck-research-ledger/1"
    assert lines[2] == "not json"
    assert rh.status(p, "run-1")["total"] == 1


@pytest.mark.parametrize("how", ["truncate", "bad-json", "wrong-type", "empty", "binary", "unreadable"])
def test_harness_corrupt_changes_the_file_as_named(tmp_path, how):
    p = rh.research_project(tmp_path)
    path = rh.write_finding(p, "R1", claims=[rh.Claim("C1", "t")], sources=[rh.Source("S1", "https://x.example", "q")],
                            verdicts=[rh.Verdict("C1", "S1", "https://x.example")])
    before = path.read_bytes()
    if how == "unreadable" and hasattr(os, "geteuid") and os.geteuid() == 0:
        assert rh.corrupt(path, how) is False
        return
    assert rh.corrupt(path, how) is True
    try:
        after = path.read_bytes()
    except PermissionError:
        assert how == "unreadable"
        path.chmod(0o644)
        return
    assert after != before
    if how == "truncate":
        assert before.startswith(after) and 0 < len(after) < len(before)
    if how == "empty":
        assert after == b""
    if how == "binary":
        assert b"\x00" in after
    if how in ("bad-json", "wrong-type"):
        body = re.search(rb"```json[^\n]*\n(.*?)\n```", after, re.S)
        assert body
        if how == "bad-json":
            with pytest.raises(ValueError):
                json.loads(body.group(1))
        else:
            assert not isinstance(json.loads(body.group(1)), list)


def test_harness_corrupt_rejects_unknown_kinds(tmp_path):
    f = tmp_path / "x"
    f.write_text("x")
    with pytest.raises(ValueError):
        rh.corrupt(f, "melt")


def test_harness_payloads_have_the_recorded_key_set(tmp_path):
    p = rh.research_project(tmp_path)
    pre = rh._payload(p, "PreToolUse", "Read", {"file_path": "/t"}, agent_id="agent-0001", tool_use_id="toolu-0001")
    post = rh._payload(p, "PostToolUse", "WebFetch", rh._tool_input("WebFetch", "https://x.example", None), agent_id="agent-0001",
                       tool_use_id="toolu-0002", tool_response=rh.fetch_response("https://x.example"))
    recorded_pre = json.loads((FIXTURES / "workflow-agent-pretooluse-read.json").read_text())
    recorded_post = json.loads((FIXTURES / "workflow-agent-posttooluse-webfetch.json").read_text())
    assert set(pre) == set(recorded_pre) and set(post) == set(recorded_post)
    assert Q1_KEYS - {"tool_response"} <= set(pre) and Q1_KEYS <= set(post)
    assert post["agent_type"] == "workflow-subagent" and set(post["tool_response"]) == {"code", "codeText", "bytes", "url", "result", "durationMs"}
    assert set(post["tool_input"]) == {"url", "prompt"}
    assert recorded_post["tool_response"]["code"] == 200 and recorded_pre["tool_name"] == "Read"


def test_harness_snapshot_tree_detects_a_change(tmp_path):
    (tmp_path / "a").write_text("1")
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "b").write_text("2")
    first = rh.snapshot_tree(tmp_path)
    assert rh.snapshot_tree(tmp_path) == first
    (tmp_path / "d" / "b").write_text("3")
    assert rh.snapshot_tree(tmp_path) != first
    (tmp_path / "d" / "b").write_text("2")
    (tmp_path / "d" / "b").chmod(0o700)
    assert rh.snapshot_tree(tmp_path) != first


def test_harness_research_doc_has_the_design_sections(tmp_path):
    p = rh.research_project(tmp_path)
    path = rh.write_research_doc(p, findings={"R1": [rh.Claim("C1", "a"), rh.Claim("C2", "b", (), True)]})
    text = path.read_text()
    for heading in ("## Findings by theme", "## Sources", "## Still unknown", "## Decision map"):
        assert heading in text
    assert "[R1.C1]" in text and "R1.C2: b (unverified)" in text and "| D1 | [R1.C1], [R1.C2] (unverified) |" in text


def test_harness_transcripts_land_at_both_depths(tmp_path):
    home = sh.FakeClaudeHome(tmp_path / "home")
    a = rh.write_transcript(home, session="s1", agent_id="abc", wf="wf_1", usage=(10, 5, 0, 0))
    b = rh.write_transcript(home, session="s1", agent_id="def", usage=[(1, 2, 3, 4), (5, 6, 7, 8)])
    assert a == home.projects / "-work-acme" / "s1" / "subagents" / "workflows" / "wf_1" / "agent-abc.jsonl"
    assert b == home.projects / "-work-acme" / "s1" / "subagents" / "agent-def.jsonl"
    lines = [json.loads(x) for x in b.read_text().splitlines()]
    assert [l["message"]["usage"]["output_tokens"] for l in lines if l["type"] == "assistant"] == [2, 6]


def test_harness_fake_session_writes_a_research_run(tmp_path):
    home = sh.FakeClaudeHome(tmp_path / "home")
    run = home.session(cwd=tmp_path).research_run()
    data = json.loads(run.path.read_text())
    assert data["workflowName"] == "spec-research"
    assert [a["label"] for a in data["workflowProgress"] if a["type"] == "workflow_agent"] == ["plan research", "research R1", "verify R1", "synthesis"]
    launch = home.sessions[0].transcript_path.read_text()
    assert '"name": "spec:spec-research"' in launch and "spec-research.js" in launch
    metas = [json.loads(run.meta_path(i).read_text()) for i in range(4)]
    assert metas[1]["agentType"] == "spec:researcher" and metas[2]["agentType"] == "spec:verifier"


def test_harness_sentinel_ck_json_writes_nothing_until_run(tmp_path):
    s = rh.sentinel_ck_json(tmp_path / "s")
    assert not s.ran() and str(s.verify_sentinel) in s.ck_json["verify"][0] and str(s.task_sentinel) in s.tasks_md
    subprocess.run(s.ck_json["verify"][0], shell=True, check=True)
    assert s.ran()


def test_harness_ck_wrappers_fail_with_cks_own_error_not_a_harness_bug(tmp_path):
    p = rh.research_project(tmp_path)
    # Before the feature exists ck answers these itself; once it exists they succeed. Neither is a harness error.
    with_exc = None
    try:
        info = rh.begin_run(p)
    except rh.CkFailed as err:
        with_exc = str(err)
    if with_exc is not None:
        assert "research" in with_exc and "Traceback" not in with_exc.split("\n")[0]
    else:
        assert info.run and info.tickets
    # gate/plan: either ck answers with its own unknown-option / unknown-hook style text, or the feature exists and it succeeds.
    for args in (("gate", "--research", p.spec, "R1", "--json"), ("plan", "--research", p.spec)):
        out = p.ck(*args)
        assert isinstance(out.exit_code, int)
        if out.exit_code != 0:
            text = out.output.lower()
            assert "traceback" not in text
            assert any(w in text for w in ("unknown", "unrecognized", "no such", "research", "usage", "error")), out.output
    code, _data = rh.gate(p, "R1")
    assert isinstance(code, int)
    code, _data = rh.plan(p)
    assert isinstance(code, int)


def test_harness_script_mode_builds_a_project(tmp_path):
    out = subprocess.run([sys.executable, str(Path(rh.__file__)), "project", "--json-args", json.dumps({"tmp": str(tmp_path), "spec": "x"})],
                         capture_output=True, text=True, check=True)
    data = json.loads(out.stdout)
    assert (Path(data["root"]) / "specs" / "x" / "research-tasks.md").is_file()
    again = subprocess.run([sys.executable, str(Path(rh.__file__)), "finding", "--json-args",
                            json.dumps({"root": data["root"], "spec": "x", "task": "R1", "claims": [{"id": "C1", "text": "t"}],
                                        "sources": [{"id": "S1", "url": "https://x.example", "quote": "q"}], "verdicts": []})],
                           capture_output=True, text=True, check=True)
    assert Path(json.loads(again.stdout)["path"]).is_file()
