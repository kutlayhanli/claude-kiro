"""TC-110: what a stopped run leaves behind (spec antigravity-compatibility, Task 80; requirements 8.8, 12.2).

Real temporary repositories, the real `ck antigravity finish` in a subprocess, run files written as design.md (Run
files) describes. Bytes, refs, merge state and locks are read with plain git and file hashes before and after, never
from the command's own report. Nothing is mocked.
"""

import hashlib
import json
import os
import subprocess
from pathlib import Path
from typing import Dict, List, Optional

import pytest

from agy_helpers import CMD_FINISH, agy_env

RUN = "antigravity-run-20261201T000000Z-abc123"
OTHER_RUN = "antigravity-run-20261130T000000Z-def456"
SPEC = "demo"
RESETS = "2026-12-01T10:00:00Z"

UNICODE_NAME = "na\u00efve \u4e16\u754c.txt"
BIN_BASE = bytes(range(256))
BIN_EDIT = bytes(reversed(range(256))) + b"\x00\x00edit"
BIN_NEW = b"\x00\x01\x02untracked\xff\xfe"

TASKS = """# Implementation Tasks: Demo

### Task 1: one
**Status:** Not Started
**Verify:** `test -f one.txt`

### Task 2: two
**Status:** Not Started
**Verify:** `test -f two.txt`
"""


# --------------------------------------------------------------------------- plain git and file hashes


def git(cwd: Path, *args: str, check: bool = True) -> str:
    out = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True,
                         env={**os.environ, "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com",
                              "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.com"})
    if check and out.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(args), out.stderr))
    return out.stdout


def tree_bytes(root: Path) -> Dict[str, str]:
    """Every file under `root` (names as bytes-safe strings) -> sha256, leaving out git's and ck's own directories and git's pointer file (a linked worktree's `.git` file)."""
    out: Dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(str(root).encode()):
        dirnames[:] = [d for d in dirnames if d not in (b".git", b".ck")]
        for name in filenames:
            if name == b".git":
                continue
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, str(root).encode()).decode("utf-8", "surrogateescape")
            if os.path.islink(full):
                out[rel] = "link:" + os.readlink(full).decode("utf-8", "surrogateescape")
            else:
                out[rel] = hashlib.sha256(Path(os.fsdecode(full)).read_bytes()).hexdigest()
    return out


def porcelain(root: Path) -> str:
    return git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all")


def merge_open(root: Path) -> bool:
    return subprocess.run(["git", "rev-parse", "-q", "--verify", "MERGE_HEAD"], cwd=str(root),
                          capture_output=True).returncode == 0


def refs(repo: Path) -> Dict[str, str]:
    rows = git(repo, "for-each-ref", "--format=%(refname) %(objectname)").splitlines()
    return dict(r.split(" ", 1) for r in rows)


def locks(repo: Path) -> Dict[str, Optional[str]]:
    """Worktree name -> lock reason ('' for a lock without reason, None when not locked), for the linked worktrees."""
    out: Dict[str, Optional[str]] = {}
    name = None
    for line in git(repo, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            name = Path(line.split(" ", 1)[1]).name
            out[name] = None
        elif line == "locked" and name:
            out[name] = ""
        elif line.startswith("locked ") and name:
            out[name] = line[len("locked "):]
    return out


# --------------------------------------------------------------------------- the scene


class Scene:
    def __init__(self, tmp_path: Path, target: str):
        self.tmp = tmp_path
        self.env = agy_env(tmp_path)
        self.repo = tmp_path / "repo"
        self.integration = self.repo / ".ck" / "worktrees" / (SPEC + "-integration")
        self.runs = self.repo / ".ck" / "antigravity" / "runs"
        self.target_kind = target
        self._build()

    def ck(self, *args: str, cwd: Optional[Path] = None) -> subprocess.CompletedProcess:
        return self.env.ck(*args, cwd=cwd or self.repo)

    def _build(self) -> None:
        repo = self.repo
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        git(repo, "config", "user.email", "t@example.com")
        git(repo, "config", "user.name", "Test")
        (repo / ".gitignore").write_text(".ck/worktrees/\n")
        for spec in (SPEC, "other"):
            (repo / "specs" / spec).mkdir(parents=True)
            (repo / "specs" / spec / "tasks.md").write_text(TASKS)
        (repo / "tracked.txt").write_text("tracked base\n")
        (repo / "shared.txt").write_text("shared base\n")
        (repo / "blob.bin").write_bytes(BIN_BASE)
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "base")
        (repo / ".ck" / "antigravity").mkdir(parents=True)
        (repo / ".ck" / "antigravity" / ".gitignore").write_text("*\n")
        self.runs.mkdir()
        git(repo, "branch", "integrate/" + SPEC)
        git(repo, "worktree", "add", "-q", str(self.integration), "integrate/" + SPEC)
        self.into = "integrate/" + SPEC if self.target_kind == "integration" else "main"
        self.target = self.integration if self.target_kind == "integration" else repo
        # Task worktrees: 1 (this run, with a commit), 2 (another run), and task 1 of another spec (this run's key).
        base = self.into
        for spec, num in ((SPEC, "1"), (SPEC, "2"), ("other", "1")):
            made = self.ck("worktree", "create", spec, num, "--base", base)
            assert made.returncode == 0, made.stdout + made.stderr
            wt = self.task_dir(spec, num)
            (wt / ("task-%s-%s.txt" % (spec, num))).write_text("work of %s %s\n" % (spec, num))
            if (spec, num) == (SPEC, "1"):
                (wt / "shared.txt").write_text("shared by task 1\n")
                (wt / "one.txt").write_text("one\n")
            git(wt, "add", "-A")
            git(wt, "commit", "-qm", "task %s of %s" % (num, spec))
        for spec, num, run in ((SPEC, "1", RUN), (SPEC, "2", OTHER_RUN), ("other", "1", RUN)):
            claimed = self.ck("worktree", "claim", spec, num, "--progress-run", run)
            assert claimed.returncode == 0 and "CLAIMED" in claimed.stdout, claimed.stdout + claimed.stderr
        held = locks(repo)
        assert all(held[self.task_dir(s, n).name] for s, n in ((SPEC, "1"), (SPEC, "2"), ("other", "1")))
        self.write_args()

    def task_dir(self, spec: str, num: str) -> Path:
        return self.repo / ".ck" / "worktrees" / ("%s-task-%s" % (spec, num))

    def write_args(self) -> Path:
        path = self.runs / (RUN + ".args.json")
        path.write_text(json.dumps({"run": RUN, "runId": RUN, "progressRun": RUN, "workflow": "spec-implement",
                                    "spec": SPEC, "root": str(self.repo), "into": self.into,
                                    "targetDir": str(self.target), "argsFile": str(path),
                                    "resultFile": str(self.runs / (RUN + ".result.json")),
                                    "logFile": str(self.runs / (RUN + ".log"))}))
        return path

    # -- states a stopped run leaves
    def open_merge(self) -> None:
        git(self.target, "merge", "--no-ff", "--no-commit", "feat/%s-task-1" % SPEC)
        assert merge_open(self.target)

    def dirty(self) -> None:
        (self.target / "tracked.txt").write_text("tracked edited\nsecond line\n")
        (self.target / "blob.bin").write_bytes(BIN_EDIT)
        (self.target / UNICODE_NAME).write_text("untracked \u00e9\u00e8\n")
        (self.target / "new.bin").write_bytes(BIN_NEW)
        (self.target / "sub dir").mkdir(exist_ok=True)
        (self.target / "sub dir" / "deep.txt").write_text("deep\n")

    def finish(self, *extra: str) -> subprocess.CompletedProcess:
        return self.ck(*CMD_FINISH, RUN, "--reason", "quota", "--resets-at", RESETS, "--json", *extra)

    def result(self) -> dict:
        return json.loads((self.runs / (RUN + ".result.json")).read_text())

    def patches(self) -> List[Path]:
        return sorted(p for p in self.runs.iterdir()
                      if p.name.startswith(RUN) and p.suffix in (".patch", ".diff"))

    def kept(self) -> dict:
        """What must never go: refs (branches, task commits), task worktree directories and their files."""
        task_dirs = sorted(p.name for p in (self.repo / ".ck" / "worktrees").iterdir())
        return {"refs": {k: v for k, v in refs(self.repo).items() if "/task-" in k or "-task-" in k},
                "dirs": task_dirs,
                "files": {d: tree_bytes(self.repo / ".ck" / "worktrees" / d) for d in task_dirs if "-task-" in d},
                "worktrees": sorted(l for l in git(self.repo, "worktree", "list", "--porcelain").splitlines()
                                    if l.startswith("worktree "))}


@pytest.fixture
def integration_scene(tmp_path: Path) -> Scene:
    return Scene(tmp_path, "integration")


@pytest.fixture
def own_scene(tmp_path: Path) -> Scene:
    return Scene(tmp_path, "own")


def stopped_integration(scene: Scene) -> dict:
    scene.open_merge()
    scene.dirty()
    return {"head": git(scene.target, "rev-parse", "HEAD").strip(), "files": tree_bytes(scene.target),
            "kept": scene.kept()}


# --------------------------------------------------------------------------- (a) the integration worktree


def test_a_integration_worktree_ends_clean_and_the_patch_gives_back_the_bytes(integration_scene, tmp_path):
    scene = integration_scene
    before = stopped_integration(scene)
    assert porcelain(scene.target) != ""

    done = scene.finish()
    assert done.returncode == 0, done.stdout + done.stderr

    assert not merge_open(scene.target)
    assert porcelain(scene.target) == ""
    assert git(scene.target, "rev-parse", "HEAD").strip() == before["head"]
    assert git(scene.target, "rev-parse", "--abbrev-ref", "HEAD").strip() == "integrate/" + SPEC

    patches = scene.patches()
    assert len(patches) == 1, "expected one patch beside the run files, found %r" % [p.name for p in scene.runs.iterdir()]
    fresh = tmp_path / "fresh-checkout"
    git(scene.repo, "worktree", "add", "-q", "--detach", str(fresh), before["head"])
    git(fresh, "apply", "--binary", str(patches[0]))
    assert tree_bytes(fresh) == before["files"]


def test_a_task_commits_branches_and_worktrees_are_kept(integration_scene):
    scene = integration_scene
    before = stopped_integration(scene)
    assert scene.finish().returncode == 0
    assert scene.kept() == before["kept"]


# --------------------------------------------------------------------------- (b) the user's own checkout


def own_checkout_dirty(scene: Scene) -> None:
    (scene.target / "tracked.txt").write_text("my edit, not committed\n")
    (scene.target / "blob.bin").write_bytes(BIN_EDIT)
    (scene.target / UNICODE_NAME).write_text("mine \u00e9\n")
    (scene.target / "new.bin").write_bytes(BIN_NEW)


def test_b_own_checkout_keeps_uncommitted_and_untracked_files_byte_identical(own_scene):
    scene = own_scene
    own_checkout_dirty(scene)
    mine = tree_bytes(scene.target)  # before the merge brings in task-demo-1.txt, shared.txt and one.txt
    scene.open_merge()  # git can abort it without touching my files
    head = git(scene.target, "rev-parse", "HEAD").strip()
    kept = scene.kept()

    done = scene.finish()
    assert done.returncode == 0, done.stdout + done.stderr

    assert not merge_open(scene.target)
    assert git(scene.target, "rev-parse", "HEAD").strip() == head
    after = tree_bytes(scene.target)
    assert {k: v for k, v in after.items() if k in mine} == mine
    assert "one.txt" not in after
    assert "task-%s-1.txt" % SPEC not in after
    assert (scene.target / "shared.txt").read_text() == "shared base\n"
    names = [e[3:] for e in porcelain(scene.target).split("\0") if e]
    assert sorted(names) == sorted(["tracked.txt", "blob.bin", UNICODE_NAME, "new.bin"])
    assert str(scene.target) in done.stdout + done.stderr + json.dumps(scene.result().get("notes"))
    assert scene.kept() == kept


def test_b_own_checkout_with_a_merge_that_cannot_end_safely_stays_open_and_exits_1(own_scene):
    scene = own_scene
    own_checkout_dirty(scene)
    scene.open_merge()
    # My unstaged edit on top of a file the merge changed: `git merge --abort` would refuse to keep it.
    (scene.target / "shared.txt").write_text("shared by task 1\nand my own line, never staged\n")
    head = git(scene.target, "rev-parse", "HEAD").strip()
    files = tree_bytes(scene.target)
    status = porcelain(scene.target)
    kept = scene.kept()

    done = scene.finish()
    assert done.returncode == 1, done.stdout + done.stderr

    assert merge_open(scene.target)
    assert git(scene.target, "rev-parse", "HEAD").strip() == head
    assert tree_bytes(scene.target) == files
    assert porcelain(scene.target) == status
    assert str(scene.target) in done.stdout + done.stderr + json.dumps(scene.result().get("notes"))
    assert scene.kept() == kept


def test_b_own_checkout_is_never_given_a_patch_or_restored(own_scene):
    scene = own_scene
    own_checkout_dirty(scene)
    scene.open_merge()
    (scene.target / "shared.txt").write_text("shared by task 1\nand my own line, never staged\n")
    files = tree_bytes(scene.target)

    done = scene.finish()

    assert done.returncode == 1, done.stdout + done.stderr
    assert tree_bytes(scene.target) == files
    assert scene.patches() == []


# --------------------------------------------------------------------------- (c) the patch cannot be written


def test_c_when_the_patch_cannot_be_written_nothing_is_aborted_or_restored(integration_scene):
    scene = integration_scene
    before = stopped_integration(scene)
    status = porcelain(scene.target)
    if os.geteuid() == 0:
        pytest.skip("root ignores directory permissions")
    scene.runs.chmod(0o555)  # the run files directory takes no new file
    try:
        with pytest.raises(OSError):
            (scene.runs / "probe").write_text("x")
        done = scene.finish()
    finally:
        scene.runs.chmod(0o755)

    assert done.returncode == 1, done.stdout + done.stderr
    assert merge_open(scene.target)
    assert porcelain(scene.target) == status
    assert tree_bytes(scene.target) == before["files"]
    assert git(scene.target, "rev-parse", "HEAD").strip() == before["head"]
    assert str(scene.target) in done.stdout + done.stderr
    assert scene.patches() == []
    assert scene.kept() == before["kept"]


# --------------------------------------------------------------------------- (d) a second run


def snapshot_for_repeat(scene: Scene) -> dict:
    return {"refs": refs(scene.repo), "locks": locks(scene.repo), "target": tree_bytes(scene.target),
            "status": porcelain(scene.target), "merge": merge_open(scene.target),
            "head": git(scene.target, "rev-parse", "HEAD").strip(), "kept": scene.kept(),
            "patches": {p.name: p.read_bytes() for p in scene.patches()}, "result": scene.result()}


def test_d_a_second_run_changes_nothing(integration_scene):
    scene = integration_scene
    stopped_integration(scene)
    assert scene.finish().returncode == 0
    first = snapshot_for_repeat(scene)
    assert len(first["patches"]) == 1

    again = scene.finish()

    assert again.returncode == 0, again.stdout + again.stderr
    assert snapshot_for_repeat(scene) == first


def test_d_a_second_run_in_my_own_checkout_changes_nothing(own_scene):
    scene = own_scene
    own_checkout_dirty(scene)
    scene.open_merge()
    assert scene.finish().returncode == 0
    first = snapshot_for_repeat(scene)

    again = scene.finish()

    assert again.returncode == 0, again.stdout + again.stderr
    assert snapshot_for_repeat(scene) == first


# --------------------------------------------------------------------------- (e) claims


def test_e_claims_of_another_spec_and_another_run_remain(integration_scene):
    scene = integration_scene
    stopped_integration(scene)
    before = locks(scene.repo)
    mine, other_run, other_spec = (scene.task_dir(SPEC, "1").name, scene.task_dir(SPEC, "2").name,
                                   scene.task_dir("other", "1").name)
    assert RUN in before[mine] and OTHER_RUN in before[other_run] and RUN in before[other_spec]

    assert scene.finish().returncode == 0

    after = locks(scene.repo)
    assert after[mine] is None, "this spec's claim of this run is released"
    assert after[other_run] == before[other_run]
    assert after[other_spec] == before[other_spec]
