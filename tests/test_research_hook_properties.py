"""Properties of the research hook's cap, run-cap and attribution decisions (research-track P-18, P-19, P-21, TC-101).

Pure seams of claude_kiro.research_ledger: decide_call folded over CallCounts, attribute_agent over bind events,
normalize_url against a hand-written table. The module is imported inside each test body so collection works
before the implementation exists.
"""

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

PROPERTIES = {
    "P-18": "test_tc50_p18_task_cap_allows_exactly_min_requests_cap",
    "P-19": "test_tc58_p19_run_cap_bounds_total_allowed",
    "P-21": "test_tc51_p21_attribution_needs_exactly_one_bound_task",
}

SETTINGS = dict(max_examples=200, derandomize=True, database=None, deadline=None,
                suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture])

# Hand-written from the design rule (lowercase scheme/host, no fragment, no default port, no trailing "/" on an
# empty path; everything else is significant). (a, b, expected equality)
URL_PAIRS = [
    ("HTTPS://example.com/a", "https://example.com/a", True),
    ("https://EXAMPLE.com/a", "https://example.com/a", True),
    ("https://example.com:443/a", "https://example.com/a", True),
    ("http://example.com:80/a", "http://example.com/a", True),
    ("https://example.com/a#section", "https://example.com/a", True),
    ("https://example.com/a#x", "https://example.com/a#y", True),
    ("https://h", "https://h/", True),
    ("https://example.com/a?page=2", "https://example.com/a", False),
    ("https://example.com/a?page=2", "https://example.com/a?page=3", False),
    ("https://example.com/Path", "https://example.com/path", False),
    ("https://example.com/a/", "https://example.com/a", False),
    ("http://example.com/a", "https://example.com/a", False),
    ("https://example.com:8443/a", "https://example.com/a", False),
    ("http://example.com:8080/a", "http://example.com/a", False),
    ("https://example.com/a", "https://example.com/b", False),
]

CITED = ("https://cited.example/a", "https://cited.example/b")


def test_tc101_normalize_url_table():
    from claude_kiro.research_ledger import normalize_url

    for a, b, equal in URL_PAIRS:
        assert (normalize_url(a) == normalize_url(b)) is equal, (a, b, equal)


def _call(tool, role):
    from claude_kiro.research_ledger import CallAttempt

    if tool == "WebSearch":
        return CallAttempt(tool="WebSearch", url=None, query="q")
    return CallAttempt(tool="WebFetch", url=CITED[0] if role == "verifier" else "https://any.example/x", query=None)


def _bind(seq, agent, task, role):
    return {"schema": "ck-research-ledger/1", "seq": seq, "event": "bind", "agentId": agent, "task": task,
            "role": role, "ticket": f"/t/{task}.{role}.md"}


@st.composite
def _p18_cases(draw):
    ntasks = draw(st.integers(1, 4))
    caps = {f"R{i + 1}": draw(st.integers(0, 20)) for i in range(ntasks)}
    roles = {t: draw(st.sampled_from(["researcher", "verifier"])) for t in caps}
    # researcher calls of both tools; a verifier call is only ever a WebFetch of a URL in its cited snapshot
    seq = draw(st.lists(st.tuples(st.sampled_from(sorted(caps)), st.sampled_from(["WebSearch", "WebFetch"]))
                        .map(lambda c: (c[0], "WebFetch" if roles[c[0]] == "verifier" else c[1])),
                        min_size=0, max_size=60))
    return caps, roles, seq


@settings(**SETTINGS)
@given(_p18_cases())
def test_tc50_p18_task_cap_allows_exactly_min_requests_cap(case):
    from claude_kiro.research_ledger import CallCounts, RunCaps, attribute_agent, decide_call

    caps, roles, seq = case
    events = [_bind(i + 1, f"agent-{t}", t, roles[t]) for i, t in enumerate(sorted(caps))]
    runcaps = RunCaps(by_task=dict(caps), run_call_cap=10_000)
    by_task, total = {}, 0
    allowed = {t: 0 for t in caps}
    requested = {t: 0 for t in caps}
    for task, tool in seq:
        att = attribute_agent(events, f"agent-{task}")
        assert att.task == task
        requested[task] += 1
        before = allowed[task]
        dec = decide_call(_call(tool, roles[task]), att, CallCounts(by_task=dict(by_task), total=total), runcaps,
                          frozenset(CITED))
        # every call up to the cap is allowed; the call past it is denied
        assert dec.allow == (before < caps[task]), (task, tool, before, caps[task], dec.reason)
        if dec.allow:
            allowed[task] += 1
            by_task[task] = by_task.get(task, 0) + 1
            total += 1
        # a blocked call consumed nothing
        assert by_task.get(task, 0) == allowed[task]
    for t in caps:
        assert allowed[t] == min(requested[t], caps[t])


@st.composite
def _p19_cases(draw):
    run_cap = draw(st.integers(0, 30))
    ntasks = draw(st.integers(1, 3))
    tasks = [f"R{i + 1}" for i in range(ntasks)]
    calls = draw(st.lists(st.tuples(st.sampled_from(tasks + [None]), st.sampled_from(["WebSearch", "WebFetch"])),
                          min_size=0, max_size=80))
    return run_cap, tasks, calls


@settings(**SETTINGS)
@given(_p19_cases())
def test_tc58_p19_run_cap_bounds_total_allowed(case):
    from claude_kiro.research_ledger import CallAttempt, CallCounts, RunCaps, attribute_agent, decide_call

    run_cap, tasks, calls = case
    events = [_bind(i + 1, f"agent-{t}", t, "researcher") for i, t in enumerate(tasks)]
    runcaps = RunCaps(by_task={t: 1000 for t in tasks}, run_call_cap=run_cap)
    by_task, total = {}, 0
    for task, tool in calls:
        att = attribute_agent(events, f"agent-{task}" if task else "agent-stray")
        assert att.task == task
        call = (CallAttempt(tool="WebSearch", url=None, query="q") if tool == "WebSearch"
                else CallAttempt(tool="WebFetch", url="https://any.example/x", query=None))
        dec = decide_call(call, att, CallCounts(by_task=dict(by_task), total=total), runcaps, frozenset())
        assert dec.allow == (total + 1 <= run_cap), (task, total, run_cap, dec.reason)
        if dec.allow:
            total += 1
            if task:
                by_task[task] = by_task.get(task, 0) + 1
        assert total <= run_cap


@st.composite
def _p21_cases(draw):
    # task ids of this spec, plus one from another active spec's run
    pool = ["R1", "R2", "R3", "R4", "R9-other-spec"]
    mine = draw(st.lists(st.sampled_from(pool), min_size=0, max_size=6))
    role = draw(st.sampled_from(["researcher", "verifier"]))
    noise = draw(st.lists(st.tuples(st.sampled_from(["other-1", "other-2"]), st.sampled_from(pool)),
                          min_size=0, max_size=6))
    noise_calls = draw(st.lists(st.tuples(st.sampled_from(pool)), min_size=0, max_size=3))
    order = draw(st.permutations(range(len(mine) + len(noise))))
    return mine, role, noise, noise_calls, order


@settings(**SETTINGS)
@given(_p21_cases())
def test_tc51_p21_attribution_needs_exactly_one_bound_task(case):
    from claude_kiro.research_ledger import attribute_agent

    mine, role, noise, noise_calls, order = case
    raw = [("me", t) for t in mine] + list(noise)
    events = []
    for n, idx in enumerate(order):
        agent, task = raw[idx]
        events.append(_bind(n + 1, agent, task, role if agent == "me" else "researcher"))
    for k, (task,) in enumerate(noise_calls):
        events.append({"schema": "ck-research-ledger/1", "seq": len(events) + 1, "event": "call",
                       "agentId": "other-1", "task": task, "role": "researcher", "tool": "WebSearch"})
    att = attribute_agent(events, "me")
    distinct = set(mine)
    if len(distinct) == 1:
        assert att.task == next(iter(distinct))
        assert att.role == role
    else:
        assert att.task is None
    assert attribute_agent(events, None).task is None
    assert attribute_agent(events, "never-bound").task is None
