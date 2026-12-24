"""Pure decisions of the Antigravity workflow host (design.md, Decision Seams).

Standalone: standard library only, Python 3.8 syntax, no claude_kiro import. The plugin ships a copy of this file.
"""

import datetime as _dt
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

SELF = "self"
ARBITER_PREFIX = "[ck-role: ck-arbiter]"

EFFORTS = ("low", "medium", "high", "xhigh")
EFFORT_LABEL = {"low": "Low", "medium": "Medium", "high": "High", "xhigh": "XHigh"}
# Gemini Carbon is offered at Low, Medium and High only (design.md); every other model also at XHigh.
MAX_EFFORT = {"gemini carbon": "high"}
DEFAULT_EFFORT = "high"
CLAUDE_FAMILIES = ("haiku", "sonnet", "opus", "fable")


class AgentMissing(Exception):
    """The agent of a role is not installed. `role` names it."""

    def __init__(self, role):
        Exception.__init__(self, "the agent for role '%s' is not installed" % role)
        self.role = role


@dataclass(frozen=True)
class CallPlan:
    type_name: str
    role: Optional[str]
    model: str
    prompt_prefix: str


@dataclass(frozen=True)
class Failure:
    kind: str
    detail: str
    resets_at: Optional[str]


# --- resolve_call ---------------------------------------------------------------------------------------

def _agent_role(name):
    """`spec:test-writer` or `ck-test-writer` -> `test_writer`."""
    if not isinstance(name, str):
        return None
    text = name.strip()
    if text.startswith("spec:"):
        text = text[len("spec:"):]
    elif text.startswith("ck-"):
        text = text[len("ck-"):]
    text = text.replace("-", "_")
    return text or None


def _installed_roles(agents):
    roles = set()
    for entry in agents or ():
        name = entry.get("name") if isinstance(entry, dict) else entry
        role = _agent_role(name)
        if role:
            roles.add(role)
    return roles


def _cap(family, effort):
    top = MAX_EFFORT.get(family.lower(), "xhigh")
    if effort not in EFFORTS:
        effort = DEFAULT_EFFORT
    if EFFORTS.index(effort) > EFFORTS.index(top):
        return top
    return effort


def _display(family, effort):
    return "%s (%s)" % (family, EFFORT_LABEL[_cap(family, effort)])


def _family_of(name, mapping, fallback):
    """The Gemini family for a model name of a call; `fallback` when it names none."""
    if not isinstance(name, str) or not name.strip():
        return fallback
    text = re.sub(r"\s*\(.*\)\s*$", "", name.strip())
    if text.lower().startswith("gemini "):
        return text
    lowered = text.lower()
    aliases = mapping.get("aliases") or {}
    for key in CLAUDE_FAMILIES:
        if key in lowered and aliases.get(key):
            return aliases[key]
    return fallback


def resolve_call(opts, mapping, agents):
    opts = opts or {}
    roles = mapping.get("roles") or {}
    role = opts.get("role") if isinstance(opts.get("role"), str) and opts.get("role") else None
    agent_name = opts.get("agentType") or opts.get("agentRole") or role
    agent_role = _agent_role(agent_name) if agent_name else None
    if agent_role == "orchestrator":
        agent_role = None
    if agent_role is not None:
        if agent_role not in _installed_roles(agents):
            raise AgentMissing(agent_role)
        type_name = "ck-" + agent_role.replace("_", "-")
    else:
        type_name = SELF

    planning = roles.get("planning") or {}
    plan_family = planning.get("model") or "Gemini Neon"
    plan_effort = planning.get("effort") or DEFAULT_EFFORT

    key = None
    if role is not None:
        key = role
        if agent_role is not None and agent_role != role and not role.startswith(agent_role + "_") \
                and agent_role in roles:
            key = agent_role  # the audit call: agent ck-auditor with role reviewer uses the auditor key
    elif agent_role is not None and opts.get("model") is None and agent_role in roles:
        key = agent_role

    if key is not None:
        entry = roles.get(key) or planning
        family = entry.get("model") or plan_family
        effort = entry.get("effort") or plan_effort
    else:
        own = roles.get(agent_role) if agent_role else None
        base = own or planning
        family = _family_of(opts.get("model"), mapping, base.get("model") or plan_family)
        effort = opts.get("effort") if opts.get("effort") in EFFORTS or opts.get("effort") == "max" \
            else (base.get("effort") or plan_effort)
        if effort == "max":
            effort = "xhigh"
    prefix = ARBITER_PREFIX if type_name == "ck-arbiter" else ""
    return CallPlan(type_name, role if role is not None else agent_role, _display(family, effort), prefix)


# --- check_result ---------------------------------------------------------------------------------------

def _json_type(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "integer" if value.is_integer() else "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, (list, tuple)):
        return "array"
    if isinstance(value, dict):
        return "object"
    return "other"


def _type_ok(value, types):
    kind = _json_type(value)
    if kind in types:
        return True
    return kind == "integer" and "number" in types


def _validate(value, schema, path):
    if not isinstance(schema, dict):
        return None
    where = path or "result"
    if "const" in schema and value != schema["const"]:
        return "%s is not %r" % (where, schema["const"])
    if "enum" in schema and value not in schema["enum"]:
        return "%s is %r, not one of %s" % (where, value, schema["enum"])
    for key in ("anyOf", "oneOf"):
        if isinstance(schema.get(key), list):
            if not any(_validate(value, s, path) is None for s in schema[key]):
                return "%s matches none of the %s alternatives" % (where, key)
    if isinstance(schema.get("allOf"), list):
        for sub in schema["allOf"]:
            reason = _validate(value, sub, path)
            if reason:
                return reason
    types = schema.get("type")
    if types is None and ("properties" in schema or "required" in schema):
        types = "object"
    if types is not None:
        types = list(types) if isinstance(types, (list, tuple)) else [types]
        if not _type_ok(value, types):
            return "%s is %s, expected %s" % (where, _json_type(value), "/".join(types))
    if isinstance(value, dict):
        for name in schema.get("required") or ():
            if name not in value:
                return "%s lacks the required key '%s'" % (where, name)
        props = schema.get("properties") or {}
        for name, sub in props.items():
            if name in value:
                reason = _validate(value[name], sub, "%s.%s" % (path, name) if path else name)
                if reason:
                    return reason
        extra = schema.get("additionalProperties")
        if extra is False:
            unknown = sorted(k for k in value if k not in props)
            if unknown:
                return "%s has the unexpected key '%s'" % (where, unknown[0])
        elif isinstance(extra, dict):
            for name in value:
                if name not in props:
                    reason = _validate(value[name], extra, "%s.%s" % (path, name) if path else name)
                    if reason:
                        return reason
    if isinstance(value, (list, tuple)):
        if isinstance(schema.get("minItems"), int) and len(value) < schema["minItems"]:
            return "%s has fewer than %d items" % (where, schema["minItems"])
        if isinstance(schema.get("maxItems"), int) and len(value) > schema["maxItems"]:
            return "%s has more than %d items" % (where, schema["maxItems"])
        items = schema.get("items")
        if isinstance(items, dict):
            for index, item in enumerate(value):
                reason = _validate(item, items, "%s[%d]" % (where, index))
                if reason:
                    return reason
    if isinstance(value, str):
        if isinstance(schema.get("minLength"), int) and len(value) < schema["minLength"]:
            return "%s is shorter than %d characters" % (where, schema["minLength"])
        if isinstance(schema.get("maxLength"), int) and len(value) > schema["maxLength"]:
            return "%s is longer than %d characters" % (where, schema["maxLength"])
        if isinstance(schema.get("pattern"), str) and not re.search(schema["pattern"], value):
            return "%s does not match the pattern %s" % (where, schema["pattern"])
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            return "%s is below %s" % (where, schema["minimum"])
        if "maximum" in schema and value > schema["maximum"]:
            return "%s is above %s" % (where, schema["maximum"])
    return None


def check_result(value, schema):
    """A reason when the result is empty or does not match `schema`; None when it can be passed on."""
    if value is None:
        return "the agent returned no result"
    if isinstance(value, str) and not value.strip():
        return "the agent returned an empty result"
    if isinstance(value, (dict, list, tuple)) and len(value) == 0:
        return "the agent returned an empty result"
    if schema is None:
        return None
    return _validate(value, schema, "")


# --- classify_failure -----------------------------------------------------------------------------------

_REFUSAL = [re.compile(p, re.I) for p in (
    r"\byou(?:'ve| have)?\s+(?:reached|hit|exceeded)\s+(?:your|the)\b[^.\n]*?\b(?:usage|quota|rate)?\s*limit",
    r"\bquota\b[ \t]+(?:limit[ \t]+)?(?:reached|exceeded)",
    r"\b(?:used|exhausted)\s+(?:up\s+)?all\s+of\s+your\b[^.\n]*?\b(?:usage|quota)",
    r"\busage\s+limit\s+(?:has\s+been\s+|is\s+)?(?:reached|exceeded)",
)]

_TZ_HOURS = {"UTC": 0, "GMT": 0, "Z": 0, "PST": -8, "PDT": -7, "MST": -7, "MDT": -6, "CST": -6, "CDT": -5,
             "EST": -5, "EDT": -4, "CET": 1, "CEST": 2, "BST": 1}
_MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
_TZ_RE = r"(?P<tz>[A-Za-z]{1,4}|[+-]\d{2}:?\d{2})?"
_ISO = re.compile(r"(?P<y>\d{4})-(?P<mo>\d{2})-(?P<d>\d{2})[T ](?P<h>\d{1,2}):(?P<mi>\d{2})(?::\d{2})?\s*" + _TZ_RE, re.I)
_DATE = re.compile(r"\b(?P<mon>[A-Za-z]{3})[a-z]*\.?\s+(?P<d>\d{1,2}),?\s+(?P<y>\d{4})(?:\s+at)?\s+"
                   r"(?P<h>\d{1,2}):(?P<mi>\d{2})\s*(?P<ap>[AaPp][Mm])?\s*" + _TZ_RE, re.I)


def _zone(text):
    if not text:
        return _dt.timezone.utc
    if text[0] in "+-":
        digits = text[1:].replace(":", "")
        delta = _dt.timedelta(hours=int(digits[:2]), minutes=int(digits[2:4]))
        return _dt.timezone(delta if text[0] == "+" else -delta)
    hours = _TZ_HOURS.get(text.upper())
    return None if hours is None else _dt.timezone(_dt.timedelta(hours=hours))


def _text_time(text):
    for match in _ISO.finditer(text):
        tz = _zone(match.group("tz"))
        if tz is None:
            tz = _dt.timezone.utc
        try:
            return _dt.datetime(int(match.group("y")), int(match.group("mo")), int(match.group("d")),
                                int(match.group("h")), int(match.group("mi")), tzinfo=tz).isoformat()
        except ValueError:
            continue
    for match in _DATE.finditer(text):
        month = _MONTHS.get(match.group("mon").lower())
        tz = _zone(match.group("tz"))
        if month is None:
            continue
        if tz is None:
            tz = _dt.timezone.utc
        hour = int(match.group("h"))
        ap = match.group("ap")
        if ap:
            hour = (hour % 12) + (12 if ap.lower() == "pm" else 0)
        try:
            return _dt.datetime(int(match.group("y")), month, int(match.group("d")), hour,
                                int(match.group("mi")), tzinfo=tz).isoformat()
        except ValueError:
            continue
    return None


def _parse_iso(text):
    try:
        value = _dt.datetime.fromisoformat(str(text).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=_dt.timezone.utc)
    return value


def _used_windows(usage):
    windows = usage.get("windows") if isinstance(usage, dict) else None
    out = []  # type: List[Dict[str, Any]]
    for window in windows if isinstance(windows, list) else ():
        if not isinstance(window, dict) or window.get("gemini") is not True:
            continue
        fraction = window.get("remainingFraction")
        if isinstance(fraction, (int, float)) and not isinstance(fraction, bool) and fraction <= 0:
            out.append(window)
    return out


def classify_failure(error_text, usage):
    text = error_text if isinstance(error_text, str) else ""
    refused = any(p.search(text) for p in _REFUSAL)
    used = _used_windows(usage)
    if not refused and not used:
        stripped = text.strip()
        return Failure("empty" if not stripped else "other", stripped[:500], None)
    resets = _text_time(text) if refused else None
    if resets is None:
        times = [t for t in (_parse_iso(w.get("resetsAt")) for w in used if w.get("resetsAt")) if t is not None]
        if times:
            resets = max(times).isoformat()
    return Failure("quota", text.strip()[:500], resets)
