"""A run older than the marker TTL (review V5): TC-125, TC-126.

These pin behaviour already built (`marker_is_live`, `activate`, the hook): a marker older than `MARKER_TTL_S` is not live,
so the hook neither records nor blocks and `ck progress begin` replaces it; a marker 60 s short of the TTL is live. The
real `ck --hook research-ledger` and the real `ck progress begin` run as subprocesses on real files; the clock is moved by
editing the marker's `started_epoch_s` (test setup), never by sleeping.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, List

import pytest

import research_helpers as rh
from research_helpers import RTask

pytestmark = pytest.mark.usefixtures("no_network")


@pytest.fixture(autouse=True)
def _no_ambient_project_dir(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.delenv("CLAUDE_PLUGIN_ROOT", raising=False)
    monkeypatch.delenv("CK_BIN", raising=False)


def _ttl() -> int:
    from claude_kiro.research_ledger import MARKER_TTL_S

    return MARKER_TTL_S


def _age_marker(info: Any, age_s: float) -> None:
    """Test setup: make the marker `age_s` seconds old by writing its `started_epoch_s`."""
    data = json.loads(info.marker.read_text())
    data["started_epoch_s"] = time.time() - age_s
    info.marker.write_text(json.dumps(data))


def _lines(path: Path) -> List[str]:
    return path.read_text().splitlines() if path.exists() else []


def _events(path: Path) -> List[dict]:
    return [json.loads(line) for line in _lines(path)]


def _url(n: int) -> str:
    return f"https://example.test/r1/page{n}"


def test_tc125_run_older_than_the_ttl_is_neither_recorded_nor_capped_and_begin_replaces_it(tmp_path):
    proj = rh.research_project(tmp_path, tasks=[RTask("R1", cap=1)])
    info = rh.begin_run(proj)
    _age_marker(info, _ttl() + 1)
    old_ledger = _lines(info.ledger)

    # A bound researcher: a search, a fetch, a second fetch (past its cap of 1), and the post of a fetch.
    results = [
        rh.hook(proj, "PreToolUse", "WebSearch", None, query="anything", task="R1", agent_id="agent-a", response=False),
        rh.hook(proj, "PreToolUse", "WebFetch", _url(1), task="R1", agent_id="agent-a", response=False),
        rh.hook(proj, "PreToolUse", "WebFetch", _url(2), task="R1", agent_id="agent-a", response=False),
        rh.hook(proj, "PostToolUse", "WebFetch", _url(2), task="R1", agent_id="agent-a", response=True),
    ]
    for res in results:
        assert res.exit_code == 0, res.output
        assert res.stdout.strip() == "", res.output
        assert not rh.is_blocked(res)
    assert _lines(info.ledger) == old_ledger

    # `ck progress begin` replaces the stale marker with a fresh run and its tickets.
    new = rh.begin_run(proj)
    assert new.run != info.run
    assert new.ledger != info.ledger
    fresh = json.loads(new.marker.read_text())
    assert fresh["run"] == new.run
    assert time.time() - fresh["started_epoch_s"] < 600
    assert Path(new.tickets["R1"]["researcher"]).is_file()
    assert Path(new.tickets["R1"]["verifier"]).is_file()

    # A fetch after a ticket Read is recorded in the new ledger; the old one is untouched.
    res = rh.hook(proj, "PreToolUse", "WebFetch", _url(3), task="R1", agent_id="agent-b", response=True)
    assert res.exit_code == 0, res.output
    assert not rh.is_blocked(res)
    recorded = _events(new.ledger)
    assert [e for e in recorded if e.get("event") == "call" and e.get("url") == _url(3)]
    assert [e for e in recorded if e.get("event") == "result"]
    assert _lines(info.ledger) == old_ledger


def test_tc126_run_60_seconds_short_of_the_ttl_is_recorded_capped_and_not_replaced(tmp_path):
    proj = rh.research_project(tmp_path, tasks=[RTask("R1", cap=2)])
    info = rh.begin_run(proj)
    _age_marker(info, _ttl() - 60)

    results = [rh.hook(proj, "PreToolUse", "WebFetch", _url(n), task="R1", agent_id="agent-a", response=False)
               for n in (1, 2, 3)]
    assert [rh.is_blocked(r) for r in results] == [False, False, True]
    out_json = (results[2].data or {}).get("hookSpecificOutput") or {}
    reason = str(out_json.get("permissionDecisionReason", "")) + results[2].stderr
    assert "R1" in reason and "cap" in reason and "2" in reason, reason

    post = rh.hook(proj, "PostToolUse", "WebFetch", _url(1), task="R1", agent_id="agent-a", response=True, code=200)
    assert post.exit_code == 0, post.output

    recorded = _events(info.ledger)
    kinds = [e.get("event") for e in recorded]
    assert kinds.count("call") == 2, recorded
    assert kinds.count("blocked") == 1, recorded
    assert [e for e in recorded if e.get("event") == "result" and e.get("code") == 200 and e.get("ok") is True], recorded

    # The run is still live, so a second begin is refused with `research.error`.
    out = proj.ck("progress", "begin", proj.spec, "--kind", "research", "--json")
    data = json.loads(out.stdout)
    research = data.get("research") or {}
    assert research.get("error"), out.output
    assert info.run in research["error"] or "already active" in research["error"], research
    assert json.loads(info.marker.read_text())["run"] == info.run
