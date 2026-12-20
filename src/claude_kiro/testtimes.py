"""Per-test durations (issue #23): recorded by `ck gate`, read by `ck tests slowest` and `ck tests shard`.

The file is `<git-common-dir>/ck/test-times.tsv`, one `node<TAB>seconds` line per test, sorted by node. It lives in
git's common directory, beside ck's other state, so a gate leaves the working tree clean (TC-74) and every worktree
of the repository (task worktrees included) builds one shared record. A merge keeps the latest measurement of every
test that ran and leaves the others untouched (a test that did not run this time still has its last time). Projects
that want the times in git copy the file into the repository and pass it with `--times` (e.g. in CI).
"""

import json
import os
import tempfile
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

TIMES_FILE = Path("ck") / "test-times.tsv"  # under the git common dir
FALLBACK_FILE = Path(".ck") / "test-times.tsv"  # outside a git repository
HEADER = "# ck test times: node<TAB>seconds (setup + call + teardown), latest run per test\n"


def times_path(project_dir: Path) -> Path:
    """The timings file for the repository containing `project_dir`: `<git-common-dir>/ck/test-times.tsv`.

    Outside a git repository it is `<project_dir>/.ck/test-times.tsv`."""
    import subprocess

    try:
        out = subprocess.run(["git", "-C", str(project_dir), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                             capture_output=True, text=True, timeout=30)
        common = out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        common = ""
    if common and Path(common).is_dir():
        return Path(common) / TIMES_FILE
    return Path(project_dir) / FALLBACK_FILE


def read_times(path: Path) -> Dict[str, float]:
    """`node -> seconds` from the timings file; a missing or unreadable file is empty, bad lines are skipped."""
    rows: Dict[str, float] = {}
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return rows
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        node, sep, seconds = line.rpartition("\t")
        if not sep or not node:
            continue
        try:
            value = float(seconds)
        except ValueError:
            continue
        if value >= 0:
            rows[node] = value
    return rows


def read_report_times(report: Path) -> Dict[str, float]:
    """The `kind: time` lines the gate's pytest plugin wrote to its report file."""
    rows: Dict[str, float] = {}
    try:
        text = Path(report).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return rows
    for raw in text.splitlines():
        try:
            obj = json.loads(raw) if raw.strip() else None
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("kind") == "time" and obj.get("node"):
            seconds = obj.get("seconds")
            if isinstance(seconds, (int, float)) and seconds >= 0:
                rows[str(obj["node"])] = float(seconds)
    return rows


def merge_times(path: Path, measured: Mapping[str, float]) -> Optional[str]:
    """Write `measured` over the timings file under a lock, atomically. Returns a problem text, never raises."""
    if not measured:
        return None
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        lock = path.with_name(path.name + ".lock")
        with open(lock, "a") as fh:
            try:
                import fcntl

                fcntl.flock(fh, fcntl.LOCK_EX)
            except (ImportError, OSError):  # no flock (Windows) or a filesystem without locks: write anyway
                pass
            rows = read_times(path)
            rows.update(measured)
            body = HEADER + "".join(f"{node}\t{rows[node]:.4f}\n" for node in sorted(rows))
            fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".test-times-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as out:
                    out.write(body)
                os.replace(tmp, path)
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
    except OSError as e:
        return f"could not record test times in {path}: {e}"
    return None


def slowest(rows: Mapping[str, float], count: int) -> List[Tuple[str, float]]:
    """The `count` slowest tests, slowest first (ties by node, so the order is stable)."""
    ordered = sorted(rows.items(), key=lambda kv: (-kv[1], kv[0]))
    return ordered[:max(count, 0)]


def node_ids(lines: Iterable[str]) -> List[str]:
    """Test node IDs from text such as `pytest --collect-only -q` output: lines naming a test (`path::name`).

    Summary lines, blanks and duplicates are dropped; the input order is kept."""
    seen: Dict[str, None] = {}
    for line in lines:
        node = line.strip()
        if not node or "::" not in node or " " in node.split("::", 1)[0]:
            continue
        seen.setdefault(node, None)
    return list(seen)


def plan_shards(nodes: Sequence[str], rows: Mapping[str, float], count: int) -> Tuple[List[List[str]], List[float], int]:
    """Split `nodes` into `count` shards by recorded time.

    Tests with a time are dealt slowest first, each to the shard with the least total so far (LPT; ties go to the
    lower shard). Tests with no recorded time go round-robin in input order. Each shard keeps the input order.
    Returns (shards, expected seconds per shard, number of tests with no time)."""
    if count < 1:
        raise ValueError("count must be at least 1")
    known = [n for n in nodes if n in rows]
    unknown = [n for n in nodes if n not in rows]
    owner: Dict[str, int] = {}
    totals = [0.0] * count
    for node in sorted(known, key=lambda n: (-rows[n], n)):
        target = min(range(count), key=lambda i: (totals[i], i))
        owner[node] = target
        totals[target] += rows[node]
    for i, node in enumerate(unknown):
        owner[node] = i % count
    shards: List[List[str]] = [[] for _ in range(count)]
    for node in nodes:
        shards[owner[node]].append(node)
    return shards, [round(t, 4) for t in totals], len(unknown)
