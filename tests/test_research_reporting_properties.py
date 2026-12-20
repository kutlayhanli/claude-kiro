"""Property P-23 (host TC-74): research runs in shared and exported analytics never leak free text (9.8).

Every example writes a `spec-research` run whose labels, prompts, results, tool summaries, arguments and spec name
hold arbitrary generated text (URLs, emails, paths, unicode) into a fake Claude home on disk, then drives the real
`ck stats collect --all` and `ck stats export --to <kiro checkout> --yes` as subprocesses. The exported keys must be a
subset of the keys the create and implement runs export, and none of the generated texts may appear in any byte under
the checkout's `analytics/` area. The reference key set comes from a create run and an implement run exported by the
same CLI. ck code is never imported: only subprocesses run.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, List, Set

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from stats_helpers import (
    AgentSpec,
    FakeClaudeHome,
    all_bytes,
    create_result,
    flatten_paths,
    fresh_env,
    git_project,
    implement_result,
    kiro_checkout,
    stats,
)

PROPERTIES = {"P-23": "test_tc74_p23_share_no_leak"}

CLI = dict(max_examples=25, derandomize=True, database=None, deadline=None, suppress_health_check=list(HealthCheck))

# dict levels whose keys are enumerated values (roles, models, verdicts), not field names
MAP_PREFIXES = ("agents_by_role", "verdicts", "tokens.by_model", "tokens.by_role", "durations.by_role", "config", "cost.by_model", "cost.by_role")

_SAFE = st.characters(blacklist_categories=("Cs", "Cc", "Zs", "Zl", "Zp"))
_WORD = st.text(_SAFE, min_size=5, max_size=14)
_URL = st.builds(lambda h, p: f"https://{h}.example.org/{p}?token={p}", _WORD.map(str.lower).filter(str.isalnum), _WORD)
_EMAIL = st.builds(lambda u, h: f"{u}@{h}.example.com", _WORD.filter(str.isalnum), _WORD.map(str.lower).filter(str.isalnum))
_PATH = st.builds(lambda a, b: f"/srv/{a}/{b}/secret.py", _WORD, _WORD)
_SPEC = st.builds(lambda w: f"spec-{w}", _WORD)
_UNICODE = st.text(st.sampled_from("éßΩжあ漢ñüø"), min_size=5, max_size=10)
SECRET = st.one_of(_WORD, _URL, _EMAIL, _PATH, _SPEC, _UNICODE).map(lambda s: "zq" + s)

_reference: List[Set[str]] = []


def folded(text: str) -> str:
    return text.replace("\x00", "").casefold()


def normalise(path: str) -> str:
    for prefix in MAP_PREFIXES:
        if path.startswith(prefix + "."):
            return prefix + ".*"
    return path


def exported_records(tmp: Path, env: dict, make_runs) -> tuple:
    home = FakeClaudeHome(Path(env["CLAUDE_CONFIG_DIR"]))
    proj = git_project(tmp, "git@github.com:acme-corp/acme-ledger.git", name="acme-ledger")
    session = home.session("-home-dana-acme-ledger", cwd=proj, git_branch="integrate/demo")
    make_runs(session, proj)
    collected = stats("collect", "--all", env=env, cwd=proj)
    assert collected.exit_code == 0, collected.output
    checkout, _bare = kiro_checkout(tmp)
    exported = stats("export", "--to", str(checkout), "--yes", env=env, cwd=proj)
    assert exported.exit_code == 0, exported.output
    records = [json.loads(p.read_text()) for p in sorted((checkout / "analytics" / "runs").rglob("*.json"))]
    return checkout, records


def reference_keys() -> Set[str]:
    if not _reference:
        with fresh_env() as env:
            def make(session, proj):
                session.create_run("wf_ref_create", args={"feature": "demo", "root": str(proj)}, result=create_result())
                session.implement_run("wf_ref_impl", args={"spec": "demo", "root": str(proj)}, result=implement_result())
            _checkout, records = exported_records(Path(env["HOME"]).parent, env, make)
        keys: Set[str] = set()
        for rec in records:
            keys |= {normalise(p) for p in flatten_paths(rec)}
        _reference.append(keys)
    return _reference[0]


@settings(**CLI)
@given(texts=st.lists(SECRET, min_size=8, max_size=8))
def test_tc74_p23_share_no_leak(texts: List[str]) -> None:
    allowed = reference_keys()
    label, prompt, result, tool, feature, answered, url, extra = texts
    with fresh_env() as env:
        def make(session, proj):
            agents = [
                AgentSpec(label, phase="Plan", prompt_preview=prompt, result_preview=result, last_tool=f"WebFetch: {url}"),
                AgentSpec(f"research {tool}", phase="Research", prompt_preview=extra, result_preview=url,
                          last_tool=f"Read: {tool}", extra_meta={"agentType": "spec:researcher"}),
                AgentSpec("synthesis", phase="Synthesis", prompt_preview=feature, result_preview=answered),
            ]
            session.research_run(
                "wf_p23research", agents=agents,
                args={"feature": feature, "projectRoot": str(proj), "etaLine": prompt},
                result={"outcome": "completed", "answered": [answered],
                        "failed": [{"task": "R3", "reason": tool}],
                        "notStarted": [{"task": "R4", "reason": result}]},
            )
        checkout, records = exported_records(Path(env["HOME"]).parent, env, make)
        assert records, "the spec-research run was dropped from the exported analytics"
        blob = folded(all_bytes(checkout / "analytics").decode("utf-8", errors="replace"))
        for term in texts:
            assert folded(term) not in blob, f"generated text {term!r} reached the shared analytics"
        for rec in records:
            extra_keys = {normalise(p) for p in flatten_paths(rec)} - allowed
            assert not extra_keys, f"keys outside the create/implement allowlist: {sorted(extra_keys)}"
