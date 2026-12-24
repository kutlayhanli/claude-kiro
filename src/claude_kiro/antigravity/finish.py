"""`ck antigravity finish`: after a workflow that did not complete, leave the target clean and write the report
(design.md, Quota stop; requirements 8.6, 8.8, 12.2 to 12.4).

Never deletes a branch, a task worktree or a commit. A second call changes nothing and writes an equal report."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional

import click

from .. import worktrees as wt

SCHEMA = "ck-antigravity-result/1"


class FinishError(Exception):
    """The target cannot be cleaned; the message says where and what to do."""


def _git(cwd: Path, *args: str, env: Optional[Dict[str, str]] = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, env=env)


def _runs_dir(root: Path) -> Path:
    return root / ".ck" / "antigravity" / "runs"


def _git_path(target: Path, name: str) -> Path:
    raw = _git(target, "rev-parse", "--git-path", name).stdout.decode().strip()
    path = Path(raw)
    return path if path.is_absolute() else target / path


def merge_open(target: Path) -> bool:
    return _git(target, "rev-parse", "-q", "--verify", "MERGE_HEAD").returncode == 0


def status_raw(target: Path) -> bytes:
    return _git(target, "status", "--porcelain=v1", "-z", "--untracked-files=all").stdout


def make_patch(target: Path) -> bytes:
    """A binary patch against HEAD of everything uncommitted: tracked changes, untracked files, an open merge's result.
    Built in a copy of the index, so the checkout's own index is not touched."""
    index = _git_path(target, "index")
    fd, tmp = tempfile.mkstemp(prefix="ck-finish-index-")
    os.close(fd)
    try:
        if index.exists():
            shutil.copyfile(str(index), tmp)
        env = dict(os.environ, GIT_INDEX_FILE=tmp)
        added = _git(target, "add", "-A", "--", ".", env=env)
        if added.returncode != 0:
            raise FinishError("git add failed: %s" % added.stderr.decode("utf-8", "replace").strip())
        diff = _git(target, "diff", "--cached", "--binary", "--full-index", "HEAD", env=env)
        if diff.returncode != 0:
            raise FinishError("git diff failed: %s" % diff.stderr.decode("utf-8", "replace").strip())
        return diff.stdout
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def clean_integration(root: Path, target: Path, into: str, patch: Path) -> None:
    """Save the uncommitted work, then end the merge and restore the checkout."""
    dirty = bool(status_raw(target)) or merge_open(target)
    if not dirty:
        return
    if patch.exists():
        raise FinishError("%s holds uncommitted work and %s already exists: move it away, then run finish again"
                          % (target, patch))
    data = make_patch(target)
    tmp = patch.with_name(patch.name + ".tmp")
    try:
        patch.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(data)
        os.replace(str(tmp), str(patch))
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise FinishError("cannot write %s (%s); %s is left as it is: make the directory writable, then run finish again"
                          % (patch, exc, target))
    head = _git(target, "rev-parse", "HEAD").stdout.decode().strip()
    if merge_open(target):
        _git(target, "merge", "--abort")
    try:
        wt._git_reset(root, target, into, head)
    except (wt.WorktreeError, subprocess.CalledProcessError, OSError) as exc:
        raise FinishError("could not restore %s: %s. Your work is saved in %s" % (target, exc, patch))
    _git(target, "clean", "-fdq")
    if status_raw(target) or merge_open(target):
        raise FinishError("%s is not clean after the restore; your work is saved in %s: check `git status` there"
                          % (target, patch))


def clean_other(target: Path) -> None:
    """Only end an open merge, and only when git can do that without touching uncommitted or untracked files."""
    if not merge_open(target):
        return
    unmerged = _git(target, "diff", "--name-only", "--diff-filter=U").stdout.split()
    staged = set(_git(target, "diff", "--cached", "--name-only", "-z").stdout.decode("utf-8", "replace").split("\0"))
    changed = set(_git(target, "diff", "--name-only", "-z").stdout.decode("utf-8", "replace").split("\0"))
    staged.discard("")
    changed.discard("")
    # An edit on top of a path the merge changed (or left unmerged) would be lost or refused by `git merge --abort`.
    if unmerged or (staged & changed):
        raise FinishError("%s has an open merge with uncommitted edits on files the merge changed: it is left open. "
                          "Run `git merge --abort` there after saving or committing your edits" % target)
    # `git merge --abort` also resets staged paths: abort only when the index is exactly what the merge produced.
    index_tree = _git(target, "write-tree").stdout.decode().strip()
    merge_tree = _git(target, "merge-tree", "--write-tree", "HEAD", "MERGE_HEAD")
    produced = merge_tree.stdout.decode().split("\n", 1)[0].strip() if merge_tree.returncode == 0 else ""
    if not index_tree or index_tree != produced:
        raise FinishError("%s has an open merge and its index holds more than the merge produced (staged edits or a "
                          "resolved conflict): it is left open. Commit or save your work there, then run "
                          "`git merge --abort`" % target)
    done = _git(target, "merge", "--abort")
    if done.returncode != 0 or merge_open(target):
        raise FinishError("git could not abort the merge in %s (%s): it is left open. Run `git merge --abort` there"
                          % (target, done.stderr.decode("utf-8", "replace").strip()))


def release_claims(root: Path, spec: str, runs: List[str]) -> List[str]:
    released: List[str] = []
    prefix = "%s-task-" % spec
    dirs = dict.fromkeys((wt.configured_dir(root), root / wt.LEGACY_WORKTREES_DIR))
    for base in dirs:
        for path in sorted(base.glob(prefix + "*")):
            if not path.is_dir():
                continue
            reason = wt.lock_reason(root, path)
            if reason and wt.claim_info(reason).run in runs:
                wt.git(root, "worktree", "unlock", str(path))
                released.append(path.name[len(prefix):])
    return released


def _tasks(entries) -> List[str]:
    return [e["task"] if isinstance(e, dict) else str(e) for e in entries]


def _spec_of(args: Dict) -> str:
    return args.get("spec") or args.get("feature") or ""


def build_result(root: Path, args: Dict, run: str, reason: str, resets_at: Optional[str], detail: Optional[str],
                 notes: List[str]) -> Dict:
    spec, into = _spec_of(args), args.get("into")
    out = list(notes)
    merged: List[str] = []
    unfinished: List[str] = []
    workflow = args.get("workflow", "spec-implement")
    if workflow == "spec-implement" and spec:
        try:
            report = wt.report(root, spec, into=into or "main")
            merged = _tasks(report.get("merged", [])) + _tasks(report.get("done", []))
            for key in ("failed", "blocked", "unstarted", "needsInput"):
                unfinished.extend(_tasks(report.get(key, [])))
        except wt.WorktreeError as exc:
            out.append("cannot report tasks: %s" % exc)
    if detail:
        out.append(detail)
    command = "ck run %s --harness antigravity" % spec
    if workflow in ("spec-create", "spec-review", "create", "review"):
        command += " --command %s" % workflow.replace("spec-", "")
    return {"schema": SCHEMA, "run": run, "workflow": workflow, "spec": spec,
            "status": "quota" if reason == "quota" else "failed", "reason": reason,
            "resetsAt": resets_at if reason == "quota" else None, "result": None, "merged": merged,
            "unfinished": unfinished, "resume": command, "notes": out}


def write_result(path: Path, result: Dict) -> bool:
    try:
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
        os.replace(str(tmp), str(path))
        return True
    except OSError:
        return False


def finish(root: Path, run: str, reason: str, resets_at: Optional[str], detail: Optional[str]) -> "tuple[Dict, int]":
    runs = _runs_dir(root)
    try:
        args = json.loads((runs / (run + ".args.json")).read_text())
        spec = _spec_of(args)
        if not spec:
            raise KeyError("spec")
        into = args.get("into")
        workflow = args.get("workflow", "spec-implement")
        target_dir = args.get("targetDir")
    except (OSError, ValueError, KeyError, AttributeError) as exc:
        raise click.ClickException("cannot read the arguments of run %s in %s: %s" % (run, runs, exc))
    # create/review/role-call runs have no integration target: nothing to clean, no claims to release.
    has_target = bool(into or target_dir) and workflow == "spec-implement"
    into = into or "main"
    target = Path(target_dir or root)
    patch = runs / (run + ".patch")
    result_path = Path(args.get("resultFile") or (runs / (run + ".result.json")))
    notes: List[str] = []
    problem: Optional[str] = None
    if has_target:
        try:
            if wt._is_managed_checkout(root, target, into):
                clean_integration(root, target, into, patch)
                notes.append("target %s is clean" % target)
                if patch.exists():
                    notes.append("uncommitted work of %s is saved in %s: apply it with `git apply --binary`"
                                 % (target, patch))
            else:
                clean_other(target)
                notes.append("target %s: no open merge" % target)
        except FinishError as exc:
            problem = str(exc)
            notes.append(problem)
        try:
            keys = [k for k in dict.fromkeys([run, args.get("progressRun") or run])]
            release_claims(root, spec, keys)
        except (wt.WorktreeError, OSError) as exc:
            problem = problem or "could not release claims: %s" % exc
            notes.append("could not release claims: %s" % exc)
    result = build_result(root, args, run, reason, resets_at, detail, notes)
    if any(n.startswith("cannot report tasks") for n in result["notes"]):
        problem = problem or "cannot report tasks"
    # Keep what the host already wrote (the error and Node's last output of a crash).
    try:
        old = json.loads(result_path.read_text())
        if isinstance(old, dict):
            if old.get("result") is not None:
                result["result"] = old["result"]
            extra = [n for n in old.get("notes", []) if isinstance(n, str) and n not in result["notes"]]
            result["notes"] = extra + result["notes"]
    except (OSError, ValueError):
        pass
    if not write_result(result_path, result):
        problem = problem or "cannot write %s" % result_path
        result["notes"].append("cannot write %s: the report was not saved" % result_path)
    return result, (1 if problem else 0)


@click.command("finish")
@click.argument("run")
@click.option("--reason", type=click.Choice(["quota", "crash"]), required=True)
@click.option("--resets-at", default=None, help="When Antigravity says the quota returns (ISO time).")
@click.option("--detail", default=None, help="Text for the report.")
@click.option("--json", "as_json", is_flag=True)
def finish_command(run: str, reason: str, resets_at: Optional[str], detail: Optional[str], as_json: bool) -> None:
    """Leave the target of a stopped RUN clean, release its claims and write its report."""
    root = wt.main_root(Path.cwd())
    result, code = finish(root, run, reason, resets_at, detail)
    if as_json:
        click.echo(json.dumps(result, indent=2))
    else:
        click.echo("run %s: %s" % (run, result["status"]))
        click.echo("merged: %s" % (", ".join(result["merged"]) or "none"))
        click.echo("unfinished: %s" % (", ".join(result["unfinished"]) or "none"))
        if result["resetsAt"]:
            click.echo("resets at: %s" % result["resetsAt"])
        for note in result["notes"]:
            click.echo(note)
        click.echo("resume: %s" % result["resume"])
    if code:
        for note in result["notes"]:
            click.echo(note, err=True)
    sys.exit(code)
