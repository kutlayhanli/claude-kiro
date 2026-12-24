"""Shape, origin, label and privacy checks of the recorded Antigravity fixtures that exist (spec antigravity-compatibility,
Task 9; criteria 6.1, 9.2, 12.3, NFR-5).

Covers `tests/fixtures/agy/hook_inputs/*.json` (payloads), `quota/*.txt`, `tools.json` when it exists and
`run-dry-run-baseline.json`. Which captures must exist is `test_agy_captures.py`'s business, not this file's.
"""

import getpass
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
AGY_FIXTURES = ROOT / "tests" / "fixtures" / "agy"
PAYLOADS = AGY_FIXTURES / "hook_inputs"
QUOTA = AGY_FIXTURES / "quota"
BASELINE = AGY_FIXTURES / "run-dry-run-baseline.json"
TOOLS = AGY_FIXTURES / "tools.json"
LABELS = ROOT / "specs" / "fixture-labels.json"
BASELINE_COMMIT = "8c4eee7"

# Non-option flags of `ck run`: they shape the output form, not the command that is printed.
NOT_BASELINE_OPTIONS = {"--help", "--dry-run", "--json"}

SECRET_PATTERNS = [
    re.compile(r"/home/(?!user\b)[\w.-]+"),
    re.compile(r"/Users/(?!user\b)[\w.-]+"),
    re.compile(r"/root\b"),
    re.compile(r"[\w.+-]+@(?!example\.com\b)[\w-]+(\.[\w-]+)+"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}"),
    re.compile(r"\bya29\.[0-9A-Za-z_-]{20,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\."),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._-]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
]


def _labels():
    return json.loads(LABELS.read_text())


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _payload_files():
    return sorted(PAYLOADS.glob("**/*.json"))


def _data_files():
    files = [*_payload_files(), *sorted(QUOTA.glob("*.txt")), BASELINE]
    if TOOLS.exists():
        files.append(TOOLS)
    return files


def test_fixtures_exist():
    assert _payload_files(), "no payload under tests/fixtures/agy/hook_inputs"
    assert sorted(QUOTA.glob("*.txt")), "no quota message under tests/fixtures/agy/quota"
    assert BASELINE.is_file(), "tests/fixtures/agy/run-dry-run-baseline.json is missing"


@pytest.mark.parametrize("path", _payload_files(), ids=lambda p: p.name)
def test_payload_has_version_and_origin(path):
    data = json.loads(path.read_text())
    assert isinstance(data, dict), "%s is not a JSON object" % path.name
    assert re.fullmatch(r"\d+\.\d+\.\d+", str(data.get("agyVersion", ""))), "%s names no agy version" % path.name
    assert data.get("origin") in ("captured", "docs"), "%s: origin must be 'captured' or 'docs'" % path.name
    event = data.get("hookEventName")
    assert event in ("PreToolUse", "PostToolUse", "PostInvocation", "Stop"), "%s: event %r" % (path.name, event)
    if event in ("PreToolUse", "PostToolUse"):
        call = data.get("toolCall")
        assert isinstance(call, dict) and call.get("name"), "%s has no toolCall.name" % path.name
        assert isinstance(call.get("args", {}), dict), "%s: toolCall.args is not an object" % path.name
    assert data.get("conversationId") and data.get("rootConversationId"), "%s lacks conversation ids" % path.name


@pytest.mark.parametrize("path", _payload_files(), ids=lambda p: p.name)
def test_payload_origin_matches_its_label(path):
    """A payload that is not a capture carries a handcrafted label with its current hash; a capture never does."""
    data = json.loads(path.read_text())
    label = _labels().get(_rel(path))
    if data["origin"] == "docs":
        assert label and label.get("source") == "handcrafted", "%s is built from the docs and must be labeled with `ck fixtures mark`" % _rel(path)
        assert str(label.get("reason", "")).strip(), "%s: the label has no reason" % _rel(path)
        assert label.get("sha256") == _sha(path), "%s changed after it was labeled; mark it again" % _rel(path)
    else:
        assert not label or label.get("source") != "handcrafted", "%s is a capture but is labeled handcrafted" % _rel(path)


@pytest.mark.parametrize("path", sorted(QUOTA.glob("*.txt")), ids=lambda p: p.name)
def test_quota_message_is_labeled(path):
    text = path.read_text()
    assert text.strip(), "%s is empty" % path.name
    label = _labels().get(_rel(path))
    assert label, "%s is neither captured nor labeled; run `ck fixtures mark`" % _rel(path)
    if label.get("source") == "handcrafted":
        assert str(label.get("reason", "")).strip() and label.get("sha256") == _sha(path), "%s: label stale" % _rel(path)


def test_quota_messages_cover_with_and_without_a_return_time():
    texts = [p.read_text() for p in QUOTA.glob("*.txt")]
    has_time = [t for t in texts if re.search(r"\d{1,2}:\d{2}|\b20\d\d\b", t)]
    assert has_time, "no quota message states a return time"
    assert len(texts) > len(has_time), "no quota message without a return time"


def test_tools_json_when_present_is_well_formed():
    if not TOOLS.exists():
        return  # Task 79 captures it; tests/test_agy_captures.py demands it
    data = json.loads(TOOLS.read_text())
    assert re.fullmatch(r"\d+\.\d+\.\d+", str(data.get("agyVersion", "")))
    assert data.get("origin") in ("captured", "docs")
    assert isinstance(data.get("tools"), list) and data["tools"]
    if data["origin"] == "docs":
        assert _labels().get(_rel(TOOLS), {}).get("source") == "handcrafted"


def test_baseline_records_commit_and_covers_every_run_option():
    data = json.loads(BASELINE.read_text())
    assert data.get("commit") == BASELINE_COMMIT, "the baseline must name the commit it came from"
    cases = data.get("cases")
    assert isinstance(cases, list) and cases
    used = {a for c in cases for a in c["args"] if a.startswith("--")}
    options = data.get("options")
    assert isinstance(options, list) and options, "the baseline must record the ck run option list of its commit"
    missing = sorted(set(options) - NOT_BASELINE_OPTIONS - used)
    assert not missing, "baseline covers no case for: %s" % ", ".join(missing)
    assert any(c["args"] == [] for c in cases), "no case with no options"
    assert any("--" in c["args"] for c in cases), "no case with arguments after `--`"
    for case in cases:
        assert case["exit"] == 0 and case["output"].get("argv"), "case %s has no command" % case["id"]
    assert len({c["id"] for c in cases}) == len(cases)


def test_baseline_is_normalized():
    text = BASELINE.read_text()
    assert "<PROJECT>" in text and "<HOME>" in text and "<TIME>" in text
    assert not re.search(r"demo-\d{8}-\d{6}", text), "a real run time was left in the baseline"


def test_baseline_is_labeled_as_a_capture():
    label = _labels().get(_rel(BASELINE))
    assert label and label.get("source") == "captured" and label.get("capture", {}).get("commit") == BASELINE_COMMIT


@pytest.mark.parametrize("path", _data_files(), ids=lambda p: p.name)
def test_no_private_data_in_fixture(path):
    text = path.read_text()
    for pattern in SECRET_PATTERNS:
        hit = pattern.search(text)
        assert not hit, "%s holds %r (matches %s)" % (_rel(path), hit.group(0), pattern.pattern)
    home = str(Path.home())
    assert home == "/" or home not in text, "%s holds this machine's home path" % _rel(path)
    user = getpass.getuser()
    if len(user) >= 4:
        assert not re.search(r"\b%s\b" % re.escape(user), text), "%s holds the user name" % _rel(path)


def test_capture_script_refuses_without_live_flag(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "CK_AGY_LIVE"}
    done = subprocess.run(["bash", str(PAYLOADS / "capture.sh"), str(tmp_path / "out")], capture_output=True, text=True,
                          env=env, timeout=60)
    assert done.returncode != 0
    assert "CK_AGY_LIVE=1" in done.stderr
    assert not (tmp_path / "out").exists()
    wrong = subprocess.run(["bash", str(PAYLOADS / "capture.sh"), str(tmp_path / "out")], capture_output=True, text=True,
                           env={**env, "CK_AGY_LIVE": "0"}, timeout=60)
    assert wrong.returncode != 0
