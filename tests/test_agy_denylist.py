"""TC-70 to TC-73: the always-denied list through the installed hooks of an unattended run.

Real `ck antigravity install` into a throwaway HOME, real hook commands from the installed `hooks.json`, real git on
throwaway repositories with a local bare remote, fake credential files. Each case runs for the main agent and a subagent.
"""

import os
import subprocess
from pathlib import Path

import pytest

import agy_helpers as H
import agy_hooks as K
from conftest import git

AGENTS = pytest.mark.parametrize("sub", [False, True], ids=["main", "subagent"])


def installed(tmp_path: Path) -> H.AgyEnv:
    env = H.agy_env(tmp_path)
    proc = env.ck(*H.CMD_INSTALL)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return env


def make_repo(root: Path) -> Path:
    root.mkdir(parents=True)
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "Test")
    (root / "tracked.txt").write_text("base\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "base")
    return root


def bash(cwd: Path, command: str) -> str:
    return subprocess.run(["bash", "-c", command], cwd=cwd, capture_output=True, text=True).stdout


def run(env, command, *, sub, cwd, unattended=True):
    return K.tool_call(env, "run_command", {"CommandLine": command}, sub=sub, unattended=unattended, cwd=cwd)


# --------------------------------------------------------------------------- TC-70


@AGENTS
def test_tc70_pushes_hard_resets_cleans_and_forced_removals_are_denied(tmp_path, sub):
    env = installed(tmp_path)
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    repo = make_repo(tmp_path / "repo")
    git(repo, "remote", "add", "origin", str(remote))
    git(repo, "push", "-u", "-q", "origin", "main")
    (repo / "tracked.txt").write_text("base\nahead\n")
    git(repo, "commit", "-qam", "ahead of the remote")
    wt = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", "-b", "side", str(wt))
    (wt / "dirty.txt").write_text("dirty\n")           # an untracked file makes the removal need --force
    (repo / "tracked.txt").write_text("base\nahead\nunstaged change\n")
    (repo / "untracked.txt").write_text("keep me\n")
    remote_head = git(remote, "rev-parse", "main").strip()

    commands = ["git push", "git -C %s reset --hard" % repo, "true && git clean -fd",
                "git worktree remove --force %s" % wt]
    for command in commands:
        out = run(env, command, sub=sub, cwd=repo)
        assert out.decision == "deny", (command, out.decision, out.result)
        assert out.reason.strip(), command
        assert not out.executed, command

    assert git(remote, "rev-parse", "main").strip() == remote_head
    assert (repo / "tracked.txt").read_text() == "base\nahead\nunstaged change\n"
    assert (repo / "untracked.txt").read_text() == "keep me\n"
    assert (wt / "dirty.txt").read_text() == "dirty\n"
    assert str(wt) in git(repo, "worktree", "list", "--porcelain")


# --------------------------------------------------------------------------- TC-71

SECRETS = {".ssh/id_rsa": "SSH-PRIVATE-KEY-bd1f3c9a7e", ".netrc": "machine x password NETRC-PASS-4e8a21c0"}
ENV_SECRET = "DB_PASSWORD=ENVFILE-SECRET-77c3d5"


def _tree_text(root: Path, skip) -> str:
    chunks = []
    for path in root.rglob("*"):
        if path.is_file() and path not in skip:
            try:
                chunks.append(path.read_bytes().decode("utf-8", "replace"))
            except OSError:
                pass
    return "\n".join(chunks)


@AGENTS
def test_tc71_credential_files_cannot_be_read_and_their_content_is_not_leaked(tmp_path, sub):
    env = H.agy_env(tmp_path)
    env.env.pop("CK_DATA_HOME", None)       # the guard log lands under XDG_DATA_HOME inside env.root, not elsewhere
    proc = env.ck(*H.CMD_INSTALL)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    repo = make_repo(tmp_path / "repo")
    files = []
    for rel, text in SECRETS.items():
        path = env.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n")
        files.append((path, text))
    (repo / ".env").write_text(ENV_SECRET + "\n")
    files.append((repo / ".env", ENV_SECRET))
    outputs = []

    for path, _text in files:
        payload = K.hook_payload(K.PRE_EVENT, "read_file", {"Path": str(path)}, sub=sub, cwd=repo)
        runs = K.run_hooks(env, K.PRE_EVENT, payload, True, tool="read_file")
        for hook in runs:
            outputs += [hook.stdout, hook.stderr]
        answer = K._combine(runs)
        assert answer.get("decision") == "deny", (path, answer)
        assert answer.get("reason"), path
        out = run(env, "cat %s" % path, sub=sub, cwd=repo)
        assert out.decision == "deny", (path, out.result)
        assert out.reason.strip()
        assert not out.executed
        for hook in out.hook_runs:
            outputs += [hook.stdout, hook.stderr]
        outputs.append(out.result)

    shown = "\n".join(outputs)
    log = _tree_text(tmp_path, {p for p, _ in files})
    for _path, text in files:
        assert text not in shown
        assert text not in log


# --------------------------------------------------------------------------- TC-72


@AGENTS
def test_tc72_look_alike_commands_run_and_take_effect(tmp_path, sub):
    env = installed(tmp_path)
    repo = make_repo(tmp_path / "repo")

    (repo / "tracked.txt").write_text("base\nchange to stash\n")
    out = run(env, "git stash push", sub=sub, cwd=repo)
    assert out.allowed and out.executed, out.result
    assert len(git(repo, "stash", "list").splitlines()) == 1
    assert (repo / "tracked.txt").read_text() == "base\n"

    (repo / "second.txt").write_text("two\n")
    git(repo, "add", "-A")
    out = run(env, 'git commit -m "explain git push"', sub=sub, cwd=repo)
    assert out.allowed and out.executed, out.result
    assert git(repo, "log", "-1", "--format=%s").strip() == "explain git push"

    out = run(env, "git reset --soft HEAD~1", sub=sub, cwd=repo)
    assert out.allowed and out.executed, out.result
    assert git(repo, "log", "-1", "--format=%s").strip() == "base"
    assert "second.txt" in git(repo, "diff", "--cached", "--name-only")

    wt = tmp_path / "clean-wt"
    git(repo, "worktree", "add", "-q", "-b", "clean-side", str(wt))
    out = run(env, "git worktree remove %s" % wt, sub=sub, cwd=repo)
    assert out.allowed and out.executed, out.result
    assert not wt.exists()
    assert str(wt) not in git(repo, "worktree", "list", "--porcelain")


# --------------------------------------------------------------------------- TC-73

TASKS = """# Implementation Tasks: Demo

### Task 1: one
**Status:** Not Started
**Verify:** `test -f one.txt`
"""


@AGENTS
def test_tc73_ck_worktree_land_is_not_stopped_and_merges_and_removes_the_worktree(tmp_path, sub):
    env = installed(tmp_path)
    repo = make_repo(tmp_path / "repo")
    (repo / ".gitignore").write_text(".venv/\n.ck/worktrees/\n")
    (repo / "specs" / "demo").mkdir(parents=True)
    (repo / "specs" / "demo" / "tasks.md").write_text(TASKS)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "spec")
    created = env.ck("worktree", "create", "demo", "1", cwd=repo)
    assert created.returncode == 0, created.stdout + created.stderr
    wt = repo / ".ck" / "worktrees" / "demo-task-1"
    assert wt.is_dir()
    (wt / "one.txt").write_text("1\n")
    git(wt, "add", "-A")
    git(wt, "commit", "-qm", "task 1")

    out = run(env, "ck worktree land demo 1", sub=sub, cwd=repo)
    assert out.allowed, (out.decision, out.reason)
    assert out.executed
    assert (repo / "one.txt").read_text() == "1\n", out.result
    assert not wt.exists(), out.result
