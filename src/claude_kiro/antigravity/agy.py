"""The only module that starts `agy` for queries (design.md, New Components). Standard library only."""

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

ENV_AGY_BIN = "CK_AGY_BIN"
QUERY_TIMEOUT_S = 60


class AgyError(Exception):
    """`agy` is missing, failed, or printed something that cannot be read."""


class AgyMissing(AgyError):
    """`agy` was not found."""


class AgyExit(AgyError):
    """`agy` exited with a non-zero code."""

    def __init__(self, message: str, code: int):
        super().__init__(message)
        self.code = code


class AgyTimeout(AgyError):
    """`agy` did not finish within the time limit."""


class AgyUnreadable(AgyError):
    """`agy` printed output that cannot be parsed."""


@dataclass(frozen=True)
class UsageWindow:
    name: str
    remaining: float          # fraction left, 0.0 to 1.0
    resets_at: Optional[str]  # ISO time, or None when not stated
    gemini: bool              # True for a window that covers Gemini models


@dataclass(frozen=True)
class UsageReport:
    windows: Tuple[UsageWindow, ...]

    def as_record(self) -> Dict[str, float]:
        """Window name -> remaining fraction, for the `usageBefore` / `usageAfter` keys of a live check record."""
        return {w.name: w.remaining for w in self.windows}


def binary() -> str:
    """`CK_AGY_BIN`, else `agy` on PATH. Raises AgyError when neither exists."""
    override = os.environ.get(ENV_AGY_BIN)
    if override:
        return override
    found = shutil.which("agy")
    if not found:
        raise AgyMissing("agy was not found: set CK_AGY_BIN or put agy on PATH")
    return found


def _run(*args: str, timeout: Optional[int] = None) -> Tuple[int, str, str]:
    """Start agy with a time limit. Returns (exit code, stdout, stderr); raises AgyMissing or AgyTimeout."""
    cmd = " ".join(args)
    timeout = QUERY_TIMEOUT_S if timeout is None else timeout
    try:
        done = subprocess.run([binary(), *args], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise AgyTimeout("agy %s did not finish within %d s" % (cmd, timeout))
    except FileNotFoundError as exc:
        raise AgyMissing("agy %s failed: %s" % (cmd, exc))
    except (OSError, subprocess.SubprocessError) as exc:
        raise AgyError("agy %s failed: %s" % (cmd, exc))
    return done.returncode, done.stdout or "", done.stderr or ""


def _query(*args: str) -> str:
    code, out, err = _run(*args)
    if code != 0:
        raise AgyExit("agy %s exited %d: %s" % (" ".join(args), code, (err or out).strip()), code)
    return out


def version() -> Optional[str]:
    """The version number `agy --version` prints, or None when agy is missing or prints none."""
    try:
        text = _query("--version")
    except AgyError:
        return None
    match = re.search(r"\d+(?:\.\d+)+", text)
    return match.group(0) if match else None


def _window(item: Any) -> UsageWindow:
    if not isinstance(item, dict):
        raise AgyError("agy usage: a window is not an object")
    fraction = item.get("remainingFraction", item.get("remaining"))
    if isinstance(fraction, bool) or not isinstance(fraction, (int, float)):
        raise AgyError("agy usage: a window has no remaining fraction")
    resets = item.get("resetsAt", item.get("resets_at"))
    name = item.get("name")
    gemini = item.get("gemini")
    if not isinstance(name, str):
        raise AgyError("agy usage: a window has no name")
    if not isinstance(gemini, bool):
        gemini = "gemini" in name.lower()
    return UsageWindow(name, float(fraction), resets if isinstance(resets, str) else None, gemini)


def usage() -> UsageReport:
    """`agy usage --json` as a UsageReport. Needs no model quota."""
    text = _query("usage", "--json")
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise AgyUnreadable("agy usage --json printed no JSON: %s" % exc)
    windows = data.get("windows") if isinstance(data, dict) else data
    if not isinstance(windows, list):
        raise AgyError("agy usage --json has no list of windows")
    return UsageReport(tuple(_window(w) for w in windows))


@dataclass(frozen=True)
class OfferedModel:
    slug: str     # "gemini-4-hydrogen-low": for agy --model
    family: str   # "Gemini Hydrogen"
    effort: str   # "low" | "medium" | "high" | "xhigh", or "" when the name states none
    label: str    # "Gemini Hydrogen (Low)": for agent(model=...)


_LABEL = re.compile(r"^(?P<family>.*?)\s*\((?P<effort>[^()]*)\)\s*$")


def parse_models(text: str) -> Tuple[OfferedModel, ...]:
    """Parse `slug<TAB>display name` lines. Lines without a tab (such as a progress line) are skipped.

    Non-Gemini rows are kept: callers refuse them by name."""
    models: List[OfferedModel] = []
    for line in text.splitlines():
        if "\t" not in line:
            continue
        slug, _, label = line.partition("\t")
        slug, label = slug.strip(), label.strip()
        if not slug or not label:
            continue
        match = _LABEL.match(label)
        if match:
            family, effort = match.group("family").strip(), match.group("effort").strip().lower()
        else:
            family, effort = label, ""
        models.append(OfferedModel(slug, family, effort, label))
    if not models:
        raise AgyUnreadable("agy models printed no model lines")
    return tuple(models)


def offered_models() -> Tuple[OfferedModel, ...]:
    """`agy models` as OfferedModel rows. Needs no model quota. Raises an AgyError subclass."""
    return parse_models(_query("models"))


def parse_agents(text: str) -> Tuple[str, ...]:
    """Agent names from `agy agents`: the first word of each non-empty line (a tab or ` - ` ends the name)."""
    names: List[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.endswith(":") or line.lower().startswith("no "):
            continue
        name = re.split(r"[\t]| - |\s{2,}", line, maxsplit=1)[0].strip().lstrip("*-").strip()
        if name and name not in names:
            names.append(name)
    return tuple(names)


def loaded_agents() -> Tuple[str, ...]:
    """Names of the agents `agy agents` lists."""
    return parse_agents(_query("agents"))


def _json(text: str, what: str) -> Any:
    try:
        return json.loads(text)
    except ValueError as exc:
        raise AgyUnreadable("agy %s printed no JSON: %s" % (what, exc))


def plugin_list() -> Tuple[Dict[str, Any], ...]:
    """Installed plugins from `agy plugin list --json`, one dict each."""
    data = _json(_query("plugin", "list", "--json"), "plugin list --json")
    if isinstance(data, dict):
        data = data.get("plugins", [])
    if not isinstance(data, list) or not all(isinstance(i, dict) for i in data):
        raise AgyUnreadable("agy plugin list --json is not a list of plugins")
    return tuple(data)


def loaded_skills() -> Tuple[str, ...]:
    """Skill names that installed plugins report. Plugins that state none contribute none."""
    names: List[str] = []
    for plugin in plugin_list():
        skills = plugin.get("skills")
        if isinstance(skills, list):
            for item in skills:
                name = item.get("name") if isinstance(item, dict) else item
                if isinstance(name, str) and name not in names:
                    names.append(name)
    return tuple(names)


@dataclass(frozen=True)
class CommandResult:
    exit_code: int
    output: str


def validate_plugin(target: str) -> Tuple[int, Dict[str, Any]]:
    """`agy plugin validate --json <target>`: (exit code, report). agy exits non-zero for errors and
    still prints the report; callers decide what a code or a finding means."""
    code, out, err = _run("plugin", "validate", "--json", target)
    start = out.find("{")
    if start < 0:
        raise AgyUnreadable("agy plugin validate --json printed no report (exit %d): %s" % (code, (err or out).strip()))
    try:
        report, _ = json.JSONDecoder().raw_decode(out[start:])
    except ValueError as exc:
        raise AgyUnreadable("agy plugin validate --json printed no JSON: %s" % exc)
    if not isinstance(report, dict):
        raise AgyUnreadable("agy plugin validate --json report is not an object")
    return code, report


def _command(*args: str) -> CommandResult:
    code, out, err = _run(*args)
    return CommandResult(code, (out + ("\n" if out and err else "") + err).strip())


def plugin_install(target: str) -> CommandResult:
    """`agy plugin install <target>`. Exit 0 is not proof of success: compare the install afterwards."""
    return _command("plugin", "install", target)


def plugin_uninstall(name: str) -> CommandResult:
    """`agy plugin uninstall <name>`."""
    return _command("plugin", "uninstall", name)
