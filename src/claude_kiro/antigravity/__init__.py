"""Antigravity (`agy`) support for claude-kiro. Constants shared by the package (design.md, New Components)."""

TESTED_VERSION = "1.6.1"
PLUGIN_NAME = "claude-kiro"
MIN_NODE = 20
DEFAULT_MAX_AGENTS = 4

# Hook timeouts in seconds, as configured in the plugin's hooks.json (design.md, Hooks).
PRE_TOOL_TIMEOUT_S = 30
POST_TOOL_TIMEOUT_S = 600
POST_INVOCATION_TIMEOUT_S = 30

# The launcher answers earlier than the hook timeout, so that its own failure answer arrives in time.
PRE_TOOL_DEADLINE_S = 20
POST_TOOL_DEADLINE_S = 585
POST_INVOCATION_DEADLINE_S = 20

HOOK_TIMEOUTS_S = {"pre-tool": PRE_TOOL_TIMEOUT_S, "post-tool": POST_TOOL_TIMEOUT_S,
                   "post-invocation": POST_INVOCATION_TIMEOUT_S}
LAUNCHER_DEADLINES_S = {"pre-tool": PRE_TOOL_DEADLINE_S, "post-tool": POST_TOOL_DEADLINE_S,
                        "post-invocation": POST_INVOCATION_DEADLINE_S}
