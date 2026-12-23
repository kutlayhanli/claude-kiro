"""Which model and effort each spec-workflow role uses.

Resolved from, lowest to highest precedence:
  1. built-in defaults (DEFAULTS below)
  2. global preferences: ~/.config/claude-kiro/config.json, key "agents"
     ($CK_CONFIG_HOME overrides the directory)
  3. the project's specs/ck.json, key "agents"
  4. overrides for one run (`ck agents --override role.key=value`, or the
     --model/--effort flags of /spec:implement)

Model values: an alias (sonnet, opus, haiku, fable; each means the newest model
of that family), a full claude-* ID, or "inherit" (use the session's model).
Effort values: low, medium, high, xhigh, max, or "inherit".
"""

import copy
import json
import os
import re
import secrets
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from claude_kiro.paths import CONFIG_FILE

MODELS = ("haiku", "sonnet", "opus", "fable")  # ascending capability
EFFORTS = ("low", "medium", "high", "xhigh", "max")  # ascending
INHERIT = "inherit"

DEFAULT_ALLOWED_DOMAINS = (
    "pypi.org",
    "files.pythonhosted.org",
    "registry.npmjs.org",
    "github.com",
    "codeload.github.com",
    "objects.githubusercontent.com",
)
_DOMAIN = re.compile(r"^(\*\.)?[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)*(:\d+)?$")

DEFAULTS: Dict[str, Dict[str, Any]] = {
    # /spec:plan and /spec:create: if the session runs below this, ask me whether to switch.
    "planning": {"min_model": "opus", "min_effort": "medium", "ask": True},
    # Agents that write code for impl-track tasks (and their retries).
    # escalate: bigger models to try, in order, once a task's retries or review
    # rounds run out on the role's model (one extra attempt each). [] = off.
    # Starting tier per task (both tracks; escalation then climbs only above it):
    # risky_model: where a **Risk:** safety task (tagged, or touching a risk_paths
    #   file in specs/ck.json) starts. null = the top of `escalate`, else `model`.
    #   Escalation only fires on failures we detect; safety bugs often pass every
    #   test, so a safety task starts on the strong model instead of earning it.
    # complexity_routing: true = a **Complexity:** High task starts at the first
    #   `escalate` model, skipping the cheap one; Low/Medium start at `model`.
    # A starting tier never steps below `model`.
    "implementer": {"model": "sonnet", "effort": "medium", "escalate": [], "risky_model": None, "complexity_routing": False},
    # Agents that write test-track tasks. null = same as implementer.
    "test_writer": {"model": None, "effort": None, "escalate": None},
    # Reviews each task's diff against design.md and requirements.md before it merges.
    # rounds: how many times the implementer may revise after blocking findings.
    # model/effort review normal tasks; set a cheaper model (e.g. sonnet) to save on them.
    # risky_model/risky_effort review every **Risk:** safety task, whatever model/effort
    # say (never below them): a cheap reviewer approved send-path and price-tripwire
    # code with real safety bugs that an Opus reviewer caught.
    # cross_test: true = once a wave of test-track tasks has merged, one read-only agent
    # (at risky_model/risky_effort) checks the merged test files agree with each other
    # and with design.md's data models, starting from `ck lint --contracts`. Report only.
    # Default on (7.1); set false globally or per project to turn it off (7.3).
    "reviewer": {"model": "opus", "effort": "high", "enabled": True, "rounds": 1, "risky_model": "opus", "risky_effort": "high", "cross_test": True},
    # Decides disputed review findings. Unset values follow reviewer.risky_model and
    # reviewer.risky_effort (resolve() fills them and names that source).
    "arbiter": {"model": None, "effort": None, "risky_model": None, "risky_effort": None},
    # Repairs a red target branch: reads the failing gate, decides environment vs code, fixes.
    # Judgment-heavy and rare (about once a run). null = same as implementer.
    # escalate: null = the implementer's list (models not above the fixer's are skipped).
    "fixer": {"model": "opus", "effort": "medium", "escalate": None},
    # Mechanical workflow steps: plan (`ck plan` + worktrees), conflict-free merges,
    # gates, re-checks. Their decisions are coded in the workflow; the agent runs a
    # command and reports.
    "orchestrator": {"model": "sonnet", "effort": "low"},
    # Resolves a merge conflict in the task worktree. A bad resolution lands broken
    # or weakened code on the target, so it gets a strong model.
    "resolver": {"model": "opus", "effort": "high"},
    # Research track: the researcher writes findings, the verifier re-checks each claim.
    "researcher": {"model": "sonnet", "effort": "medium"},
    "verifier": {"model": "sonnet", "effort": "high"},
    # How many tasks may have an implementing agent at work at once (review and the
    # merge queue don't count). null = unlimited; lower it for memory-heavy test
    # suites or a tight usage budget.
    # allowed_domains: the only hosts shell commands may reach when `ck run` sandboxes
    # the session (package registries and GitHub). [] = no network at all.
    # budget_usd: `ck run`'s spend cap (null = $40, or budget_per_task_usd x the tasks not Done
    # when that is set); `ck run --budget` overrides both for one run.
    "run": {"max_concurrent": None, "allowed_domains": list(DEFAULT_ALLOWED_DOMAINS), "budget_usd": None,
            "budget_per_task_usd": None,
            # finish_first: true = a task whose agent is done may land before the others still running
            # (landing order follows finish order); off = land in task order.
            "finish_first": True,
            # handoff: true = a whole-spec /spec:implement started from a .claude/worktrees/ session hands the run to
            # `ck run` in the main checkout; false (default) = it runs as a workflow in the session, where its
            # progress is visible. /spec:create and /spec:review always run in the session.
            "handoff": False,
            # analytics: record each `ck run` into the local stats database. machine_label: a slug
            # naming this machine in exports (null = unset).
            "analytics": True, "machine_label": None,
            # notify_command: a shell command `ck` runs (in the main checkout) when a task parks as needs-input;
            # it gets a Notification-hook JSON on stdin and CK_NOTIFY_MESSAGE. null = no notification.
            "notify_command": None,
            # eta_slip_minutes: a slip notice is sent when the finish estimate moves later than the launch
            # estimate's p90 by more than this many minutes (and again at each further multiple).
            "eta_slip_minutes": 15},
}

ROLE_KEYS = {
    "planning": {"min_model", "min_effort", "ask"},
    "implementer": {"model", "effort", "escalate", "risky_model", "complexity_routing"},
    "test_writer": {"model", "effort", "escalate"},
    "reviewer": {"model", "effort", "enabled", "rounds", "risky_model", "risky_effort", "cross_test"},
    "fixer": {"model", "effort", "escalate"},
    "arbiter": {"model", "effort", "risky_model", "risky_effort"},
    "orchestrator": {"model", "effort"},
    "resolver": {"model", "effort"},
    "researcher": {"model", "effort"},
    "verifier": {"model", "effort"},
    "run": {"max_concurrent", "allowed_domains", "budget_usd", "budget_per_task_usd", "finish_first", "handoff", "analytics", "machine_label", "notify_command",
            "eta_slip_minutes"},
}
UNLIMITED = "unlimited"


class AgentConfigError(ValueError):
    pass


def core_count() -> Optional[int]:
    """CPUs this process may use: the affinity mask where the platform has one, else os.cpu_count()."""
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0))
    return os.cpu_count()


def runtime_agent_slots(cpus: Optional[int], env: Mapping[str, str]) -> int:
    """How many agent slots this machine runs at once: CK_AGENT_SLOTS if it is a positive int,
    else min(16, cpus - 2), at least 1. This is the one place the runtime cap is computed."""
    override = (env.get("CK_AGENT_SLOTS") or "").strip()
    if override.isdigit() and int(override) >= 1:
        return int(override)
    if cpus is None:
        return 1
    return max(1, min(16, cpus - 2))


# Claude Code's ceiling for one foreground Bash command when nothing raises it (10 minutes).
BASH_DEFAULT_CEILING_MS = 600000


def _env_ms(value: Optional[str]) -> int:
    """A Claude Code millisecond variable as Claude Code reads it (digits, `2e3`, `64_000`); 0 when unset or bad."""
    try:
        n = float(str(value or "").strip().replace("_", ""))
    except ValueError:
        return 0
    return int(n) if n > 0 and n != float("inf") else 0


def bash_timeout_ms(env: Mapping[str, str]) -> int:
    """The longest timeout this session's Bash tool accepts: the larger of BASH_MAX_TIMEOUT_MS and
    BASH_DEFAULT_TIMEOUT_MS, never below the 10-minute default. The workflow's thin gates ask for it (gateWaitMs)."""
    return max(BASH_DEFAULT_CEILING_MS, _env_ms(env.get("BASH_MAX_TIMEOUT_MS")), _env_ms(env.get("BASH_DEFAULT_TIMEOUT_MS")))


def gate_wait_ms(config: Mapping[str, Any]) -> int:
    """How long one attributed `ck gate` may take, as a Bash timeout: each of its steps (install, the collect
    command, every verify command, the rerun of failures) is bounded by verify_timeout, plus 10 minutes of slack."""
    timeout = int(config.get("verify_timeout", 540))
    steps = len(config.get("verify") or []) + 3
    return steps * timeout * 1000 + BASH_DEFAULT_CEILING_MS


def runtime_info(env: Optional[Mapping[str, str]] = None) -> Dict[str, int]:
    """The machine facts `ck agents --json` reports under "runtime"."""
    cpus = core_count() or 1
    env = os.environ if env is None else env
    return {"cpus": cpus, "agentSlots": runtime_agent_slots(cpus, env), "bashTimeoutMs": bash_timeout_ms(env)}


def global_config_path() -> Path:
    base = os.environ.get("CK_CONFIG_HOME") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "claude-kiro"
    )
    return Path(base) / "config.json"


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _valid_model(value: Any, allow_inherit: bool = True) -> bool:
    if value is None:
        return True
    if not isinstance(value, str):
        return False
    return value in MODELS or value.startswith("claude-") or (allow_inherit and value == INHERIT)


def _valid_effort(value: Any, allow_inherit: bool = True) -> bool:
    return value is None or value in EFFORTS or (allow_inherit and value == INHERIT)


_MACHINE_LABEL = re.compile(r"[a-z0-9-]{1,32}")
MACHINE_LABEL_ERROR = "machine label must be 1-32 lowercase letters, digits or hyphens"


def valid_machine_label(value: Any) -> bool:
    return isinstance(value, str) and _MACHINE_LABEL.fullmatch(value) is not None


validate_machine_label = valid_machine_label


def _coerce(role: str, key: str, value: Any) -> Any:
    """Validate one setting; strings from the command line are converted."""
    if key not in ROLE_KEYS.get(role, set()):
        raise AgentConfigError(f"unknown setting {role}.{key} (known: {', '.join(sorted(ROLE_KEYS.get(role, ())) or '-')})")
    if key == "escalate" and isinstance(value, str) and value.strip().lower() in ("none", "off"):
        value = []  # an explicit "no escalation", so it can switch off a list saved in a lower layer
    if key == "allowed_domains" and isinstance(value, str) and value.strip().lower() in ("none", "off", "[]", ""):
        value = []  # no network for sandboxed commands
    if key == "machine_label" and role == "run":
        if value is None or value in ("none", "default"):
            return None
        if not valid_machine_label(value):
            raise AgentConfigError(MACHINE_LABEL_ERROR)
        return value
    if key == "notify_command" and role == "run":
        if value is None or (isinstance(value, str) and value.strip().lower() in ("none", "default", "null")):
            return None
        if not isinstance(value, str) or not value.strip():
            raise AgentConfigError("run.notify_command must be a non-empty command, or default to remove it")
        return value
    if isinstance(value, str) and value.lower() in ("null", "none", "default"):
        value = None
    if key in ("ask", "enabled", "complexity_routing", "cross_test", "analytics", "finish_first", "handoff"):
        if value is None and key == "finish_first":
            return None  # reset: the key is removed and the default (true) applies
        if isinstance(value, str):
            if value.lower() not in ("true", "false", "yes", "no", "on", "off"):
                raise AgentConfigError(f"{role}.{key} must be true or false (also yes/no, on/off)")
            value = value.lower() in ("true", "yes", "on")
        if not isinstance(value, bool):
            raise AgentConfigError(f"{role}.{key} must be true or false (also yes/no, on/off)")
        return value
    if key == "escalate":
        if value is None:
            return None
        if isinstance(value, str):
            value = [] if value.strip().lower() in ("", "off", "[]") else [m.strip() for m in value.split(",")]
        if not isinstance(value, list) or any(not isinstance(m, str) or not m or not _valid_model(m, allow_inherit=False) for m in value):
            raise AgentConfigError(f"{role}.escalate must be a comma-separated list of models ({', '.join(MODELS)} or claude-* IDs), or none")
        return value
    if key == "allowed_domains":
        if value is None:
            return None
        if isinstance(value, str):
            value = [d.strip() for d in value.split(",")]
        if not isinstance(value, list) or any(not isinstance(d, str) or not _DOMAIN.match(d) for d in value):
            raise AgentConfigError(f"{role}.allowed_domains must be a comma-separated list of host names (e.g. pypi.org,*.github.com), or none")
        return value
    if key == "max_concurrent":
        if value is None or value == UNLIMITED:
            return value
        try:
            number = int(str(value))
        except ValueError:
            number = 0
        if number < 1:
            raise AgentConfigError(f"{role}.max_concurrent must be a whole number of 1 or more, or {UNLIMITED}")
        return number
    if key == "eta_slip_minutes":
        if value is None:
            return None
        try:
            number = int(str(value))
        except ValueError:
            number = 0
        if isinstance(value, bool) or number < 1 or str(value).strip() != str(number):
            raise AgentConfigError(f"{role}.eta_slip_minutes must be a whole number of 1 or more")
        return number
    if key in ("budget_usd", "budget_per_task_usd"):
        if value is None:
            return None
        try:
            number = float(str(value).lstrip("$"))
        except ValueError:
            number = 0.0
        if not 0 < number < float("inf"):
            raise AgentConfigError(f"{role}.{key} must be a positive number of US dollars, or default")
        return int(number) if number.is_integer() else number
    if key == "rounds":
        try:
            value = int(value)
        except (TypeError, ValueError):
            raise AgentConfigError(f"{role}.rounds must be a whole number")
        if value < 0:
            raise AgentConfigError(f"{role}.rounds must be 0 or more")
        return value
    if key in ("model", "min_model", "risky_model"):
        # implementer.risky_model names a tier to start at; "inherit" is no tier.
        inherit_ok = key == "model" or (key == "risky_model" and role in ("reviewer", "arbiter"))
        if not _valid_model(value, allow_inherit=inherit_ok):
            raise AgentConfigError(f"{role}.{key}: unknown model {value!r} (use {', '.join(MODELS)}, a claude-* ID{', or inherit' if inherit_ok else ''})")
        return value
    if key in ("effort", "min_effort", "risky_effort"):
        if not _valid_effort(value, allow_inherit=key in ("effort", "risky_effort")):
            raise AgentConfigError(f"{role}.{key}: unknown effort {value!r} (use {', '.join(EFFORTS)} or inherit)")
        return value
    return value


def _merge(into: Dict[str, Dict[str, Any]], layer: Any, source: str, sources: Dict[str, str]) -> None:
    if not isinstance(layer, dict):
        return
    for role, settings in layer.items():
        if role not in DEFAULTS or not isinstance(settings, dict):
            raise AgentConfigError(f"{source}: unknown agent role {role!r} (known: {', '.join(DEFAULTS)})")
        for key, value in settings.items():
            into[role][key] = _coerce(role, key, value)
            sources[f"{role}.{key}"] = source


def parse_override(text: str) -> Tuple[str, str, str]:
    """'reviewer.effort=xhigh' -> ('reviewer', 'effort', 'xhigh')."""
    if "=" not in text or "." not in text.split("=", 1)[0]:
        raise AgentConfigError(f"override {text!r} must look like role.key=value, e.g. implementer.model=haiku")
    path, value = text.split("=", 1)
    role, key = path.split(".", 1)
    key = key.strip()
    # Whitespace is part of a machine label or boolean word, so it must be rejected, not trimmed away.
    return role.strip(), key, value if key in ("machine_label", "analytics", "notify_command") else value.strip()


def resolve(project_dir: Path, overrides: Optional[List[str]] = None) -> Dict[str, Any]:
    """Effective settings per role, with where each value came from."""
    return resolve_layers(_read_json(global_config_path()).get("agents"), str(global_config_path()),
                          _read_json(project_dir / CONFIG_FILE).get("agents"), overrides)


def resolve_layers(global_layer: Any, global_source: str, project_layer: Any,
                   overrides: Optional[List[str]] = None) -> Dict[str, Any]:
    """`resolve` from already-read layers: the user's global "agents" object, then specs/ck.json's, then overrides."""
    roles = copy.deepcopy(DEFAULTS)
    sources = {f"{r}.{k}": "default" for r, s in DEFAULTS.items() for k in s}
    _merge(roles, global_layer, global_source, sources)
    _merge(roles, project_layer, CONFIG_FILE, sources)
    layer: Dict[str, Dict[str, Any]] = {}
    for text in overrides or []:
        role, key, value = parse_override(text)
        layer.setdefault(role, {})[key] = value
    _merge(roles, layer, "override", sources)

    # Roles that follow the implementer unless set.
    for role in ("test_writer", "fixer"):
        for key in ("model", "effort", "escalate"):
            if roles[role][key] is None:
                roles[role][key] = roles["implementer"][key]
                sources[f"{role}.{key}"] = f"implementer ({sources['implementer.' + key]})"
    # The arbiter's unset values follow the reviewer's risky settings.
    for key in ("model", "effort", "risky_model", "risky_effort"):
        if roles["arbiter"][key] is None:
            suffix = "model" if key.endswith("model") else "effort"
            roles["arbiter"][key] = roles["reviewer"]["risky_" + suffix]
            sources[f"arbiter.{key}"] = f"reviewer.risky_{suffix} ({sources['reviewer.risky_' + suffix]})"
    if roles["run"]["allowed_domains"] is None:
        roles["run"]["allowed_domains"] = list(DEFAULT_ALLOWED_DOMAINS)
    if roles["run"]["max_concurrent"] == UNLIMITED:
        roles["run"]["max_concurrent"] = None
    return {"roles": roles, "sources": sources}


def write_setting(path: Path, role: str, key: str, value: str) -> Dict[str, Any]:
    """Set agents.<role>.<key> in a JSON config file (global preferences or specs/ck.json)."""
    if role not in DEFAULTS:
        raise AgentConfigError(f"unknown agent role {role!r} (known: {', '.join(DEFAULTS)})")
    coerced = _coerce(role, key, value)
    data = _read_json(path)
    agents = data.setdefault("agents", {})
    if not isinstance(agents, dict):
        raise AgentConfigError(f"{path}: \"agents\" must be an object")
    settings = agents.setdefault(role, {})
    if coerced is None:
        settings.pop(key, None)
        if not settings:
            agents.pop(role, None)
    else:
        settings[key] = coerced
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        private = (path.stat().st_mode & 0o777) == 0o600
    except OSError:
        private = False
    if private:
        _write_private(path, data)
    else:
        path.write_text(json.dumps(data, indent=2) + "\n")
    return data


def _write_private(path: Path, data: Dict[str, Any]) -> None:
    """Write JSON through a temp file at 0600, then replace; the result is 0600."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(data, indent=2) + "\n")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
    os.chmod(path, 0o600)


def _decode_salt(value: Any) -> Optional[bytes]:
    """The raw salt bytes for a stored hex string, or None if it is absent or not valid hex."""
    if not isinstance(value, str) or not value:
        return None
    try:
        return bytes.fromhex(value)
    except ValueError:
        return None


def read_salt() -> Optional[bytes]:
    """The pseudonym salt (raw bytes, stored as hex) in the global config file, or None.

    A stored value that is not valid hex counts as no salt.
    """
    return _decode_salt(_read_json(global_config_path()).get("stats_salt")) or None


def _read_config_strict(path: Path) -> Dict[str, Any]:
    """Like _read_json, but a file that exists and is not a readable JSON object is an error."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise AgentConfigError(f"{path}: cannot read as JSON ({exc}); not overwriting it")
    if not isinstance(data, dict):
        raise AgentConfigError(f"{path}: must hold a JSON object; not overwriting it")
    return data


def ensure_salt() -> bytes:
    """Return the pseudonym salt (32 random bytes), creating it once; stored as hex, file ends up 0600.

    Raises AgentConfigError if the config file exists but cannot be parsed, rather than replacing it.
    """
    path = global_config_path()
    data = _read_config_strict(path)
    salt = _decode_salt(data.get("stats_salt"))
    if salt:
        return salt
    salt = secrets.token_bytes(32)
    # Re-read just before writing so a salt created meanwhile by another process wins.
    data = _read_config_strict(path)
    existing = _decode_salt(data.get("stats_salt"))
    if existing:
        return existing
    data["stats_salt"] = salt.hex()
    _write_private(path, data)
    return salt


def _rank(value: str, order: Tuple[str, ...]) -> Optional[int]:
    return order.index(value) if value in order else None


def model_family(model: str) -> Optional[str]:
    """'claude-opus-5-5' or 'opus' -> 'opus'; None for anything else."""
    text = (model or "").lower()
    for family in MODELS:
        if family in text:
            return family
    return None


GUARD_LADDER = ("sonnet", "opus", "fable")


def guard_ladder(model: Optional[str]) -> List[str]:
    """Models to try, in order, after a guard stop on `model`: the ladder models ranked above its family.

    The single source of the rule (S20). None, inherited or unknown gives all three; `fable` gives [].
    It ignores implementer.escalate.
    """
    family = model_family(model) if isinstance(model, str) else None
    if family is None:
        return list(GUARD_LADDER)
    rank = MODELS.index(family)
    return [m for m in GUARD_LADDER if MODELS.index(m) > rank]


def meets_planning_bar(model: str, effort: Optional[str], planning: Dict[str, Any]) -> Tuple[bool, str]:
    """Whether a session's model/effort is at least the planning minimum, and why not."""
    family = model_family(model)
    need_model, need_effort = planning.get("min_model"), planning.get("min_effort")
    if need_model and family and _rank(family, MODELS) < _rank(model_family(need_model) or need_model, MODELS):
        return False, f"model {model} is below {need_model}"
    if need_model and not family:
        return False, f"model {model!r} is not a known family; expected {need_model} or higher"
    if need_effort and effort and effort in EFFORTS and _rank(effort, EFFORTS) < _rank(need_effort, EFFORTS):
        return False, f"effort {effort} is below {need_effort}"
    return True, "ok"


# --- Agent types for vendored projects ------------------------------------------
# The plugin ships one agent type per role (plugin/agents/, `spec:<name>`) with the
# default model and effort; skills pass each project's model and effort per Agent
# call. A vendored project (no plugin) gets .claude/agents/ck-<name>.md instead,
# generated from the same plugin agent files with the project's resolved settings.

AGENTS_DIR = ".claude/agents"
GENERATED_MARK = "<!-- generated by `ck agents sync`; edits are overwritten. Change settings with `ck agents set`. -->"


def _yaml_value(value: str) -> str:
    return f'"{value}"' if ": " in value or value.startswith(("'", '"')) else value


def agent_type_files(roles: Dict[str, Dict[str, Any]], reader: Optional[Any] = None) -> Dict[str, str]:
    """File name -> content of each ck-* agent type, for the resolved roles. `inherit` leaves the field out.

    `reader` supplies the plugin agent sources (default: the installed plugin dir)."""
    from claude_kiro import plugin

    files = {}
    for name, (meta, body) in plugin.agent_sources(reader).items():
        role = plugin.AGENT_ROLES[name]
        # The runner has no role: its frontmatter is fixed in the plugin file.
        settings = roles[role] if role else {"model": meta.get("model"), "effort": meta.get("effort")}
        lines = ["---", f"name: ck-{name}", f"description: {_yaml_value(meta['description'])}"]
        for key in ("model", "effort"):
            if settings.get(key) and settings[key] != INHERIT:
                lines.append(f"{key}: {settings[key]}")
        if meta.get("tools"):
            lines.append(f"tools: {meta['tools']}")
        if meta.get("maxTurns"):
            lines.append(f"maxTurns: {meta['maxTurns']}")
        lines += ["---", "", GENERATED_MARK, "", body, ""]
        files[f"ck-{name}.md"] = "\n".join(lines)
    return files


def generated_agent_files(project_dir: Path) -> List[Path]:
    """ck-* agent files in the project that ck generated (they carry GENERATED_MARK)."""
    target = project_dir / AGENTS_DIR
    if not target.is_dir():
        return []
    return sorted(p for p in target.glob("ck-*.md") if GENERATED_MARK in p.read_text())


def sync_agent_types(project_dir: Path, overrides: Optional[List[str]] = None, dry_run: bool = False) -> Dict[str, Any]:
    """Write .claude/agents/ck-*.md from the resolved roles.

    A file without GENERATED_MARK is the user's own and is left alone ("skipped").
    "created_dir" matters: Claude Code watches an existing agents directory, but
    a session started before the directory existed needs a restart to see it.
    """
    roles = resolve(project_dir, overrides)["roles"]
    target = project_dir / AGENTS_DIR
    result: Dict[str, Any] = {
        "dir": str(target),
        "created_dir": not target.is_dir(),
        "changed": [],
        "unchanged": [],
        "skipped": [],
    }
    for fname, content in agent_type_files(roles).items():
        path = target / fname
        current = path.read_text() if path.exists() else None
        if current == content:
            result["unchanged"].append(fname)
        elif current is not None and GENERATED_MARK not in current:
            result["skipped"].append(fname)
        else:
            result["changed"].append(fname)
            if not dry_run:
                target.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
    return result
