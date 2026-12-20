"""Hook execution runner for Claude Code integration."""

import importlib
import re
from typing import Any, Dict, List, Optional


class HookRegistry:
    """Registry of available hooks for Claude Kiro."""

    _hooks: Dict[str, str] = {
        "post-file-ops": "claude_kiro.hooks.post_file_ops_spec_context:hook",
        "pre-tool-guard": "claude_kiro.hooks.pre_tool_guard:hook",
        "done-verify": "claude_kiro.hooks.done_verify:hook",
        "post-bash-check": "claude_kiro.hooks.post_bash_check:hook",
        "stop-verify": "claude_kiro.hooks.stop_verify:hook",
        "research-ledger": "claude_kiro.hooks.research_ledger:hook",
    }

    descriptions: Dict[str, str] = {
        "post-file-ops": "Injects spec task context after file edits; records tasks.md edits",
        "pre-tool-guard": "Asks before tests are weakened/deleted or requirements/test plan edited mid-implementation",
        "done-verify": "Runs the task's verification gate when it is marked Done; reports a failure to Claude",
        "post-bash-check": "Reports a Bash command that weakened or deleted an existing test (also run by done-verify)",
        "stop-verify": "Warns at the end of a turn about Done tasks that never passed the gate (runs no tests)",
        "research-ledger": "Records research WebFetch/WebSearch calls in the run's ledger and enforces the call caps",
    }

    def get_hook(self, name: str) -> Optional[str]:
        """Get hook module path by name.

        Args:
            name: Hook name (e.g., 'post-file-ops')

        Returns:
            Module path string if hook exists, None otherwise
        """
        return self._hooks.get(name)

    def list_hooks(self) -> List[str]:
        """List all available hook names.

        Returns:
            List of hook names
        """
        return list(self._hooks.keys())



# Shell guard for the research-ledger hook: starts no process unless a live-run marker exists in the project
# directory or the current directory, or in a directory above either (Read is the most frequent tool call).
RESEARCH_HOOK_COMMAND = (
    'for d in "${CLAUDE_PROJECT_DIR:-$PWD}" "$PWD"; do while [ "${d#/}" != "$d" ]; do '
    'for m in "$d"/.ck/research/active/*.json; do [ -e "$m" ] && exec ck --hook research-ledger; done; '
    'd=${d%/*}; done; done; exit 0'
)

_GUARDED_HOOK = re.compile(r"exec ck --hook ([\w-]+);")


def ck_hook_name(command: Any) -> Optional[str]:
    """The ck hook a settings command runs: `ck --hook <name>` or the guarded research form; None for others."""
    if not isinstance(command, str):
        return None
    if command.startswith("ck --hook "):
        parts = command.split()
        return parts[-1] if parts else None
    if command.startswith("for d in ") and "/.ck/research/active/" in command:
        m = _GUARDED_HOOK.search(command)
        return m.group(1) if m else None
    return None


def _spec_command(spec: Dict[str, Any]) -> str:
    return spec.get("command") or f"ck --hook {spec['hook']}"


# Claude Code settings entries that `ck init` installs. Timeouts are in seconds.
HOOK_SETTINGS: List[Dict[str, Any]] = [
    {"event": "PreToolUse", "matcher": "Edit|Write|MultiEdit|Bash", "hook": "pre-tool-guard", "timeout": 30},
    {"event": "PostToolUse", "matcher": "Edit|Write|MultiEdit", "hook": "post-file-ops", "timeout": 10},
    {"event": "PostToolUse", "matcher": "Edit|Write|MultiEdit|Bash", "hook": "done-verify", "timeout": 600},
    {"event": "Stop", "matcher": None, "hook": "stop-verify", "timeout": 30},
    {"event": "PreToolUse", "matcher": "WebFetch|WebSearch|Read", "hook": "research-ledger", "timeout": 30,
     "command": RESEARCH_HOOK_COMMAND},
    {"event": "PostToolUse", "matcher": "WebFetch", "hook": "research-ledger", "timeout": 30,
     "command": RESEARCH_HOOK_COMMAND},
]


def install_hook_settings(settings: Dict[str, Any]) -> Dict[str, Any]:
    """Add Claude Kiro hooks to a settings dict, replacing older ck entries only.

    ck entries an older version installed that are no longer wanted (e.g. the
    SubagentStop gate) are removed. Hooks from other tools are left untouched.
    """
    hooks = settings.setdefault("hooks", {})
    wanted = {(spec["event"], _spec_command(spec)) for spec in HOOK_SETTINGS}
    for event in list(hooks):
        groups = hooks[event] if isinstance(hooks[event], list) else []
        kept_groups = []
        for group in groups:
            entries = group.get("hooks", []) if isinstance(group, dict) else []
            kept = [
                h
                for h in entries
                if not (
                    isinstance(h, dict)
                    and ck_hook_name(h.get("command", "")) is not None
                    and (event, h["command"]) not in wanted
                )
            ]
            if kept or not entries:
                kept_groups.append({**group, "hooks": kept} if isinstance(group, dict) else group)
        if kept_groups:
            hooks[event] = kept_groups
        else:
            del hooks[event]
    for spec in HOOK_SETTINGS:
        command = _spec_command(spec)
        groups = [
            g
            for g in hooks.get(spec["event"], [])
            if not any(
                isinstance(h, dict)
                and (h.get("command", "") == command or "ckh-" in h.get("command", "")
                     or (ck_hook_name(h.get("command", "")) == spec["hook"] and g.get("matcher") == spec["matcher"]))
                for h in g.get("hooks", [])
            )
        ]
        group: Dict[str, Any] = {"hooks": [{"type": "command", "command": command, "timeout": spec["timeout"]}]}
        if spec["matcher"]:
            group = {"matcher": spec["matcher"], **group}
        groups.append(group)
        hooks[spec["event"]] = groups
    return settings


def configured_hooks(settings: Dict[str, Any]) -> Dict[str, List[str]]:
    """Map event -> ck hook names configured for it."""
    found: Dict[str, List[str]] = {}
    for event, groups in settings.get("hooks", {}).items():
        for group in groups if isinstance(groups, list) else []:
            for h in group.get("hooks", []) if isinstance(group, dict) else []:
                cmd = h.get("command", "") if isinstance(h, dict) else ""
                name = ck_hook_name(cmd)
                if name:
                    found.setdefault(event, []).append(name)
    return found



def execute_hook(
    hook_name: str, input_data: Dict[str, Any]
) -> Optional[Dict[str, Any]]:
    """Execute a hook by name with the provided input data.

    Args:
        hook_name: Name of the hook to execute
        input_data: JSON data to pass to the hook

    Returns:
        Hook output as dict, or None if no output

    Raises:
        ValueError: If hook is not found
        Exception: If hook execution fails
    """
    registry = HookRegistry()
    hook_path = registry.get_hook(hook_name)

    if not hook_path:
        raise ValueError(
            f"Hook '{hook_name}' not found. Available: {', '.join(registry.list_hooks())}"
        )

    # Parse module and function name
    if ":" in hook_path:
        module_path, func_name = hook_path.rsplit(":", 1)
    else:
        module_path = hook_path
        func_name = "hook"

    try:
        # Import the hook module
        module = importlib.import_module(module_path)

        # Get the hook function
        if not hasattr(module, func_name):
            raise ValueError(
                f"Hook module {module_path} does not have function '{func_name}'"
            )

        hook_func = getattr(module, func_name)

        # Execute the hook - it's now a clean function that takes dict and returns dict
        return hook_func(input_data)

    except ImportError as e:
        raise ImportError(f"Failed to import hook module {module_path}: {e}")
    except Exception as e:
        raise Exception(f"Hook execution failed: {e}")
