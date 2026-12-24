"""TC-56 (8.9): `ck worktree land` refuses task branches that change Antigravity configuration.

Real git repositories, real task branches and worktrees, the real `ck worktree land`. Every refusal checks that the
target ref did not move, not only the state. The controls land a branch that changes no protected file and a branch
that is red, so the refusal is shown to come from the protected-path rule and not from the harness.
"""

import json
from pathlib import Path
from typing import Dict, Optional

import pytest

import unattended_helpers as h

INTO = "integrate/demo"


def _spec_tasks(n: int, verify: str) -> str:
    return "# Implementation Tasks: Demo\n\n## Task Breakdown\n\n" + "".join(
        f"### Task {i}: task {i}\n**Status:** Not Started\n**Track:** impl\n**Dependencies:** None\n"
        f"**Verify:** `{verify}`\n\n" for i in range(1, n + 1))


def land_repo(tmp_path: Path, changes: Dict[int, Dict[str, Optional[str]]], verify: str = "python -c pass") -> Path:
    """A repo with `integrate/demo` and one task branch per entry of `changes` (task number -> files)."""
    root = h.init_repo(tmp_path / "repo")
    (root / ".gitignore").write_text(".venv/\n.ck/worktrees/\n")
    (root / "src").mkdir()
    (root / "src" / "a.py").write_text("A = 1\n")
    (root / "docs").mkdir()
    (root / "docs" / "keep.md").write_text("keep\n")
    (root / ".agents").mkdir()
    (root / ".agents" / "old.md").write_text("old\n")
    spec = root / "specs" / "demo"
    spec.mkdir(parents=True)
    (spec / "tasks.md").write_text(_spec_tasks(max(changes), verify))
    (root / "specs" / "ck.json").write_text(json.dumps({}) + "\n")
    h.commit_all(root, "base")
    code, _, err = h.ck_text(root, "worktree", "integration", "demo")
    assert code == 0, f"ck worktree integration demo failed ({code}): {err}"
    nums = [str(n) for n in sorted(changes)]
    code, _, err = h.ck_text(root, "worktree", "create", "demo", *nums, "--base", INTO)
    assert code == 0, f"ck worktree create failed ({code}): {err}"
    for n, files in changes.items():
        h._commit_in(h.task_worktree(root, n), files, f"task {n}")
    return root


def land(root: Path, n: int):
    code, obj, err = h.ck_json(root, "worktree", "land", "demo", str(n), "--into", INTO, "--keep", "--gate", "--json")
    assert obj is not None, f"land printed no JSON ({code}): {err}"
    items = obj["tasks"] if isinstance(obj, dict) else obj
    return code, {str(i["task"]): i for i in items}, err


def tree(root: Path, ref: str):
    return h.raw(root, "ls-tree", "-r", "--name-only", ref).stdout.splitlines()


@pytest.mark.parametrize("path", [".agents/hooks.json", ".agents/agents/x.md", "sub/.agents/hooks.json"])
def test_tc56_landing_refuses_a_branch_that_changes_antigravity_configuration(tmp_path, path):
    root = land_repo(tmp_path, {1: {path: "{}\n"}})
    before = h.ref(root, INTO)
    code, items, err = land(root, 1)
    item = items["1"]
    assert code != 0, f"landing {path} exited 0"
    assert item["state"] in ("PROTECTED", "REFUSED"), f"{path} was not refused: {item} {err}"
    assert path in json.dumps(item, ensure_ascii=False), f"the refusal does not name {path}: {item}"
    assert h.ref(root, INTO) == before, f"landing {path} moved {INTO}"
    assert path not in tree(root, INTO)
    assert not (h.integration_worktree(root) / path).exists()


def test_tc56_a_changed_or_deleted_antigravity_file_is_refused_too(tmp_path):
    root = land_repo(tmp_path, {1: {".agents/old.md": "changed\n"}, 2: {".agents/old.md": None}})
    before = h.ref(root, INTO)
    for n in (1, 2):
        _, items, err = land(root, n)
        assert items[str(n)]["state"] in ("PROTECTED", "REFUSED"), f"task {n} was not refused: {items} {err}"
        assert ".agents/old.md" in json.dumps(items[str(n)]), items[str(n)]
        assert h.ref(root, INTO) == before, f"task {n} moved {INTO}"
    assert ".agents/old.md" in tree(root, INTO)


def test_tc56_the_refusal_is_not_there_for_files_that_only_look_like_agents_files(tmp_path):
    root = land_repo(tmp_path, {1: {"docs/agents/hooks.json": "{}\n", "src/agents/x.py": "X = 1\n",
                                    ".agents.md": "notes\n", "my.agents/hooks.json": "{}\n"}})
    before = h.ref(root, INTO)
    code, items, err = land(root, 1)
    assert items["1"]["state"] == "MERGED", f"a near-miss path was refused: {items} {err}"
    assert h.ref(root, INTO) != before
    assert "docs/agents/hooks.json" in tree(root, INTO)


def test_tc56_a_red_gate_is_still_refused_and_the_target_does_not_move(tmp_path):
    root = land_repo(tmp_path, {1: {"src/a.py": "A = 2\n"}}, verify="python -c \"raise SystemExit(1)\"")
    before = h.ref(root, INTO)
    _, items, err = land(root, 1)
    assert items["1"]["state"] == "RED", f"a red gate must be refused as RED: {items} {err}"
    assert h.ref(root, INTO) == before


def test_tc56_control_the_same_branch_lands_when_the_gate_is_green(tmp_path):
    root = land_repo(tmp_path, {1: {"src/a.py": "A = 2\n"}}, verify="python -c pass")
    before = h.ref(root, INTO)
    _, items, err = land(root, 1)
    assert items["1"]["state"] == "MERGED", f"{items} {err}"
    assert h.ref(root, INTO) != before
