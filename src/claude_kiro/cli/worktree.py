"""`ck worktree` and `ck waves`: the stable commands parallel task agents call."""

import json
import os
import re
import socket
import sys
from dataclasses import asdict
from pathlib import Path

import click

from ..config import install_command, load_config
from ..paths import LEGACY_SPECS_DIR, SPECS_DIR, spec_roots
from .. import worktrees as wt


def _spec_dir(project_dir: Path, spec: str, required="tasks.md") -> Path:
    """The spec directory holding REQUIRED (a file name, or names tried in order); exits 2 when none is found."""
    names = (required,) if isinstance(required, str) else tuple(required)
    candidate = Path(spec) if Path(spec).is_absolute() else project_dir / spec
    for name in names:
        if (candidate / name).exists():
            return candidate
        for root in spec_roots(project_dir):
            if (root / spec / name).exists():
                return root / spec
    click.echo(f"❌ No {' or '.join(names)} found for '{spec}' (looked in {SPECS_DIR}/ and {LEGACY_SPECS_DIR}/)")
    sys.exit(2)


def _spec_name(spec: str) -> str:
    return Path(spec.rstrip("/")).name


def _root() -> Path:
    try:
        return wt.main_root(Path.cwd())
    except wt.WorktreeError as e:
        click.echo(f"❌ Not in a git repository: {e}")
        sys.exit(2)


def _emit(outcomes, as_json: bool, bad_states=("BUSY", "ERROR", "CONFLICT", "MISSING")) -> None:
    if as_json:
        click.echo(json.dumps([o.as_dict() for o in outcomes], indent=2))
    else:
        for outcome in outcomes:
            click.echo(outcome.line())
    if any(o.state == "CONFLICT" for o in outcomes):
        sys.exit(2)
    if any(o.state in bad_states for o in outcomes):
        sys.exit(3)


@click.command()
@click.argument("spec")
@click.option("--json", "as_json", is_flag=True, help="Machine-readable output")
def waves(spec: str, as_json: bool):
    """Show SPEC's tasks by dependency level (display only; tasks start when their own dependencies merge)."""
    from ..waves import plan_waves

    plan = plan_waves(_spec_dir(Path.cwd(), spec))
    if as_json:
        click.echo(json.dumps(plan, indent=2))
        return
    done = set(plan["done"])
    click.echo(f"Waves for {plan['spec']} (from {plan['source']}):")
    for index, wave in enumerate(plan["waves"], 1):
        items = [f"{n}{'✓' if n in done else ''}{' [test]' if plan['tracks'].get(n) == 'test' else ''}" for n in wave]
        click.echo(f"  Wave {index}: {', '.join(items)}")
    for warning in plan["warnings"]:
        click.echo(f"  ⚠️  {warning}")


def _plan(project_dir: Path, spec: str, exclude: set, as_json: bool = False) -> dict:
    from ..graph import build_graph, write_set_overlaps
    from ..hooks._shared.spec_parser import TrackError, parse_tasks, validate_tracks
    from ..lint import lint_spec, task_risk
    from ..waves import plan_waves

    spec_dir = _spec_dir(project_dir, spec)
    tasks = parse_tasks(spec_dir / "tasks.md")
    try:
        validate_tracks(tasks)
    except TrackError as e:
        if as_json:
            click.echo(json.dumps({"error": str(e), "trackError": [list(p) for p in e.problems]}))
        else:
            click.echo(str(e))
        sys.exit(2)
    lint = lint_spec(spec_dir, project_dir)
    graph = build_graph(project_dir, spec_dir)
    if lint["cycles"]:
        plan = {
            "spec": spec_dir.name,
            "waves": [],
            "deps": {t.num: t.dependencies for t in tasks},
            "done": [t.num for t in tasks if t.done],
            "titles": {t.num: t.title for t in tasks},
            "tracks": {t.num: t.track for t in tasks},
            "source": "none (dependency cycle)",
            "warnings": [],
        }
    else:
        plan = plan_waves(spec_dir)
    wave_of = {n: i + 1 for i, wave in enumerate(plan["waves"]) for n in wave}
    done = set(plan["done"])
    blocked = {c["task"] for c in lint["verifyCycles"]} | {n for cycle in lint["cycles"] for n in cycle}
    ready = [
        n
        for n, deps in plan["deps"].items()
        if n not in done and n not in exclude and n not in blocked and all(d in done for d in deps)
    ]
    chain = _chain_lengths(plan["deps"], done)
    # Longest remaining chain first: when slots are short, the critical path starts first.
    ready.sort(key=lambda n: (-chain.get(n, 1), int(n) if n.isdigit() else 0))
    return {
        **plan,
        **lint,
        # plan_waves' warnings (strings) keep their key; lint's principles warnings travel as lintWarnings.
        "warnings": plan["warnings"],
        "lintWarnings": lint["warnings"],
        # Routing inputs for /spec:implement: "safety" tasks start on a stronger model
        # and get the risky reviewer; complexity feeds implementer.complexity_routing.
        "risk": task_risk({t.num: t for t in tasks}, load_config(project_dir))["risk"],
        "complexity": {t.num: t.complexity for t in tasks},
        "wave": wave_of,
        "chain": chain,
        "ready": ready,
        "remaining": [n for n in plan["deps"] if n not in done],
        # Absolute directory of this spec's task worktrees (spec-implement's worktreeDir arg).
        "worktreeDir": _worktree_dir(project_dir, spec_dir.name),
        # The spec graph (11.6): the same graph lint reads, so every consumer sees one mapping (plan never writes).
        "overlaps": write_set_overlaps({t.num: t.files for t in tasks}),
        "testVerifies": {path[len("file:"):]: [n[len("task:"):] for n in nums] for path, nums in graph.test_verifies.items()},
        "provides": _provides_by_command(graph),
        # impl task -> the test tasks that verify it (the arbiter and the workflows read this map).
        "verifiedBy": {t.num: list(t.verified_by) for t in tasks if t.verified_by},
    }


def _provides_by_command(graph) -> dict:
    """{command: the tasks that provide it}, from the graph's provides edges."""
    out: dict = {}
    for e in graph.edges:
        if e.kind == "provides" and e.src.startswith("task:") and e.dst.startswith("cmd:"):
            out.setdefault(e.dst[len("cmd:"):], set()).add(e.src[len("task:"):])
    return {cmd: sorted(nums, key=lambda n: (not n.isdigit(), int(n) if n.isdigit() else 0, n)) for cmd, nums in sorted(out.items())}


# The keys `ck plan --compact` prints: what the scheduler reads.
COMPACT_KEYS = ("done", "remaining", "deps", "ready", "cycles", "verifyCycles", "verifyScope", "verifiedBy", "overlaps", "testVerifies", "provides")


def _plan_research(spec: str, exclude: set) -> None:
    """`ck plan --research`: ck-research-plan/1 JSON from research-tasks.md only (never tasks.md)."""
    from .. import research_gate, research_ledger, research_tasks as rt

    root = Path(research_ledger.checkout_root(str(Path.cwd())))
    spec_dir = _spec_dir(root, spec, "research-tasks.md")
    doc = rt.parse_research_tasks_text((spec_dir / "research-tasks.md").read_text(encoding="utf-8"))
    plan_path = spec_dir / "PLAN.md"
    plan_text = plan_path.read_text(encoding="utf-8") if plan_path.is_file() else None
    answered = research_gate.answered_tasks(root, spec_dir, doc, plan_text)
    rp = rt.plan_research(doc, answered, exclude)
    out = {
        "schema": "ck-research-plan/1",
        "spec": spec_dir.name,
        "order": list(rp.order),
        "titles": {t.id: t.title for t in doc.tasks},
        "deps": {k: list(v) for k, v in rp.deps.items()},
        "informs": {t.id: list(t.informs) for t in doc.tasks},
        "caps": {t.id: t.cap for t in doc.tasks},
        "capsDefaulted": [t.id for t in doc.tasks if t.cap_defaulted],
        "spendCapUsd": doc.spend_cap_usd,
        "runCallCap": doc.run_call_cap,
        "answered": list(rp.answered),
        "remaining": list(rp.remaining),
        "ready": list(rp.ready),
        "chain": dict(rp.chain),
        "cycles": [list(c) for c in rp.cycles],
        "unknownDeps": {k: list(v) for k, v in rp.unknown_deps.items()},
        "problems": list(doc.problems),
    }
    click.echo(json.dumps(out, indent=2, sort_keys=True))
    if rp.cycles or rp.unknown_deps or doc.problems:
        sys.exit(1)


def _archive_research(spec: str, as_json: bool) -> None:
    """`ck plan --research <spec> --archive`: move the earlier research files into research/archive/<run>/ (2.11)."""
    from .. import research_ledger, research_tasks as rt

    root = Path(research_ledger.checkout_root(str(Path.cwd())))
    spec_dir = _spec_dir(root, spec, ("research-tasks.md", "PLAN.md", "tasks.md"))
    marker = research_ledger.live_marker(str(root), spec_dir.name)
    if marker is not None:
        hours = research_ledger.MARKER_TTL_S // 3600
        click.echo(
            f"❌ research run {marker.run} of {spec_dir.name} is still active, so its files stay where they are. "
            f"End it with `ck progress end {spec_dir.name} --outcome halted`, or wait for it to expire "
            f"({hours} h after it started), then regenerate."
        )
        sys.exit(2)
    entries = sorted(p.relative_to(spec_dir).as_posix() for p in spec_dir.rglob("*") if p.is_file())
    run_keys = [Path(e).stem for e in entries if e.startswith("research/ledger/") and e.endswith(".jsonl") and e.count("/") == 2]
    archive_root = spec_dir / "research" / "archive"
    existing = {p.name for p in archive_root.iterdir()} if archive_root.is_dir() else set()
    ap = rt.archive_plan(entries, run_keys, existing)
    moved = []
    if ap.dest is not None:
        for src, dst in ap.moves:
            target = spec_dir / dst
            try:
                if target.exists():
                    raise OSError("target exists")
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(spec_dir / src, target)
            except OSError as e:
                click.echo(f"❌ could not move {src}: {e}")
                sys.exit(2)
            moved.append(src)
    out = {"archived": ap.dest, "moved": moved}
    if as_json:
        click.echo(json.dumps(out, indent=2))
    else:
        click.echo(f"archived {len(moved)} file(s)" + (f" to {ap.dest}" if ap.dest else ""))


def _worktree_dir(project_dir: Path, spec: str):
    try:
        return str(wt.worktrees_dir(wt.main_root(project_dir), spec))
    except wt.WorktreeError:  # not a git checkout: no worktrees to place
        return None


def _chain_lengths(deps: dict, done: set) -> dict:
    """For each open task, the number of open tasks on its longest chain of dependents, itself included."""
    dependents: dict = {n: [] for n in deps}
    for n, ds in deps.items():
        for d in ds:
            if d in dependents and n not in done:
                dependents[d].append(n)
    lengths: dict = {}

    def length(n: str, stack: frozenset) -> int:
        if n not in lengths:
            below = [length(m, stack | {m}) for m in dependents[n] if m not in stack]
            lengths[n] = 1 + max(below, default=0)
        return lengths[n]

    return {n: length(n, frozenset({n})) for n in deps if n not in done}


@click.command()
@click.argument("spec")
@click.option("--exclude", default="", help="Comma-separated tasks to leave out of `ready` (running or failed)")
@click.option("--json", "as_json", is_flag=True, hidden=True)  # output is always JSON; accepted because the docs and workflow pass it
@click.option("--progress-run", default=None, help="Run key whose progress file records --failed tasks")
@click.option("--failed", default="", help="Comma-separated tasks that failed (recorded once each in the progress file)")
@click.option("--compact", is_flag=True, help="Print only the scheduler keys (done, remaining, deps, ready, cycles, verifyCycles, overlaps, testVerifies, provides)")
@click.option("--research", is_flag=True, help="Plan research-tasks.md (ck-research-plan/1) instead of tasks.md")
@click.option("--archive", is_flag=True, help="With --research: move the earlier research files into research/archive/<run>/ (regenerate)")
def plan(spec: str, exclude: str, as_json: bool, progress_run, failed: str, compact: bool, research: bool, archive: bool):
    """Machine-readable plan for SPEC (JSON): deps, done, ready-to-start tasks (longest remaining chain first), lint results, and display waves."""
    excluded = {x.strip() for x in exclude.split(",") if x.strip()}
    if archive and not research:
        click.echo("❌ --archive needs --research")
        sys.exit(2)
    if research and archive:
        _archive_research(spec, as_json)
        return
    if research:
        _plan_research(spec, excluded)
        return
    result = _plan(Path.cwd(), spec, excluded, as_json)
    if compact:
        result = {k: result[k] for k in COMPACT_KEYS}
    click.echo(json.dumps(result, indent=2))
    ids = [x.strip() for x in failed.split(",") if x.strip()]
    if progress_run and ids:
        _record_failed(_spec_name(spec), progress_run, ids)


def _record_failed(spec: str, key: str, ids) -> None:
    try:
        from .. import progress as prog

        events, _ = prog.read_events(prog.run_file(key, os.environ))
        state = prog.fold(events)
        start = next((e for e in events if e.get("kind") == "start"), {})
        known = {str(t) for t in (start.get("open") or [])}
        todo = [t for t in dict.fromkeys(ids) if t in known and not (t in state.tasks and state.tasks[t].status == "failed")]
    except Exception:  # noqa: BLE001
        return
    if todo:
        _record_progress(spec, key, [("task-failed", {"task": t}) for t in todo])


@click.command()
@click.argument("spec")
@click.option("--json", "as_json", is_flag=True)
@click.option("--contracts", is_flag=True, help="Instead: flag keys and status values the spec's test files use that design.md never names")
@click.option("--fidelity", is_flag=True, help="Instead: check test-track tasks' test values against their test-plan rows and design models")
@click.option("--task", "tasks", multiple=True, help="With --contracts or --fidelity: only these test tasks (repeatable)")
@click.option("--base", help="With --contracts: check the test files changed since this git ref instead")
@click.option("--strict", is_flag=True, help="With --contracts: exit 1 when anything is flagged (default: warn)")
@click.option("--simulate", is_flag=True, help="Instead: print the suites due at --task N's gate and the tests they select (JSON)")
def lint(spec: str, as_json: bool, contracts: bool, fidelity: bool, tasks, base, strict: bool, simulate: bool):
    """Check SPEC's task plan: dependency cycles, verify-order cycles, verify scope, reasonless dependencies, untagged risk-path tasks, critical path.

    Exits 1 if there is a cycle (the plan can't be executed as written) or a verify-scope finding.
    With --contracts, checks test files against design.md's data models instead (a heuristic: it warns unless --strict).
    """
    if contracts:
        _lint_contracts(spec, as_json, tasks, base, strict)
        return
    if fidelity:
        _lint_fidelity(spec, as_json, tasks)
        return
    if simulate:
        if len(tasks) != 1:
            raise click.UsageError("--simulate needs exactly one --task N")
        from ..lint import simulate_gate

        click.echo(json.dumps(simulate_gate(_spec_dir(Path.cwd(), spec), Path.cwd(), tasks[0]), indent=2))
        return
    from ..lint_scope import lint_verdict

    result = _plan(Path.cwd(), spec, set())
    if as_json:
        payload = {k: result[k] for k in ("cycles", "verifyCycles", "verifyScope", "notChecked", "reasonless", "criticalPath",
                                          "waves", "riskUntagged", "commandEdges", "unknownCommands", "untaggedTests",
                                          "noWriteSet", "graphProblems", "justifications")}
        payload["warnings"] = result["lintWarnings"]
        click.echo(json.dumps(payload, indent=2))
    else:
        click.echo(f"Plan lint for {result['spec']}:")
        if result["cycles"]:
            for cycle in result["cycles"]:
                click.echo(f"  ✗ dependency cycle: {' -> '.join('Task ' + n for n in cycle)}")
        else:
            click.echo("  ✓ no dependency cycles")
        from ..hooks._shared.spec_parser import parse_tasks

        parsed = parse_tasks(_spec_dir(Path.cwd(), spec) / "tasks.md")
        known = {t.num for t in parsed}
        for t in parsed:
            unknown = [d for d in t.dependencies if d not in known]
            if unknown:
                click.echo(f"  ⚠ Task {t.num} depends on unknown Task {', '.join(unknown)}")
        for item in result["verifyCycles"]:
            if item.get("kind") == "verify-file":
                click.echo(f"  ✗ verify-file cycle: {item['message']}")
            else:
                click.echo(f"  ✗ verify-order cycle: {item['message']}")
        if not result["verifyCycles"] and not result["cycles"]:
            click.echo("  ✓ no verify-order cycles found (checked Python imports of existing test files and Verify test files owned by test tasks)")
        for item in result["verifyScope"]:
            click.echo(f"  ✗ verify scope: {item['message']}")
        for item in result["notChecked"]:
            click.echo(f"  ⚠ {item['message']}")
        if result["reasonless"]:
            click.echo(f"  ⚠ {len(result['reasonless'])} dependenc{'y' if len(result['reasonless']) == 1 else 'ies'} without a stated reason (each one serializes work):")
            for item in result["reasonless"][:25]:
                hint = f"; shares {', '.join(item['sharedFiles'])}" if item["sharedFiles"] else "; no shared files"
                click.echo(f"      Task {item['task']} -> Task {item['dependsOn']}{hint}")
            if len(result["reasonless"]) > 25:
                click.echo(f"      ... and {len(result['reasonless']) - 25} more (see --json)")
            click.echo('      Add a reason in parentheses, e.g. "Task 3 (calls parse_config)", or drop the edge.'
                       " Specs written before ck 0.4 have no reasons; review the edges on the critical path first.")
        for item in result["riskUntagged"]:
            click.echo(f"  ⚠ Task {item['task']} touches risk path {item['file']} but has no **Risk:** safety (matches {item['pattern']} in risk_paths)")
        if result["riskUntagged"]:
            click.echo("      It is routed as safety anyway. Add \"**Risk:** safety (one-line reason)\" so the spec says so.")
        # The spec graph's findings are warnings, never fatal (12.1, 12.3, 13.4).
        for item in result["commandEdges"]:
            click.echo(f"  ⚠ {item['message']}")
        if result["commandEdges"]:
            click.echo(f"      `ck relink {spec} --commands --apply` adds the missing edges.")
        for item in result["unknownCommands"]:
            click.echo(f"  ⚠ {item['message']}")
        for item in result["untaggedTests"]:
            click.echo(f"  ⚠ {item['message']}")
        for item in result["noWriteSet"]:
            click.echo(f"  ⚠ {item['message']}")
        for item in result["graphProblems"]:
            click.echo(f"  ⚠ {item['source']}: {item['problem']}")
        # The requirements' justifications fail lint (3.1); the plan's principles warn only (3.7).
        for item in result["justifications"]:
            click.echo(f"  ✗ {item['message']}")
        for item in result["lintWarnings"]:
            click.echo(f"  ⚠ {item['message']}")
        path = result["criticalPath"]
        if path:
            click.echo(f"  ℹ critical path ({len(path)} of {len(result['remaining'])} open tasks): {' -> '.join(path)}")
            click.echo(f"  ℹ ready now: {', '.join(result['ready']) or 'none'}")
    if lint_verdict(result).exit_nonzero:
        sys.exit(1)


def _lint_fidelity(spec: str, as_json: bool, tasks) -> None:
    """`ck lint --fidelity`: the row-fidelity lists of the given test tasks (default: every test-track task). Reads only; exits 1 on mismatches."""
    from dataclasses import asdict

    from ..fidelity import check_task
    from ..hooks._shared.spec_parser import parse_tasks

    project_dir = Path.cwd()
    spec_dir = _spec_dir(project_dir, spec)
    nums = list(tasks) or [t.num for t in parse_tasks(spec_dir / "tasks.md") if t.track == "test"]
    found = [check_task(project_dir, spec_dir, num) for num in nums]
    result = {
        "checked": [asdict(v) for r in found for v in r.checked],
        "mismatches": [dict(m) for r in found for m in r.mismatches],
        "unparsed": [dict(u) for r in found for u in r.unparsed],
        "unmatched": [u for r in found for u in r.unmatched],
    }
    if as_json:
        click.echo(json.dumps(result, indent=2))
    else:
        click.echo(f"Row fidelity for {spec_dir.name}: {len(result['checked'])} checked, {len(result['mismatches'])} mismatched, "
                   f"{len(result['unparsed'])} unparsed, {len(result['unmatched'])} unmatched")
        for m in result["mismatches"]:
            want = m.get("allowed", m.get("expected"))
            click.echo(f"  ✗ {m['test']} line {m['line']}: {m['value']} (expected {want})")
    if result["mismatches"]:
        sys.exit(1)


def _lint_contracts(spec: str, as_json: bool, tasks, base, strict: bool) -> None:
    from ..contracts import check_contracts

    project_dir = Path.cwd()
    spec_dir = _spec_dir(project_dir, spec)
    try:
        result = check_contracts(spec_dir, project_dir, tasks=tasks, base=base)
    except ValueError as e:
        click.echo(f"❌ {e}")
        sys.exit(2)
    if as_json:
        click.echo(json.dumps(result, indent=2))
    else:
        click.echo(f"Contract lint for {spec_dir.name} ({len(result['checkedFiles'])} test file(s) against {result['designNames']} design.md names):")
        if result["skipped"]:
            click.echo(f"  ℹ skipped: {result['skipped']}")
        elif not result["unknown"]:
            click.echo("  ✓ no unknown keys or status values")
        else:
            for item in result["unknown"]:
                what = "key" if item["kind"] == "key" else "compared value"
                hint = f" (did you mean '{item['suggest']}'?)" if item["suggest"] else ""
                click.echo(f"  ⚠ {item['file']}:{item['line']}: {what} '{item['key']}' is not in design.md{hint}")
            click.echo("      A heuristic: each is a string literal the tests use that no design.md code block, table or")
            click.echo("      backticked name defines. Fix the test or the design, or list deliberate ones in")
            click.echo("      specs/ck.json \"contracts_ignore\".")
    if strict and result["unknown"]:
        sys.exit(1)


# --------------------------------------------------------------------------- progress events


def _record_progress(spec: str, key, builds, *, eta: bool = False):
    """Append events to a run's progress file, then recompute. Returns (eta line or None, failure text or None).

    `key` is a run key, or None to use the spec's active run (park/resolve). `builds` is a list of
    (kind, options) pairs. A progress failure never reaches the caller's output or exit code."""
    try:
        from .. import progress as prog
        from . import eta as ce

        env = os.environ
        now = prog.clock_now(env)
        if key is None:
            key = prog.active_run(spec, _root(), env, now=now)
            if not key:
                return None, None
        events, _ = prog.read_events(prog.run_file(key, env))
        failure = None
        for kind, opts in builds:  # one bad event does not drop the others
            try:
                ev = ce._build_event(spec, kind, events, now, opts, True)
            except Exception as exc:  # noqa: BLE001
                failure = failure or f"failed: {type(exc).__name__}: {exc}"
                continue
            err = prog.append(key, ev, env)
            if err is not None:
                return None, f"failed: {err}"
            events.append(ev)
        from ..eta import service

        line = service.after_event(key, now=prog.clock_now(env), env=env)
        return (line if eta else None), failure
    except Exception as exc:  # noqa: BLE001 - progress never changes a command
        return None, f"failed: {type(exc).__name__}: {exc}"


@click.group()
def worktree():
    """Create, claim, merge, and inspect per-task git worktrees.

    \b
    Layout: <worktree_dir>/<spec>-task-<N> on branch feat/<spec>-task-<N>;
    worktree_dir is set in specs/ck.json (default .ck/worktrees). Worktrees made by
    older ck in .claude/worktrees are still found.
    Exit codes: 0 ok, 2 merge conflict, 3 something busy/missing/failed.
    """


@worktree.command("create")
@click.argument("spec")
@click.argument("tasks", nargs=-1, required=True)
@click.option("--base", help="Branch to create from (default: the main checkout's branch)")
@click.option("--install", "do_install", is_flag=True, help="Run the install step (specs/ck.json \"install\", or detected) in each worktree")
@click.option("--reuse-dirty", is_flag=True, help="Reuse an existing worktree even if it has uncommitted changes")
@click.option("--json", "as_json", is_flag=True)
def create_cmd(spec, tasks, base, do_install, reuse_dirty, as_json):
    """Create (or reuse) worktrees for TASKS of SPEC. Claimed or dirty worktrees are reported BUSY."""
    root = _root()
    install = install_command(load_config(root), root) if do_install else None
    try:
        outcomes = wt.create(root, _spec_name(spec), list(tasks), base=base, install=install, reuse_dirty=reuse_dirty)
    except wt.WorktreeError as e:
        click.echo(f"❌ {e}")
        sys.exit(3)
    _emit(outcomes, as_json)


@worktree.command("integration")
@click.argument("spec")
@click.option("--base", help="Branch to create from (default: the main checkout's branch)")
@click.option("--json", "as_json", is_flag=True)
def integration_cmd(spec, base, as_json):
    """Create the integrate/<SPEC> worktree that task merges can go into instead of main.

    Also installs (or repairs) ck's git hooks, which refuse unapproved protected changes to integrate/*;
    the outcome reports them as `hooks` and names why when they could not be installed.
    """
    root = _root()
    try:
        outcome = wt.create_integration(root, _spec_name(spec), base=base)
    except wt.WorktreeError as e:
        click.echo(f"❌ {e}")
        sys.exit(3)
    if as_json:
        click.echo(json.dumps(outcome.as_dict(), indent=2))
    else:
        click.echo(outcome.line())


@worktree.command("start")
@click.argument("spec")
@click.option("--base", help="Branch to create the integration branch from (default: the main checkout's branch)")
@click.option("--run", "run_key", default=None, help="Progress run key of the starting run (its own claims are kept)")
@click.option("--json", "as_json", is_flag=True)
def start_cmd(spec, base, run_key, as_json):
    """Run start: integration worktree, hooks, protected baseline, and the sweep of dead runs' claims.

    Exit 0 even when the hooks could not be installed (see `hooks.problems`); exit 3 when the
    integration worktree cannot be created.
    """
    from .. import protect

    root = _root()
    name = _spec_name(spec)
    try:
        outcome = wt.create_integration(root, name, base=base)
    except (wt.WorktreeError, OSError) as e:
        click.echo(f"❌ {e}")
        sys.exit(3)
    if outcome.state in ("ERROR", "BUSY", "CONFLICT", "MISSING"):
        click.echo(outcome.line())
        sys.exit(3)
    warnings = []
    hooks = outcome.hooks or {}
    for problem in hooks.get("problems", []) or []:
        warnings.append(f"hooks: {problem}")
    ref = f"refs/heads/{outcome.branch}"
    baseline = {"commit": "", "files": {}}
    try:
        state = protect.read_approved_state(root, name, ref)
        if state is not None:
            baseline = {"commit": state.commit, "files": dict(state.files)}
        else:
            tip = wt.git(root, "rev-parse", ref).stdout.strip()
            baseline = {"commit": tip, "files": protect.protected_files_at(root, tip)}
    except (OSError, ValueError, wt.WorktreeError) as e:
        warnings.append(f"baseline unavailable: {e}")
    try:
        claims = wt.release_for_run_start(root, name, run_key, dict(os.environ))
    except (OSError, wt.WorktreeError) as e:
        warnings.append(f"claim sweep failed: {e}")
        claims = wt.RunStartClaims()
    for k in claims.kept:
        if k.get("error"):
            warnings.append(f"task {k['task']}: could not release the claim: {k['error']}")
    doc = {
        "schema": "ck-run-start/1",
        "integration": outcome.as_dict(),
        "hooks": hooks,
        "baseline": baseline,
        "releasedClaims": claims.released,
        "keptClaims": claims.kept,
        "warnings": warnings,
    }
    if as_json:
        click.echo(json.dumps(doc, indent=2))
        return
    click.echo(outcome.line())
    for r in claims.released:
        click.echo(f"released claim on task {r['task']} (run {r['run'] or 'none'})")
    for k in claims.kept:
        click.echo(f"kept claim on task {k['task']} (run {k['run'] or 'none'})")
    for w in warnings:
        click.echo(f"warning: {w}")


@worktree.command("audit")
@click.argument("spec")
@click.option("--into", default=None, help="Integration branch to audit (default: integrate/SPEC)")
@click.option("--json", "as_json", is_flag=True)
def audit_cmd(spec, into, as_json):
    """Run-end audit: protected files vs the approved state, ck's hooks, recorded-fixture lock.

    Exit 0 when clean, 1 on drift or hook problems, 3 when incomplete (approved state missing or unreadable).
    """
    from .. import protect

    root = _root()
    name = _spec_name(spec)
    branch = into or wt.integration_branch(name)
    try:
        report = protect.audit(root, name, branch)
    except (OSError, ValueError, wt.WorktreeError) as e:
        click.echo(f"❌ {e}")
        sys.exit(3)
    doc = {"schema": "ck-audit/1", "spec": name, "into": branch, "head": report.head,
           "complete": report.complete, "clean": report.clean, "drift": [dict(d) for d in report.drift],
           "hooks": protect.hook_status_json(report.hooks), "fixtures": dict(report.fixtures),
           "problems": list(report.problems)}
    if as_json:
        click.echo(json.dumps(doc, indent=2))
    else:
        click.echo("audit clean" if report.clean else "audit NOT clean")
        for p in report.problems:
            click.echo(f"  {p}")
    sys.exit(0 if report.clean else (1 if report.complete else 3))


@worktree.command("claim")
@click.argument("spec")
@click.argument("task")
@click.option("--owner", default=None, help="Who holds the claim (default: ck task agent on <host>); a token and the time are appended")
@click.option("--takeover", is_flag=True, help="Take over a claim left by an agent that is gone, however recent")
@click.option("--progress-run", default=None, help="Run key to record a progress event in (only when the claim succeeds)")
@click.option("--progress-event", type=click.Choice(["task-start", "retry", "escalation", "revision", "landfix", "resolve"]),
              default=None, help="Kind of progress event for this claim")
@click.option("--progress-model", default=None, help="Model of the agent that will work on the task")
@click.option("--attempt", type=int, default=None, help="Attempt number for the progress event")
def claim_cmd(spec, task, owner, takeover, progress_run, progress_event, progress_model, attempt):
    """Mark a task worktree as in use (git worktree lock). Fails with BUSY if already claimed.

    A claim with no activity (claim, `ck gate` run, commit) for claim_stale_minutes
    in specs/ck.json (default 60) is stale and taken over without --takeover.
    """
    root = _root()
    owner = owner or f"ck task agent on {socket.gethostname()}"
    outcome = wt.claim(root, _spec_name(spec), task, owner, takeover=takeover, run=progress_run)
    if outcome.state == "CLAIMED" and progress_run and progress_event:
        _record_progress(_spec_name(spec), progress_run,
                         [(progress_event, {"task": task, "model": progress_model, "attempt": attempt})])
    _emit([outcome], False)


@worktree.command("release")
@click.argument("spec")
@click.argument("task")
def release_cmd(spec, task):
    """Release a task worktree claim."""
    _emit([wt.release(_root(), _spec_name(spec), task)], False)


@worktree.command("merge")
@click.argument("spec")
@click.argument("tasks", nargs=-1, required=True)
@click.option("--into", help="Target branch (default: the main checkout's branch)")
@click.option("--keep", is_flag=True, help="Keep the worktree and branch after merging")
@click.option("--json", "as_json", is_flag=True)
def merge_cmd(spec, tasks, into, keep, as_json):
    """Merge TASKS' branches into the target one at a time; stop at the first conflict.

    A merged task's worktree and branch are removed. On CONFLICT the merge is
    aborted and nothing is left half-merged: resolve inside the task worktree
    (git merge <target> there), commit, and run this again.
    """
    root = _root()
    try:
        def say(checkout, rec):
            if as_json:
                return
            tail = "; a merge was in progress" if rec["mergeInProgress"] else ""
            click.echo(f"restored {checkout} to {rec['head']}: discarded {', '.join(rec['paths'])}{tail}")

        outcomes = wt.merge(root, _spec_name(spec), list(tasks), into=into, keep=keep, on_recovered=say)
    except wt.WorktreeError as e:
        click.echo(f"❌ {e}")
        sys.exit(3)
    _emit(outcomes, as_json, bad_states=("CONFLICT", "ERROR", "BUSY", "PROTECTED"))


def _testfix_changed(target: Path, num: str) -> list:
    """The files the landed test fix `num` changed: its merge commit on the target against its first parent."""
    import subprocess

    def run(*args):
        return subprocess.run(["git", "-C", str(target), *args], capture_output=True, text=True)

    found = run("log", "--first-parent", "-1", "--format=%H", f"--grep=(task {num})", "HEAD").stdout.strip()
    if not found:
        return []
    return [f for f in run("diff", "--name-only", "--no-renames", f"{found}^1", found).stdout.splitlines() if f]


def _pre_batch_commit(target: Path, nums) -> "str | None":
    """The target's commit before the oldest `Merge ... (task N)` of this batch: the base the tamper check compares with,
    since the gate runs on the merged tree and the target's own branch would show no change."""
    import subprocess

    log = subprocess.run(["git", "-C", str(target), "log", "--first-parent", "-50", "--format=%H %s"],
                         capture_output=True, text=True).stdout.splitlines()
    wanted = {f"(task {n})" for n in nums if not str(n).startswith("testfix")}
    oldest = None
    for line in log:
        sha, _, subject = line.partition(" ")
        if subject.startswith("Merge ") and any(subject.endswith(w) for w in wanted):
            oldest = sha
        elif oldest is not None:
            break
    if oldest is None:
        return None
    parent = subprocess.run(["git", "-C", str(target), "rev-parse", f"{oldest}^1"], capture_output=True, text=True)
    return parent.stdout.strip() or None


def _gate_fn(spec: str, scopes: dict = None):
    """Run the task gate in-process in the target checkout: (green, failing part of the report, failure entries).

    A `testfix<k>` landing is not a task: it gates the test tasks that own a file the fix changes
    (`testfix.gate_scope`, 4.4), recorded in `scopes` for the land JSON's `gateTasks`; an empty scope is RED.
    """
    from ..gate import run_gate

    def gate(target: Path, nums, whole: bool = True):
        spec_dir = next((r / spec for r in spec_roots(target) if (r / spec / "tasks.md").exists()), None)
        if spec_dir is None:
            return False, f"no tasks.md for {spec} in {target}", []
        tasks = [n for n in nums if not str(n).startswith("testfix")]
        for num in (n for n in nums if str(n).startswith("testfix")):
            from ..graph import build_graph
            from ..testfix import gate_scope

            scope = gate_scope(build_graph(target, spec_dir), _testfix_changed(target, num), [])
            if scopes is not None:
                scopes[num] = scope
            if not scope:
                return False, f"✗ test fix {num} changes no file a test task owns", []
            tasks.extend(scope)
        config = None
        if tasks:
            before = _pre_batch_commit(target, nums)
            if before:
                from ..config import load_config

                config = {**load_config(target), "base": before}
        result = run_gate(target, spec_dir, list(dict.fromkeys(tasks)), config, escalate_complete=whole)
        if result.ok:
            return True, "", []
        lines = []
        for check in result.checks:
            if not check.ok:
                lines.append(f"✗ {check.name}")
                lines.extend(f"    {line}" for line in check.detail.rstrip().splitlines())
        # The same ck-gate/1 entries `ck gate --json` prints, never truncated.
        return False, "\n".join(lines[-80:]), result.to_json()["failures"]

    return gate


def _record_landing(spec: str, key: str, result: dict) -> dict:
    """Append the landing, merge and hand-landing events; return `result` with `eta` (and `progress` on failure)."""
    states = {}
    for item in result["tasks"]:
        states.setdefault(item["state"], []).append(str(item["task"]))
    gates = result.get("gates") or []
    green = all(bool(g.get("green")) for g in gates) if gates else not states.get("RED")
    builds = [("landing", {"tasks": ",".join(str(i["task"]) for i in result["tasks"]),
                           "merged": ",".join(states.get("MERGED", [])), "red": ",".join(states.get("RED", [])),
                           "conflict": ",".join(states.get("CONFLICT", [])),
                           "protected": ",".join(states.get("PROTECTED", [])), "green": green})]
    builds += [("merge", {"task": t}) for t in states.get("MERGED", [])]
    builds += [("hand-landing", {"task": t}) for t in states.get("PROTECTED", [])]
    line, failure = _record_progress(spec, key, builds, eta=True)
    result = {**result, "eta": line}
    if failure:
        result["progress"] = failure
    return result


def _priority(target: Path, spec: str) -> dict:
    """Longest remaining dependency chain per task, from tasks.md on the target (critical path lands first)."""
    from ..waves import plan_waves

    for r in spec_roots(target):
        if (r / spec / "tasks.md").exists():
            try:
                plan = plan_waves(r / spec)
                return _chain_lengths(plan["deps"], set(plan["done"]))
            except Exception:  # an unparsable plan only loses the ordering
                return {}
    return {}


def _verify_gate_fn(spec: str):
    """The gate of a spec-edit landing: each named Done task's own Verify commands, run in the target.

    A spec edit changes how a finished task is verified, not what it delivered, so its acceptance boxes and
    test files are not re-checked here (the task gate did that when it finished); the commands are (8.4).
    """
    import subprocess

    def gate(target: Path, nums, whole: bool = True):
        spec_dir = next((r / spec for r in spec_roots(target) if (r / spec / "tasks.md").exists()), None)
        if spec_dir is None:
            return False, f"no tasks.md for {spec} in {target}", []
        from ..hooks._shared.spec_parser import parse_tasks

        timeout = int(load_config(target).get("verify_timeout", 540))
        tasks = {t.num: t for t in parse_tasks(spec_dir / "tasks.md")}
        lines = []
        for num in nums:
            for command in tasks[num].verify if num in tasks else []:
                try:
                    proc = subprocess.run(command, shell=True, cwd=target, capture_output=True, text=True, timeout=timeout)
                except subprocess.TimeoutExpired:
                    lines.append(f"✗ Task {num}: `{command}` timed out after {timeout}s")
                    continue
                if proc.returncode != 0:
                    out = (proc.stdout + proc.stderr).strip().splitlines()[-20:]
                    lines.append(f"✗ Task {num}: `{command}` exit {proc.returncode}")
                    lines.extend(f"    {line}" for line in out)
        return (not lines), "\n".join(lines), []

    return gate


def _land_spec_edit(root, name, num, into, do_gate, as_json):
    """`ck worktree land SPEC arbiter<k>`: one entry, state MERGED|CONFLICT|RED|REFUSED|ERROR, with commit and moved."""
    try:
        integ = wt.integration_branch(name)
        use_integ = wt.branch_exists(root, integ) and wt.checkout_of(root, integ) is not None
        target_branch = into or (integ if use_integ else wt.current_branch(root))
        entry = wt.land_spec_edit(root, name, num, into=target_branch, gate=_verify_gate_fn(name) if do_gate else None)
    except wt.WorktreeError as e:
        if as_json:
            click.echo(json.dumps({"error": str(e), "tasks": []}, indent=2))
        else:
            click.echo(f"❌ {e}")
        sys.exit(3)
    if as_json:
        click.echo(json.dumps(asdict(entry), indent=2))
    else:
        click.echo(entry.line())
    if entry.state in ("BUSY", "ERROR", "MISSING", "PROTECTED", "REFUSED"):
        sys.exit(3)
    if entry.state == "CONFLICT":
        sys.exit(2)
    if entry.state == "RED":
        sys.exit(1)


@worktree.command("land")
@click.argument("spec")
@click.argument("tasks", nargs=-1, required=True)
@click.option("--into", help="Target branch (default: integrate/SPEC if it is checked out, else the main checkout's branch)")
@click.option("--gate", "do_gate", is_flag=True, help="Gate the batch (ck gate --task for every landed task) and bisect a red batch")
@click.option("--install", "do_install", is_flag=True, help="Refresh dependencies in the target (specs/ck.json \"install\", or detected) before each gate")
@click.option("--release", "release_claims", is_flag=True, help="Release claims left on the task worktrees (their agents have finished)")
@click.option("--keep", is_flag=True, help="Keep merged tasks' worktrees and branches")
@click.option("--progress-run", default=None, help="Run key to record the landing in; adds an `eta` line to the JSON")
@click.option("--json", "as_json", is_flag=True)
def land_cmd(spec, tasks, into, do_gate, do_install, release_claims, keep, progress_run, as_json):
    """Land a batch of TASKS on the target: precheck, merge, one gate, bisect if red.

    \b
    Each branch is checked with `git merge-tree` first, so a CONFLICT never touches
    the target; a branch that only conflicts with an earlier one in the batch is
    DEFERRED to the next batch. The clean ones merge (--no-ff, critical path first)
    and, with --gate, are gated together. A red batch is bisected by halving:
    the target is reset to its pre-batch commit and the halves re-landed until the
    culprits are found. Culprits are RED and stay off the target (branch kept).
    A branch that changes .claude/**, .mcp.json, git hook directories or
    specs/ck.json is PROTECTED and never merged (a human reviews it), unless
    specs/ck.json "land": {"allow_paths": [...]} lists the paths, or "allow_vendored":
    true lets through the .claude/ copies `ck vendor` renders from the landed commit's
    plugin/ (exactly, by this ck). Allowed paths
    the target can't write (Claude Code's Bash sandbox keeps the main checkout's
    .claude/ read-only) are PROTECTED too: land those attended, outside the sandbox.
    Exit codes: 0 ok, 1 a task RED, 2 a CONFLICT, 3 busy/missing/protected/failed.
    """
    root = _root()
    name = _spec_name(spec)
    scopes: dict = {}
    if len(tasks) == 1 and re.fullmatch(r"arbiter\d+", str(tasks[0])):
        _land_spec_edit(root, name, str(tasks[0]), into, do_gate, as_json)
        return
    try:
        integ = wt.integration_branch(name)
        use_integ = wt.branch_exists(root, integ) and wt.checkout_of(root, integ) is not None
        target_branch = into or (integ if use_integ else wt.current_branch(root))
        target = wt.checkout_of(root, target_branch)
        result = wt.land(
            root,
            name,
            list(tasks),
            into=target_branch,
            gate=_gate_fn(name, scopes) if do_gate else None,
            install=install_command(load_config(target or root), target or root) if do_install else None,
            keep=keep,
            release_claims=release_claims,
            priority=_priority(target, name) if target else {},
        )
    except wt.WorktreeError as e:
        if as_json:
            click.echo(json.dumps({"error": str(e), "tasks": []}, indent=2))
        else:
            click.echo(f"❌ {e}")
        sys.exit(3)
    for item in result["tasks"]:
        if str(item["task"]) in scopes:
            item["gateTasks"] = list(scopes[str(item["task"])])
    if progress_run:
        result = _record_landing(name, progress_run, result)
    if as_json:
        click.echo(json.dumps(result, indent=2))
    else:
        for item in result["tasks"]:
            click.echo(wt.Landed(**item).line())
        gates = result["gates"]
        if gates:
            click.echo(f"{len(gates)} gate run(s){' (bisected)' if result['bisected'] else ''}")
    states = {t["state"] for t in result["tasks"]}
    if states & {"BUSY", "ERROR", "MISSING", "PROTECTED"}:
        sys.exit(3)
    if "CONFLICT" in states:
        sys.exit(2)
    if "RED" in states:
        sys.exit(1)


@worktree.command("approve")
@click.argument("spec")
@click.argument("task")
@click.option("--into", help="Target branch (default: integrate/SPEC if it exists, else the main checkout's branch)")
def approve_cmd(spec, task, into):
    """Approve landing TASK's protected files (needs a real terminal; only I can type the code).

    \b
    Prints the protected files the task changes and a random 6-character code. Type the code to
    land the task with those files; anything else, or a stdin/stdout that is not a terminal,
    refuses with exit 2 and changes nothing. There is no --json and no code on the command line.
    """
    import secrets
    from .. import protect

    stdin_tty, stdout_tty = sys.stdin.isatty(), sys.stdout.isatty()
    if not (stdin_tty and stdout_tty):
        click.echo("❌ refused: approval needs a real terminal on stdin and stdout")
        sys.exit(2)
    root = _root()
    name = _spec_name(spec)
    scopes: dict = {}
    try:
        integ = wt.integration_branch(name)
        target_branch = into or (integ if wt.branch_exists(root, integ) else wt.current_branch(root))
        target = wt.checkout_of(root, target_branch)
        if target is None:
            raise wt.WorktreeError(f"branch {target_branch} is not checked out anywhere")
        base = wt.git(target, "rev-parse", "HEAD").stdout.strip()
        branch = wt.task_branch(name, task)
        if not wt.branch_exists(root, branch):
            raise wt.WorktreeError(f"no branch {branch}")
        files, _, _ = wt.blocked_protected(root, base, branch, target)
        if target_branch.startswith("integrate/") and protect.read_approved_state(root, name, f"refs/heads/{target_branch}") is None:
            raise wt.WorktreeError(f"the approved state for {target_branch} is missing or unreadable; nothing can be recorded")
        tip = wt.git(root, "rev-parse", branch).stdout.strip()
    except (wt.WorktreeError, OSError) as e:
        click.echo(f"❌ refused: {e}")
        sys.exit(2)
    if not files:
        click.echo(f"❌ refused: task {task} changes no protected files that need approval")
        sys.exit(2)
    code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
    click.echo(f"Task {task} of {name} changes protected files:")
    for f in files:
        click.echo(f"  {f}")
    click.echo(f"To approve landing them (branch tip {tip[:10]}) on {target_branch}, type the code {code}:")
    typed = sys.stdin.readline()
    if not protect.approval_decision(stdin_tty, stdout_tty, typed, code):
        click.echo("❌ refused: the code did not match; nothing landed")
        sys.exit(2)
    try:
        if wt.git(root, "rev-parse", branch).stdout.strip() != tip:
            click.echo(f"❌ refused: {branch} changed after the prompt (was {tip[:10]}); nothing landed")
            sys.exit(2)
        # keep: the task branch stays as the record of exactly what I approved.
        result = wt.land(root, name, [task], into=target_branch, approved={task: files}, keep=True)
    except (wt.WorktreeError, OSError) as e:
        click.echo(f"❌ {e}")
        sys.exit(3)
    for item in result["tasks"]:
        click.echo(wt.Landed(**item).line())
    states = {t["state"] for t in result["tasks"]}
    if states != {"MERGED"}:
        sys.exit(3)


@worktree.command("status")
@click.argument("spec")
@click.option("--json", "as_json", is_flag=True)
def status_cmd(spec, as_json):
    """List SPEC's task worktrees: claimed, uncommitted changes, commits ahead."""
    outcomes = wt.status(_root(), _spec_name(spec))
    if not outcomes and not as_json:
        click.echo("No task worktrees.")
        return
    _emit(outcomes, as_json, bad_states=())


@worktree.command("report")
@click.argument("spec")
@click.option("--into", help="Target branch (default: the main checkout's branch)")
@click.option("--json", "as_json", is_flag=True)
def report_cmd(spec, into, as_json):
    """What landed, from git: merged / done / failed / blocked / unstarted tasks of SPEC.

    \b
    merged:    a merge commit on the target names the task branch
    done:      Done in tasks.md on the target, no merge commit (earlier run)
    failed:    the task branch has commits that never landed
    blocked:   a dependency is not Done on the target ("on")
    unstarted: ready, but nothing was committed for it
    needs input: parked with `ck worktree park`; waits for `ck worktree resolve`
    Each task is in exactly one list. Agent claims are not consulted; an
    orchestrator adds its agents' reasons to this as annotations.
    """
    try:
        result = wt.report(_root(), _spec_name(spec), into=into)
    except wt.WorktreeError as e:
        if as_json:
            click.echo(json.dumps({"error": str(e)}, indent=2))
        else:
            click.echo(f"❌ {e}")
        sys.exit(3)
    if as_json:
        click.echo(json.dumps(result, indent=2))
        return
    click.echo(f"Report for {result['spec']} on {result['into']} ({result['head'][:10]}):")
    for key in ("merged", "done", "failed", "blocked", "unstarted"):
        items = result[key]
        shown = ", ".join(f"{e['task']} (on {', '.join(e['on'])})" if key == "blocked" else e["task"] for e in items)
        click.echo(f"  {key} {len(items)}{': ' + shown if shown else ''}")
    waiting = result.get("needsInput", [])
    if waiting:
        # Unindented on purpose: a notification message and this line must not share a 12-character window.
        click.echo(f"needs input {len(waiting)}: " + ", ".join(f"{e['task']} ({e['decision']})" for e in waiting))
        for e in waiting:
            click.echo(f"    task {e['task']} ({e['file']}, {e['kind']}):")
            click.echo(f"      test: {e['test']}")
            click.echo(f"      requirement: {e['requirement']}")
        click.echo("    Answer with `ck worktree resolve <spec> <N>` (answer JSON on stdin), then run the spec again.")


def _read_stdin_object(what: str) -> dict:
    """The JSON object on stdin, or exit 3 with a message."""
    try:
        data = json.loads(sys.stdin.read())
    except ValueError as e:
        click.echo(f"❌ {what}: stdin is not valid JSON ({e})")
        sys.exit(3)
    if not isinstance(data, dict):
        click.echo(f"❌ {what}: stdin must be a JSON object")
        sys.exit(3)
    return data


@worktree.command("park")
@click.argument("spec")
@click.argument("task")
@click.option("--no-notify", is_flag=True, help="Write the park note without sending a notification")
@click.option("--json", "as_json", is_flag=True)
def park_cmd(spec, task, no_notify, as_json):
    """Park TASK as needing my decision: write the note, send one notification.

    \b
    Reads {"file", "kind", "test", "requirement", "decision"} as JSON on stdin.
    The notification (run.notify_command) names the spec and task only, never
    the quoted text. Exits 0 once the note is written, even if the notification
    failed; exits 3 when the note cannot be written or stdin is not valid JSON.
    Inside `ck run` (CK_RUN_NOTIFY=parent) ck run's own process sends it.
    """
    from .. import agents as ag
    from .. import notify

    root = _root()
    name = _spec_name(spec)
    note = _read_stdin_object("park")
    try:
        path = wt.park(root, name, task, note)
    except wt.WorktreeError as e:
        click.echo(f"❌ {e}")
        sys.exit(3)
    if no_notify:
        status, detail = "skipped", "--no-notify"
    elif os.environ.get("CK_RUN_NOTIFY") == "parent":
        status, detail = "deferred", "ck run sends it"
    else:
        try:
            command = ag.resolve(root)["roles"]["run"]["notify_command"]
        except ag.AgentConfigError as e:
            command = None
            outcome = notify.NotifyOutcome("failed", f"cannot read run.notify_command: {e}")
        else:
            outcome = notify.send(command, notify.notify_message(name, task), root)
        status, detail = outcome.status, outcome.detail
    _record_progress(name, None, [("park", {"task": task})])
    result = {"parked": True, "note": str(path), "notification": status, "detail": detail}
    if as_json:
        click.echo(json.dumps(result, indent=2))
    else:
        click.echo(f"parked {name} task {task}: {path}")
        click.echo(f"notification: {status}" + (f" ({detail})" if detail else ""))


@worktree.command("resolve")
@click.argument("spec")
@click.argument("task")
@click.option("--json", "as_json", is_flag=True)
def resolve_cmd(spec, task, as_json):
    """Record my answer for a parked TASK, clear its park note.

    Reads {"answer": "..."} as JSON on stdin. Every later attempt of the task
    reads the decision note first.
    """
    root = _root()
    name = _spec_name(spec)
    data = _read_stdin_object("resolve")
    answer = data.get("answer")
    if not isinstance(answer, str) or not answer.strip():
        click.echo("❌ resolve: stdin must be {\"answer\": \"<text>\"}")
        sys.exit(3)
    try:
        had = task in wt.parked(root, name)
        path = wt.resolve(root, name, task, answer)
    except wt.WorktreeError as e:
        click.echo(f"❌ {e}")
        sys.exit(3)
    if had:
        _record_progress(name, None, [("unpark", {"task": task})])
    result = {"resolved": True, "decisionNote": str(path), "hadParkNote": bool(had)}
    if as_json:
        click.echo(json.dumps(result, indent=2))
    else:
        click.echo(f"resolved {name} task {task}: {path}")


def _relink_commands(project: Path, spec: str, do_apply: bool, commit: bool, as_json: bool) -> None:
    """`ck relink SPEC --commands`: add the **Dependencies:** edges a test task's commands need (12.2). Cyclic edges are
    refused and reported; a second run changes nothing. Exit 1 when an edge was refused or the commit failed."""
    import subprocess

    from .. import relink as rl
    from ..graph import build_graph
    from ..hooks._shared.spec_parser import parse_tasks_text

    spec_dir = _spec_dir(project, spec)
    tasks_md = spec_dir / "tasks.md"
    try:
        raw = tasks_md.read_bytes()  # bytes, so CRLF endings and everything else outside the edges stay as they are
    except OSError as e:
        click.echo(f"❌ cannot read {tasks_md}: {e}")
        sys.exit(2)
    text = raw.decode("utf-8")
    tasks = {t.num: t for t in parse_tasks_text(text)}
    r = rl.plan_command_relink(build_graph(project, spec_dir), tasks)
    new_text = rl.apply_command_relink(text, r)
    out = {**r.to_dict(), "applied": False}
    if do_apply and r.adds:
        tasks_md.write_bytes(new_text.encode("utf-8"))
        out["applied"] = True
        if commit:
            rel = os.path.relpath(tasks_md, project)
            msg = f"relink: add command dependency edges ({spec_dir.name})"
            res = subprocess.run(["git", "-C", str(project), "commit", "-q", "-m", msg, "--", rel], capture_output=True, text=True)
            out["committed"] = res.returncode == 0
            if res.returncode != 0:
                out["commitError"] = (res.stderr or res.stdout).strip()[-400:]
    if as_json:
        click.echo(json.dumps(out, indent=2))
    else:
        if not r.adds and not r.refused:
            click.echo("no command edges are missing: nothing to relink")
        for a in out["adds"]:
            click.echo(f"  Task {a['task']} depends on Task {a['dependsOn']} (provides `{a['command']}`)")
        for item in r.refused:
            click.echo(f"  refused: {item['message']}")
        if r.adds:
            click.echo("  written to tasks.md" + (" and committed" if out.get("committed") else "") if out["applied"]
                       else "  (dry run: add --apply to write it)")
    sys.exit(1 if r.refused or out.get("commitError") else 0)


@click.command()
@click.argument("spec")
@click.argument("task", required=False)
@click.option("--commands", is_flag=True, help="Instead: add the dependency edges that test commands need (a test invokes a command another task provides). TASK is not needed")
@click.option("--apply", "do_apply", is_flag=True, help="Write the relinked tasks.md (default: show the edits only)")
@click.option("--commit", is_flag=True, help="With --apply: commit tasks.md on the current branch")
@click.option("--json", "as_json", is_flag=True, help="Machine-readable result")
def relink(spec: str, task, do_apply: bool, commit: bool, as_json: bool, commands: bool):
    """Break TASK's verify-order cycle in SPEC's tasks.md, the way `ck lint` suggests.

    TASK becomes a foundation task: the test task whose tests need a later task verifies that later
    task instead, and TASK's Verify commands that run those tests are dropped. Refused (exit 1) when
    nothing would verify TASK afterwards, or when the relinked plan still has a cycle at TASK.
    Exit 0 when relinked (or, without --apply, when a relink is possible).

    With --commands (no TASK), adds the **Dependencies:** edges that test commands need instead.
    """
    import subprocess

    from .. import relink as rl
    from ..lint import verify_file_cycles, verify_order_cycles
    from ..hooks._shared.spec_parser import parse_tasks_text

    project = Path.cwd()
    if commands:
        _relink_commands(project, spec, do_apply, commit, as_json)
        return
    if task is None:
        raise click.UsageError("TASK is required unless --commands is given")
    tasks_md = _spec_dir(project, spec) / "tasks.md"
    try:
        text = tasks_md.read_text(encoding="utf-8")
    except OSError as e:
        click.echo(f"❌ cannot read {tasks_md}: {e}")
        sys.exit(2)
    config = load_config(project)
    new_text, r = rl.relink_text(text, project, config, task)
    out = r.to_dict()
    if r.fixable:
        after = {t.num: t for t in parse_tasks_text(new_text)}
        left = [c for c in verify_order_cycles(after, project, config) + verify_file_cycles(after, config) if str(c.get("task")) == str(task)]
        if left:
            r.fixable = False
            out.update(fixable=False, reason=f"the relinked plan still has a cycle at Task {task}: {left[0].get('message')}")
    out["applied"] = False
    if r.fixable and do_apply:
        tasks_md.write_text(new_text, encoding="utf-8")
        out["applied"] = True
        if commit:
            rel = os.path.relpath(tasks_md, project)
            msg = f"relink: break Task {task}'s verify-order cycle ({spec})"
            res = subprocess.run(["git", "-C", str(project), "commit", "-q", "-m", msg, "--", rel], capture_output=True, text=True)
            out["committed"] = res.returncode == 0
            if res.returncode != 0:
                out["commitError"] = (res.stderr or res.stdout).strip()[-400:]
    if as_json:
        click.echo(json.dumps(out, indent=2))
    else:
        click.echo(f"Task {task}: {out['reason']}")
        for c in out["cycles"]:
            click.echo(f"  cycle: {c['message']}")
        if out["fixable"]:
            for n, v in out["verifiedBy"].items():
                click.echo(f"  Task {n} Verified by: {', '.join('Task ' + x for x in v) or 'None'}")
            for n, v in out["verifies"].items():
                click.echo(f"  Task {n} Verifies: {', '.join('Task ' + x for x in v) or 'None'}")
            for n, v in out["verify"].items():
                click.echo(f"  Task {n} Verify: {' '.join('`' + c + '`' for c in v)}")
            click.echo("  written to tasks.md" + (" and committed" if out.get("committed") else "") if out["applied"] else "  (dry run: add --apply to write it)")
    sys.exit(0 if out["fixable"] and (out["applied"] or not do_apply) and not out.get("commitError") else 1)
