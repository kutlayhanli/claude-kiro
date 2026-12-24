"""Role to Gemini model mapping, config reading and validation (design.md, Configuration).

Reads only the `antigravity` key of `~/.config/claude-kiro/config.json` (`CK_CONFIG_HOME` respected) and of
`specs/ck.json`; the `agents` section that Claude Code and OpenCode use is never read or written here.
Standard library only.
"""

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Tuple

EFFORTS = ("low", "medium", "high", "xhigh")
DEFAULT_MAX_AGENTS = 4
OTHER_ROLE_DEFAULT = ("Gemini Helium", "high")

DEFAULT_ROLES = {
    "implementer": ("Gemini Helium", "high"),
    "test_writer": ("Gemini Helium", "high"),
    "reviewer": ("Gemini Neon", "high"),
    "fixer": ("Gemini Neon", "high"),
    "reviewer_risky": ("Gemini Neon", "xhigh"),
    "auditor": ("Gemini Neon", "xhigh"),
    "planning": ("Gemini Neon", "xhigh"),
    "arbiter": ("Gemini Neon", "xhigh"),
    "arbiter_risky": ("Gemini Neon", "xhigh"),
    "resolver": ("Gemini Neon", "xhigh"),
    "orchestrator": ("Gemini Helium", "low"),
    "runner": ("Gemini Helium", "low"),
}
DEFAULT_ALIASES = {
    "haiku": "Gemini Helium",
    "sonnet": "Gemini Helium",
    "opus": "Gemini Neon",
    "fable": "Gemini Neon",
}


@dataclass(frozen=True)
class RoleModel:
    model: str   # family name
    effort: str
    source: str  # "default", a config file, or "override"


@dataclass(frozen=True)
class Mapping:
    roles: Dict[str, RoleModel]
    aliases: Dict[str, str]  # haiku | sonnet | opus | fable -> family
    max_agents: Any          # 1 or more; kept as read so check_mapping can refuse a bad value


@dataclass(frozen=True)
class ModelProblem:
    role: str
    value: str
    reason: str
    offered: Tuple[str, ...]  # Gemini labels


def global_config_path() -> Path:
    base = os.environ.get("CK_CONFIG_HOME") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "claude-kiro")
    return Path(base) / "config.json"


def _section(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    section = data.get("antigravity") if isinstance(data, dict) else None
    return section if isinstance(section, dict) else {}


def role_default(role: str) -> Tuple[str, str]:
    """The default for a role: the table, else Gemini Helium high (a new plugin agent needs no change here)."""
    return DEFAULT_ROLES.get(role, OTHER_ROLE_DEFAULT)


def _apply(section: Dict[str, Any], source: str, roles: Dict[str, RoleModel], aliases: Dict[str, str],
           state: Dict[str, Any]) -> None:
    configured = section.get("roles")
    if isinstance(configured, dict):
        for role, entry in configured.items():
            if not isinstance(entry, dict):
                continue
            current = roles.get(role) or RoleModel(*role_default(role), "default")
            model = entry["model"] if "model" in entry else current.model
            effort = entry["effort"] if "effort" in entry else current.effort
            if "model" in entry or "effort" in entry:
                roles[role] = RoleModel(model, effort, source)
    configured = section.get("aliases")
    if isinstance(configured, dict):
        for name, target in configured.items():
            aliases[str(name).lower()] = target
    if "max_agents" in section:
        state["max_agents"] = section["max_agents"]


def _override(item: str, roles: Dict[str, RoleModel], aliases: Dict[str, str], state: Dict[str, Any]) -> None:
    key, sep, value = item.partition("=")
    if not sep or not key:
        raise ValueError("override %r is not ROLE.KEY=VALUE" % item)
    if key == "max_agents":
        try:
            state["max_agents"] = int(value)
        except ValueError:
            state["max_agents"] = value
        return
    name, dot, field = key.rpartition(".")
    if not dot or not name:
        raise ValueError("override %r is not ROLE.KEY=VALUE" % item)
    if name in ("alias", "aliases"):
        aliases[field.lower()] = value
        return
    if field not in ("model", "effort"):
        raise ValueError("override %r: the key must be model or effort" % item)
    current = roles.get(name) or RoleModel(*role_default(name), "default")
    roles[name] = RoleModel(value if field == "model" else current.model,
                            value if field == "effort" else current.effort, "override")


def load_mapping(project_dir: Path, overrides: Sequence[str] = ()) -> Mapping:
    roles = {r: RoleModel(m, e, "default") for r, (m, e) in DEFAULT_ROLES.items()}
    aliases = dict(DEFAULT_ALIASES)
    state: Dict[str, Any] = {"max_agents": DEFAULT_MAX_AGENTS}
    for path in (global_config_path(), Path(project_dir) / "specs" / "ck.json"):
        _apply(_section(path), str(path), roles, aliases, state)
    for item in overrides:
        _override(item, roles, aliases, state)
    return Mapping(roles, aliases, state["max_agents"])


def _is_gemini(value: Any) -> bool:
    return isinstance(value, str) and value.startswith("Gemini ") and value == value.strip() \
        and "  " not in value and len(value) > len("Gemini ")


def _check_pair(role: str, model: Any, effort: Any, offered: Optional[Sequence[Any]],
                labels: Tuple[str, ...]) -> Tuple[ModelProblem, ...]:
    if not _is_gemini(model):
        return (ModelProblem(role, str(model), "not a Gemini model", labels),)
    if effort not in EFFORTS:
        return (ModelProblem(role, str(effort), "effort must be one of %s" % ", ".join(EFFORTS), labels),)
    if offered is None:
        return ()
    families = {o.family for o in offered}
    if model not in families:
        return (ModelProblem(role, model, "model is not offered to this account", labels),)
    if not any(o.family == model and o.effort == effort for o in offered):
        efforts = [o.effort for o in offered if o.family == model]
        return (ModelProblem(role, "%s (%s)" % (model, effort),
                             "effort is not offered for this model (offered: %s)" % ", ".join(efforts), labels),)
    return ()


def check_mapping(mapping: Mapping, offered: Optional[Sequence[Any]]) -> Tuple[ModelProblem, ...]:
    """Every value that is not a usable Gemini model; `offered=None` checks what can be known without the list."""
    labels = tuple(o.label for o in offered if o.family.startswith("Gemini ")) if offered is not None else ()
    problems = []
    for role, rm in mapping.roles.items():
        problems.extend(_check_pair(role, rm.model, rm.effort, offered, labels))
    for name, target in mapping.aliases.items():
        problems.extend(_alias_problem(name, target, offered, labels))
    n = mapping.max_agents
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        problems.append(ModelProblem("max_agents", str(n), "max_agents must be a whole number of 1 or more", labels))
    return tuple(problems)


def _alias_problem(name: str, target: Any, offered: Optional[Sequence[Any]],
                   labels: Tuple[str, ...]) -> Tuple[ModelProblem, ...]:
    role = "aliases.%s" % name
    if not _is_gemini(target):
        return (ModelProblem(role, str(target), "not a Gemini model", labels),)
    if offered is not None and target not in {o.family for o in offered}:
        return (ModelProblem(role, target, "model is not offered to this account", labels),)
    return ()
