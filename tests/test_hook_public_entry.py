"""Unit tests of the public hook entry points: guard `evaluate`, `record_unfinished`, and the Stop check's timeout listing."""

import subprocess
import tempfile
from pathlib import Path

import pytest

TASKS_OPEN = "# Tasks\n\n### Task 1: Thing\n**Status:** In Progress\n**Track:** impl\n"
TASKS_DONE = TASKS_OPEN.replace("In Progress", "Done")


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


@pytest.fixture
def project(tmp_path, monkeypatch):
    cache = tmp_path / "tmpdir"
    cache.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(cache))
    root = tmp_path / "proj"
    spec = root / "specs" / "feat"
    spec.mkdir(parents=True)
    (spec / "tasks.md").write_text(TASKS_OPEN)
    _git(root, "init", "-q")
    _git(root, "-c", "user.email=a@b.c", "-c", "user.name=t", "add", ".")
    _git(root, "-c", "user.email=a@b.c", "-c", "user.name=t", "commit", "-q", "-m", "init")
    return root


def _edit_input(root, session):
    return {
        "session_id": session,
        "cwd": str(root),
        "tool_name": "Edit",
        "tool_input": {"file_path": str(root / "specs" / "feat" / "tasks.md")},
    }


def test_evaluate_matches_hook_and_raises_on_internal_error(project, monkeypatch):
    from claude_kiro.hooks import pre_tool_guard as g

    odd = {"tool_name": 5}
    assert g.evaluate(odd) == g.hook(odd) is None
    call = {"cwd": str(project), "tool_name": "Bash", "tool_input": {"command": "ls"}, "session_id": "s"}
    assert g.evaluate(call) == g.hook(call)

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(g, "_check_bash", boom)
    with pytest.raises(RuntimeError):
        g.evaluate(call)
    assert g.hook(call) is None


def test_evaluate_clears_git_deadline_on_every_exit(project, monkeypatch):
    from claude_kiro.hooks import pre_tool_guard as g

    seen = []
    monkeypatch.setattr(g.git_utils, "set_deadline", lambda v: seen.append(v))
    monkeypatch.setattr(g, "_check_bash", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    call = {"cwd": str(project), "tool_name": "Bash", "tool_input": {"command": "ls"}, "session_id": "s"}
    with pytest.raises(RuntimeError):
        g.evaluate(call)
    assert seen[-1] is None


def test_record_unfinished_marks_timeout_and_stop_names_it(project):
    from claude_kiro.hooks import done_verify, stop_verify

    (project / "specs" / "feat" / "tasks.md").write_text(TASKS_DONE)
    data = _edit_input(project, "sess-a")
    done_verify.record_unfinished(data)
    message = stop_verify.hook({"session_id": "sess-a", "cwd": str(project)})
    assert message and "Task 1" in message["systemMessage"]
    assert "gate did not finish" in message["systemMessage"]


def test_record_unfinished_is_not_regated_by_next_shell_command(project, monkeypatch):
    from claude_kiro.hooks import done_verify

    (project / "specs" / "feat" / "tasks.md").write_text(TASKS_DONE)
    done_verify.record_unfinished(_edit_input(project, "sess-b"))
    called = []
    import claude_kiro.gate as gate

    monkeypatch.setattr(gate, "run_gate", lambda *a, **k: called.append(a))
    bash = {"session_id": "sess-b", "cwd": str(project), "tool_name": "Bash", "tool_input": {"command": "ls"}}
    assert done_verify._gate_hook(bash) is None
    assert called == []


def test_stop_in_main_checkout_lists_timeout_in_task_worktree_not_unclaimed(project, tmp_path):
    from claude_kiro.hooks import done_verify, stop_verify

    wt = tmp_path / "wt"
    _git(project, "worktree", "add", "-q", "-b", "task-branch", str(wt))
    spec = wt / "specs" / "feat" / "tasks.md"
    spec.write_text(TASKS_DONE)
    data = {"session_id": "sess-c", "cwd": str(project), "tool_name": "Edit", "tool_input": {"file_path": str(spec)}}
    done_verify.record_unfinished(data)
    message = stop_verify.hook({"session_id": "sess-c", "cwd": str(project)})
    assert message and "gate did not finish" in message["systemMessage"] and str(wt) in message["systemMessage"]

    # A task there with no claim stays unreported.
    spec.write_text(TASKS_DONE + "\n### Task 2: Other\n**Status:** Done\n**Track:** impl\n")
    other = {"session_id": "sess-d", "cwd": str(project)}
    assert stop_verify.hook(other) is None
