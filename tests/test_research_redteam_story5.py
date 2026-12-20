"""Red-team for Story 5's no-test-run rule (research-track 5.12, TC-45), through the real `ck gate --research`.

5.12: `ck gate --research` SHALL NOT run any test command, read `tasks.md`, or read Verify lines.

Every case builds a temp git repo with `research_helpers`, plants sentinel commands (a `specs/ck.json` verify/pre/post
hook, a `tasks.md` Verify line, Verify and Track lines inside research-tasks.md, shell-looking finding text) and runs the
real subprocess. A sentinel file on disk afterwards means a command ran. A `tasks.md` that cannot be read (directory,
chmod 000, symlink to a device, binary, unknown Track) must cause no error either, which proves it is never opened.
Nothing is mocked and no project module is imported.
"""

import json
import os
import stat
from pathlib import Path

import pytest

import research_helpers as rh
from research_helpers import Claim, RTask, Source, Verdict


def _sentinels(project, tmp_path):
    """ck.json hooks and a tasks.md Verify line that each write a sentinel; returns the sentinel paths."""
    s = rh.sentinel_ck_json(tmp_path / "sentinels")
    extra = {n: tmp_path / "sentinels" / f"{n}-ran" for n in ("pre", "post", "gate", "test")}
    ck_json = {**s.ck_json, "pre": [f"touch {extra['pre']}"], "post": [f"touch {extra['post']}"],
               "gate": [f"touch {extra['gate']}"], "test": [f"touch {extra['test']}"]}
    (project.root / "specs" / "ck.json").write_text(json.dumps(ck_json))
    (project.spec_dir / "tasks.md").write_text(s.tasks_md)
    return [s.verify_sentinel, s.task_sentinel, *extra.values()]


def _gate(project, *args, tasks=("R1",)):
    out = project.ck("gate", "--research", project.spec, *tasks, *args, "--json")
    assert "No such option" not in out.output, f"--research is unknown: {out.output}"
    return out


def _no_sentinel(paths):
    assert [p for p in paths if p.exists()] == []


def _checked(out, codes=(0, 1)):
    assert out.exit_code in codes, out.output
    assert rh._json_or_none(out.stdout) is not None or out.exit_code == 2, out.output


def _project(tmp_path, **kw):
    project = rh.research_project(tmp_path, **kw)
    return project, _sentinels(project, tmp_path)


def test_tc45_redteam_baseline_passing_and_failing_findings(tmp_path):
    project, paths = _project(tmp_path, tasks=[RTask("R1"), RTask("R2")])
    rh.answer(project, "R1")
    ok = _gate(project, tasks=("R1",))
    bad = _gate(project, tasks=("R2",))
    assert ok.exit_code == 0, ok.output
    assert bad.exit_code == 1, bad.output
    _no_sentinel(paths)


def test_tc45_redteam_unknown_track_in_tasks_md_gives_no_error(tmp_path):
    project, paths = _project(tmp_path)
    (project.spec_dir / "tasks.md").write_text(
        "# Tasks\n\n### Task 1: x\n**Status:** Not Started\n**Track:** nonsense\n**Verify:** `touch %s`\n" % paths[1])
    rh.answer(project, "R1")
    out = _gate(project)
    assert out.exit_code == 0, out.output
    assert "track" not in out.output.lower()
    _no_sentinel(paths)


def test_tc45_redteam_research_tasks_with_verify_track_and_fence(tmp_path):
    project, paths = _project(tmp_path)
    s = tmp_path / "sentinels" / "fence-ran"
    s2 = tmp_path / "sentinels" / "verify-line-ran"
    text = project.tasks_path.read_text()
    text = text.replace("**Scope:**", f"**Verify:** `touch {s2}`\n**Track:** impl\n**Scope:**")
    text += f"\n```bash\nuv run pytest -q && touch {s}\n```\n\n~~~\n**Verify:** `touch {s}`\n~~~\n"
    project.tasks_path.write_text(text)
    rh.answer(project, "R1")
    out = _gate(project)
    _checked(out)
    assert "unknown track" not in out.output.lower()
    _no_sentinel(paths + [s, s2])


@pytest.mark.parametrize("claim_text", [
    "$(touch {s})", "`touch {s}`", "**Verify:** `touch {s}`", "x; touch {s}", "uv run pytest -q tests/ && touch {s}",
    "\n**Verify:** `touch {s}`\n**Track:** test",
])
def test_tc45_redteam_finding_text_that_is_a_command(tmp_path, claim_text):
    project, paths = _project(tmp_path)
    s = tmp_path / "sentinels" / "claim-ran"
    text = claim_text.format(s=s)
    url = "https://example.test/r1/s1"
    claims = [Claim("C1", text, ("S1",))]
    sources = [Source("S1", url, text)]
    rh.begin_run(project)
    for role, agent in (("researcher", "researcher-R1"),):
        rh.hook(project, "PreToolUse", "WebFetch", url, task="R1", role=role, agent_id=agent)
    rh.write_finding(project, "R1", claims=claims, sources=sources, verdicts=[Verdict("C1", "S1", url)], text=text)
    out = _gate(project)
    _checked(out)
    _no_sentinel(paths + [s])


def test_tc45_redteam_tasks_md_is_a_directory(tmp_path):
    project, paths = _project(tmp_path)
    (project.spec_dir / "tasks.md").unlink()
    (project.spec_dir / "tasks.md").mkdir()
    rh.answer(project, "R1")
    out = _gate(project)
    assert out.exit_code == 0, out.output
    _no_sentinel(paths)


def test_tc45_redteam_tasks_md_unreadable(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("chmod 000 does not stop root")
    project, paths = _project(tmp_path)
    tasks_md = project.spec_dir / "tasks.md"
    tasks_md.chmod(0)
    try:
        rh.answer(project, "R1")
        out = _gate(project)
        assert out.exit_code == 0, out.output
        assert "tasks.md" not in out.output
        _no_sentinel(paths)
    finally:
        tasks_md.chmod(stat.S_IRUSR | stat.S_IWUSR)


def test_tc45_redteam_tasks_md_symlink_to_device(tmp_path):
    project, paths = _project(tmp_path)
    tasks_md = project.spec_dir / "tasks.md"
    tasks_md.unlink()
    tasks_md.symlink_to("/dev/zero")
    rh.answer(project, "R1")
    out = project.ck("gate", "--research", project.spec, "R1", "--json")
    assert "No such option" not in out.output
    assert out.exit_code == 0, out.output
    _no_sentinel(paths)


def test_tc45_redteam_tasks_md_binary_and_dangling_symlink(tmp_path):
    project, paths = _project(tmp_path)
    tasks_md = project.spec_dir / "tasks.md"
    tasks_md.write_bytes(b"\xff\xfe\x00\x00" + os.urandom(256) + b"**Verify:** `touch x`\n")
    rh.answer(project, "R1")
    out = _gate(project)
    assert out.exit_code == 0, out.output
    tasks_md.unlink()
    tasks_md.symlink_to(tmp_path / "does-not-exist")
    out = _gate(project)
    assert out.exit_code == 0, out.output
    _no_sentinel(paths)


def test_tc45_redteam_no_tasks_md_at_all(tmp_path):
    project, paths = _project(tmp_path)
    (project.spec_dir / "tasks.md").unlink()
    rh.answer(project, "R1")
    out = _gate(project)
    assert out.exit_code == 0, out.output
    _no_sentinel(paths)


def test_tc45_redteam_ck_json_hooks_do_not_run_and_bad_ck_json_is_not_read(tmp_path):
    project, paths = _project(tmp_path)
    rh.answer(project, "R1")
    (project.root / "specs" / "ck.json").write_text("{ not json")
    out = _gate(project)
    assert out.exit_code == 0, out.output
    (project.root / "specs" / "ck.json").write_bytes(b"\xff\x00")
    out = _gate(project)
    assert out.exit_code == 0, out.output
    _no_sentinel(paths)


def _resolved_r1(out):
    """5.12: id 1 resolves to R1 (never tasks.md task 1): the run is a normal gate run that names R1."""
    assert out.exit_code in (0, 1), out.output
    assert "R1" in out.output, out.output
    assert "Traceback" not in out.output, out.output


def test_tc45_redteam_task_id_one_collides_with_tasks_md_task(tmp_path):
    project, paths = _project(tmp_path)
    rh.answer(project, "R1")
    out = _gate(project, tasks=("1",))
    _resolved_r1(out)
    _no_sentinel(paths)
    out = project.ck("gate", "--research", project.spec, "--task", "1", "--json")
    assert "No such option" not in out.output
    _resolved_r1(out)
    _no_sentinel(paths)


def test_tc45_redteam_task_flags_r1_and_1(tmp_path):
    project, paths = _project(tmp_path)
    rh.answer(project, "R1")
    out = project.ck("gate", "--research", project.spec, "--task", "R1", "--task", "1", "--json")
    assert "No such option" not in out.output
    _resolved_r1(out)
    out = project.ck("gate", "--research", project.spec, "--task", "1", "--task", "R1", "--json")
    _resolved_r1(out)
    _no_sentinel(paths)


def test_tc45_redteam_task_id_collisions_in_research_tasks(tmp_path):
    """Near-miss ids are never looked up in tasks.md; the spec leaves their leniency open."""
    project, paths = _project(tmp_path)
    rh.answer(project, "R1")
    for bad in ("r1", "R01", "01", "R1 ", "1.0", "R1;touch x", "Task 1", "-1", "R7"):
        out = project.ck("gate", "--research", project.spec, "--task", bad, "--json")
        assert "No such option: --research" not in out.output
        assert out.exit_code in (0, 1, 2), (bad, out.output)
        assert "Traceback" not in out.output, (bad, out.output)
        if bad in ("R1;touch x", "Task 1", "R7"):
            assert out.exit_code == 2, (bad, out.output)
    _no_sentinel(paths)


@pytest.mark.parametrize("flags", [("--attribute",), ("--attribute", "--full"), ("--no-reuse",), ("--install",)])
def test_tc45_redteam_code_gate_options_with_research(tmp_path, flags):
    project, paths = _project(tmp_path)
    rh.answer(project, "R1")
    out = project.ck("gate", "--research", project.spec, "R1", *flags, "--json")
    assert "No such option: --research" not in out.output, out.output
    assert out.exit_code in (0, 1, 2), out.output
    _no_sentinel(paths)
    claims_dir = project.root / ".ck"
    assert not (claims_dir / "attributions").exists()


def test_tc45_redteam_synthesis_flag_does_not_read_tasks_md(tmp_path):
    project, paths = _project(tmp_path)
    rh.answer(project, "R1")
    (project.spec_dir / "tasks.md").unlink()
    (project.spec_dir / "tasks.md").mkdir()
    out = project.ck("gate", "--research", project.spec, "--synthesis", "--json")
    assert "No such option" not in out.output
    assert out.exit_code in (0, 1), out.output
    _no_sentinel(paths)


def test_tc45_redteam_gate_output_fed_back_as_findings_stays_inert(tmp_path):
    """The gate's own JSON, used as the finding text, is not executed either."""
    project, paths = _project(tmp_path)
    rh.answer(project, "R1")
    first = _gate(project)
    (project.research_dir / "R1.md").write_text(first.stdout + "\n" + (project.research_dir / "R1.md").read_text())
    out = _gate(project)
    _checked(out)
    _no_sentinel(paths)


def test_tc45_redteam_tree_unchanged_by_gate(tmp_path):
    project, paths = _project(tmp_path)
    rh.answer(project, "R1")
    before = rh.snapshot_tree(project.root / "specs")
    _gate(project)
    assert rh.snapshot_tree(project.root / "specs") == before
    _no_sentinel(paths)
