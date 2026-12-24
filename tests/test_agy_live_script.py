"""TC-4: a failing Story 1 live check blocks the spec (spec antigravity-compatibility, criteria 1.1-1.4).

`ck antigravity live-check long-run|sandbox --yes-spend` runs against the stand-in `agy` of `tests/agy_helpers.py`. The
stand-in runs the probe's own workflow (prompt form of design.md, Story 1 probes), so no test writes events itself.
No test here starts a real `agy`: the tripwire fixture fails any call that is not the stand-in.
"""

import json
import re
from pathlib import Path

import pytest

from agy_evidence import load_record, validate_long_run, validate_sandbox
from agy_helpers import CMD_LIVE_CHECK, FLAGS, agy_env
from unattended_helpers import commit_all, init_repo

SHORT_HOURS = "0.0005"  # about 2 seconds

# (check name, scenario switch of the stand-in, word the failing part must be named by)
FAILURES = [
    pytest.param("long-run", {"lose_agent": 1}, ("agent",), id="long-run-agent-lost"),
    pytest.param("sandbox", {"refuse_commit": True}, ("commit",), id="sandbox-commit-refused"),
    pytest.param("sandbox", {"refuse_network": True}, ("network",), id="sandbox-network-refused"),
]


def _project(tmp_path: Path) -> Path:
    """A throwaway git project the check runs in; records are written under it, never into the real checkout."""
    root = init_repo(tmp_path / "project")
    (root / "README.md").write_text("probe project\n")
    commit_all(root, "base")
    return root


def _args(name: str, *extra: str):
    base = [*CMD_LIVE_CHECK, name]
    if name == "long-run":
        base += [FLAGS["hours"], SHORT_HOURS]
    return base + list(extra)


def _records(root: Path, name: str):
    out = []
    for path in sorted(root.glob("**/live-checks/%s-*.json" % name)):
        out.append((path, json.loads(path.read_text())))
    return out


def _print_calls(env):
    return [r for r in env.invocations() if FLAGS["print"] in (r.get("argv") or [])]


@pytest.mark.parametrize("name, scenario, parts", FAILURES)
def test_tc4_failing_check_exits_1_with_failed_record_and_blocked_message(tmp_path, name, scenario, parts):
    env = agy_env(tmp_path, {"agent_delay_s": 0.2, **scenario})
    root = _project(tmp_path)
    done = env.ck(*_args(name, FLAGS["yes_spend"]), cwd=root, timeout=180)
    text = done.stdout + done.stderr
    assert done.returncode == 1, "expected exit 1, got %d:\n%s" % (done.returncode, text)
    assert re.search(r"block", text, re.I), "the message must say that the spec is blocked:\n%s" % text
    assert "PLAN.md" in text, "the message must say that the decision goes back to PLAN.md:\n%s" % text
    for part in parts:
        assert part in text.lower(), "the message must name the failing part %r:\n%s" % (part, text)

    records = _records(root, name)
    assert records, "no live-checks/%s-<time>.json record was written under %s" % (name, root)
    for _, record in records:
        assert record.get("name") == name
        assert record.get("passed") is False
        reason = str(record.get("reason", "")).lower()
        assert any(part in reason for part in parts), "record reason does not name the failing part: %r" % reason
    assert _print_calls(env), "the check must have run its workflow through the stand-in"


@pytest.mark.parametrize("name, scenario, parts", FAILURES)
def test_tc4_failed_record_does_not_count_as_evidence(tmp_path, name, scenario, parts):
    env = agy_env(tmp_path, {"agent_delay_s": 0.2, **scenario})
    root = _project(tmp_path)
    env.ck(*_args(name, FLAGS["yes_spend"]), cwd=root, timeout=180)
    records = _records(root, name)
    assert records, "no record written"
    live_dir = records[-1][0].parent
    assert load_record(name, live_dir) is None, "a failed record must not load as a passed one"
    validate = validate_long_run if name == "long-run" else validate_sandbox
    assert validate(load_record(name, live_dir)), "a failed record must not satisfy the validator"
    assert validate(records[-1][1]), "the failed record itself must not satisfy the validator"


def test_tc4_shortened_long_run_is_recorded_but_does_not_satisfy_tc1(tmp_path):
    """No failure switch: a long-run shortened with --hours still exits 1 and its record fails TC-1 (1.1)."""
    env = agy_env(tmp_path, {"agent_delay_s": 0.05})
    root = _project(tmp_path)
    done = env.ck(*_args("long-run", FLAGS["yes_spend"]), cwd=root, timeout=180)
    assert done.returncode == 1, done.stdout + done.stderr
    records = _records(root, "long-run")
    assert records, "a shortened long-run must still be recorded"
    path, record = records[-1]
    assert record.get("passed") is False
    problems = validate_long_run(record)
    assert any("1.1" in p for p in problems), problems
    assert load_record("long-run", path.parent) is None


def test_tc4_long_run_records_a_lost_agent_as_not_returned(tmp_path):
    env = agy_env(tmp_path, {"agent_delay_s": 0.2, "lose_agent": 1})
    root = _project(tmp_path)
    env.ck(*_args("long-run", FLAGS["yes_spend"]), cwd=root, timeout=180)
    records = _records(root, "long-run")
    assert records
    agents = records[-1][1].get("evidence", {}).get("agents")
    assert isinstance(agents, list) and agents, "evidence.agents must list every agent"
    assert any(a.get("returned") is False for a in agents), agents
    assert records[-1][1].get("agentsReturned") < records[-1][1].get("agentsStarted")


@pytest.mark.parametrize("name", ["long-run", "sandbox"])
def test_live_check_without_yes_spend_exits_2_and_starts_no_agent(tmp_path, name):
    env = agy_env(tmp_path)
    root = _project(tmp_path)
    done = env.ck(*_args(name), cwd=root, timeout=60)
    assert done.returncode == 2, "expected exit 2, got %d:\n%s%s" % (done.returncode, done.stdout, done.stderr)
    assert "yes-spend" in (done.stdout + done.stderr), "the output must say that --yes-spend is needed"
    assert _print_calls(env) == [], "no agent may start without --yes-spend"
    assert env.agent_calls() == []
    assert _records(root, name) == [], "nothing may be recorded without --yes-spend"
