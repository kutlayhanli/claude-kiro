"""TC-92 / P-10: the workflow's ready order (decisions block of spec-research.js) equals `ck plan --research`.

Both sides are real: the CLI runs as a subprocess on a research-tasks.md written by the factory, and the JS side is the
decisions block loaded by `tests/js/load_research_decisions.mjs` and called through a node subprocess.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

from hypothesis import HealthCheck, given, settings, strategies as st

import research_helpers as rh

JS_DIR = Path(__file__).resolve().parent / "js"
LOADER_URL = (JS_DIR / "load_research_decisions.mjs").as_uri()

NODE_CALLER = f"""
import {{ loadResearchDecisions }} from {json.dumps(LOADER_URL)}
const input = JSON.parse(process.argv[1])
const d = loadResearchDecisions()
const base = {{ order: input.order, deps: input.deps, answered: [], exclude: [] }}
const out = {{
  ready: d.readyResearch(base),
  readyTasks: d.readyTasks({{ order: input.order, deps: input.deps, done: [], exclude: [] }}),
  chain: d.chainLengths(input.order, input.deps, []),
}}
process.stdout.write(JSON.stringify(out))
"""

PROPERTIES = {"P-10": "test_tc92_p10_ready_parity"}


def js_decisions(order, deps):
    p = subprocess.run(["node", "--input-type=module", "-e", NODE_CALLER, json.dumps({"order": order, "deps": deps})],
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, f"node decisions call failed:\n{p.stdout}{p.stderr}"
    return json.loads(p.stdout)


def cli_plan(tmp_path, specs):
    """specs: list of (id, deps) in file order. Returns (JS result, ck plan --research JSON)."""
    tasks = [rh.RTask(i, deps=tuple(d)) for i, d in specs]
    proj = rh.research_project(tmp_path, tasks=tasks)
    r = proj.ck("plan", "--research", proj.spec)
    assert r.exit_code == 0, f"ck plan --research failed ({r.exit_code}):\n{r.stdout}{r.stderr}"
    plan = json.loads(r.stdout)
    js = js_decisions([i for i, _ in specs], {i: list(d) for i, d in specs})
    return js, plan


def assert_parity(js, plan):
    assert plan["ready"] == js["ready"], f"ck ready {plan['ready']} != workflow readyResearch {js['ready']}"
    assert js["readyTasks"] == js["ready"]
    assert plan["chain"] == js["chain"], f"ck chain {plan['chain']} != workflow chainLengths {js['chain']}"


def test_tc92_ready_parity_examples(tmp_path):
    cases = [
        # chain tie: R1 and R2 both head chains of length 2; number breaks the tie
        [("R2", ()), ("R1", ()), ("R4", ("R2",)), ("R3", ("R1",))],
        # R2 vs R10: numeric order, not lexical or file order
        [("R10", ()), ("R2", ()), ("R1", ())],
        # a longer chain outranks a lower number
        [("R1", ()), ("R5", ()), ("R6", ("R5",)), ("R7", ("R6",))],
        # only tasks whose deps are met are ready
        [("R1", ()), ("R2", ("R1",)), ("R3", ("R1", "R2"))],
    ]
    for n, specs in enumerate(cases):
        d = tmp_path / f"case{n}"
        d.mkdir()
        js, plan = cli_plan(d, specs)
        assert_parity(js, plan)
    # the R2 vs R10 example pins the number-aware tie-break explicitly
    d = tmp_path / "r2r10"
    d.mkdir()
    js, plan = cli_plan(d, [("R10", ()), ("R2", ())])
    assert plan["ready"] == ["R2", "R10"] == js["ready"]



@st.composite
def dags(draw):
    n = draw(st.integers(1, 10))
    nums = draw(st.lists(st.integers(1, 12), min_size=n, max_size=n, unique=True))
    ids = [f"R{k}" for k in nums]
    # dependencies only point at earlier ids of a hidden topological order, so the graph is acyclic
    specs = {}
    for pos, i in enumerate(ids):
        deps = draw(st.lists(st.sampled_from(ids[:pos]), unique=True, max_size=3)) if pos else []
        specs[i] = deps
    file_order = draw(st.permutations(ids))
    return [(i, tuple(specs[i])) for i in file_order]


@settings(derandomize=True, max_examples=25, database=None, deadline=None,
          suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(dags())
def test_tc92_p10_ready_parity(specs):
    with tempfile.TemporaryDirectory() as tmp:
        js, plan = cli_plan(Path(tmp), specs)
        assert_parity(js, plan)
