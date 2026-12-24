"""TC-31 (P-10), TC-57 (P-16), TC-83 (P-30) and TC-112: the decisions for each hosted call.

The seams are `resolve_call`, `check_result` and `classify_failure` of `claude_kiro.antigravity.host_core`. None of them
needs a running host, Node or an agent: they are pure functions, and the tests call them directly. Project modules are
imported inside the test bodies, so this file collects before the code exists.

Shapes the tests feed the seams (the shapes the host receives, as JSON):
- `opts`: the JS call options, a dict with the camelCase keys of the workflows (`role`, `agentType`, `agentRole`,
  `model`, `effort`, `label`, `phase`, `schema`).
- `mapping`: `{"roles": {role: {"model": <family>, "effort": <effort>}}, "aliases": {claude name: family},
  "max_agents": n}`, built here directly, not through `claude_kiro.antigravity.models`.
- `agents`: a list of the installed agent names, `ck-<name>`.
- `usage`: the object `agy usage --json` prints, `{"windows": [{"name", "gemini", "remainingFraction", "resetsAt"}]}`, or None.
- `CallPlan.model` is the display name with the effort (it starts with the family); `Failure.resets_at` is an ISO 8601
  string or None.

P-16 uses the schemas that the two real workflow scripts pass to `agent()`. They are recorded here by running the real
`plugin/workflows/spec-implement.js` and `spec-create.js` through the JS test loader (`tests/js/load_workflow.mjs`) with
the shared fake projects, and are never copied by hand.
"""

import datetime as dt
import functools
import json
import subprocess
from pathlib import Path

from hypothesis import given, settings, strategies as st

import agy_helpers as H

PROPERTIES = {
    "P-10": ["test_tc31_p10_escalated_calls_reach_only_gemini_models",
             "test_tc31_p10_calls_without_a_role_reach_only_gemini_models"],
    "P-16": ["test_tc57_p16_valid_value_passes",
             "test_tc57_p16_value_with_a_required_key_removed_fails",
             "test_tc57_p16_value_with_a_wrong_type_fails",
             "test_tc57_p16_value_outside_an_enum_fails",
             "test_tc57_p16_json_inside_a_string_fails",
             "test_tc57_p16_empty_string_null_and_empty_object_fail",
             "test_tc57_p16_call_without_schema_passes_text_and_fails_blank_text"],
    "P-30": ["test_tc83_p30_refusal_text_is_a_quota_stop_with_any_report",
             "test_tc83_p30_near_miss_is_a_quota_stop_only_with_a_used_up_gemini_window"],
}

PURE = dict(derandomize=True, max_examples=200, database=None, deadline=None)

QUOTA_DIR = Path(__file__).parent / "fixtures" / "agy" / "quota"


def _seam(name):
    return H.seam(name)


# --- schemas recorded from the real workflows ----------------------------------------------------

RECORDER = r"""
import path from 'node:path'
import { pathToFileURL } from 'node:url'
const root = process.argv[2]
const imp = f => import(pathToFileURL(path.join(root, 'tests/js', f)).href)
const { runWorkflow } = await imp('load_workflow.mjs')
const { project } = await imp('fake_project.mjs')
const { stub } = await imp('fake_create.mjs')
const { VirtualClock } = await imp('virtual_clock.mjs')
const schemas = {}
const note = opts => { if (opts && opts.schema) schemas[JSON.stringify(opts.schema)] = opts.schema }
const AGENTS = {
  implementer: { model: 'haiku', effort: 'low', escalate: ['sonnet', 'opus'] },
  test_writer: { model: 'haiku', effort: 'low' },
  fixer: { model: 'haiku', effort: 'low', escalate: ['sonnet', 'opus'] },
  reviewer: { model: 'sonnet', effort: 'high', enabled: true, rounds: 2, cross_test: true },
  orchestrator: { model: 'sonnet' },
  resolver: { model: 'sonnet' },
}
{
  const p = project({ deps: { 1: [], 2: ['1'] }, failUntil: { 1: 2 } })
  const agent = async (prompt, opts) => { note(opts); return p.agent(prompt, opts) }
  const args = { spec: 'demo', root: '/repo', into: 'integrate/demo', targetDir: '/repo/.ck/worktrees/demo-integration', agents: AGENTS, agentRoles: true }
  await runWorkflow(path.join(root, 'plugin/workflows/spec-implement.js'), { agent, args, clock: new VirtualClock() })
}
for (const mode of ['create', 'review', 'apply-cuts']) {
  const s = stub({})
  const agent = async (prompt, opts) => { note(opts); return s.agent(prompt, opts) }
  const args = { mode, feature: 'f', projectRoot: '/p', specDir: '/p/specs/f', date: '2026-10-04', agentRoles: true }
  await runWorkflow(path.join(root, 'plugin/workflows/spec-create.js'), { agent, args, clock: new VirtualClock() })
}
console.log(JSON.stringify(Object.values(schemas)))
"""


@functools.lru_cache(maxsize=None)
def _recorded_schemas_json():
    done = subprocess.run(["node", "--input-type=module", "-", str(H.REPO)], input=RECORDER, capture_output=True,
                          text=True, timeout=300)
    assert done.returncode == 0, "recording the workflow schemas failed: " + done.stderr[-2000:]
    return done.stdout


def recorded_schemas():
    schemas = json.loads(_recorded_schemas_json())
    assert len(schemas) >= 8, "expected the schemas of both workflows, got %d" % len(schemas)
    assert any(s.get("required") and "status" in s.get("properties", {}) for s in schemas), "the task result schema is missing"
    assert any("verdict" in s.get("properties", {}) for s in schemas), "the review schema is missing"
    assert any("rulings" in s.get("properties", {}) or "contradictions" in s.get("properties", {}) or "copied" in s.get("properties", {}) for s in schemas)
    return schemas


# --- P-16: check_result ----------------------------------------------------------------------------

def _types(schema):
    t = schema.get("type")
    return [] if t is None else (t if isinstance(t, list) else [t])


def _json_type_of(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    return "object"


def _has_type(value, types):
    jt = _json_type_of(value)
    return jt in types or (jt == "integer" and "number" in types)


def valid_values(schema):
    """Strategy for values that match `schema` (type, enum, properties, required, items)."""
    if "enum" in schema:
        return st.sampled_from(schema["enum"])
    types = _types(schema) or ["object"]
    options = []
    for t in types:
        if t == "string":
            options.append(st.text(alphabet="abcdef xyz012-_/", max_size=12))
        elif t == "integer":
            options.append(st.integers(min_value=-5, max_value=500))
        elif t == "number":
            options.append(st.floats(min_value=-5, max_value=500, allow_nan=False))
        elif t == "boolean":
            options.append(st.booleans())
        elif t == "null":
            options.append(st.none())
        elif t == "array":
            items = schema.get("items")
            options.append(st.lists(valid_values(items) if items else st.text(max_size=5), max_size=3))
        elif t == "object":
            props = schema.get("properties", {})
            required = list(schema.get("required", []))
            if props:
                options.append(st.fixed_dictionaries(
                    {k: valid_values(props[k]) for k in required if k in props},
                    optional={k: valid_values(v) for k, v in props.items() if k not in required}))
            else:
                options.append(st.dictionaries(st.text(alphabet="abc", min_size=1, max_size=3), st.text(max_size=5), max_size=3))
    return st.one_of(*options)


def _sites(value, schema, path=()):
    """(path, schema, value) for every place of `value` that its `schema` describes."""
    out = [(path, schema, value)]
    if isinstance(value, dict):
        for k, sub in schema.get("properties", {}).items():
            if k in value:
                out.extend(_sites(value[k], sub, path + (k,)))
    elif isinstance(value, list) and schema.get("items"):
        for i, item in enumerate(value):
            out.extend(_sites(item, schema["items"], path + (i,)))
    return out


def _replace(value, path, new):
    if not path:
        return new
    copy = json.loads(json.dumps(value))
    node = copy
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = new
    return copy


def _reason_ok(reason):
    assert isinstance(reason, str) and reason.strip(), "an unusable result needs a reason, got %r" % (reason,)


def _check(value, schema):
    return _seam("check_result")(value, schema)


@given(st.data())
@settings(**PURE)
def test_tc57_p16_valid_value_passes(data):
    schema = data.draw(st.sampled_from(recorded_schemas()))
    value = data.draw(valid_values(schema))
    assert _check(value, schema) is None, "a matching value was refused: %r against %s" % (value, json.dumps(schema)[:200])


@given(st.data())
@settings(**PURE)
def test_tc57_p16_value_with_a_required_key_removed_fails(data):
    schema = data.draw(st.sampled_from(recorded_schemas()))
    value = data.draw(valid_values(schema))
    sites = [s for s in _sites(value, schema) if isinstance(s[2], dict) and s[1].get("required")]
    if not sites:
        return
    path, sub, node = data.draw(st.sampled_from(sites))
    key = data.draw(st.sampled_from(sorted(sub["required"])))
    broken = json.loads(json.dumps(value))
    target = broken
    for step in path:
        target = target[step]
    target.pop(key, None)
    _reason_ok(_check(broken, schema))


@given(st.data())
@settings(**PURE)
def test_tc57_p16_value_with_a_wrong_type_fails(data):
    schema = data.draw(st.sampled_from(recorded_schemas()))
    value = data.draw(valid_values(schema))
    sites = [s for s in _sites(value, schema) if _types(s[1]) and "enum" not in s[1]]
    path, sub, node = data.draw(st.sampled_from(sites))
    pool = ["text", "", 12, 1.5, True, None, [], ["x"], {}, {"k": "v"}]
    wrong = [w for w in pool if not _has_type(w, _types(sub))]
    new = data.draw(st.sampled_from(wrong))
    _reason_ok(_check(_replace(value, path, new), schema))


@given(st.data())
@settings(**PURE)
def test_tc57_p16_value_outside_an_enum_fails(data):
    schema = data.draw(st.sampled_from(recorded_schemas()))
    value = data.draw(valid_values(schema))
    sites = [s for s in _sites(value, schema) if "enum" in s[1]]
    if not sites:
        return
    path, sub, node = data.draw(st.sampled_from(sites))
    outside = data.draw(st.sampled_from(["zzz-not-allowed", "DONE", "Approve", ""]))
    if outside in sub["enum"]:
        return
    _reason_ok(_check(_replace(value, path, outside), schema))


@given(st.data())
@settings(**PURE)
def test_tc57_p16_json_inside_a_string_fails(data):
    schema = data.draw(st.sampled_from(recorded_schemas()))
    value = data.draw(valid_values(schema))
    if not isinstance(value, (dict, list)):
        return
    _reason_ok(_check(json.dumps(value), schema))


@given(st.data())
@settings(**PURE)
def test_tc57_p16_empty_string_null_and_empty_object_fail(data):
    schema = data.draw(st.sampled_from(recorded_schemas()))
    empty = data.draw(st.sampled_from(["", None, {}, "   ", []]))
    _reason_ok(_check(empty, schema))


@given(text=st.text(alphabet="abc xyz.\n\t012", max_size=30), blank=st.text(alphabet=" \t\n\r", max_size=6))
@settings(**PURE)
def test_tc57_p16_call_without_schema_passes_text_and_fails_blank_text(text, blank):
    if text.strip():
        assert _check(text, None) is None
    _reason_ok(_check(blank, None))
    _reason_ok(_check(None, None))


# --- P-10: resolve_call ----------------------------------------------------------------------------

ROLE_KEYS = ["implementer", "test_writer", "reviewer", "fixer", "reviewer_risky", "auditor", "planning", "arbiter",
             "arbiter_risky", "resolver", "orchestrator", "runner"]
AGENT_NAMES = ["ck-implementer", "ck-test-writer", "ck-reviewer", "ck-fixer", "ck-auditor", "ck-arbiter", "ck-resolver",
               "ck-runner", "ck-orchestrator", "ck-planner"]
ESCALATION_NAMES = ["opus", "sonnet", "fable", "haiku", "claude-opus-4-5", "claude-sonnet-4-5", "claude-haiku-4-5",
                    "Gemini Neon", "Gemini Helium", "Gemini Carbon"]
CLAUDE_EFFORTS = ["low", "medium", "high", "xhigh", "max"]


def default_mapping():
    roles = {k: {"model": "Gemini Neon", "effort": "xhigh"} for k in
             ("reviewer_risky", "auditor", "planning", "arbiter", "arbiter_risky", "resolver")}
    roles.update({k: {"model": "Gemini Helium", "effort": "high"} for k in ("implementer", "test_writer")})
    roles.update({k: {"model": "Gemini Neon", "effort": "high"} for k in ("reviewer", "fixer")})
    roles.update({k: {"model": "Gemini Helium", "effort": "low"} for k in ("orchestrator", "runner")})
    return {"roles": roles,
            "aliases": {"haiku": "Gemini Helium", "sonnet": "Gemini Helium", "opus": "Gemini Neon", "fable": "Gemini Neon"},
            "max_agents": 4}


def assert_gemini(plan):
    assert plan.model.startswith("Gemini "), "a model that is not Gemini reached agent(): %r" % (plan.model,)
    lowered = plan.model.lower()
    assert not any(w in lowered for w in ("claude", "opus", "sonnet", "haiku", "fable", "gpt")), plan.model
    # The label must be one an `agy models` listing can offer: Low/Medium/High/XHigh, never Max, and Carbon never XHigh
    # (design.md: Carbon is offered at Low, Medium and High only; an escalated effort drops to the highest offered one).
    family, _, effort = plan.model.partition(" (")
    assert effort.rstrip(")") in ("Low", "Medium", "High", "XHigh"), plan.model
    assert not (family == "Gemini Carbon" and effort == "XHigh)"), plan.model


@st.composite
def escalation_runs(draw):
    ladder = draw(st.lists(st.sampled_from(ESCALATION_NAMES), max_size=4))
    failures = draw(st.integers(min_value=0, max_value=6))
    role = draw(st.sampled_from(["implementer", "fixer", "test_writer"]))
    effort = draw(st.sampled_from(CLAUDE_EFFORTS))
    return ladder, failures, role, effort


@given(escalation_runs())
@settings(**PURE)
def test_tc31_p10_escalated_calls_reach_only_gemini_models(run):
    ladder, failures, role, effort = run
    resolve_call = _seam("resolve_call")
    mapping, agents = default_mapping(), list(AGENT_NAMES)
    # Attempt 0 is the role's own call; every later attempt takes the next name of the escalation list (the last one
    # repeats) and keeps only the agent role, as the real workflow's escalated call does.
    for attempt in range(failures + 1):
        if attempt == 0 or not ladder:
            opts = {"role": role, "agentRole": role, "agentType": "ck-" + role.replace("_", "-"), "model": "haiku", "effort": "low",
                    "label": "task 1"}
        else:
            name = ladder[min(attempt - 1, len(ladder) - 1)]
            opts = {"agentRole": role, "agentType": "ck-" + role.replace("_", "-"), "model": name, "effort": effort,
                    "label": "task 1 retry %d" % attempt}
        assert_gemini(resolve_call(opts, mapping, agents))


@given(name=st.sampled_from(ESCALATION_NAMES + [None]), effort=st.sampled_from(CLAUDE_EFFORTS + [None]))
@settings(**PURE)
def test_tc31_p10_calls_without_a_role_reach_only_gemini_models(name, effort):
    opts = {"label": "plan 1"}
    if name is not None:
        opts["model"] = name
    if effort is not None:
        opts["effort"] = effort
    assert_gemini(_seam("resolve_call")(opts, default_mapping(), list(AGENT_NAMES)))


# --- TC-112: which mapping key a call uses -------------------------------------------------------------

DISTINCT_FAMILIES = dict(zip(ROLE_KEYS, ["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel",
                                          "India", "Juliet", "Kilo", "Lima"]))


def distinct_mapping():
    return {"roles": {k: {"model": "Gemini " + fam, "effort": "high"} for k, fam in DISTINCT_FAMILIES.items()},
            "aliases": {"haiku": "Gemini Helium", "sonnet": "Gemini Helium", "opus": "Gemini Neon", "fable": "Gemini Neon"},
            "max_agents": 4}


def _plan(agent_type, role):
    return _seam("resolve_call")({"agentType": agent_type, "role": role, "label": "x"}, distinct_mapping(), list(AGENT_NAMES))


def _uses(plan, key):
    assert plan.model.startswith("Gemini " + DISTINCT_FAMILIES[key]), \
        "expected the model of %r (%s), got %r" % (key, DISTINCT_FAMILIES[key], plan.model)


def test_tc112_audit_call_uses_the_auditor_key_not_the_reviewer_key():
    for form in ("ck-auditor", "spec:auditor"):
        plan = _plan(form, "reviewer")
        _uses(plan, "auditor")
        assert plan.type_name == "ck-auditor"
        assert plan.prompt_prefix == ""


def test_tc112_risky_reviewer_keeps_its_own_key():
    for form in ("ck-reviewer", "spec:reviewer"):
        plan = _plan(form, "reviewer_risky")
        _uses(plan, "reviewer_risky")
        assert plan.type_name == "ck-reviewer"
    _uses(_plan("ck-reviewer", "reviewer"), "reviewer")


def test_tc112_arbiter_and_risky_arbiter_keep_their_own_keys():
    for form in ("ck-arbiter", "spec:arbiter"):
        _uses(_plan(form, "arbiter"), "arbiter")
        _uses(_plan(form, "arbiter_risky"), "arbiter_risky")
        assert _plan(form, "arbiter").type_name == "ck-arbiter"


def test_tc112_only_the_arbiter_gets_the_role_prefix():
    assert _plan("ck-arbiter", "arbiter").prompt_prefix == "[ck-role: ck-arbiter]"
    for agent_type, role in (("ck-auditor", "reviewer"), ("ck-reviewer", "reviewer_risky"), ("ck-runner", "runner"),
                             ("ck-implementer", "implementer")):
        assert _plan(agent_type, role).prompt_prefix == ""


def test_tc112_runner_uses_the_runner_key():
    for form in ("ck-runner", "spec:runner"):
        plan = _plan(form, "runner")
        _uses(plan, "runner")
        assert plan.type_name == "ck-runner"
        assert plan.prompt_prefix == ""


# --- P-30: classify_failure --------------------------------------------------------------------------

TZ_HOURS = {"UTC": 0, "GMT": 0, "PST": -8, "PDT": -7, "EST": -5, "EDT": -4}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
WRAPPERS = ["{}", "Error: {}", "{}\n", "agy: {}\n"]
CASES = ["same", "upper", "lower"]


def _instant(y, mo, d, h, mi, tz):
    return dt.datetime(y, mo, d, h, mi, tzinfo=dt.timezone(dt.timedelta(hours=TZ_HOURS[tz])))


def _parse(text):
    assert isinstance(text, str), "resets_at must be an ISO 8601 string, got %r" % (text,)
    value = dt.datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    assert value.tzinfo is not None, "resets_at carries no time zone: %r" % (text,)
    return value


def _vary(text, case):
    return text.upper() if case == "upper" else text.lower() if case == "lower" else text


@st.composite
def refusals(draw):
    """(error_text, expected return time or None) for a text in which Antigravity says a limit is reached."""
    kind = draw(st.sampled_from(["fixture", "iso", "date", "plain-number", "plain-number-two"]))
    case = draw(st.sampled_from(CASES))
    wrapper = draw(st.sampled_from(WRAPPERS))
    expected = None
    if kind == "fixture":
        name = draw(st.sampled_from(sorted(p.name for p in QUOTA_DIR.glob("refusal-*.txt"))))
        text = (QUOTA_DIR / name).read_text().strip()
        expected = {"refusal-with-return-time.txt": _instant(2026, 12, 24, 3, 0, "PST"),
                    "refusal-with-return-date.txt": _instant(2026, 12, 28, 9, 15, "UTC")}.get(name)
    elif kind == "iso":
        y, mo, d = draw(st.integers(2026, 2027)), draw(st.integers(1, 12)), draw(st.integers(1, 28))
        h, mi, tz = draw(st.integers(0, 23)), draw(st.integers(0, 59)), draw(st.sampled_from(sorted(TZ_HOURS)))
        text = ("You have reached your Gemini usage limit for this window. Your quota resets at "
                "%04d-%02d-%02d %02d:%02d %s. Try again after that time." % (y, mo, d, h, mi, tz))
        expected = _instant(y, mo, d, h, mi, tz)
    elif kind == "date":
        y, mo, d = draw(st.integers(2026, 2027)), draw(st.integers(1, 12)), draw(st.integers(1, 28))
        h12, mi, tz = draw(st.integers(1, 12)), draw(st.integers(0, 59)), draw(st.sampled_from(sorted(TZ_HOURS)))
        half = draw(st.sampled_from(["AM", "PM"]))
        text = ("Quota exceeded: you have used all of your weekly Gemini usage. Usage resets on %s %d, %d at %d:%02d %s %s."
                % (MONTHS[mo - 1], d, y, h12, mi, half, tz))
        h24 = (h12 % 12) + (12 if half == "PM" else 0)
        expected = _instant(y, mo, d, h24, mi, tz)
    elif kind == "plain-number":
        n = draw(st.integers(1, 99999))
        text = "You have reached your usage limit of %d requests. Please try again later." % n
    else:
        n = draw(st.integers(1, 99999))
        text = "Gemini quota limit reached (%d of %d)." % (n, n)
    return wrapper.format(_vary(text, case)), expected


NEAR_MISSES = [
    "I added a quota calculator to the billing module and wrote a test for the usage limit it applies.",
    "AssertionError: test_quota_limit_reached failed: expected 3 got 4",
    "FAILED tests/test_quota.py::test_quota_limit_reached - assert False",
    "schema validation failed: required property 'summary' is missing",
    "HTTP 500 Internal Server Error",
    "",
    "   ",
    "The agent explained that quotas are per tenant and that a rate limit applies to the public API.",
    "Traceback (most recent call last):\n  File \"quota.py\", line 3, in check\nValueError: bad input",
    "model returned an empty response",
]


@st.composite
def usage_reports(draw):
    """(usage report or None, windows) where windows are the dicts of the report."""
    shape = draw(st.sampled_from(["absent", "left", "used-reset", "used-no-reset", "two-used", "claude-used", "mixed"]))
    day = lambda n: "2026-12-%02dT%02d:00:00Z" % (draw(st.integers(20, 28)), draw(st.integers(0, 23))) if n else None  # noqa: E731

    def window(gemini, used, reset):
        return {"name": ("Gemini" if gemini else "Claude and GPT") + " window", "gemini": gemini,
                "remainingFraction": 0 if used else draw(st.floats(min_value=0.01, max_value=1.0)),
                "resetsAt": day(reset)}
    if shape == "absent":
        return None, []
    if shape == "left":
        windows = [window(True, False, True), window(False, False, True)]
    elif shape == "used-reset":
        windows = [window(True, True, True), window(False, False, True)]
    elif shape == "used-no-reset":
        windows = [window(True, True, False), window(False, False, True)]
    elif shape == "two-used":
        windows = [window(True, True, True), window(True, True, True), window(False, False, True)]
    elif shape == "claude-used":
        windows = [window(True, False, True), window(False, True, True)]
    else:
        windows = [window(True, True, draw(st.booleans())), window(False, True, True), window(True, True, draw(st.booleans())),
                   window(True, False, True)]
    windows = draw(st.permutations(windows))
    return {"windows": list(windows)}, list(windows)


def _window_time(windows):
    used = [w for w in windows if w["gemini"] and w["remainingFraction"] <= 0 and w["resetsAt"]]
    return max((_parse(w["resetsAt"]) for w in used), default=None)


def _used_up(windows):
    return any(w["gemini"] and w["remainingFraction"] <= 0 for w in windows)


def _same_instant(failure_time, expected):
    if expected is None:
        assert failure_time is None, "a return time was reported although none is stated: %r" % (failure_time,)
    else:
        assert failure_time is not None, "the stated return time %s was not reported" % expected.isoformat()
        assert _parse(failure_time) == expected, "return time %r, expected %s" % (failure_time, expected.isoformat())


@given(refusals(), usage_reports())
@settings(**PURE)
def test_tc83_p30_refusal_text_is_a_quota_stop_with_any_report(refusal, report):
    text, text_time = refusal
    usage, windows = report
    failure = _seam("classify_failure")(text, usage)
    assert failure.kind == "quota", "a refusal text was not a quota stop: %r (%s)" % (text, failure.kind)
    _same_instant(failure.resets_at, text_time or _window_time(windows))


@given(st.sampled_from(NEAR_MISSES), usage_reports())
@settings(**PURE)
def test_tc83_p30_near_miss_is_a_quota_stop_only_with_a_used_up_gemini_window(text, report):
    usage, windows = report
    failure = _seam("classify_failure")(text, usage)
    if _used_up(windows):
        assert failure.kind == "quota", "a used-up Gemini window was not a quota stop: %r" % (failure,)
        _same_instant(failure.resets_at, _window_time(windows))
    else:
        assert failure.kind != "quota", "%r with quota left was taken for a quota stop" % (text,)
        assert failure.resets_at is None
