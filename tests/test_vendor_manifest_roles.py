"""Vendored workflow copies match the manifest, and the JS role-tag test runs in the pytest suite (Task 18)."""
import hashlib
import json
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def test_vendored_workflows_match_manifest_and_plugin():
    files = json.loads((REPO / ".claude/ck-manifest.json").read_text())["files"]
    for name in ("spec-create.js", "spec-implement.js"):
        vendored = REPO / ".claude/workflows" / name
        assert vendored.read_bytes() == (REPO / "plugin/workflows" / name).read_bytes()
        assert files[f".claude/workflows/{name}"] == hashlib.sha256(vendored.read_bytes()).hexdigest()[:16]


def test_agent_roles_js_test_passes():
    res = subprocess.run(["node", str(REPO / "tests/js/agent_roles.test.mjs")], cwd=REPO, capture_output=True, text=True)
    assert res.returncode == 0, res.stdout + res.stderr
