"""Per-test durations from `ck gate`, `ck tests slowest` and `ck tests shard` (issue #23).

Everything runs the real ck CLI in a subprocess on real git repos with real pytest.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from unattended_helpers import ALL_DONE, attr_project, ck_json, ck_text, commit_all


def times_file(root: Path) -> Path:
    return root / ".git" / "ck" / "test-times.tsv"


def read_times(root: Path) -> dict:
    rows = {}
    for line in times_file(root).read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        node, seconds = line.split("\t")
        rows[node] = float(seconds)
    return rows


def by_name(times: dict, name: str) -> float:
    hits = [v for k, v in times.items() if k.endswith("::" + name)]
    assert len(hits) == 1, (name, times)
    return hits[0]


def write_times(root: Path, rows: dict) -> None:
    times_file(root).parent.mkdir(parents=True, exist_ok=True)
    times_file(root).write_text("".join(f"{n}\t{s}\n" for n, s in rows.items()))


# --------------------------------------------------------------------------- recording


def test_gate_records_every_tests_duration_passing_and_failing(tmp_path):
    root = attr_project(tmp_path, statuses=ALL_DONE,
                        tests={"test_tc1_slow": "sleep:0.4", "test_tc2_quick": "pass", "test_tc3_broken": "fail"})
    code, _, _ = ck_json(root, "gate", "demo", "--json")
    assert code == 1  # the failing test makes the gate red; its time is still recorded
    times = read_times(root)
    assert by_name(times, "test_tc1_slow") >= 0.4
    assert by_name(times, "test_tc2_quick") < 0.4
    assert by_name(times, "test_tc3_broken") >= 0.0


def test_a_later_gate_updates_times_it_ran_and_keeps_the_others(tmp_path):
    root = attr_project(tmp_path, statuses=ALL_DONE, tests={"test_tc1_a": "pass", "test_tc2_b": "pass"})
    ck_json(root, "gate", "demo", "--json")
    first = read_times(root)
    node_b = next(k for k in first if k.endswith("::test_tc2_b"))
    rows = dict(first)
    rows[node_b] = 99.0
    rows["tests/test_gone.py::test_removed"] = 7.5  # a test the next run does not collect
    write_times(root, rows)
    ck_json(root, "gate", "demo", "--json", "--no-reuse")
    after = read_times(root)
    assert after[node_b] < 99.0, "the measured time replaces the old one"
    assert after["tests/test_gone.py::test_removed"] == 7.5, "tests that did not run keep their time"


def test_times_are_recorded_under_xdist(tmp_path):
    pytest.importorskip("xdist")
    root = attr_project(tmp_path, statuses=ALL_DONE, tests={"test_tc1_slow": "sleep:0.3", "test_tc2_quick": "pass"},
                        config={"verify": ["python -m pytest -q -p no:cacheprovider -n 2 tests"]})
    code, obj, err = ck_json(root, "gate", "demo", "--json")
    assert isinstance(obj, dict), err[-800:]
    # The demo fixture's other tasks have no test files, so the whole gate is red; the xdist command itself passes.
    xdist_check = next(c for c in obj["checks"] if "-n 2" in c["name"])
    assert xdist_check["ok"], xdist_check
    times = read_times(root)
    assert by_name(times, "test_tc1_slow") >= 0.3
    assert by_name(times, "test_tc2_quick") < 0.3


# --------------------------------------------------------------------------- slowest


def test_slowest_lists_the_slowest_recorded_tests_and_the_total(tmp_path):
    root = attr_project(tmp_path, statuses=ALL_DONE, tests={})
    write_times(root, {"t.py::a": 1.0, "t.py::b": 53.0, "t.py::c": 2.5})
    code, obj, err = ck_json(root, "tests", "slowest", "-n", "2", "--json")
    assert code == 0, err
    assert [row["node"] for row in obj["slowest"]] == ["t.py::b", "t.py::c"]
    assert obj["total_seconds"] == pytest.approx(56.5)
    assert obj["tests"] == 3
    code, text, _ = ck_text(root, "tests", "slowest", "-n", "1")
    assert code == 0 and "t.py::b" in text and "53.0" in text and "t.py::a" not in text


def test_slowest_without_timings_says_how_to_get_them(tmp_path):
    root = attr_project(tmp_path, statuses=ALL_DONE, tests={})
    code, text, _ = ck_text(root, "tests", "slowest")
    assert code == 0
    assert "ck gate" in text


# --------------------------------------------------------------------------- shard


def shard(root: Path, of: int, index: int, nodes, *extra):
    return ck_text(root, "tests", "shard", "--of", str(of), "--index", str(index), *extra,
                   input="".join(f"{n}\n" for n in nodes))


def test_shard_deals_slowest_first_to_the_least_loaded_shard_and_unknown_tests_round_robin(tmp_path):
    root = attr_project(tmp_path, statuses=ALL_DONE, tests={})
    write_times(root, {"t.py::a": 10, "t.py::b": 6, "t.py::c": 5, "t.py::d": 4})
    nodes = ["t.py::d", "t.py::a", "t.py::x", "t.py::c", "t.py::b", "t.py::y"]
    shards = []
    for index in (0, 1):
        code, out, err = shard(root, 2, index, nodes)
        assert code == 0, err
        shards.append(out.split())
    # LPT: a(10)->0, b(6)->1, c(5)->1 (6<10), d(4)->0 (10<11); unknown x, y round-robin in input order.
    assert sorted(shards[0]) == ["t.py::a", "t.py::d", "t.py::x"]
    assert sorted(shards[1]) == ["t.py::b", "t.py::c", "t.py::y"]
    # Each shard keeps the input order, so a run reads naturally.
    assert shards[0] == ["t.py::d", "t.py::a", "t.py::x"]


def test_shard_reads_pytest_collect_only_output_and_covers_every_test_once(tmp_path):
    root = attr_project(tmp_path, statuses=ALL_DONE,
                        tests={f"test_tc{i}_n{i}": "pass" for i in range(1, 8)})
    collect = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", "tests"],
                             cwd=root, capture_output=True, text=True)
    assert collect.returncode == 0, collect.stdout + collect.stderr
    listed = [line for line in collect.stdout.splitlines() if "::" in line]
    assert len(listed) == 7
    seen = []
    for index in range(3):
        code, out, err = ck_text(root, "tests", "shard", "--of", "3", "--index", str(index), input=collect.stdout)
        assert code == 0, err
        part = out.split()
        assert part, f"shard {index} is empty"
        seen += part
    assert sorted(seen) == sorted(listed)


def test_shard_json_reports_each_shards_expected_seconds(tmp_path):
    root = attr_project(tmp_path, statuses=ALL_DONE, tests={})
    write_times(root, {"t.py::a": 10, "t.py::b": 6, "t.py::c": 5})
    code, obj, err = ck_json(root, "tests", "shard", "--of", "2", "--index", "1", "--json",
                             input="t.py::a\nt.py::b\nt.py::c\nt.py::new\n")
    assert code == 0, err
    assert obj["nodes"] == ["t.py::b", "t.py::c"]
    assert obj["expected_seconds"] == [10.0, 11.0]
    assert obj["unknown"] == 1


@pytest.mark.parametrize("args", [["--of", "0", "--index", "0"], ["--of", "2", "--index", "2"],
                                  ["--of", "2", "--index", "-1"]])
def test_shard_refuses_an_impossible_split(tmp_path, args):
    root = attr_project(tmp_path, statuses=ALL_DONE, tests={})
    code, _, err = ck_text(root, "tests", "shard", *args, input="t.py::a\n")
    assert code == 2
    assert "--of" in err or "--index" in err


def test_recording_leaves_the_working_tree_clean(tmp_path):
    """TC-74's invariant: a gate leaves `git status` empty, so the times live in git's common dir."""
    root = attr_project(tmp_path, statuses=ALL_DONE, tests={"test_tc1_a": "pass"})
    ck_json(root, "gate", "demo", "--json")
    assert times_file(root).is_file()
    status = subprocess.run(["git", "-C", str(root), "status", "--porcelain"], capture_output=True, text=True)
    assert status.stdout.strip() == ""


def test_slowest_and_shard_read_a_committed_copy_with_times(tmp_path):
    root = attr_project(tmp_path, statuses=ALL_DONE, tests={})
    committed = root / "ci-test-times.tsv"
    committed.write_text("t.py::a\t3\nt.py::b\t1\n")
    code, obj, err = ck_json(root, "tests", "slowest", "--times", str(committed), "--json")
    assert code == 0, err
    assert [r["node"] for r in obj["slowest"]] == ["t.py::a", "t.py::b"]
    code, out, err = ck_text(root, "tests", "shard", "--of", "2", "--index", "0", "--times", str(committed),
                             input="t.py::a\nt.py::b\n")
    assert code == 0 and out.split() == ["t.py::a"], err
