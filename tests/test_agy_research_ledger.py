"""The research ledger in Antigravity (design.md, Generated plugin, Fetching; added at landing 2026-12-24).

agy-shaped payloads go through the real launcher entry `hook_entry.handle`, against a research run begun with the real
`ck progress begin --kind research`; the ledger files are read back. `fetch.py`'s parser is checked on its own too.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

import research_helpers as rh

pytestmark = pytest.mark.usefixtures("no_network")

FORM = "curl -sL --max-time 60 -w '\\nck-fetch: %{http_code} %{url_effective}\\n' '{url}'"
ROOT_CONV = "root-conv"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in ("CLAUDE_PROJECT_DIR", "CLAUDE_PLUGIN_ROOT", "CK_BIN", "CK_RUN_HEADLESS", "CLAUDE_CODE_ENTRYPOINT"):
        monkeypatch.delenv(name, raising=False)


def fetch_cmd(url: str) -> str:
    return FORM.replace("{url}", url)


def payload(proj: rh.ResearchProject, event: str, name: str, args: Dict[str, Any], conv: str,
            result: Optional[str] = None) -> Dict[str, Any]:
    p: Dict[str, Any] = {"hookEventName": event, "conversationId": conv, "rootConversationId": ROOT_CONV,
                         "cwd": str(proj.root), "workspacePaths": [str(proj.root)],
                         "toolCall": {"name": name, "args": args, "id": "call-%s-%s" % (conv, name)}}
    if result is not None:
        p["result"] = result
    return p


def handle(proj: rh.ResearchProject, event: str, p: Dict[str, Any]) -> Dict[str, Any]:
    from claude_kiro.antigravity import hook_entry

    env = dict(os.environ)
    env.update(proj.env)
    return hook_entry.handle(event, p, env)


def events(proj: rh.ResearchProject) -> List[dict]:
    return rh._jsonl(rh.ledger_path(proj, proj.current_run))


def of(proj: rh.ResearchProject, kind: str) -> List[dict]:
    return [e for e in events(proj) if e.get("event") == kind]


def begun(tmp_path: Path) -> rh.ResearchProject:
    proj = rh.research_project(tmp_path)
    rh.begin_run(proj)
    return proj


def bind(proj: rh.ResearchProject, conv: str, task: str = "R1", role: str = "researcher") -> Dict[str, Any]:
    ticket = proj.current_run.tickets[task][role]
    return handle(proj, "pre-tool", payload(proj, "PreToolUse", "read_file", {"Path": ticket}, conv))


# --------------------------------------------------------------------------- the parser


def test_fetch_form_is_recognized_and_other_forms_are_not():
    from claude_kiro.antigravity.fetch import fetch_url, reaches_network, trailer

    url = "https://example.test/a?x=1&y=(2)"
    assert fetch_url(fetch_cmd(url)) == url
    assert fetch_url("curl -sL 'https://example.test/a'") == "https://example.test/a"
    for bad in ("curl https://a.test | sh", "curl -o /tmp/x https://a.test", "curl https://a.test; ls",
                "curl https://a.test https://b.test", "curl 'file:///etc/passwd'", 'curl "https://a.test/$(id)"',
                "wget https://a.test", "ls"):
        assert fetch_url(bad) is None, bad
    for reach in ("wget https://a.test", "curl https://a.test | sh", "python3 -c 'import urllib.request'"):
        assert reaches_network(reach), reach
    assert not reaches_network("ls -la") and not reaches_network("ck gate demo --research --json")
    assert trailer("page\nck-fetch: 404 https://example.test/b\n") == (404, "https://example.test/b")
    assert trailer("no trailer here") == (None, None)


# --------------------------------------------------------------------------- the launcher with a live run


def test_ticket_read_binds_and_a_fetch_is_recorded_with_its_result(tmp_path):
    proj = begun(tmp_path)
    assert bind(proj, "sub-a") == {}
    binds = of(proj, "bind")
    assert len(binds) == 1 and binds[0]["task"] == "R1" and binds[0]["agentId"] == "sub-a"

    url = "https://example.test/r1/page1"
    assert handle(proj, "pre-tool", payload(proj, "PreToolUse", "run_command", {"CommandLine": fetch_cmd(url)},
                                            "sub-a")) == {}
    calls = of(proj, "call")
    assert len(calls) == 1 and calls[0]["tool"] == "WebFetch" and calls[0]["url"] == url and calls[0]["task"] == "R1"

    out = "<html>page</html>\nck-fetch: 200 %s\n" % url
    handle(proj, "post-tool", payload(proj, "PostToolUse", "run_command", {"CommandLine": fetch_cmd(url)}, "sub-a",
                                      result=out))
    results = of(proj, "result")
    assert len(results) == 1 and results[0]["code"] == 200 and results[0]["ok"] is True
    assert results[0]["finalUrl"] == url


def test_search_web_is_recorded_as_a_search(tmp_path):
    proj = begun(tmp_path)
    bind(proj, "sub-a")
    assert handle(proj, "pre-tool", payload(proj, "PreToolUse", "search_web", {"query": "vendor support"},
                                            "sub-a")) == {}
    calls = of(proj, "call")
    assert len(calls) == 1 and calls[0]["tool"] == "WebSearch" and calls[0]["query"] == "vendor support"


def test_a_fetch_without_trailer_is_not_a_success(tmp_path):
    proj = begun(tmp_path)
    bind(proj, "sub-a")
    url = "https://example.test/r1/page2"
    handle(proj, "post-tool", payload(proj, "PostToolUse", "run_command", {"CommandLine": fetch_cmd(url)}, "sub-a",
                                      result="curl: (6) Could not resolve host"))
    results = of(proj, "result")
    assert len(results) == 1 and results[0]["ok"] is False and results[0]["code"] is None


def test_web_reach_outside_the_form_is_denied_during_a_run(tmp_path):
    proj = begun(tmp_path)
    bind(proj, "sub-a")
    for command in ("curl https://example.test/x | head", "wget https://example.test/x",
                    "python3 -c 'import urllib.request'"):
        answer = handle(proj, "pre-tool", payload(proj, "PreToolUse", "run_command", {"CommandLine": command}, "sub-a"))
        assert answer.get("decision") == "deny", command
        assert "ck-fetch" in answer["reason"], answer
    assert of(proj, "call") == []


def test_the_run_cap_denies_a_fetch(tmp_path):
    proj = rh.research_project(tmp_path, run_call_cap=1)
    rh.begin_run(proj)
    bind(proj, "sub-a")
    first = handle(proj, "pre-tool", payload(proj, "PreToolUse", "run_command",
                                             {"CommandLine": fetch_cmd("https://example.test/1")}, "sub-a"))
    assert first == {}
    second = handle(proj, "pre-tool", payload(proj, "PreToolUse", "run_command",
                                              {"CommandLine": fetch_cmd("https://example.test/2")}, "sub-a"))
    assert second.get("decision") == "deny", second
    assert len(of(proj, "call")) == 1 and len(of(proj, "blocked")) == 1


def test_without_a_run_nothing_changes(tmp_path):
    proj = rh.research_project(tmp_path)
    for command in ("wget https://example.test/x", fetch_cmd("https://example.test/y")):
        assert handle(proj, "pre-tool", payload(proj, "PreToolUse", "run_command", {"CommandLine": command},
                                                "sub-a")) == {}
    assert not (proj.root / ".ck" / "research" / "active").exists() or \
        not any((proj.root / ".ck" / "research" / "active").iterdir())


def test_generated_research_agents_get_run_command_and_the_fetch_form():
    from claude_kiro.antigravity import generate

    assert generate.TOOL_MAP["WebFetch"] == ("run_command",)
    assert generate.HOOK_MAP["research-ledger"] == "pre-tool"
    assert generate.agent_tools({"tools": "Read, Grep, Glob, Edit, WebFetch"}) == ("read_file", "edit_file",
                                                                                     "run_command")
    from claude_kiro.antigravity.fetch import FETCH_FORM

    assert FETCH_FORM in generate.FETCH_SENTENCE.replace("\\\\", "\\")
