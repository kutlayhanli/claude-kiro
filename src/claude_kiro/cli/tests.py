"""`ck tests slowest|shard` (issue #23): per-test durations that `ck gate` records, and time-balanced shards."""

import json
import sys
from pathlib import Path
from typing import Optional

import click

from .. import testtimes as tt


@click.group("tests")
def tests():
    """Per-test durations recorded by `ck gate`, and test shards balanced by them."""


def _times_path(times_file: Optional[str]) -> Path:
    return Path(times_file) if times_file else tt.times_path(Path.cwd())


@tests.command("slowest")
@click.option("-n", "count", type=click.IntRange(min=1), default=20, show_default=True, help="How many tests to list")
@click.option("--times", "times_file", default=None, help="Timings file (default: <main checkout>/.ck/test-times.tsv)")
@click.option("--json", "as_json", is_flag=True, help="Print {slowest: [{node, seconds}], total_seconds, tests, file}")
def slowest_cmd(count: int, times_file: Optional[str], as_json: bool):
    """The slowest recorded tests and the total: one long test sets the floor for any shard."""
    path = _times_path(times_file)
    rows = tt.read_times(path)
    top = tt.slowest(rows, count)
    total = round(sum(rows.values()), 4)
    if as_json:
        click.echo(json.dumps({"slowest": [{"node": n, "seconds": s} for n, s in top], "total_seconds": total,
                               "tests": len(rows), "file": str(path)}, indent=2))
        return
    if not rows:
        click.echo(f"No test times recorded in {path} yet. `ck gate` records them on every pytest verify command.")
        return
    click.echo(f"{len(rows)} tests, {total:.1f}s in total ({path}). Slowest {len(top)}:")
    for node, seconds in top:
        click.echo(f"  {seconds:8.1f}s  {node}")


@tests.command("shard")
@click.option("--of", "count", type=int, required=True, help="Number of shards")
@click.option("--index", type=int, required=True, help="This shard, 0-based")
@click.option("--from", "source", default="-", show_default=True,
              help="File of test node IDs, or - for stdin (e.g. `pytest --collect-only -q` output)")
@click.option("--times", "times_file", default=None, help="Timings file (default: <main checkout>/.ck/test-times.tsv)")
@click.option("--json", "as_json", is_flag=True,
              help="Print {nodes, index, of, expected_seconds (every shard), unknown}")
def shard_cmd(count: int, index: int, source: str, times_file: Optional[str], as_json: bool):
    """Print this shard's test node IDs, one per line, balanced by recorded time.

    Slowest tests go first, each to the shard with the least total so far; tests with no recorded time go
    round-robin. Every shard gets the same plan, so N jobs with --index 0..N-1 run each test exactly once:

        pytest --collect-only -q | ck tests shard --of 6 --index $I | xargs pytest -q
    """
    if count < 1:
        raise click.UsageError("--of must be at least 1")
    if not 0 <= index < count:
        raise click.UsageError(f"--index must be between 0 and {count - 1} for --of {count}")
    if source == "-":
        text = sys.stdin.read()
    else:
        try:
            text = Path(source).read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            raise click.UsageError(f"cannot read {source}: {e}")
    nodes = tt.node_ids(text.splitlines())
    shards, expected, unknown = tt.plan_shards(nodes, tt.read_times(_times_path(times_file)), count)
    if as_json:
        click.echo(json.dumps({"nodes": shards[index], "index": index, "of": count, "expected_seconds": expected,
                               "unknown": unknown}, indent=2))
        return
    for node in shards[index]:
        click.echo(node)
