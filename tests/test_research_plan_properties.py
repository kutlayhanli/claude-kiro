"""Properties of the research plan seam (research-track P-1, P-4, P-6).

Pure seam: `research_tasks.parse_research_tasks_text` and `research_tasks.plan_research` over generated
research-tasks.md text. The text is written by the shared factory (`research_helpers.render_research_tasks`).
P-5 (tasks.md independence through the real CLI) lives in tests/test_research_cli_properties.py.
"""

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import research_helpers as rh

PROPERTIES = {
    "P-1": "test_tc20_p1_ready_is_exactly_the_unblocked_tasks_in_chain_order",
    "P-4": "test_tc19_p4_cycles_and_unknown_deps_are_reported_and_block_readiness",
    "P-6": "test_tc20_p6_answering_a_ready_task_only_removes_it_and_unblocks_dependents",
}

SETTINGS = dict(derandomize=True, max_examples=200, database=None, deadline=None,
                suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture])

NEAR_MISSES = ("R0", "R{n1}", "r1", "R01", "Task 1", "1", "R99", "Task {n}")


def num(task_id):
    return int(task_id[1:])


@st.composite
def dags(draw):
    """(ids in file order, deps) for an acyclic graph over R1..Rn, n in 1..15, with a random topological order."""
    n = draw(st.integers(1, 15))
    ids = [f"R{i}" for i in range(1, n + 1)]
    topo = draw(st.permutations(ids))
    density = draw(st.sampled_from([0.0, 0.1, 0.3, 0.6, 1.0]))
    chain_ties = draw(st.booleans())  # forced ties: independent equal-length chains
    deps = {t: [] for t in ids}
    if chain_ties:
        width = draw(st.integers(1, 4))
        for i, t in enumerate(topo):
            if i >= width:
                deps[t] = [topo[i - width]]
    else:
        for i, t in enumerate(topo):
            for j in range(i):
                if draw(st.floats(0, 1)) < density:
                    deps[t].append(topo[j])
    file_order = draw(st.permutations(ids))
    return list(file_order), {t: sorted(d, key=num) for t, d in deps.items()}


def render(ids, deps, extra=None):
    extra = extra or {}
    tasks = [rh.RTask(t, question=f"question {t}", deps=tuple(deps[t]) + tuple(extra.get(t, ()))) for t in ids]
    return rh.render_research_tasks("demo", tasks)


def expected_ready(ids, deps, answered, exclude):
    remaining = [t for t in ids if t not in answered]
    dependents = {t: [] for t in ids}
    for t in ids:
        for d in deps[t]:
            dependents[d].append(t)
    memo = {}

    def chain(t):
        if t not in memo:
            memo[t] = max([1 + chain(u) for u in dependents[t] if u not in answered], default=0)
        return memo[t]

    ready = [t for t in remaining if t not in exclude and all(d in answered for d in deps[t])]
    return sorted(ready, key=lambda t: (-chain(t), num(t)))


def plan_of(text, answered, exclude):
    from claude_kiro import research_tasks as rt
    doc = rt.parse_research_tasks_text(text)
    assert not doc.problems, doc.problems
    return rt.plan_research(doc, set(answered), set(exclude))


@st.composite
def scenarios(draw):
    ids, deps = draw(dags())
    answered = set(draw(st.sets(st.sampled_from(ids))))
    rest = [t for t in ids if t not in answered]
    exclude = set(draw(st.sets(st.sampled_from(rest)))) if rest else set()
    return ids, deps, answered, exclude


@settings(**SETTINGS)
@given(scenarios())
def test_tc20_p1_ready_is_exactly_the_unblocked_tasks_in_chain_order(s):
    ids, deps, answered, exclude = s
    plan = plan_of(render(ids, deps), answered, exclude)
    assert list(plan.ready) == expected_ready(ids, deps, answered, exclude)
    assert not plan.cycles and not plan.unknown_deps


@settings(**SETTINGS)
@given(scenarios(), st.data())
def test_tc20_p6_answering_a_ready_task_only_removes_it_and_unblocks_dependents(s, data):
    ids, deps, answered, exclude = s
    text = render(ids, deps)
    before = list(plan_of(text, answered, exclude).ready)
    if not before:
        return
    t = data.draw(st.sampled_from(before))
    answered2 = answered | {t}
    after = list(plan_of(text, answered2, exclude).ready)
    newly = [u for u in ids if t in deps[u] and u not in answered2 and u not in exclude
             and all(d in answered2 for d in deps[u])]
    assert set(after) >= set(before) - {t}
    assert t not in after
    assert set(after) == (set(before) - {t}) | set(newly)
    assert after == expected_ready(ids, deps, answered2, exclude)


@st.composite
def broken_graphs(draw):
    ids, deps = draw(dags())
    n = len(ids)
    kind = draw(st.sampled_from(["self", "two", "long", "unknown", "both"]))
    extra = {}
    members = set()
    bad = {}
    if kind in ("self", "two", "long", "both"):
        shape = "self" if kind == "both" else kind
        size = {"self": 1, "two": 2, "long": draw(st.integers(3, max(3, n)))}[shape]
        size = min(size, n)
        if size == 1 and shape != "self" or (shape == "two" and size < 2) or (shape == "long" and size < 3):
            shape, size = "self", 1
        ring = draw(st.permutations(ids))[:size]
        for i, t in enumerate(ring):
            extra.setdefault(t, []).append(ring[(i + 1) % size] if size > 1 else t)
        members = set(ring)
    if kind in ("unknown", "both"):
        t = draw(st.sampled_from(ids))
        form = draw(st.sampled_from(NEAR_MISSES)).format(n1=n + 1, n=n)
        extra.setdefault(t, []).append(form)
        bad[t] = form
    return ids, deps, extra, members, bad


@settings(**SETTINGS)
@given(broken_graphs(), st.data())
def test_tc19_p4_cycles_and_unknown_deps_are_reported_and_block_readiness(g, data):
    from claude_kiro import research_tasks as rt
    ids, deps, extra, members, bad = g
    answered = data.draw(st.sets(st.sampled_from(ids)))
    doc = rt.parse_research_tasks_text(render(ids, deps, extra))
    plan = rt.plan_research(doc, set(answered), set())
    in_cycles = {t for c in plan.cycles for t in c}
    assert members <= in_cycles
    for t, form in bad.items():
        assert t in plan.unknown_deps and plan.unknown_deps[t], (t, form)
    assert not plan.ready
