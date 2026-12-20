"""TC-88 (NFR-3, 6.6): the research hook's overhead, measured on the real shim and vendored-command processes.

Serial: a timing budget, run in the separate `-m serial` verify step, not under `-n auto` load.

Two commands are measured, each as a real child process:
- the plugin shim `plugin/bin/ck-research-hook --hook research-ledger --plugin-hook` (what `plugin/hooks/hooks.json` runs);
- the vendored `command` of the `research-ledger` entries of `HOOK_SETTINGS` (what `ck init` writes), run by `sh -c`.

Both reach `ck` through a `ck` script on PATH that runs `python -m claude_kiro.cli`, the same entry `ck --version` is timed
through for the baseline (`eta_helpers.baseline_startup_s`). `claude_kiro` is imported only inside test bodies, so the file
collects before the feature exists and fails for the right reason: the shim and the `command` do not exist yet.

Active run: 20 PreToolUse + PostToolUse calls (20 pairs, 40 timed calls); the median per call, minus the baseline, is under
200 ms. No run: 20 `Read` payloads per command exit 0, write nothing, and the median call is below the baseline itself, so
the shell guard starts no Python.
"""

from __future__ import annotations

import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Sequence

import pytest

import eta_helpers as eh
import research_helpers as rh

REPO = Path(__file__).resolve().parent.parent
SHIM = REPO / "plugin" / "bin" / "ck-research-hook"
CALLS = 20
ADDED_BUDGET_S = 0.200


def _fake_ck_dir(base: Path) -> Path:
    """A directory with a `ck` that runs the checkout's own CLI, as an installed `ck` would."""
    d = base / "fake-bin"
    d.mkdir(parents=True, exist_ok=True)
    ck = d / "ck"
    ck.write_text(f'#!/bin/sh\nexec "{sys.executable}" -m claude_kiro.cli "$@"\n')
    ck.chmod(0o755)
    return d


def _vendored_command(event: str) -> str:
    from claude_kiro.cli.runner import HOOK_SETTINGS

    found = [s for s in HOOK_SETTINGS if s["hook"] == "research-ledger" and s["event"] == event and s.get("command")]
    assert found, f"HOOK_SETTINGS has no research-ledger {event} entry carrying a guarded `command`"
    return found[0]["command"]


def _shim_available() -> None:
    assert SHIM.is_file() and os.access(SHIM, os.X_OK), f"the plugin shim {SHIM} does not exist or is not executable"


class _Runner:
    """Runs one hook command as a child process with CLAUDE_PROJECT_DIR set and the repo as cwd."""

    def __init__(self, project: rh.ResearchProject, bin_dir: Path):
        self.project = project
        self.env = {**os.environ, **project.env, "CLAUDE_PROJECT_DIR": str(project.root), "CLAUDE_PLUGIN_ROOT": str(REPO / "plugin"),
                    "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", "")}

    def shim(self, payload: dict) -> subprocess.CompletedProcess:
        _shim_available()
        return self._run([str(SHIM), "--hook", "research-ledger", "--plugin-hook"], payload)

    def vendored(self, event: str, payload: dict) -> subprocess.CompletedProcess:
        return self._run(["/bin/sh", "-c", _vendored_command(event)], payload)

    def _run(self, argv: Sequence[str], payload: dict) -> subprocess.CompletedProcess:
        return subprocess.run(list(argv), input=json.dumps(payload), capture_output=True, text=True, cwd=self.project.root,
                              env=self.env, timeout=120)


def _timed(fn, *args) -> float:
    t0 = time.perf_counter()
    done = fn(*args)
    elapsed = time.perf_counter() - t0
    assert done.returncode == 0, (done.returncode, done.stdout, done.stderr)
    return elapsed


@pytest.mark.serial
def test_tc88_active_run_adds_under_200_ms_per_call_through_both_commands(tmp_path):
    project = rh.research_project(tmp_path, tasks=[rh.RTask("R1", cap=100)], run_call_cap=1000)
    info = rh.begin_run(project)
    runner = _Runner(project, _fake_ck_dir(tmp_path))
    agent = "agent-0001"
    bind = rh._payload(project, "PreToolUse", "Read", {"file_path": info.tickets["R1"]["researcher"]}, agent_id=agent,
                       tool_use_id=project.next_tool_use_id())
    assert runner.vendored("PreToolUse", bind).returncode == 0
    baseline = eh.baseline_startup_s()

    def pair(i: int, label: str) -> List[dict]:
        url = f"https://example.test/{label}/{i}"
        tuid = project.next_tool_use_id()
        tool_input = rh._tool_input("WebFetch", url, None)
        return [rh._payload(project, "PreToolUse", "WebFetch", tool_input, agent_id=agent, tool_use_id=tuid),
                rh._payload(project, "PostToolUse", "WebFetch", tool_input, agent_id=agent, tool_use_id=tuid,
                            tool_response=rh.fetch_response(url))]

    shim_times: List[float] = []
    vendored_times: List[float] = []
    for i in range(CALLS):
        pre, post = pair(i, "shim")
        shim_times += [_timed(runner.shim, pre), _timed(runner.shim, post)]
        pre, post = pair(i, "vendored")
        vendored_times += [_timed(runner.vendored, "PreToolUse", pre), _timed(runner.vendored, "PostToolUse", post)]

    events = rh._jsonl(info.ledger)
    assert sum(1 for e in events if e.get("event") == "call") >= 2 * CALLS, "the measured calls did not reach the ledger"
    for name, times in (("plugin shim", shim_times), ("vendored command", vendored_times)):
        added = statistics.median(times) - baseline
        assert added < ADDED_BUDGET_S, (name, statistics.median(times), baseline, added)


@pytest.mark.serial
def test_tc88_no_run_read_writes_nothing_and_starts_no_python_through_both_commands(tmp_path):
    project = rh.research_project(tmp_path)
    runner = _Runner(project, _fake_ck_dir(tmp_path))
    _shim_available()
    read = rh._payload(project, "PreToolUse", "Read", {"file_path": str(project.root / "README.md")}, agent_id="agent-0001",
                       tool_use_id="toolu-0001")
    roots = (project.root, project.env["XDG_DATA_HOME"], project.env["CK_CONFIG_HOME"])
    before = rh.snapshot_tree(*roots)
    baseline = eh.baseline_startup_s()

    shim_times = [_timed(runner.shim, read) for _ in range(CALLS)]
    vendored_times = [_timed(runner.vendored, "PreToolUse", read) for _ in range(CALLS)]

    assert rh.snapshot_tree(*roots) == before, "a Read with no active run wrote something"
    for name, times in (("plugin shim", shim_times), ("vendored command", vendored_times)):
        assert statistics.median(times) < baseline, (name, statistics.median(times), baseline)
