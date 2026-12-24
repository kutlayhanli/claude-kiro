"""Tests of antigravity/prepare.py: node_ok, the checks that refuse before writing, and the run files (Task 44)."""
import json
import subprocess

import pytest

from claude_kiro.antigravity import prepare as P


@pytest.mark.parametrize("text,ok", [
    ("v20.0.0", True), ("v22.11.0\n", True), ("v20", True), ("20.1.0", True), ("v19.9.9", False), ("v18.20.0", False),
    ("", False), ("node", False), ("v", False), ("vtwenty", False), (None, False),
])
def test_node_ok(text, ok):
    assert P.node_ok(text) is ok


def _repo(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    return tmp_path


def test_role_call_checks_name_the_wrong_field():
    roles = ["implementer", "reviewer"]
    good = {"spec": None, "groups": [{"task": "3", "calls": [{"role": "implementer", "prompt": "x", "schema": None}]}]}
    P._check_role_call(good, roles)
    for bad, field in [
        ({"groups": []}, "groups"),
        ({"groups": [{"task": "1", "calls": []}]}, "groups[0].calls"),
        ({"groups": [{"task": "1", "calls": [{"role": "nope", "prompt": "x"}]}]}, "groups[0].calls[0].role"),
        ({"groups": [{"task": "", "calls": [{"role": "reviewer", "prompt": "x"}]}]}, "groups[0].task"),
    ]:
        with pytest.raises(P.Refusal) as info:
            P._check_role_call(bad, roles)
        assert field in str(info.value)


def test_refuses_old_node_and_writes_nothing(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    monkeypatch.setattr(P, "_node", lambda: (_ for _ in ()).throw(P.Refusal("Node 20 or newer")))
    from claude_kiro.antigravity import install
    monkeypatch.setattr(install, "plugin_status", lambda home: type("S", (), {"current": True})())
    with pytest.raises(P.Refusal, match="Node 20 or newer"):
        P.prepare("role-call", {}, root, ())
    assert not (root / ".ck").exists()


def test_host_script_is_identical_every_time():
    assert P._host_script() == P._host_script()
    assert P._host_script().endswith(b"result = await main(args, agent, phase, log)\n")
