"""Unit tests of antigravity/finish.py on real temporary repositories (Task 45)."""
import subprocess
from pathlib import Path

import pytest

from claude_kiro.antigravity import finish


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True,
                   env={"PATH": "/usr/bin:/bin:/usr/local/bin", "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@e.com",
                        "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@e.com", "HOME": str(cwd)})


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "a.txt").write_text("base\n")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    return tmp_path


def test_make_patch_covers_tracked_untracked_and_leaves_the_index(repo):
    (repo / "a.txt").write_text("edited\n")
    (repo / "new.bin").write_bytes(b"\x00\xff")
    before = (repo / ".git" / "index").read_bytes()
    patch = finish.make_patch(repo)
    assert b"a.txt" in patch and b"new.bin" in patch and b"GIT binary patch" in patch
    assert (repo / ".git" / "index").read_bytes() == before
    assert finish.status_raw(repo)


def test_clean_other_does_nothing_without_a_merge(repo):
    (repo / "a.txt").write_text("mine\n")
    finish.clean_other(repo)
    assert (repo / "a.txt").read_text() == "mine\n"


def test_missing_args_file_is_a_usage_error(repo):
    import click
    with pytest.raises(click.ClickException):
        finish.finish(repo, "no-such-run", "crash", None, None)
