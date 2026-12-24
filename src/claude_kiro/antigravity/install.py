"""Install, check and restore the generated Antigravity plugin (design.md, install.py).

Order: look `agy` up, render in memory, write into a staging directory next to the plugins, run Antigravity's
validator, copy an installed plugin aside, install, compare the loaded skills and agents with the manifest. After
any failure past the copy the earlier plugin is installed again, or the new one is uninstalled when there was none.
"""

import hashlib
import json
import os
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import click

from . import PLUGIN_NAME
from . import agy
from .generate import GenerationError, render_plugin, runner_path
from .rewrite import Problem

FIX_COMMAND = "ck antigravity install"
README_LINK = ("README.md, section \"What is always denied\" "
               "(https://github.com/angelsen/claude-kiro#what-is-always-denied)")
DENIED_NOTE = ("The always-denied list matches command text and does not stop a determined workaround; see %s."
               % README_LINK)

MISSING, CHANGED, OUT_OF_DATE, CURRENT = "missing", "changed", "out_of_date", "current"


@dataclass(frozen=True)
class PluginStatus:
    state: str            # "missing" | "changed" | "out_of_date" | "current"
    detail: str = ""

    @property
    def current(self) -> bool:
        return self.state == CURRENT

    @property
    def message(self) -> str:
        if self.state == CURRENT:
            return "The Antigravity plugin %s is current." % PLUGIN_NAME
        text = {
            MISSING: "The Antigravity plugin %s is not installed." % PLUGIN_NAME,
            CHANGED: "The installed Antigravity plugin %s was changed on disk." % PLUGIN_NAME,
            OUT_OF_DATE: "The installed Antigravity plugin %s is out of date with the current plugin source."
                         % PLUGIN_NAME,
        }[self.state]
        if self.detail:
            text += " " + self.detail
        return "%s Run `%s`." % (text, FIX_COMMAND)


@dataclass(frozen=True)
class InstallResult:
    exit_code: int
    state: str                      # "installed" | "current" | "would-install" | "failed" | "no-agy"
    message: str
    problems: Tuple[Problem, ...] = ()
    lines: Tuple[str, ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:
        return self.exit_code == 0

    def as_dict(self) -> Dict[str, Any]:
        return {"ok": self.ok, "exit_code": self.exit_code, "state": self.state, "message": self.message,
                "problems": [{"item": p.item, "reason": p.reason} for p in self.problems],
                "readme": README_LINK}


# --------------------------------------------------------------------------- pure comparison


def _names(value: Any) -> List[str]:
    out: List[str] = []
    for item in value if isinstance(value, (list, tuple)) else []:
        name = item.get("name") if isinstance(item, Mapping) else item
        if isinstance(name, str):
            out.append(name)
    return out


def finding_item(file: str) -> str:
    """The item a validator finding names: its file with a trailing `/SKILL.md` or `.md` dropped (design: ValidatorReport)."""
    if file.endswith("/SKILL.md"):
        return file[: -len("/SKILL.md")]
    return file[:-3] if file.endswith(".md") else file


def compare_install(expected: Mapping, found: Mapping, validator: Mapping) -> Tuple[Problem, ...]:
    """One Problem for each expected skill or agent that did not load, and one for each validator error.
    An item that is both missing and in an error is named once. Warnings give no problem."""
    problems: List[Problem] = []
    seen = set()
    errors = []
    for entry in (validator or {}).get("findings") or []:
        if isinstance(entry, Mapping) and entry.get("severity") == "error":
            errors.append((finding_item(str(entry.get("file", ""))), str(entry.get("message", ""))))
    error_by_item: Dict[str, str] = {}
    for item, reason in errors:
        error_by_item.setdefault(item, reason)
    for kind in ("skills", "agents"):
        loaded = set(_names(found.get(kind)))
        for name in _names(expected.get(kind)):
            if name in loaded:
                continue
            item = "%s/%s" % (kind, name)
            if item in seen:
                continue
            seen.add(item)
            reason = "did not load"
            if item in error_by_item:
                reason += ": " + error_by_item[item]
            problems.append(Problem(item, reason))
    for item, reason in errors:
        if item in seen:
            continue
        seen.add(item)
        problems.append(Problem(item, reason))
    return tuple(problems)


# --------------------------------------------------------------------------- paths and trees


def plugins_dir(home: Path) -> Path:
    return Path(home) / ".gemini" / "config" / "plugins"


def plugin_dir(home: Path) -> Path:
    return plugins_dir(home) / PLUGIN_NAME


def staging_dir(home: Path) -> Path:
    return Path(home) / ".gemini" / "config" / "ck-staging"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _tree(root: Path) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not root.is_dir():
        return out
    for p in sorted(root.rglob("*")):
        rel = str(p.relative_to(root))
        if p.is_symlink():
            out[rel] = "link:" + os.readlink(p)
        elif p.is_file():
            out[rel] = _sha(p.read_bytes())
        else:
            out[rel] = "dir"
    return out


def _source() -> Path:
    from .. import plugin
    return plugin.root()


def _render(home: Path) -> Dict[str, bytes]:
    return render_plugin(_source(), runner_path(), plugin_dir(home))


def _manifest_of(files: Mapping[str, bytes]) -> Dict[str, Any]:
    return json.loads(files["ck-manifest.json"].decode("utf-8"))


def _status_from(files: Optional[Mapping[str, bytes]], home: Path, problem: str = "") -> PluginStatus:
    target = plugin_dir(home)
    manifest_path = target / "ck-manifest.json"
    if not target.is_dir() or not manifest_path.is_file():
        return PluginStatus(MISSING)
    try:
        installed = json.loads(manifest_path.read_text("utf-8"))
        hashes = installed["files"]
        digest = installed["source_digest"]
    except (OSError, ValueError, KeyError, TypeError):
        return PluginStatus(CHANGED, "Its ck-manifest.json cannot be read.")
    if not isinstance(hashes, dict):
        return PluginStatus(CHANGED, "Its ck-manifest.json cannot be read.")
    changed = []
    for rel, want in sorted(hashes.items()):
        path = target / rel
        try:
            have = _sha(path.read_bytes())
        except OSError:
            changed.append(rel)
            continue
        if have != want:
            changed.append(rel)
    if changed:
        shown = ", ".join(changed[:5]) + (" and %d more" % (len(changed) - 5) if len(changed) > 5 else "")
        return PluginStatus(CHANGED, "Changed or missing: %s." % shown)
    if files is None:
        return PluginStatus(OUT_OF_DATE, problem)
    if _manifest_of(files).get("source_digest") != digest:
        return PluginStatus(OUT_OF_DATE)
    return PluginStatus(CURRENT)


def plugin_status(home: Path) -> PluginStatus:
    """Whether the plugin is missing, changed on disk, out of date with the current source, or current."""
    home = Path(home)
    try:
        files: Optional[Mapping[str, bytes]] = _render(home)
        problem = ""
    except GenerationError as exc:
        files, problem = None, "The current source cannot be rendered: %s" % "; ".join(
            "%s: %s" % (p.item, p.reason) for p in exc.problems)
    except (OSError, ValueError) as exc:
        files, problem = None, "The current source cannot be rendered: %s" % exc
    return _status_from(files, home, problem)


# --------------------------------------------------------------------------- the install


def _fail(message: str, problems=(), code: int = 1, lines=()) -> InstallResult:
    return InstallResult(code, "failed" if code == 1 else "no-agy", message, tuple(problems), tuple(lines))


def _problem_lines(problems) -> List[str]:
    return ["  %s: %s" % (p.item, p.reason) for p in problems]


def _agy_present() -> Optional[str]:
    """None when agy can be started, else the reason."""
    try:
        binary = agy.binary()
    except agy.AgyError as exc:
        return str(exc)
    if os.sep in binary or os.path.isabs(binary):
        if not (os.path.isfile(binary) and os.access(binary, os.X_OK)):
            return "agy was not found at %s" % binary
    return None


def _write_tree(files: Mapping[str, bytes], root: Path) -> None:
    for rel, data in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        if rel.startswith(("bin/", "hooks/", "scripts/")):
            target.chmod(0o755)


def _found_entry() -> Dict[str, Any]:
    for entry in agy.plugin_list():
        if entry.get("name") == PLUGIN_NAME:
            return entry
    return {"name": PLUGIN_NAME, "skills": [], "agents": []}


def _check_loaded(manifest: Mapping, target: Path) -> Tuple[Problem, ...]:
    """Validate the installed plugin and compare what agy lists with the manifest. Raises AgyError."""
    _, report = agy.validate_plugin(str(target))
    return compare_install(manifest, _found_entry(), report)


def _restore(aside: Optional[Path], target: Path) -> Optional[str]:
    """Put the earlier plugin back (or remove the failed one). Returns a problem text, or None when restored."""
    notes: List[str] = []
    if aside is None:
        try:
            agy.plugin_uninstall(PLUGIN_NAME)
        except agy.AgyError as exc:
            notes.append(str(exc))
        if target.exists() or target.is_symlink():
            shutil.rmtree(target, ignore_errors=True)
        return None if not target.exists() else "; ".join(notes) or "the failed plugin could not be removed"
    want = _tree(aside)
    try:
        agy.plugin_install(str(aside))
    except agy.AgyError as exc:
        notes.append(str(exc))
    if _tree(target) != want:
        try:
            if target.exists() or target.is_symlink():
                shutil.rmtree(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(aside, target, symlinks=True)
        except OSError as exc:
            notes.append(str(exc))
    return None if _tree(target) == want else ("; ".join(notes) or "the earlier plugin could not be restored")


def install(home: Path, dry_run: bool = False) -> InstallResult:
    home = Path(home)
    missing = _agy_present()
    if missing:
        return InstallResult(2, "no-agy", "%s. Install Antigravity (agy) first; nothing was changed." % missing)

    try:
        files = _render(home)
    except GenerationError as exc:
        return _fail("Cannot generate the Antigravity plugin; nothing was installed.", exc.problems,
                     lines=_problem_lines(exc.problems))
    except (OSError, ValueError) as exc:
        return _fail("Cannot generate the Antigravity plugin: %s; nothing was installed." % exc)
    manifest = _manifest_of(files)
    target = plugin_dir(home)
    status = _status_from(files, home)

    if status.current:
        try:
            problems = _check_loaded(manifest, target)
        except agy.AgyError:
            problems = (Problem("plugin", "agy could not be asked what it loaded"),)
        if not problems:
            return InstallResult(0, "current", "The Antigravity plugin %s is already current; nothing changed."
                                 % PLUGIN_NAME)
    if dry_run:
        return InstallResult(0, "would-install", "Would install the Antigravity plugin %s (%s). Nothing was written."
                             % (PLUGIN_NAME, status.state.replace("_", " ")))

    staging_root = staging_dir(home)
    try:
        staging_root.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="install-", dir=str(staging_root)))
    except OSError as exc:
        return _fail("could not write the rendered plugin: %s: %s" % (exc.filename or staging_root,
                                                                       exc.strerror or exc))
    try:
        return _install_from(files, manifest, target, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _install_from(files: Mapping[str, bytes], manifest: Mapping, target: Path, work: Path) -> InstallResult:
    rendered = work / "rendered" / PLUGIN_NAME
    try:
        _write_tree(files, rendered)
    except OSError as exc:
        return _fail("could not write the rendered plugin: %s: %s" % (exc.filename or rendered, exc.strerror or exc))

    try:
        _, report = agy.validate_plugin(str(rendered))
    except agy.AgyError as exc:
        return _fail("The validator of agy gave no usable report; nothing was installed: %s" % exc)
    problems = compare_install(manifest, {"skills": manifest["skills"], "agents": manifest["agents"]}, report)
    if problems:
        return _fail("The Antigravity validator rejected the plugin; nothing was installed.", problems,
                     lines=_problem_lines(problems))

    aside: Optional[Path] = None
    if target.exists() or target.is_symlink():
        aside = work / "aside" / PLUGIN_NAME
        try:
            aside.parent.mkdir(parents=True)
            shutil.copytree(target, aside, symlinks=True)
        except OSError as exc:
            return _fail("could not copy the installed plugin aside: %s: %s; nothing was changed."
                         % (exc.filename or aside, exc.strerror or exc))

    failure = ""
    problems = ()
    try:
        done = agy.plugin_install(str(rendered))
        try:
            problems = _check_loaded(manifest, target)
        except agy.AgyError as exc:
            failure = "Could not check what agy loaded: %s" % exc
        landed = _status_from(files, target.parent.parent.parent.parent)
        if not landed.current and not problems and done.exit_code == 0:
            failure = failure or "agy plugin install did not install the rendered plugin (%s). %s" % (
                landed.state.replace("_", " "), done.output[:200])
        if done.exit_code != 0:
            failure = failure or "agy plugin install exited %d: %s" % (done.exit_code, done.output)
        elif problems:
            failure = "Some items of the plugin did not load."
    except agy.AgyError as exc:
        failure = "agy plugin install failed: %s" % exc
    except Exception as exc:                                # any other failure rolls back too
        failure = "install failed: %s" % exc
    if not failure and not problems:
        return InstallResult(0, "installed", "Installed the Antigravity plugin %s: %d skills, %d agents."
                             % (PLUGIN_NAME, len(manifest["skills"]), len(manifest["agents"])))

    restore_problem = _restore(aside, target)
    message = failure
    if aside is None:
        message += " The new plugin was uninstalled." if restore_problem is None else ""
    else:
        message += " The earlier plugin was restored." if restore_problem is None else ""
    if restore_problem:
        message += " Could not restore the earlier state: %s" % restore_problem
    return _fail(message, problems, lines=_problem_lines(problems))


# --------------------------------------------------------------------------- the command


@click.command("install")
@click.option("--dry-run", is_flag=True, help="Say what would happen; write nothing.")
@click.option("--json", "as_json", is_flag=True, help="Print the result as JSON.")
def install_command(dry_run: bool, as_json: bool) -> None:
    """Generate the Antigravity plugin from plugin/, check it, and install it."""
    result = install(Path.home(), dry_run=dry_run)
    if as_json:
        click.echo(json.dumps(result.as_dict(), indent=2))
    else:
        click.echo(result.message, err=not result.ok)
        for line in result.lines:
            click.echo(line, err=not result.ok)
        if result.exit_code != 2:
            click.echo(DENIED_NOTE)
    raise SystemExit(result.exit_code)
