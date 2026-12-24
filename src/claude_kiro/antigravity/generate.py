"""Render `plugin/` into an Antigravity plugin, in memory (design.md, Generated plugin).

Nothing here is edited by hand or committed. The lists of skills, agents, workflows and resources come from the
directories of the source, never from `SKILLS` or `AGENT_ROLES` in `claude_kiro.plugin` (2.2). Whatever cannot be
expressed stops generation with every problem listed in one `GenerationError` (2.4).
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path, PurePath
from typing import Mapping

from . import HOOK_TIMEOUTS_S, PLUGIN_NAME
from .rewrite import Problem, leftovers, rewrite_tree

__all__ = [
    "GenerationError", "HOOK_MAP", "SCHEMA", "UnmappedTool", "agent_tools", "find_problems", "render_plugin",
    "runner_path",
]

SCHEMA = "ck-antigravity-plugin/1"

SKILL_LIMIT = 46080     # bytes: Antigravity's activation limit
DESCRIPTION_LIMIT = 1024    # characters
NAME_LIMIT = 64     # characters

# design.md, Generated plugin, Tools. Order is the order of the list that an agent file gets.
FULL_TOOLS = ("read_file", "edit_file", "write_file", "run_command", "manage_task", "search_web")
TOOL_MAP = {
    "Read": ("read_file",), "Grep": ("read_file",), "Glob": ("read_file",),
    "Edit": ("edit_file",), "MultiEdit": ("edit_file",), "Write": ("write_file",),
    "Bash": ("run_command", "manage_task"), "WebSearch": ("search_web",),
    # Antigravity 1.6.1 lists read_url_content but does not let the model call it (checked live 2026-12-24): a page is
    # fetched with curl through run_command, in the one form FETCH_SENTENCE gives, which the research hook counts.
    "WebFetch": ("run_command",),
}
NO_SEARCH_SENTENCE = ("You have no search tool here: open the files that your prompt names, by name.")
#: Appended to an agent whose source tools include WebFetch. The form is the one antigravity/fetch.py recognizes.
FETCH_SENTENCE = ("To fetch a web page, run exactly `curl -sL --max-time 60 -w '\\nck-fetch: %{http_code} "
                  "%{url_effective}\\n' '<url>'` with run_command: one URL per command, nothing before or after it, "
                  "no pipe or redirect. That is one fetch, counted like any other; any other way to reach the web is "
                  "refused while a research run is active.")

#: How each hook of `plugin/hooks/hooks.json` is expressed: the launcher event, or None for "omitted on purpose".
#: `post-file-ops` is omitted because PLAN.md's scope names only the guard, the Done check and the Stop check. A hook in
#: neither list stops generation, so a new hook is never dropped silently.
HOOK_MAP = {
    "pre-tool-guard": "pre-tool",
    "done-verify": "post-tool",
    "stop-verify": "post-invocation",
    "post-file-ops": None,
    "research-ledger": "pre-tool",   # also post-tool: the launcher runs it after the guard (antigravity/fetch.py)
}

# Antigravity event, matcher (None: no matcher), launcher event.
HOOK_EVENTS = (
    ("PreToolUse", "*", "pre-tool"),
    ("PostToolUse", "edit_file|write_file|run_command", "post-tool"),
    ("PostInvocation", None, "post-invocation"),
)

HOOK_SCRIPT = """#!/bin/sh
# claude-kiro guard hook for Antigravity: run the launcher with python3. If python3 is missing or fails, print the
# failure answer here: a denial before a tool in an unattended run, otherwise nothing that blocks.
event="$1"
here=$(cd "$(dirname "$0")" 2>/dev/null && pwd)
if out=$(python3 -I "$here/hook_launcher.py" "$event" 2>/dev/null) && [ -n "$out" ]; then
  printf '%s\\n' "$out"
  exit 0
fi
unattended=0
[ "$CK_RUN_HEADLESS" = "1" ] && unattended=1
case "$CLAUDE_CODE_ENTRYPOINT" in sdk*) unattended=1 ;; esac
case "$event" in
  post-tool|post-invocation) printf '{}\\n' ;;
  *)
    if [ "$unattended" = "1" ]; then
      printf '%s\\n' '{"decision": "deny", "reason": "ck'"'"'s guard could not run: python3 is missing or failed"}'
    else
      printf '{}\\n'
    fi
    ;;
esac
exit 0
"""

HOST_ENTRY_LINE = "result = await main(args, agent, phase, log)\n"


class GenerationError(Exception):
    """Generation stopped. `problems` lists every item that cannot be generated, each with its reason."""

    def __init__(self, problems):
        self.problems = tuple(problems)
        lines = ["cannot generate the Antigravity plugin:"]
        lines.extend("  %s: %s" % (p.item, p.reason) for p in self.problems)
        Exception.__init__(self, "\n".join(lines))


class UnmappedTool(ValueError):
    """A tool of a plugin agent that has no Antigravity equivalent."""


# --------------------------------------------------------------------------- frontmatter

_FM = re.compile(r"\A---\n(.*?)\n---\n?", re.S)


def _split(text):
    """(frontmatter as an ordered dict of raw values, body), or None when the text has no frontmatter."""
    m = _FM.match(text)
    if not m:
        return None
    meta = {}
    last = None
    for line in m.group(1).split("\n"):
        km = re.match(r"([A-Za-z_][\w-]*):[ \t]*(.*)$", line)
        if km and not line[:1].isspace():
            last = km.group(1)
            meta[last] = km.group(2).rstrip()
        elif last is not None and line.strip():
            meta[last] = (meta[last] + " " + line.strip()).strip()
    return meta, text[m.end():]


def _scalar(raw):
    raw = raw.strip()
    if raw.startswith('"'):
        try:
            value = json.loads(raw)
            if isinstance(value, str):
                return value
        except ValueError:
            pass
        return raw[1:-1] if raw.endswith('"') and len(raw) >= 2 else raw
    if raw.startswith("'") and raw.endswith("'") and len(raw) >= 2:
        return raw[1:-1].replace("''", "'")
    return raw


def _quote(value):
    return json.dumps(value, ensure_ascii=False)


def _name_value(name):
    return name if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name) else _quote(name)


# --------------------------------------------------------------------------- tools


def agent_tools(meta: Mapping) -> tuple:
    """The Antigravity tools of an agent, from its frontmatter. No `tools` line: the full set. Raises on an unmapped tool."""
    if "tools" not in meta or meta["tools"] is None:
        return FULL_TOOLS
    raw = meta["tools"]
    names = [str(t).strip() for t in raw] if isinstance(raw, (list, tuple)) else [t.strip() for t in str(raw).split(",")]
    granted = set()
    for name in names:
        if name not in TOOL_MAP:
            raise UnmappedTool("tool %r has no Antigravity equivalent" % name)
        granted.update(TOOL_MAP[name])
    return tuple(t for t in FULL_TOOLS if t in granted)


def _source_tools(meta):
    raw = meta.get("tools")
    if raw is None:
        return []
    return [str(t).strip() for t in raw] if isinstance(raw, (list, tuple)) else [t.strip() for t in str(raw).split(",")]


def _needs_fetch_note(meta):
    return "WebFetch" in _source_tools(meta)


def _needs_search_note(meta):
    raw = meta.get("tools")
    if raw is None:
        return False
    names = [str(t).strip() for t in raw] if isinstance(raw, (list, tuple)) else [t.strip() for t in str(raw).split(",")]
    return any(n in ("Grep", "Glob") for n in names) and "Bash" not in names and "WebFetch" not in names


# --------------------------------------------------------------------------- problems in rendered files

_SKILL_PATH = re.compile(r"skills/([^/]+)/SKILL\.md\Z")
_AGENT_PATH = re.compile(r"agents/([^/]+)\.md\Z")
_RESOURCE_PATH = re.compile(r"resources/([^/]+)\.md\Z")
_PERMISSION_KEYS = frozenset(("permissions", "allow", "allowedtools", "allowed_tools", "sandbox"))


def _has_permission_key(node):
    if isinstance(node, dict):
        return any(str(k).lower() in _PERMISSION_KEYS or _has_permission_key(v) for k, v in node.items())
    if isinstance(node, list):
        return any(_has_permission_key(v) for v in node)
    return False


def _carries_permissions(text):
    try:
        return _has_permission_key(json.loads(text))
    except ValueError:
        return False


def _limit_problems(item, name, text, size, is_skill):
    """Size, name and description limit problems of one item, from its text (and its size in bytes)."""
    problems = []
    if is_skill and size > SKILL_LIMIT:
        problems.append(Problem(item, "%d bytes, over the limit of %d bytes" % (size, SKILL_LIMIT)))
    if len(name) > NAME_LIMIT:
        problems.append(Problem(item, "name is %d characters, over the limit of %d" % (len(name), NAME_LIMIT)))
    parts = _split(text)
    if parts is not None and "description" in parts[0]:
        n = len(_scalar(parts[0]["description"]))
        if n > DESCRIPTION_LIMIT:
            problems.append(Problem(item, "description is %d characters, over the limit of %d" % (n, DESCRIPTION_LIMIT)))
    return problems


def _decode(data):
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def find_problems(files: Mapping[str, bytes]) -> tuple:
    """Problems in rendered files: Claude Code-only tokens, size and length limits, a permission setting."""
    problems = []
    for path in sorted(files):
        data = files[path]
        m = _SKILL_PATH.match(path)
        a = _AGENT_PATH.match(path)
        r = _RESOURCE_PATH.match(path)
        if not (m or a or r):
            if path in ("plugin.json", "hooks.json") and _carries_permissions(_decode(data) or ""):
                problems.append(Problem(path, "an allow rule or sandbox setting; the plugin must carry none"))
            continue
        item = ("skills/" + m.group(1)) if m else ("agents/" + a.group(1)) if a else ("resources/" + r.group(1))
        text = _decode(data)
        if text is None:
            problems.append(Problem(item, "the file is not valid UTF-8"))
            continue
        left = leftovers(text)
        if left:
            problems.append(Problem(item, "leftover Claude Code token: " + ", ".join(left)))
        name = m.group(1) if m else a.group(1) if a else None
        if name is not None:
            problems.extend(_limit_problems(item, name, text, len(data), bool(m)))
    return tuple(problems)


# --------------------------------------------------------------------------- reading the source


def _read(path):
    return path.read_bytes().decode("utf-8")


def _skill_dirs(source):
    root = source / "skills"
    if not root.is_dir():
        return []
    return sorted(d for d in root.iterdir()
                  if d.is_dir() and (d / "SKILL.md").is_file())


def _agent_files(source):
    root = source / "agents"
    if not root.is_dir():
        return []
    out = []
    for p in sorted(root.glob("*.md")):
        if p.is_file() and p.name.lower() != "readme.md":
            out.append(p)
    return out


def _flat_files(source, sub, pattern):
    root = source / sub
    if not root.is_dir():
        return []
    return sorted(p for p in root.glob(pattern) if p.is_file())


def runner_path() -> Path:
    """The workflow runner: packaged in a wheel (`claude_kiro/_runner/runner.mjs`), else in the repository."""
    package = Path(__file__).resolve().parents[1]
    packaged = package / "_runner" / "runner.mjs"
    if packaged.is_file():
        return packaged
    checkout = package.parents[1] / "opencode" / "src" / "runner.mjs"
    if checkout.is_file():
        return checkout
    raise FileNotFoundError("the workflow runner (runner.mjs) was not found; reinstall claude-kiro")


def _ck_version():
    try:
        from importlib.metadata import version
        return version("claude-kiro")
    except Exception:
        return "0.0.0"


_HOOK_NAME = re.compile(r"--hook(?:=|\s+)([^\s\"'=]+)")


def _hook_names(source):
    """(hook names, problems) of hooks.json, or None when it is not valid JSON. Every command gives a name or a problem."""
    path = source / "hooks" / "hooks.json"
    if not path.is_file():
        return [], []
    try:
        data = json.loads(_read(path))
    except ValueError:
        return None
    found, problems = [], []

    def command_of(entry):
        command = entry.get("command")
        if not isinstance(command, str):
            problems.append(Problem("hooks/hooks.json", "a hook entry with no command string: %s"
                                    % json.dumps(entry, sort_keys=True)))
            return
        m = _HOOK_NAME.search(command)
        if m:
            found.append(m.group(1))
        else:
            problems.append(Problem("hooks/hooks.json", "a hook command with no recognisable ck --hook name: "
                                    + command))

    def walk(node):
        if isinstance(node, dict):
            if isinstance(node.get("hooks"), list):
                for entry in node["hooks"]:
                    if isinstance(entry, dict) and not isinstance(entry.get("hooks"), list):
                        command_of(entry)
                    elif not isinstance(entry, dict):
                        problems.append(Problem("hooks/hooks.json", "a hook entry that is not an object"))
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data)
    return found, problems


def _hooks_json():
    group = {}
    for event, matcher, launcher_event in HOOK_EVENTS:
        entry = {}
        if matcher is not None:
            entry["matcher"] = matcher
        entry["hooks"] = [{"type": "command", "command": "sh ./hooks/ck-hook.sh " + launcher_event,
                           "timeout": HOOK_TIMEOUTS_S[launcher_event]}]
        group[event] = [entry]
    return json.dumps({"ck-guard": group}, indent=2) + "\n"


def _json(value):
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


# --------------------------------------------------------------------------- rendering


def render_plugin(source: Path, runner: Path, install_root: Path) -> dict:
    """The generated plugin as `path -> bytes`, in memory and sorted. Raises `GenerationError` listing every problem."""
    source = Path(source)
    here = Path(__file__).resolve().parent
    problems = []
    files = {}

    skills = {d.name: _read(d / "SKILL.md") for d in _skill_dirs(source)}
    agents = {p.stem: _read(p) for p in _agent_files(source)}
    resources = {p.stem: _read(p) for p in _flat_files(source, "resources", "*.md")}
    workflows = _flat_files(source, "workflows", "*.js")

    items = {}
    for name, text in skills.items():
        items["skills/" + name] = text
    for name, text in agents.items():
        items["agents/" + name] = text
    for name, text in resources.items():
        items["resources/" + name] = text
    rewritten, rewrite_problems = rewrite_tree(items, PurePath(install_root))

    def generated(item):
        kind, name = item.split("/", 1)
        return {"skills": "skills/spec-", "agents": "agents/ck-"}.get(kind, kind + "/") + name

    for p in rewrite_problems:
        problems.append(Problem(generated(p.item), p.reason))

    skill_names, agent_names = [], []
    for name in sorted(skills):
        item = "skills/spec-" + name
        parts = _split(rewritten["skills/" + name])
        if parts is None:
            problems.append(Problem(item, "the file has no frontmatter"))
            continue
        meta, body = parts
        if "description" not in meta:
            problems.append(Problem(item, "the frontmatter has no description"))
            problems.extend(_limit_problems(item, "spec-" + name, rewritten["skills/" + name],
                                            len(rewritten["skills/" + name].encode("utf-8")), True))
            continue
        head = ["---", "name: " + _name_value("spec-" + name), "description: " + _quote(_scalar(meta["description"]))]
        if "argument-hint" in meta:
            head.append("argument-hint: " + _quote(_scalar(meta["argument-hint"])))
        head.append("---")
        files["skills/spec-%s/SKILL.md" % name] = ("\n".join(head) + "\n" + body).encode("utf-8")
        skill_names.append("spec-" + name)

    for name in sorted(agents):
        item = "agents/ck-" + name
        source_parts = _split(agents[name])
        parts = _split(rewritten["agents/" + name])
        if parts is None or source_parts is None:
            problems.append(Problem(item, "the file has no frontmatter"))
            problems.extend(_limit_problems(item, "ck-" + name, rewritten["agents/" + name], 0, False))
            continue
        meta, body = parts
        source_meta = {k: _scalar(v) for k, v in source_parts[0].items()}
        if "description" not in meta:
            problems.append(Problem(item, "the frontmatter has no description"))
            problems.extend(_limit_problems(item, "ck-" + name, rewritten["agents/" + name], 0, False))
            continue
        try:
            tools = agent_tools(source_meta)
        except UnmappedTool as exc:
            problems.append(Problem(item, str(exc)))
            problems.extend(_limit_problems(item, "ck-" + name, rewritten["agents/" + name], 0, False))
            continue
        if _needs_search_note(source_meta):
            body = body.rstrip("\n") + "\n\n" + NO_SEARCH_SENTENCE + "\n"
        if _needs_fetch_note(source_meta):
            body = body.rstrip("\n") + "\n\n" + FETCH_SENTENCE + "\n"
        head = ["---", "name: " + _name_value("ck-" + name), "description: " + _quote(_scalar(meta["description"])),
                "tools: [" + ", ".join(tools) + "]", "---"]
        files["agents/ck-%s.md" % name] = ("\n".join(head) + "\n" + body).encode("utf-8")
        agent_names.append("ck-" + name)

    for name in sorted(resources):
        files["resources/%s.md" % name] = rewritten["resources/" + name].encode("utf-8")

    workflow_names = []
    for p in workflows:
        files["workflows/" + p.name] = p.read_bytes()
        workflow_names.append(p.stem)

    hook_result = _hook_names(source)
    if hook_result is None:
        problems.append(Problem("hooks/hooks.json", "not valid JSON"))
    else:
        names, hook_problems = hook_result
        problems.extend(hook_problems)
        for hook in sorted(set(names)):
            if hook not in HOOK_MAP:
                problems.append(Problem("hooks/" + hook, "a hook that is neither mapped nor listed as omitted "
                                                         "(add it to HOOK_MAP in antigravity/generate.py)"))

    ck_bin = source / "bin" / "ck"
    if ck_bin.is_file():
        files["bin/ck"] = ck_bin.read_bytes()
    else:
        problems.append(Problem("bin/ck", "the plugin source has no bin/ck"))
    files["hooks.json"] = _hooks_json().encode("utf-8")
    files["hooks/ck-hook.sh"] = HOOK_SCRIPT.encode("utf-8")
    files["hooks/hook_launcher.py"] = (here / "hook_launcher.py").read_bytes()
    host = (here / "host_core.py").read_bytes()
    if not host.endswith(b"\n"):
        host += b"\n"
    files["scripts/ck_workflow.py"] = host + HOST_ENTRY_LINE.encode("utf-8")
    files["scripts/runner.mjs"] = Path(runner).read_bytes()
    files["plugin.json"] = _json({
        "name": PLUGIN_NAME,
        "version": _ck_version(),
        "description": "claude-kiro spec-driven development for Antigravity: spec skills, role agents and "
                       "gate-checked workflows. Needs the `ck` CLI.",
    }).encode("utf-8")

    seen = {(p.item, p.reason) for p in problems}
    for p in find_problems(files):
        if (p.item, p.reason) not in seen:
            seen.add((p.item, p.reason))
            problems.append(p)
    if problems:
        raise GenerationError(problems)

    digest = hashlib.sha256()
    hashes = {}
    for path in sorted(files):
        digest.update(path.encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(files[path]).digest())
        hashes[path] = hashlib.sha256(files[path]).hexdigest()
    files["ck-manifest.json"] = _json({
        "schema": SCHEMA,
        "ck_version": _ck_version(),
        "source_digest": digest.hexdigest(),
        "files": hashes,
        "skills": sorted(skill_names),
        "agents": sorted(agent_names),
        "workflows": sorted(workflow_names),
    }).encode("utf-8")
    return {path: files[path] for path in sorted(files)}
