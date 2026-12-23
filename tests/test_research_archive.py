"""Archiving earlier research files on regenerate (research-track Task 74; review decision R3).

TC-127 (real `ck plan --research <spec> --archive --json` on real files), TC-128 (shipped research skill step 2) and
P-28 (`research_tasks.archive_plan`, hand-written oracle). Project modules are imported inside the test body so a
missing module fails one test, not collection.
"""

import json
import re
from pathlib import Path

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import research_helpers as rh
from research_helpers import RTask

REPO = Path(__file__).resolve().parent.parent
RESEARCH_SKILL = REPO / "plugin" / "skills" / "research" / "SKILL.md"

PROPERTIES = {
    "P-28": "test_tc127_p28_archive_plan_moves_exactly_the_research_files_to_a_fresh_name",
}

K1 = "20290101T000000Z-aaaaaa"
K2 = "29990101T000000Z-bbbbbb"


def _snapshot(spec_dir):
    return {str(p.relative_to(spec_dir)): p.read_bytes() for p in sorted(spec_dir.rglob("*")) if p.is_file()}


def _archive(project):
    out = project.ck("plan", "--research", project.spec, "--archive", "--json")
    return out, rh._json_or_none(out.stdout)


def _populate(project, k1=K1, k2=K2):
    rh.write_finding(project, "R1", claims=[rh.Claim("C1", "one", ("S1",))], sources=[rh.Source("S1", "https://example.test/a", "q")])
    rh.write_finding(project, "R2", claims=[rh.Claim("C1", "two", ("S1",))], sources=[rh.Source("S1", "https://example.test/b", "q")])
    rh.write_ledger(project, k1, [{"event": "call", "task": "R1"}])
    rh.write_ledger(project, k2, [{"event": "call", "task": "R2"}])
    (project.spec_dir / "RESEARCH.md").write_bytes(b"# Research\nsynthesis \xe2\x9c\x93\n")
    (project.spec_dir / "RESEARCH.rejected.md").write_bytes(b"# Rejected\n")


def test_tc127_archive_moves_every_research_file_and_never_overwrites(tmp_path):
    project2 = rh.research_project(tmp_path, tasks=[RTask("R1"), RTask("R2")])
    rh.answer(project2, "R1")
    rh.end_run(project2)
    plan = rh._json_or_none(project2.ck("plan", "--research", project2.spec).stdout)
    assert plan and plan["answered"] == ["R1"]
    _populate(project2)
    before = _snapshot(project2.spec_dir)
    moved_files = {p: b for p, b in before.items() if p != "PLAN.md"}

    out, data = _archive(project2)
    assert out.exit_code == 0, out.output
    assert data is not None, out.output
    assert data["archived"] == f"research/archive/{K2}", data
    after = _snapshot(project2.spec_dir)
    assert after["PLAN.md"] == before["PLAN.md"]
    dest = f"research/archive/{K2}"
    for rel, content in moved_files.items():
        name = Path(rel).name
        target = f"{dest}/ledger/{name}" if rel.startswith("research/ledger/") else f"{dest}/{name}"
        assert rel not in after, f"{rel} left in place"
        assert after.get(target) == content, f"{rel} not moved byte-identically to {target}"
    assert set(after) == {"PLAN.md"} | {
        (f"{dest}/ledger/{Path(r).name}" if r.startswith("research/ledger/") else f"{dest}/{Path(r).name}") for r in moved_files
    }
    assert sorted(data["moved"]) == sorted(moved_files), data["moved"]

    # a newly written research-tasks.md has no answered task
    project2.tasks_path.write_text(rh.render_research_tasks(project2.spec, [RTask("R1"), RTask("R2")]))
    plan = rh._json_or_none(project2.ck("plan", "--research", project2.spec).stdout)
    assert plan and plan["answered"] == []

    # a second archive with new files uses `<k2>-2` and leaves the first untouched
    first = {p: b for p, b in after.items() if p.startswith(dest + "/")}
    rh.write_finding(project2, "R1", claims=[rh.Claim("C1", "new", ("S1",))], sources=[rh.Source("S1", "https://example.test/c", "q")])
    rh.write_ledger(project2, K2, [{"event": "call", "task": "R1"}])
    before2 = _snapshot(project2.spec_dir)
    out, data = _archive(project2)
    assert out.exit_code == 0, out.output
    assert data["archived"] == f"research/archive/{K2}-2", data
    after2 = _snapshot(project2.spec_dir)
    for p, b in first.items():
        assert after2.get(p) == b, f"first archive changed: {p}"
    dest2 = f"research/archive/{K2}-2"
    assert after2[f"{dest2}/R1.md"] == before2["research/R1.md"]
    assert after2[f"{dest2}/ledger/{K2}.jsonl"] == before2[f"research/ledger/{K2}.jsonl"]
    assert after2[f"{dest2}/research-tasks.md"] == before2["research-tasks.md"]
    assert "research/R1.md" not in after2 and "research-tasks.md" not in after2


def test_tc127_nothing_to_move_gives_null_and_no_directory(tmp_path):
    project = rh.research_project(tmp_path, tasks=[])
    before = _snapshot(project.spec_dir)
    out, data = _archive(project)
    assert out.exit_code == 0, out.output
    assert data is not None and data["archived"] is None, out.output
    assert data["moved"] == []
    assert _snapshot(project.spec_dir) == before
    assert not (project.research_dir / "archive").exists()


def test_tc127_live_marker_exits_2_naming_the_run_and_moves_nothing(tmp_path):
    project = rh.research_project(tmp_path, tasks=[RTask("R1")])
    run = rh.begin_run(project)
    _populate(project)
    before = _snapshot(project.spec_dir)
    out, _ = _archive(project)
    assert out.exit_code == 2, out.output
    assert run.run in out.output, out.output
    assert _snapshot(project.spec_dir) == before
    assert not (project.research_dir / "archive").exists()


def _step2():
    text = RESEARCH_SKILL.read_text(encoding="utf-8")
    m = re.search(r"(?ms)^## Step 2\b.*?(?=^## Step 3\b)", text)
    assert m, "step 2 not found in the research skill"
    return m.group(0)


def test_tc128_skill_step_2_archives_on_regenerate_stops_on_failure_and_keeps_on_keep():
    from claude_kiro.cli.worktree import plan as plan_command

    step = _step2()
    cmd = re.search(r"ck plan --research <spec> --archive --json", step)
    options = {o for p in plan_command.params for o in p.opts}
    assert cmd and "--archive" in options, (
        f"step 2 must run `ck plan --research <spec> --archive --json`, a command ck plan offers (options: {sorted(options)})"
    )
    regen = re.search(r"regenerat", step, re.I)
    assert regen and regen.start() < cmd.start(), "the archive command must come in the regenerate branch"
    # by position: the command precedes step 3, where research-tasks.md is written
    text = RESEARCH_SKILL.read_text(encoding="utf-8")
    assert text.index(cmd.group(0)) < text.index("## Step 3")
    after = step[cmd.end():]
    assert re.search(r"stop", after, re.I) and re.search(r"non-?zero", after, re.I), "no stop on a nonzero exit"
    keep = re.search(r"(?i)\bkeep\b[^.]*\b(moves? nothing|nothing (is )?moved|no file|not move|never move|leave)", step)
    assert keep, "step 2 does not say that keep moves nothing"


ENTRY_POOL = (
    "research/R1.md", "research/R2.md", "research/R10.md", "research/ledger/a.jsonl", "research/ledger/b-1.jsonl",
    "RESEARCH.md", "RESEARCH.rejected.md", "research-tasks.md",
    "research/R1.md.bak", "research/notes.md", "research/archive/x/R1.md", "research/ledger/x.json", "tasks.md",
    "PLAN.md", "research/R.md", "research/Rx.md", "research/ledger/sub/c.jsonl", "research/ledger/.jsonl.bak",
)
RUN_KEY = st.sampled_from(["2026A", "2026B", "2027A", "k", "no-run-x"])


def _oracle_is_research(entry):
    if entry in ("RESEARCH.md", "RESEARCH.rejected.md", "research-tasks.md"):
        return True
    if re.fullmatch(r"research/R[0-9]+\.md", entry):
        return True
    return re.fullmatch(r"research/ledger/[^/]+\.jsonl", entry) is not None


@settings(derandomize=True, max_examples=200, database=None, deadline=None,
          suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture])
@given(
    entries=st.lists(st.sampled_from(ENTRY_POOL), unique=True, max_size=len(ENTRY_POOL)),
    run_keys=st.lists(RUN_KEY, max_size=3, unique=True),
    extra_existing=st.sets(st.sampled_from(["old", "2026A", "other-2"]), max_size=3),
    collide=st.integers(min_value=0, max_value=2),
)
def test_tc127_p28_archive_plan_moves_exactly_the_research_files_to_a_fresh_name(entries, run_keys, extra_existing, collide):
    from claude_kiro import research_tasks

    base = max(run_keys) if run_keys else "no-run"
    existing = set(extra_existing)
    if collide >= 1:
        existing.add(base)
    if collide >= 2:
        existing.add(base + "-2")
    plan = research_tasks.archive_plan(list(entries), list(run_keys), set(existing))

    expected = [e for e in entries if _oracle_is_research(e)]
    if not expected:
        assert plan.dest is None
        assert tuple(plan.moves) == ()
        return

    assert plan.dest is not None
    name = plan.dest.rstrip("/").rsplit("/", 1)[-1]
    if "/" in plan.dest:
        assert plan.dest.rstrip("/") == f"research/archive/{name}", plan.dest
    assert name not in existing
    want = base
    n = 2
    while want in existing:
        want = f"{base}-{n}"
        n += 1
    assert name == want
    moves = {src: dst for src, dst in plan.moves}
    assert len(moves) == len(plan.moves), "a source is moved twice"
    assert set(moves) == set(expected)
    assert len(set(moves.values())) == len(moves), "destinations are not distinct"
    prefix = f"research/archive/{name}/"
    for src, dst in moves.items():
        base_name = src.rsplit("/", 1)[-1]
        want_dst = prefix + ("ledger/" + base_name if src.startswith("research/ledger/") else base_name)
        assert dst == want_dst, (src, dst)
