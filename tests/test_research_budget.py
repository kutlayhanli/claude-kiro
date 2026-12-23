"""The researcher's verifier reserve in the ticket and the agent file (research-track TC-123, CLI half; requirement 7.7,
design "Researcher budget contract"). The ticket is written by the real `ck progress begin demo --kind research --json`;
the agent file is the shipped plugin/agents/researcher.md. The workflow prompt half is tests/js/spec_research_cap.test.mjs.
Project modules are imported inside the test bodies so the file collects before they exist.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

import research_helpers as rh
from research_helpers import RTask

pytestmark = pytest.mark.usefixtures("no_network")

REPO = Path(__file__).resolve().parent.parent
HOOK_BLOCKS_BELOW = re.compile(r"hook[^.\n]*(block|den(y|ies|ied))[^.\n]*below|below the (task )?cap[^.\n]*(block|den(y|ies|ied))", re.I)


def _tickets(tmp_path: Any) -> dict:
    proj = rh.research_project(tmp_path, tasks=[RTask("R1", cap=80)])
    info = rh.begin_run(proj)
    return {role: Path(path) for role, path in info.tickets["R1"].items()}


def test_tc123_researcher_ticket_states_the_reserve_beside_the_cap(tmp_path):
    text = _tickets(tmp_path)["researcher"].read_text()
    assert "Cap: 80" in text
    assert "Verifier reserve: 27" in text
    assert text.index("Cap: 80") < text.index("Verifier reserve: 27")
    assert "at least one call per source" in text.lower()
    assert "third of the cap" in text.lower()
    assert not HOOK_BLOCKS_BELOW.search(text)


def test_tc123_verifier_ticket_has_no_reserve_line(tmp_path):
    text = _tickets(tmp_path)["verifier"].read_text()
    assert "Cap: 80" in text
    assert not re.search(r"reserve", text, re.I)


def test_tc123_researcher_agent_file_tells_it_to_leave_a_reserve(tmp_path):
    ticket = _tickets(tmp_path)["researcher"].read_text().lower()
    text = (REPO / "plugin" / "agents" / "researcher.md").read_text()
    low = text.lower()
    # The agent file and the ticket the real `ck progress begin` writes state the same rule.
    for phrase in ("verifier reserve", "at least one call per source", "third of the cap"):
        assert phrase in low and phrase in ticket, f"{phrase!r} missing from researcher.md or from the ticket: {ticket!r}"
    assert not HOOK_BLOCKS_BELOW.search(text)
