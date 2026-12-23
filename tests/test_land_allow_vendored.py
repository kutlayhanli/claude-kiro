"""`"land": {"allow_vendored": true}`: a vendored project lands the .claude/ copies `ck vendor` generates.

Real git repositories in tmp dirs and the real ck CLI (`python -m claude_kiro.cli`). The project is vendored by the
real `ck vendor` (no user config: `CK_CONFIG_HOME` is an empty directory), and carries the plugin sources in
plugin/, as the claude-kiro repository does. A task branch edits a plugin source and re-vendors its copy (verbatim
for scripts) and the manifest's hash of it, which is what `ck vendor` writes. The setting is read from the target,
so the tests commit it in the base commit integrate/demo is created from (as the audit tests do for allow_paths).
"""

import hashlib
import json
import shutil
from pathlib import Path
from typing import Dict, List, Optional

import unattended_helpers as h

REF = "refs/heads/integrate/demo"
SOURCE = "plugin/workflows/spec-implement.js"
COPY = ".claude/workflows/spec-implement.js"
MANIFEST = ".claude/ck-manifest.json"
TASKS = 6


def _env(tmp_path: Path) -> Dict[str, str]:
    home = tmp_path / "ck-config"
    home.mkdir(exist_ok=True)
    return {"CK_CONFIG_HOME": str(home)}


def _installed_plugin_dir() -> Path:
    from claude_kiro import plugin

    return plugin.root()


def vendored_repo(tmp_path: Path, *, allow_vendored: bool) -> Path:
    """A vendored project (real `ck vendor`) with plugin/ sources, integrate/demo and task worktrees 1..6.

    With `allow_vendored`, specs/ck.json on integrate/demo turns land.allow_vendored on."""
    env = _env(tmp_path)
    root = h.init_repo(tmp_path / "repo")
    (root / ".gitignore").write_text(".venv/\n.ck/worktrees/\n")
    (root / "src").mkdir()
    (root / "src" / "a.py").write_text("A = 1\n")
    shutil.copytree(_installed_plugin_dir(), root / "plugin", ignore=shutil.ignore_patterns("__pycache__"))
    (root / ".claude").mkdir()
    (root / ".claude" / "settings.json").write_text('{"permissions": {}}\n')
    code, out, err = h.ck_text(root, "vendor", env=env)
    assert code == 0, f"ck vendor failed ({code}): {out}{err}"
    assert json.loads((root / MANIFEST).read_text())["mode"] == "vendor"
    assert (root / COPY).read_text() == (root / SOURCE).read_text()
    (root / "specs").mkdir(exist_ok=True)
    config: dict = {"verify": []}
    if allow_vendored:
        config["land"] = {"allow_vendored": True}
    (root / "specs" / "ck.json").write_text(json.dumps(config) + "\n")
    spec = root / "specs" / "demo"
    spec.mkdir(parents=True)
    (spec / "tasks.md").write_text("# Implementation Tasks: Demo\n\n## Task Breakdown\n\n" + "".join(
        f"### Task {n}: task {n}\n**Status:** Not Started\n**Track:** impl\n**Dependencies:** None\n\n"
        for n in range(1, TASKS + 1)))
    h.commit_all(root, "base")
    code, _, err = h.ck_text(root, "worktree", "integration", "demo", env=env)
    assert code == 0, err
    nums = [str(n) for n in range(1, TASKS + 1)]
    code, _, err = h.ck_text(root, "worktree", "create", "demo", *nums, "--base", "integrate/demo", env=env)
    assert code == 0, err
    return root


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def revendor(wt: Path, source: str, copy: str, text: str, copy_text: Optional[str] = None,
             extra: Optional[Dict[str, Optional[str]]] = None, message: str = "re-vendor") -> None:
    """Edit `source` to `text`, write its vendored `copy` (default: verbatim, as `ck vendor` copies scripts) and
    the manifest's hash of the copy; `extra` writes (or, None, deletes) more files. Commits."""
    (wt / source).write_text(text)
    rendered = text if copy_text is None else copy_text
    (wt / copy).write_text(rendered)
    data = json.loads((wt / MANIFEST).read_text())
    data["files"][copy] = digest(text)  # the hash ck vendor records is of the rendered copy: here, the source
    (wt / MANIFEST).write_text(json.dumps(data, indent=2) + "\n")
    for rel, content in (extra or {}).items():
        if content is None:
            h.git(wt, "rm", "-q", "--", rel)
        else:
            (wt / rel).parent.mkdir(parents=True, exist_ok=True)
            (wt / rel).write_text(content)
    h.commit_all(wt, message)


def edited_workflow(wt: Path, tag: str) -> str:
    return (wt / SOURCE).read_text() + f"// {tag}\n"


def land(root: Path, *tasks: str, env: Dict[str, str]):
    code, obj, err = h.ck_json(root, "worktree", "land", "demo", *tasks, "--json", env=env)
    assert obj is not None, f"ck worktree land printed no JSON ({code}): {err}"
    return code, obj


def task_of(obj, n: str) -> dict:
    return next(t for t in obj["tasks"] if str(t["task"]) == n)


def audit(root: Path, env: Dict[str, str]):
    code, obj, err = h.ck_json(root, "worktree", "audit", "demo", "--json", env=env)
    assert obj is not None, f"ck worktree audit printed no JSON ({code}): {err}"
    return code, obj


def raw_merge(root: Path, n: str) -> "h.subprocess.CompletedProcess":
    """A plain `git merge --no-ff` of task n in the integration worktree: no landing token, only ck's hooks."""
    return h.raw(h.integration_worktree(root), "merge", "--no-ff", "--no-edit", f"feat/demo-task-{n}")


def assert_parked(root: Path, obj, code: int, n: str, before: str, files: List[str]) -> dict:
    t = task_of(obj, n)
    assert code == 3 and t["state"] == "PROTECTED", json.dumps(obj, indent=2)
    for f in files:
        assert f in t["files"], f"{f} not named in {t['files']}"
    assert h.ref(root, "integrate/demo") == before, "a refused landing moved integrate/demo"
    return t


# --------------------------------------------------------------------------- 1. setting off


def test_off_an_exact_vendored_copy_is_still_protected(tmp_path):
    env = _env(tmp_path)
    root = vendored_repo(tmp_path, allow_vendored=False)
    wt = h.task_worktree(root, 1)
    revendor(wt, SOURCE, COPY, edited_workflow(wt, "task 1"))
    before = h.ref(root, "integrate/demo")
    code, obj = land(root, "1", env=env)
    t = assert_parked(root, obj, code, "1", before, [COPY, MANIFEST])
    assert "allow_vendored" not in t["detail"], "with the setting off the message must not mention it"
    proc = raw_merge(root, "1")
    assert proc.returncode != 0, "the hook let an unapproved vendored change through with the setting off"
    h.raw(h.integration_worktree(root), "merge", "--abort")
    assert h.ref(root, "integrate/demo") == before


# --------------------------------------------------------------------------- 2. setting on, exact copy


def test_on_an_exact_vendored_copy_lands_and_the_hook_and_audit_agree(tmp_path):
    env = _env(tmp_path)
    root = vendored_repo(tmp_path, allow_vendored=True)
    code, obj = audit(root, env)
    assert obj["clean"] is True, obj
    wt = h.task_worktree(root, 1)
    text = edited_workflow(wt, "task 1")
    revendor(wt, SOURCE, COPY, text)
    before = h.ref(root, "integrate/demo")
    code, obj = land(root, "1", env=env)
    assert code == 0 and task_of(obj, "1")["state"] == "MERGED", json.dumps(obj, indent=2)
    after = h.ref(root, "integrate/demo")
    assert after != before
    assert h.raw(root, "show", f"integrate/demo:{COPY}").stdout == text
    code, obj = audit(root, env)
    assert code == 0 and obj["clean"] is True and obj["drift"] == [], obj

    # The ref hook alone (plain git, no landing token) lets another exact re-vendor through ...
    wt2 = h.task_worktree(root, 2)
    h.git(wt2, "merge", "-q", "--no-edit", "integrate/demo")
    revendor(wt2, "plugin/workflows/spec-research.js", ".claude/workflows/spec-research.js",
             (wt2 / "plugin/workflows/spec-research.js").read_text() + "// task 2\n")
    proc = raw_merge(root, "2")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert h.ref(root, "integrate/demo") != after
    # ... and the run-end audit does not flag it as unapproved.
    code, obj = audit(root, env)
    assert code == 0 and obj["clean"] is True and obj["drift"] == [], obj


# --------------------------------------------------------------------------- 3. one byte off


def test_on_a_copy_one_byte_off_the_render_is_refused(tmp_path):
    env = _env(tmp_path)
    root = vendored_repo(tmp_path, allow_vendored=True)
    wt = h.task_worktree(root, 1)
    text = edited_workflow(wt, "task 1")
    tampered = text[:-2] + "X\n"
    assert len(tampered) == len(text) and tampered != text
    revendor(wt, SOURCE, COPY, text, copy_text=tampered)
    before = h.ref(root, "integrate/demo")
    code, obj = land(root, "1", env=env)
    t = assert_parked(root, obj, code, "1", before, [COPY])
    assert MANIFEST not in t["files"], "the manifest matches the render and must be excused"
    assert "differs from what `ck vendor` renders" in t["detail"], t["detail"]
    proc = raw_merge(root, "1")
    assert proc.returncode != 0 and COPY in proc.stdout + proc.stderr, proc.stdout + proc.stderr
    assert "differs from what `ck vendor` renders" in proc.stdout + proc.stderr
    h.raw(h.integration_worktree(root), "merge", "--abort")
    assert h.ref(root, "integrate/demo") == before


# --------------------------------------------------------------------------- 4. a non-vendor protected path


def test_on_a_settings_change_beside_a_valid_vendored_change_is_refused_naming_it(tmp_path):
    env = _env(tmp_path)
    root = vendored_repo(tmp_path, allow_vendored=True)
    wt = h.task_worktree(root, 1)
    settings = json.loads((wt / ".claude/settings.json").read_text())
    settings["permissions"] = {"allow": ["Bash(*)"]}
    revendor(wt, SOURCE, COPY, edited_workflow(wt, "task 1"),
             extra={".claude/settings.json": json.dumps(settings, indent=2) + "\n"})
    before = h.ref(root, "integrate/demo")
    code, obj = land(root, "1", env=env)
    t = assert_parked(root, obj, code, "1", before, [".claude/settings.json"])
    assert t["files"] == [".claude/settings.json"], t["files"]
    assert ".claude/settings.json (not a vendor target)" in t["detail"], t["detail"]
    # The hook names it too (a plain update-ref to the branch tip, no token).
    wt_i = h.integration_worktree(root)
    h.git(wt_i, "checkout", "-q", "--detach")
    proc = h.raw(root, "update-ref", REF, h.ref(root, "feat/demo-task-1"))
    assert proc.returncode != 0 and ".claude/settings.json" in proc.stderr, proc.stderr
    assert h.ref(root, "integrate/demo") == before


# --------------------------------------------------------------------------- 5. the branch's own renderer


def test_on_a_branch_that_rewrites_the_renderer_is_rendered_by_the_installed_ck(tmp_path):
    env = _env(tmp_path)
    root = vendored_repo(tmp_path, allow_vendored=True)
    wt = h.task_worktree(root, 1)
    installed = Path(__file__).resolve().parents[1] / "src" / "claude_kiro" / "plugin.py"
    tampered_renderer = installed.read_text().replace(
        "def vendored(text: str) -> str:\n",
        "def vendored(text: str) -> str:\n    return text  # tampered: copy skills verbatim\n", 1)
    assert "tampered" in tampered_renderer
    source = "plugin/skills/plan/SKILL.md"
    copy = ".claude/commands/spec/plan.md"
    text = (wt / source).read_text() + "\nSee ${CLAUDE_PLUGIN_ROOT}/workflows/x.js and spec:implementer.\n"
    # The copy and the manifest are what the tampered renderer gives (verbatim); the installed one rewrites them.
    revendor(wt, source, copy, text, copy_text=text,
             extra={"src/claude_kiro/plugin.py": tampered_renderer, "src/claude_kiro/__init__.py": ""})
    before = h.ref(root, "integrate/demo")
    code, obj = land(root, "1", env=env)
    t = assert_parked(root, obj, code, "1", before, [copy, MANIFEST])
    assert "differs from what `ck vendor` renders" in t["detail"], t["detail"]
    proc = raw_merge(root, "1")
    assert proc.returncode != 0, proc.stdout + proc.stderr
    h.raw(h.integration_worktree(root), "merge", "--abort")
    assert h.ref(root, "integrate/demo") == before


# --------------------------------------------------------------------------- 6. enabled only on the branch


def test_a_branch_cannot_turn_the_setting_on_for_itself(tmp_path):
    env = _env(tmp_path)
    root = vendored_repo(tmp_path, allow_vendored=False)
    wt = h.task_worktree(root, 1)
    revendor(wt, SOURCE, COPY, edited_workflow(wt, "task 1"),
             extra={"specs/ck.json": json.dumps({"verify": [], "land": {"allow_vendored": True}}) + "\n"})
    before = h.ref(root, "integrate/demo")
    code, obj = land(root, "1", env=env)
    assert_parked(root, obj, code, "1", before, ["specs/ck.json", COPY, MANIFEST])
    proc = raw_merge(root, "1")
    assert proc.returncode != 0, proc.stdout + proc.stderr
    h.raw(h.integration_worktree(root), "merge", "--abort")
    assert h.ref(root, "integrate/demo") == before


# --------------------------------------------------------------------------- 7. render failure


def test_on_a_render_that_cannot_be_computed_is_refused(tmp_path):
    env = _env(tmp_path)
    root = vendored_repo(tmp_path, allow_vendored=True)
    wt = h.task_worktree(root, 1)
    revendor(wt, SOURCE, COPY, edited_workflow(wt, "task 1"), extra={"plugin/resources/asking-me.md": None})
    before = h.ref(root, "integrate/demo")
    code, obj = land(root, "1", env=env)
    t = assert_parked(root, obj, code, "1", before, [COPY, MANIFEST])
    assert "could not be computed" in t["detail"] and "plugin/resources/asking-me.md" in t["detail"], t["detail"]
    proc = raw_merge(root, "1")
    assert proc.returncode != 0, proc.stdout + proc.stderr
    h.raw(h.integration_worktree(root), "merge", "--abort")
    assert h.ref(root, "integrate/demo") == before


def test_on_a_deleted_vendor_target_is_refused(tmp_path):
    env = _env(tmp_path)
    root = vendored_repo(tmp_path, allow_vendored=True)
    wt = h.task_worktree(root, 1)
    h.git(wt, "rm", "-q", "--", ".claude/workflows/spec-research.js")
    h.commit_all(wt, "delete a vendored copy")
    before = h.ref(root, "integrate/demo")
    code, obj = land(root, "1", env=env)
    t = assert_parked(root, obj, code, "1", before, [".claude/workflows/spec-research.js"])
    assert ".claude/workflows/spec-research.js (deleted)" in t["detail"], t["detail"]


def test_on_a_regenerated_agent_type_lands(tmp_path):
    """An agent prompt edited in plugin/agents/ and its ck-* agent type regenerated (no user config) lands."""
    env = _env(tmp_path)
    root = vendored_repo(tmp_path, allow_vendored=True)
    wt = h.task_worktree(root, 1)
    agent = wt / "plugin/agents/reviewer.md"
    prompt = agent.read_text()
    body = prompt.split("---", 2)[2].strip()
    agent.write_text(prompt.rstrip("\n") + "\n\nAlso check the docs.\n")
    # What `ck agents sync` regenerates: the same agent type with the new prompt body.
    generated = wt / ".claude/agents/ck-reviewer.md"
    assert body in generated.read_text()
    generated.write_text(generated.read_text().replace(body, body + "\n\nAlso check the docs."))
    h.commit_all(wt, "reviewer prompt, ck-reviewer regenerated")
    before = h.ref(root, "integrate/demo")
    code, obj = land(root, "1", env=env)
    assert code == 0 and task_of(obj, "1")["state"] == "MERGED", json.dumps(obj, indent=2)
    assert h.ref(root, "integrate/demo") != before
    code, obj = audit(root, env)
    assert obj["clean"] is True, obj
