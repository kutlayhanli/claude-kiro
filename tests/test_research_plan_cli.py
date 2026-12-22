"""`ck plan --research` through the real CLI (research-track Task 31).

TC-19, TC-20, TC-21, TC-22, TC-91 and the plan half of TC-86 (NFR-2). Every test runs the real `ck plan` subprocess in a
temp git repo built by `research_helpers`; nothing in the project is mocked and no project module is imported.
"""

import json
from pathlib import Path

import research_helpers as rh
from research_helpers import RTask


def _flat(cycles):
    return {i for cycle in cycles for i in cycle}


def _run_plan(project):
    out = project.ck("plan", "--research", project.spec)
    return out, rh._json_or_none(out.stdout)


def test_tc19_cycle_and_unknown_dep_are_reported_and_ready_excludes_them(tmp_path):
    project = rh.research_project(
        tmp_path,
        tasks=[RTask("R1", deps=("R2",)), RTask("R2", deps=("R1",)), RTask("R3", deps=("R9",)), RTask("R4")],
    )
    out, data = _run_plan(project)
    assert data is not None, f"no JSON on stdout: {out.output}"
    assert out.exit_code == 1, out.output
    assert {"R1", "R2"} <= _flat(data["cycles"])
    assert data["unknownDeps"] == {"R3": ["R9"]}
    for bad in ("R1", "R2", "R3"):
        assert bad not in data["ready"]


def test_tc20_answered_remaining_ready_order_and_deps(tmp_path):
    project = rh.research_project(
        tmp_path,
        tasks=[RTask("R1"), RTask("R2", deps=("R1",)), RTask("R3", deps=("R2",)), RTask("R4")],
    )
    rh.answer(project, "R1")
    out, data = _run_plan(project)
    assert out.exit_code == 0, out.output
    assert data["answered"] == ["R1"]
    assert data["remaining"] == ["R2", "R3", "R4"]
    # chain first (R2 heads a chain of one), then task number
    assert data["ready"] == ["R2", "R4"]
    assert data["deps"] == {"R1": [], "R2": ["R1"], "R3": ["R2"], "R4": []}
    assert data["cycles"] == []
    assert data["unknownDeps"] == {}


def test_tc20_ready_order_is_chain_before_number(tmp_path):
    # R1 has no dependants, R5 heads a chain: R5 comes first although R1 has the lower number.
    project = rh.research_project(
        tmp_path, tasks=[RTask("R1"), RTask("R2"), RTask("R5"), RTask("R6", deps=("R5",))]
    )
    out, data = _run_plan(project)
    assert out.exit_code == 0, out.output
    assert data["ready"] == ["R5", "R1", "R2"]


def test_tc21_tasks_md_is_never_read(tmp_path):
    tasks_md = (
        "# Tasks: demo\n\n### Task 1: Other\n**Status:** Not Started\n**Track:** research\n"
        "**Description:** different work\n\n### Task 2: More\n**Status:** Not Started\n**Track:** bogus\n"
    )
    project = rh.research_project(tmp_path, tasks=[RTask("R1"), RTask("R2")], tasks_md=tasks_md)
    out, data = _run_plan(project)
    assert out.exit_code == 0, out.output
    assert data is not None, out.output
    assert data["order"] == ["R1", "R2"]
    assert set(data["deps"]) == {"R1", "R2"}
    assert "Task" not in out.stdout and "bogus" not in out.output


def test_tc22_missing_research_tasks_md_exits_2_naming_the_file(tmp_path):
    project = rh.research_project(tmp_path, tasks=[], tasks_md="# Tasks: demo\n\n### Task 1: x\n**Status:** Not Started\n")
    assert project.spec_dir.joinpath("tasks.md").is_file()
    assert not project.tasks_path.exists()
    out, _ = _run_plan(project)
    assert out.exit_code == 2, out.output
    assert "research-tasks.md" in out.output


def test_tc91_self_dependency_is_a_cycle(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1", deps=("R1",)), RTask("R2")])
    out, data = _run_plan(project)
    assert data is not None, out.output
    assert out.exit_code == 1, out.output
    assert data["cycles"] == [["R1"]]
    assert "R1" not in data["ready"]


def test_tc86_plan_output_is_byte_identical_across_runs(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1"), RTask("R2", deps=("R1",)), RTask("R3")])
    first = project.ck("plan", "--research", project.spec)
    second = project.ck("plan", "--research", project.spec)
    assert first.exit_code == 0, first.output
    assert first.stdout and first.stdout == second.stdout
    assert json.loads(first.stdout)["schema"] == "ck-research-plan/1"


def test_tc64_caps_default_is_shown_and_listed(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1", depth="standard"), RTask("R2", depth="deep", cap=120)])
    out, data = _run_plan(project)
    assert out.exit_code == 0, out.output
    assert data["caps"]["R1"] == 80  # DEFAULT_CAPS["standard"]
    assert data["caps"]["R2"] == 120
    assert data["capsDefaulted"] == ["R1"]
