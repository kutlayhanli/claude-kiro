"""Research runs in ck's reporting: progress, eta, stats, cost, share/export, graph and labels.

TC-12 (CLI), TC-69 to TC-75, TC-93 and TC-102 of specs/research-track (requirements 2.9, 7.4, 7.6, 9.2 to 9.9).
Every case runs the real `ck` as a subprocess (`python -m claude_kiro.cli`) over real files: a fake Claude home on
disk (`FakeClaudeHome`), the shared eta pools, a real git repo for the spec. Nothing of ck's analytics is mocked.
Before the feature exists these fail on the rejected `--kind research` choice, the dropped `spec-research` run, or
the unknown research run key of `ck cost`; never from a broken fixture. ck code is imported in test bodies only.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List

import pytest

import eta_helpers as h
import research_helpers as rh
from stats_helpers import (
    AgentSpec, FakeClaudeHome, all_bytes, begin, create_result, fresh_env, git_project, kiro_checkout, load_record, stats,
    ck_sub,
)

pytestmark = pytest.mark.usefixtures("no_network")

NOW = "2026-12-20T03:00:00Z"
ROOT = Path(__file__).resolve().parent
FAKE_RESEARCH = ROOT / "js" / "fake_research.mjs"
COST_FIXTURE = ROOT / "fixtures" / "cost" / "ck-cost-run.json"

TASKS_MD = (
    "# Implementation Tasks: demo\n\n"
    "### Task 1: first\n**Status:** Not Started\n**Track:** impl\n**Verify:** `true`\n**Dependencies:** None\n\n"
    "### Task 2: second\n**Status:** Not Started\n**Track:** impl\n**Verify:** `true`\n**Dependencies:** Task 1\n"
)


def collect_all(env) -> None:
    out = stats("collect", "--all", env=env)
    assert out.exit_code == 0, out.output


def eta_view(env, cwd, kind: str) -> dict:
    out = h.eta(env, cwd, "demo", "--kind", kind, "--json", "--seed", "4", now=NOW)
    assert out.exit_code == 0, out.output
    return json.loads(out.stdout)


def research_runs(home: FakeClaudeHome, project: Path, count: int) -> None:
    session = home.session("-work-demo", cwd=project)
    for i in range(count):
        session.research_run(f"wf_research-{i:02d}", start=f"2026-12-{1 + i:02d}T10:00:00Z")


# --------------------------------------------------------------------------- TC-12


def test_tc12_stats_begin_starts_a_research_record():
    with fresh_env() as env:
        proj = git_project(env.root)
        run_id, manifest = begin(env, proj, "research", "demo")
        data = json.loads(manifest.read_text())
        assert data["kind"] == "research" and data["spec"] == "demo" and data["runId"] == run_id


# --------------------------------------------------------------------------- TC-69


def test_tc69_progress_begin_and_eta_accept_research_and_leave_other_kinds_alone(tmp_path):
    proj = rh.research_project(tmp_path, tasks_md=TASKS_MD)
    env = dict(proj.env)
    xdg = Path(env["XDG_DATA_HOME"])
    h.install_pool(h.POOL_IMPL, xdg)
    h.install_pool(h.POOL_CREATE, xdg)
    before = {k: h.eta(env, proj.root, "demo", "--kind", k, "--json", "--seed", "4", now=NOW) for k in ("implement", "create")}
    assert all(r.exit_code == 0 for r in before.values()), [r.output for r in before.values()]

    begun = ck_sub(*h.PROGRESS_BEGIN, "demo", "--kind", "research", "--json", env=h._env_with(env, NOW), cwd=proj.root)
    assert begun.exit_code == 0, begun.output
    started = json.loads(begun.stdout)
    assert started.get("run"), started
    est = h.eta(env, proj.root, "demo", "--kind", "research", "--json", "--seed", "4", now=NOW)
    assert est.exit_code == 0, est.output
    assert json.loads(est.stdout)["runKind"] == "research"
    ended = h.end(env, proj.root, "demo", "completed", now=NOW)
    assert ended.exit_code == 0, ended.output

    for kind, was in before.items():
        now = h.eta(env, proj.root, "demo", "--kind", kind, "--json", "--seed", "4", now=NOW)
        assert now.exit_code == 0 and now.stdout == was.stdout, f"--kind {kind} output changed"


# --------------------------------------------------------------------------- TC-70


def test_tc70_research_estimates_use_research_history_only(tmp_path):
    proj = rh.research_project(tmp_path, tasks_md=TASKS_MD)
    env = dict(proj.env)
    xdg = Path(env["XDG_DATA_HOME"])
    h.install_pool(h.POOL_IMPL, xdg)
    h.install_pool(h.POOL_CREATE, xdg)

    cold = eta_view(env, proj.root, "research")
    assert cold["finish"] is None and cold["confidence"] == "none", cold

    research_runs(FakeClaudeHome(Path(env["CLAUDE_CONFIG_DIR"])), proj.root, 8)
    out = ck_sub("stats", "collect", "--all", env=env, cwd=proj.root)
    assert out.exit_code == 0, out.output
    warm = eta_view(env, proj.root, "research")
    assert warm["finish"] is not None and warm["confidence"] != "none", warm

    runs = xdg / "claude-kiro" / "runs"
    removed = 0
    for path in sorted(runs.glob("*.json")):
        if json.loads(path.read_text()).get("workflow") in ("spec-implement", "spec-create"):
            path.unlink()
            removed += 1
    assert removed > 0, "the implement and create pools left no records to remove"
    assert eta_view(env, proj.root, "research") == warm


# --------------------------------------------------------------------------- TC-71 and TC-72


def test_tc71_collect_stores_a_research_run_and_still_drops_a_foreign_one():
    with fresh_env() as env:
        proj = git_project(env.root)
        session = FakeClaudeHome(env.claude).session("-work-demo", cwd=proj)
        session.research_run("wf_research-1")
        session.foreign_run("wf_foreign-1")
        collect_all(env)

        listed = json.loads(stats("show", "--kind", "research", "--json", env=env).stdout)
        assert [r["runId"] for r in listed["runs"]] == ["wf_research-1"]
        assert listed["runs"][0]["workflow"] == "spec-research"

        rec = load_record(env.xdg, "wf_research-1")
        assert rec["workflow"] == "spec-research"
        roles = {a["label"]: a["role"] for a in rec["agents"]}
        assert roles["research R1"] == "researcher" and roles["verify R1"] == "verifier" and roles["synthesis"] == "synthesis"
        assert not (env.xdg / "claude-kiro" / "runs" / "wf_foreign-1.json").exists()


def test_tc72_show_kind_research_lists_only_the_research_run():
    with fresh_env() as env:
        proj = git_project(env.root)
        session = FakeClaudeHome(env.claude).session("-work-demo", cwd=proj)
        session.implement_run("wf_impl-1")
        session.create_run("wf_create-1", result=create_result())
        session.research_run("wf_research-1")
        collect_all(env)

        def listed(kind: str) -> List[str]:
            out = stats("show", "--kind", kind, "--json", env=env)
            assert out.exit_code == 0, out.output
            return sorted(r["runId"] for r in json.loads(out.stdout)["runs"])

        assert listed("research") == ["wf_research-1"]
        assert listed("spec-implement") == ["wf_impl-1"]
        assert listed("spec-create") == ["wf_create-1"]


# --------------------------------------------------------------------------- TC-73 and TC-102


SESSION = "5f0e2c1a-1111-4222-8333-944455556666"
WF = "wf_research-cost-1"
RUN_KEY = "demo--20261220T030000Z-a1b2c3"


def _write_lines(path: Path, lines: List[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(line) + "\n" for line in lines))


def _usage(model: str, req: str, **kw: int) -> dict:
    from test_cost import usage_line

    return usage_line(model, req, **kw)


def _binds(*agent_ids: str) -> List[dict]:
    roles = ["researcher", "verifier"]
    return [{"event": "bind", "agentId": a, "sessionId": SESSION, "task": "R1", "role": roles[i % 2],
             "ticket": f"/t/R1.{roles[i % 2]}.md"} for i, a in enumerate(agent_ids)]


def _cost(proj: rh.ResearchProject, run: str = RUN_KEY):
    return proj.ck("cost", "--run", run, "--json")


def test_tc73_cost_of_a_research_run_prices_both_agents(tmp_path):
    proj = rh.research_project(tmp_path)
    home = Path(proj.env["CLAUDE_CONFIG_DIR"]) / "projects" / "-proj"
    _write_lines(home / f"{SESSION}.jsonl", [_usage("claude-sonnet-5-5", "m1", out=1_000_000)])  # the main session: not research spend
    run_dir = home / SESSION / "subagents" / "workflows" / WF
    _write_lines(run_dir / "agent-a1.jsonl", [_usage("claude-haiku-5-5", "r1", read=10_000_000)])
    _write_lines(run_dir / "agent-a2.jsonl", [_usage("claude-opus-5-5", "r2", out=100_000)])
    (home / SESSION / "workflows").mkdir(parents=True)
    (home / SESSION / "workflows" / f"{WF}.json").write_text(json.dumps({
        "runId": WF, "workflowName": "spec-research",
        "workflowProgress": [{"type": "workflow_agent", "agentId": "a1", "tokens": 50_000},
                             {"type": "workflow_agent", "agentId": "a2", "tokens": 50_000}]}))
    rh.write_ledger(proj, RUN_KEY, _binds("a1", "a2"))

    out = _cost(proj)
    assert out.exit_code == 0, out.output
    data = json.loads(out.stdout)
    assert data["priced_usd"] == pytest.approx(2.1)
    assert set(data["by_model"]) == {"claude-haiku-5-5", "claude-opus-5-5"}
    assert data["by_model"]["claude-haiku-5-5"]["usd"] == pytest.approx(0.1)
    assert data["by_model"]["claude-opus-5-5"]["usd"] == pytest.approx(2.0)
    captured = json.loads(COST_FIXTURE.read_text())
    assert set(data) == set(captured) | {"researchRun"}
    assert data["researchRun"] == RUN_KEY


def test_tc102_no_workflow_cost_is_the_bound_agents_only_and_a_missing_transcript_fails(tmp_path):
    proj = rh.research_project(tmp_path)
    home = Path(proj.env["CLAUDE_CONFIG_DIR"]) / "projects" / "-proj"
    _write_lines(home / f"{SESSION}.jsonl", [_usage("claude-sonnet-5-5", "m1", out=1_000_000)])
    agents = home / SESSION / "subagents"
    _write_lines(agents / "agent-a1.jsonl", [_usage("claude-haiku-5-5", "r1", read=10_000_000)])
    _write_lines(agents / "agent-a2.jsonl", [_usage("claude-opus-5-5", "r2", out=100_000)])
    rh.write_ledger(proj, RUN_KEY, _binds("a1", "a2"))

    out = _cost(proj)
    assert out.exit_code == 0, out.output
    assert json.loads(out.stdout)["priced_usd"] == pytest.approx(2.1)

    (agents / "agent-a2.jsonl").unlink()
    missing = _cost(proj)
    assert missing.exit_code == 1, missing.output
    assert "Traceback" not in missing.output, missing.output
    assert "a2" in missing.output or "transcript" in missing.output.lower(), missing.output

    rh.write_ledger(proj, "demo--20261220T030001Z-d4e5f6", [])
    empty = _cost(proj, "demo--20261220T030001Z-d4e5f6")
    assert empty.exit_code == 0, empty.output
    empty_data = json.loads(empty.stdout)
    assert empty_data["priced_usd"] == 0.0 and empty_data["basis"] == "no-agents-yet", empty.output


# --------------------------------------------------------------------------- TC-74


SECRETS = ("sk-live-SECRET-9f8e7d", "https://secret-intranet.example/payroll?token=abc123", "/srv/secret-client/ledger.py",
           "Secret Client Merger Memo")


def test_tc74_share_and_export_keep_research_records_to_the_allowlist():
    with fresh_env() as env:
        proj = git_project(env.root)
        session = FakeClaudeHome(env.claude).session("-work-demo", cwd=proj)
        leaky = [
            AgentSpec(f"plan research {SECRETS[0]}", phase="Plan", prompt_preview=SECRETS[3], result_preview=SECRETS[1]),
            AgentSpec(f"research R1 {SECRETS[3]}", phase="Research", prompt_preview=SECRETS[3], result_preview=SECRETS[1],
                      last_tool=f"WebFetch: {SECRETS[1]}",
                      extra_meta={"agentType": "spec:researcher", "worktreePath": SECRETS[2], "description": SECRETS[3]}),
            AgentSpec(f"verify R1 {SECRETS[2]}", phase="Research", extra_meta={"agentType": "spec:verifier"}, last_tool=f"Read: {SECRETS[2]}"),
            AgentSpec("synthesis", phase="Synthesis", prompt_preview=SECRETS[0], result_preview=SECRETS[2]),
        ]
        run = session.research_run("wf_research-1", agents=leaky, args={"feature": "demo", "projectRoot": SECRETS[2]})
        session.create_run("wf_create-1", result=create_result())
        collect_all(env)
        checkout, _bare = kiro_checkout(env.root)
        out = stats("export", "--to", str(checkout), "--yes", env=env)
        assert out.exit_code == 0, out.output

        files = sorted((checkout / "analytics" / "runs").rglob("*.json"))
        records = [json.loads(f.read_text()) for f in files]
        by_flow = {r.get("workflow"): r for r in records}
        assert "spec-research" in by_flow and "spec-create" in by_flow, sorted(map(str, by_flow))

        from claude_kiro.analytics.share import validate_shareable

        for rec in records:
            assert validate_shareable(rec) == []
        from test_stats_export import assert_documented

        assert_documented(records)
        assert set(by_flow["spec-research"]) <= set(by_flow["spec-create"]), "research records carry keys outside the create allowlist"

        raw = all_bytes(checkout / "analytics")
        low = raw.lower()
        for term in (*SECRETS, run.run_id, run.session_id, *run.agent_ids, str(env.root)):
            assert term.encode() not in raw, f"export holds {term!r}"
            assert term.lower().encode() not in low, f"export holds {term!r} (case-folded)"


# --------------------------------------------------------------------------- TC-75


def test_tc75_graph_ignores_research_files(tmp_path):
    proj = rh.research_project(tmp_path, tasks_md=TASKS_MD)
    rh.write_finding(proj, "R1", claims=[rh.Claim("C1", "a claim")], sources=[rh.Source("S1", "https://example.test/a", "quote")])
    assert proj.tasks_path.is_file() and proj.research_dir.is_dir()

    def graph() -> str:
        out = proj.ck("graph", "demo", "--json")
        assert out.exit_code == 0, out.output
        return out.stdout

    with_research = graph()
    proj.tasks_path.unlink()
    shutil.rmtree(proj.research_dir)
    assert graph() == with_research
    assert "R1" not in with_research


# --------------------------------------------------------------------------- TC-93


def test_tc93_every_research_label_maps_to_a_research_or_thin_role():
    node = shutil.which("node")
    assert node, "node is required to read the stub's label corpus"
    script = f"import {{ RESEARCH_LABELS }} from {json.dumps(FAKE_RESEARCH.as_uri())}; console.log(JSON.stringify(RESEARCH_LABELS))"
    done = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    labels: List[str] = json.loads(done.stdout)
    assert {"synthesis", "plan research", "research R1", "verify R1"} <= set(labels)

    from claude_kiro.analytics import roles

    got: Dict[str, Any] = {label: roles.match_label(label, "spec-research") for label in labels}
    assert {label for label, m in got.items() if m.role == "other"} == set(), "labels with no role"
    assert got["research R1"].role == "researcher" and got["verify R1"].role == "verifier" and got["synthesis"].role == "synthesis"
    thin_or_other = {label for label in labels if not label.startswith(("research R", "verify R")) and label != "synthesis"}
    for label in thin_or_other:
        assert got[label].role not in ("researcher", "verifier", "synthesis"), f"{label} maps to {got[label].role}"
    for label, m in got.items():
        if label.startswith("research R"):
            assert m.role == "researcher", label
        if label.startswith("verify R"):
            assert m.role == "verifier", label
