"""Unit tests of the agy output parsers (Task 15)."""
import stat

import pytest

from claude_kiro.antigravity import agy

MODELS = (
    "Fetching available models...\n"
    "gemini-4-neon-xhigh\tGemini Neon (XHigh)\n"
    "gemini-4-hydrogen-low\tGemini Hydrogen (Low)\n"
    "gemini-helium-high\tGemini Helium (High)\n"
    "claude-sonnet\tClaude Sonnet\n"
)


def test_models_family_effort_slug():
    rows = {m.slug: m for m in agy.parse_models(MODELS)}
    low = rows["gemini-4-hydrogen-low"]
    assert (low.family, low.effort, low.label) == ("Gemini Hydrogen", "low", "Gemini Hydrogen (Low)")
    assert rows["gemini-4-neon-xhigh"].effort == "xhigh"


def test_non_gemini_rows_kept():
    rows = {m.slug: m for m in agy.parse_models(MODELS)}
    assert rows["claude-sonnet"].family == "Claude Sonnet"
    assert rows["claude-sonnet"].effort == ""


def test_models_unreadable():
    with pytest.raises(agy.AgyUnreadable):
        agy.parse_models("Fetching available models...\n")


def test_parse_agents():
    assert agy.parse_agents("implementer\treviews code\nverifier - checks\n\n") == ("implementer", "verifier")
    assert agy.parse_agents("") == ()


def _fake(tmp_path, monkeypatch, body):
    path = tmp_path / "fake-agy"
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv(agy.ENV_AGY_BIN, str(path))


def test_errors_distinguishable(tmp_path, monkeypatch):
    monkeypatch.setenv(agy.ENV_AGY_BIN, str(tmp_path / "nope"))
    with pytest.raises(agy.AgyMissing):
        agy.offered_models()
    _fake(tmp_path, monkeypatch, "echo boom >&2\nexit 3\n")
    with pytest.raises(agy.AgyExit) as info:
        agy.offered_models()
    assert info.value.code == 3
    _fake(tmp_path, monkeypatch, "echo garbage\n")
    with pytest.raises(agy.AgyUnreadable):
        agy.offered_models()
    _fake(tmp_path, monkeypatch, "sleep 5\n")
    monkeypatch.setattr(agy, "QUERY_TIMEOUT_S", 1)
    with pytest.raises(agy.AgyTimeout):
        agy.offered_models()


def test_validate_returns_code_and_report(tmp_path, monkeypatch):
    _fake(tmp_path, monkeypatch, 'echo \'{"findings": []}\'\necho "Error: x" >&2\nexit 1\n')
    code, report = agy.validate_plugin("/x")
    assert code == 1 and report == {"findings": []}


def test_install_exit_zero_not_ok(tmp_path, monkeypatch):
    _fake(tmp_path, monkeypatch, "echo partial\nexit 0\n")
    result = agy.plugin_install("/x")
    assert result.exit_code == 0 and "partial" in result.output
    assert agy.plugin_uninstall("p").exit_code == 0


def test_plugin_list(tmp_path, monkeypatch):
    _fake(tmp_path, monkeypatch, 'echo \'[{"name": "p", "skills": ["a", {"name": "b"}]}]\'\n')
    assert agy.plugin_list()[0]["name"] == "p"
    assert agy.loaded_skills() == ("a", "b")
