"""P-20 (TC-53, requirement 6.6): with no active research run the real hook neither records nor blocks.

For any payload (WebFetch, WebSearch, Read, Bash, Edit; with or without ticket paths; any code; Pre or Post) and a
project with no active run (never begun, or begun then ended), `execute_hook("research-ledger", ...)` through
`research_helpers.hook_inproc` returns no output, and the repo, `XDG_DATA_HOME` and `CK_CONFIG_HOME` trees are
byte-identical afterwards.
"""

import os
import tempfile
from pathlib import Path

from hypothesis import HealthCheck, example, given, settings, strategies as st

import research_helpers as rh

PROPERTIES = {"P-20": "test_tc53_p20_no_run_no_write"}

HOOK_SETTINGS = settings(derandomize=True, max_examples=25, database=None, deadline=None,
                         suppress_health_check=[HealthCheck.function_scoped_fixture])

TOOLS = ["WebFetch", "WebSearch", "Read", "Bash", "Edit"]
CODES = [200, 201, 204, 301, 403, 404, 429, 500, 503, 0, 999]
URLS = ["https://example.test/a", "https://example.test/b?q=1", "http://localhost/x", "https://example.test/r1/s1"]
QUERIES = ["vendor support", "", "a b c", "ck research"]
PATHS = ["README.md", "specs/demo/PLAN.md", "/etc/hostname", "src/app.py"]


@st.composite
def calls(draw):
    return {
        "event": draw(st.sampled_from(["PreToolUse", "PostToolUse"])),
        "tool": draw(st.sampled_from(TOOLS)),
        "target": draw(st.sampled_from(URLS + PATHS + ["TICKET"])),
        "query": draw(st.sampled_from(QUERIES)),
        "code": draw(st.sampled_from(CODES)),
        "agent_id": draw(st.sampled_from(["agent-0001", "agent-0002", "", "x" * 40])),
        "role": draw(st.sampled_from(["researcher", "verifier"])),
        "begun_then_ended": draw(st.booleans()),
    }


@example({"event": "PreToolUse", "tool": "Read", "target": "TICKET", "query": "", "code": 200, "agent_id": "agent-0001", "role": "researcher", "begun_then_ended": True})
@example({"event": "PreToolUse", "tool": "Read", "target": "TICKET", "query": "", "code": 200, "agent_id": "agent-0001", "role": "researcher", "begun_then_ended": False})
@example({"event": "PreToolUse", "tool": "Read", "target": "TICKET", "query": "", "code": 200, "agent_id": "agent-0001", "role": "verifier", "begun_then_ended": True})
@example({"event": "PreToolUse", "tool": "Read", "target": "TICKET", "query": "", "code": 200, "agent_id": "agent-0001", "role": "verifier", "begun_then_ended": False})
@example({"event": "PreToolUse", "tool": "WebFetch", "target": "https://example.test/a", "query": "", "code": 200, "agent_id": "agent-0001", "role": "researcher", "begun_then_ended": True})
@example({"event": "PreToolUse", "tool": "WebFetch", "target": "https://example.test/a", "query": "", "code": 200, "agent_id": "agent-0001", "role": "researcher", "begun_then_ended": False})
@example({"event": "PostToolUse", "tool": "WebFetch", "target": "https://example.test/a", "query": "", "code": 200, "agent_id": "agent-0001", "role": "researcher", "begun_then_ended": True})
@example({"event": "PostToolUse", "tool": "WebFetch", "target": "https://example.test/a", "query": "", "code": 200, "agent_id": "agent-0001", "role": "researcher", "begun_then_ended": False})
@given(calls())
@HOOK_SETTINGS
def test_tc53_p20_no_run_no_write(call):
    with tempfile.TemporaryDirectory() as tmp, _env():
        project = rh.research_project(tmp, tasks=[rh.RTask("R1"), rh.RTask("R2")])
        _apply_env(project)
        ticket = None
        if call["begun_then_ended"]:
            info = rh.begin_run(project)
            ticket = info.tickets["R1"][call["role"]]
            result = rh.end_run(project)
            assert result.exit_code == 0, result.output
        assert project.current_run is None
        target = call["target"]
        if target == "TICKET":
            target = ticket or str(project.root / ".ck" / "research" / project.spec / "run-0001" / "tickets"
                                   / f"R1.{call['role']}.md")
        before = rh.snapshot_tree(project.root, project.env["XDG_DATA_HOME"], project.env["CK_CONFIG_HOME"])
        tool = call["tool"]
        res = rh.hook_inproc(project, call["event"], tool, target, query=call["query"], agent_id=call["agent_id"],
                             code=call["code"], response=tool == "WebFetch")
        assert res.exit_code == 0
        assert res.stdout == "" and res.data is None, res.output
        assert not rh.is_blocked(res)
        post = getattr(res, "post", None)
        if post is not None:
            assert post.stdout == "" and post.data is None
        after = rh.snapshot_tree(project.root, project.env["XDG_DATA_HOME"], project.env["CK_CONFIG_HOME"])
        assert after == before


class _env:
    """Restore os.environ afterwards: the in-process hook reads the isolated store from the environment."""

    def __enter__(self):
        self._saved = dict(os.environ)
        self._cwd = os.getcwd()

    def __exit__(self, *exc):
        os.environ.clear()
        os.environ.update(self._saved)
        os.chdir(self._cwd)


def _apply_env(project):
    os.environ.update(project.env)
    os.environ["CLAUDE_PROJECT_DIR"] = str(project.root)
    os.chdir(project.root)
