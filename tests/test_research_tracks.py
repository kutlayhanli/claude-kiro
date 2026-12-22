"""Story 10: fail closed on an unknown Track in tasks.md (TC-76, TC-77, TC-78, TC-80).

Real `ck plan` and `ck gate` subprocesses on real tasks.md files in real git repos. A sentinel verify command proves
whether ck ran project commands; the tasks.md bytes and the verified-stamp directory prove nothing changed.
TC-79 (the implement workflow) is tests/js/spec_implement_unknown_track.test.mjs.
"""

import json
import re
from pathlib import Path

import pytest

import research_helpers as rh
from unattended_helpers import ck_run, commit_all, git, init_repo

REPO = Path(__file__).resolve().parent.parent
TRACK_ERROR_PHRASE = json.loads((REPO / "tests" / "js" / "track_error_phrase.json").read_text())["phrase"]
SPECS = sorted(p.parent.name for p in (REPO / "specs").glob("*/tasks.md"))


def _task(n, title, track_line, verify, deps="None"):
    lines = [f"### Task {n}: {title}", "**Status:** Not Started"]
    if track_line is not None:
        lines.append(track_line)
    lines += [f"**Dependencies:** {deps}", f"**Verify:** `{verify}`", ""]
    return "\n".join(lines)


def _project(tmp_path, tasks_md, sentinel=None):
    root = init_repo(tmp_path / "proj")
    spec = root / "specs" / "calc"
    spec.mkdir(parents=True)
    (spec / "tasks.md").write_text(tasks_md)
    if sentinel is not None:
        (root / "specs" / "ck.json").write_text(json.dumps(sentinel.ck_json) + "\n")
    commit_all(root, "calc spec")
    return root


def _stamps(root):
    d = root / ".git" / "ck-verified"
    return sorted(p.name for p in d.glob("*")) if d.exists() else []


def _unknown_tasks_md(sentinel):
    verify = f"touch {sentinel.task_sentinel}"
    return "# Implementation Tasks: calc\n\n" + "\n".join([
        _task(1, "first", "**Track:** impl", verify),
        _task(2, "second", "**Track:** research", verify, deps="Task 1"),
    ])


def test_tc76_known_tracks_and_no_track_parse_as_before(tmp_path):
    tasks_md = "# Implementation Tasks: calc\n\n" + "\n".join([
        _task(1, "lower test", "**Track:** test", "true"),
        _task(2, "capital test", "**Track:** Test", "true"),
        _task(3, "lower impl", "**Track:** impl", "true"),
        _task(4, "trailing space", "**Track:** impl ", "true"),
        _task(5, "no track line", None, "true"),
    ])
    root = _project(tmp_path, tasks_md)
    out = ck_run(root, "plan", "calc", "--json")
    assert out.returncode == 0, out.stderr
    tracks = json.loads(out.stdout)["tracks"]
    assert tracks == {"1": "test", "2": "test", "3": "impl", "4": "impl", "5": "impl"}


def test_tc77_plan_fails_on_unknown_track_and_leaves_tasks_md_alone(tmp_path):
    sentinel = rh.sentinel_ck_json(tmp_path / "s")
    root = _project(tmp_path, _unknown_tasks_md(sentinel))
    path = root / "specs" / "calc" / "tasks.md"
    before = path.read_bytes()
    for extra in ([], ["--json"]):
        out = ck_run(root, "plan", "calc", *extra)
        assert out.returncode != 0, out.stdout
        text = out.stdout + out.stderr
        assert re.search(r"Task 2\b", text) and "research" in text, text
        assert TRACK_ERROR_PHRASE in text, text
        assert path.read_bytes() == before
    assert git(root, "status", "--porcelain") == ""


@pytest.mark.parametrize("argv", [("calc",), ("calc", "--task", "1")])
def test_tc78_gate_fails_with_one_track_known_check_and_runs_nothing(tmp_path, argv):
    sentinel = rh.sentinel_ck_json(tmp_path / "s")
    root = _project(tmp_path, _unknown_tasks_md(sentinel), sentinel)
    path = root / "specs" / "calc" / "tasks.md"
    before = path.read_bytes()
    out = ck_run(root, "gate", *argv, "--json")
    assert out.returncode == 1, out.stdout + out.stderr
    result = json.loads(out.stdout)
    assert result["schema"] == "ck-gate/1"
    assert result["ok"] is False
    failed = [c for c in result["checks"] if not c["ok"]]
    assert [c["name"] for c in failed] == ["track-known"], result["checks"]
    detail = failed[0]["detail"]
    assert re.search(r"Task 2\b", detail) and "research" in detail, detail
    assert not sentinel.ran(), "ck ran a project command despite the unknown track"
    assert path.read_bytes() == before
    assert git(root, "status", "--porcelain") == ""
    assert _stamps(root) == [], "a verified stamp was recorded for a failed gate"


@pytest.mark.parametrize("spec", SPECS)
def test_tc80_every_repo_spec_parses_without_a_track_error(tmp_path, spec):
    root = init_repo(tmp_path / "proj")
    dest = root / "specs" / spec
    dest.mkdir(parents=True)
    (dest / "tasks.md").write_text((REPO / "specs" / spec / "tasks.md").read_text())
    commit_all(root, "copy")
    out = ck_run(root, "plan", spec, "--json")
    text = out.stdout + out.stderr
    assert not re.search(r"Task \S+ has unknown Track", text), text
    assert out.returncode == 0, out.stderr
