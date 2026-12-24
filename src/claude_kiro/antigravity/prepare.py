"""`ck antigravity prepare`: the checks before a workflow starts, and the files the host needs (design.md, Run files;
requirements 3.5, 3.7, 5.2, 5.4, 5.5, 5.8, 8.1, 8.3, 8.7, 8.10, 9.4, 11.1).

Everything is checked before anything is written. A refusal prints the reason and the fix and exits 2."""

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import click

from . import MIN_NODE
from .generate import HOST_ENTRY_LINE
from .models import check_mapping, load_mapping

ENV_RUN = "CK_ANTIGRAVITY_RUN"
ROLE_CALL = "role-call"
SCHEMA_NOTE = "RoleCallArgs"


class Refusal(Exception):
    """A check failed; the message says why and what to do."""


def node_ok(version_text: str) -> bool:
    """Whether the output of `node --version` names Node 20 or newer."""
    if not isinstance(version_text, str):
        return False
    m = re.match(r"\s*v?(\d+)(?:\.\d+){0,2}(?:[-+][^\s]*)?\s*\Z", version_text)
    return bool(m) and int(m.group(1)) >= MIN_NODE


# --------------------------------------------------------------------------- checks

def _node() -> Tuple[str, str]:
    path = shutil.which("node")
    fix = "Install Node %d or newer and put it on PATH." % MIN_NODE
    if not path:
        raise Refusal("Node %d or newer is needed to run a workflow, and `node` was not found. %s" % (MIN_NODE, fix))
    try:
        done = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=30)
        text = done.stdout.strip() if done.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        text = ""
    if not node_ok(text):
        raise Refusal("Node %d or newer is needed to run a workflow, and `node --version` says %r. %s"
                      % (MIN_NODE, text or "nothing", fix))
    return path, text


def _offered() -> Optional[list]:
    from . import agy
    try:
        return list(agy.offered_models())
    except Exception:
        return None


def _mapping_dict(mapping) -> Dict[str, Any]:
    return {"roles": {r: {"model": m.model, "effort": m.effort} for r, m in mapping.roles.items()},
            "aliases": dict(mapping.aliases), "max_agents": mapping.max_agents}


def _problem_text(p) -> str:
    text = "%s = %s: %s" % (p.role, p.value, p.reason)
    if p.offered:
        text += ". Offered: %s" % ", ".join(p.offered)
    return text


def _check_role_call(args: Any, roles: Sequence[str]) -> None:
    def bad(field: str, why: str):
        raise Refusal("The role-call arguments are not valid: %s %s. Fix that field (%s in design.md)."
                      % (field, why, SCHEMA_NOTE))
    if not isinstance(args, dict):
        bad("arguments", "must be a JSON object")
    spec = args.get("spec")
    if spec is not None and not isinstance(spec, str):
        bad("spec", "must be a string or null")
    groups = args.get("groups")
    if not isinstance(groups, list) or not groups:
        bad("groups", "must hold at least one group")
    for i, group in enumerate(groups):
        at = "groups[%d]" % i
        if not isinstance(group, dict):
            bad(at, "must be an object")
        task = group.get("task")
        if isinstance(task, bool) or not isinstance(task, (str, int)) or task == "":
            bad(at + ".task", "must be a task number or a short name")
        calls = group.get("calls")
        if not isinstance(calls, list) or not calls:
            bad(at + ".calls", "must hold at least one call")
        for j, call in enumerate(calls):
            cat = "%s.calls[%d]" % (at, j)
            if not isinstance(call, dict):
                bad(cat, "must be an object")
            role = call.get("role")
            if not isinstance(role, str) or role not in roles:
                bad(cat + ".role", "%r is not a known role (known: %s)" % (role, ", ".join(sorted(roles))))
            if not isinstance(call.get("prompt"), str) or not call["prompt"].strip():
                bad(cat + ".prompt", "must be a non-empty string")
            if call.get("schema") is not None and not isinstance(call["schema"], dict):
                bad(cat + ".schema", "must be a JSON Schema object or null")


def _agent_names(source: Path) -> List[str]:
    folder = source / "agents"
    return sorted("ck-" + p.stem for p in folder.glob("*.md")) if folder.is_dir() else []


def _vocabulary(install_root: str) -> List[List[str]]:
    from .rewrite import VOCABULARY
    return [[pattern, repl.replace("${INSTALL}", install_root)] for pattern, repl in VOCABULARY]


def _host_script() -> bytes:
    host = (Path(__file__).resolve().parent / "host_core.py").read_bytes()
    if not host.endswith(b"\n"):
        host += b"\n"
    return host + HOST_ENTRY_LINE.encode("utf-8")


def _run_id() -> str:
    given = os.environ.get(ENV_RUN)
    if given:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", given):
            raise Refusal("%s=%r is not usable as a file name. Use letters, digits, dot, dash and underscore."
                          % (ENV_RUN, given))
        return given
    return "%s-%s" % (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), secrets.token_hex(3))


# --------------------------------------------------------------------------- prepare

def prepare(workflow: str, args: Any, project_dir: Path, overrides: Sequence[str] = ()) -> Dict[str, Any]:
    """Check, then write the run files. Returns `{"scriptPath": ..., "args": {...}}`; raises `Refusal`."""
    from .. import plugin, worktrees
    from .install import plugin_dir, plugin_status
    home = Path.home()
    root = worktrees.main_root(Path(project_dir))

    source = plugin.root()
    script_src = source / "workflows" / (workflow + ".js")
    if workflow != ROLE_CALL and not (re.fullmatch(r"[a-z][a-z0-9-]*", workflow) and script_src.is_file()):
        names = sorted(p.stem for p in (source / "workflows").glob("*.js")) + [ROLE_CALL]
        raise Refusal("The workflow %r is not in the plugin. Known: %s." % (workflow, ", ".join(names)))

    status = plugin_status(home)
    if not status.current:
        raise Refusal(status.message)

    node_path, _ = _node()

    try:
        mapping = load_mapping(root, overrides)
    except ValueError as exc:
        raise Refusal("%s. Write an override as ROLE.KEY=VALUE, for example reviewer.model=\"Gemini Neon\"." % exc)
    offered = _offered()
    problems = check_mapping(mapping, offered)
    if problems:
        raise Refusal("The model mapping is not valid:\n  " + "\n  ".join(_problem_text(p) for p in problems)
                      + "\nFix it in specs/ck.json or the global config, or pass --override.")

    if not isinstance(args, dict):
        raise Refusal("The arguments must be a JSON object.")
    if workflow == ROLE_CALL:
        _check_role_call(args, sorted(mapping.roles))

    installed = plugin_dir(home)
    install_root = installed.as_posix()
    run = _run_id()
    base = root / ".ck" / "antigravity"
    runs = base / "runs"
    script_path = base / "ck_workflow.py"
    args_file = runs / (run + ".args.json")
    max_agents = mapping.max_agents

    full = dict(args)
    full["brief"] = (installed / "resources" / "spec-implement-brief.md").as_posix()
    full["agentSlots"] = max_agents
    full["agentRoles"] = True

    js = installed / "workflows" / (workflow + ".js")
    script = None if workflow == ROLE_CALL else js.as_posix()
    sha = None if workflow == ROLE_CALL else hashlib.sha256(js.read_bytes()).hexdigest()
    host_args = {
        "run": run, "workflow": workflow, "script": script, "scriptSha256": sha,
        "runner": (installed / "scripts" / "runner.mjs").as_posix(), "node": node_path,
        "ck": shutil.which("ck") or "ck", "argsFile": str(args_file),
        "resultFile": str(runs / (run + ".result.json")), "logFile": str(runs / (run + ".log")),
        "mapping": _mapping_dict(mapping),
        "offered": None if offered is None else [o.label for o in offered],
        "agents": _agent_names(source), "maxAgents": max_agents,
        "vocabulary": _vocabulary(install_root),
    }

    try:
        runs.mkdir(parents=True, exist_ok=True)
        (base / ".gitignore").write_text("*\n")
        script_path.write_bytes(_host_script())
        args_file.write_text(json.dumps(full, indent=2, sort_keys=True) + "\n")
    except OSError as exc:
        raise Refusal("Could not write the run files in %s: %s" % (base, exc))
    return {"scriptPath": str(script_path), "args": host_args}


def _read_args(source: str) -> Any:
    try:
        text = sys.stdin.read() if source == "-" else Path(source).read_text()
    except OSError as exc:
        raise Refusal("Could not read the arguments from %s: %s" % (source, exc))
    try:
        return json.loads(text) if text.strip() else {}
    except ValueError as exc:
        raise Refusal("The arguments are not valid JSON: %s" % exc)


@click.command("prepare")
@click.argument("workflow")
@click.option("--args", "args_source", required=True, metavar="FILE|-", help="The workflow's arguments as JSON.")
@click.option("--override", "overrides", multiple=True, metavar="ROLE.KEY=VALUE", help="Override a model setting.")
@click.option("--json", "as_json", is_flag=True, help="Print the result as JSON.")
def prepare_command(workflow: str, args_source: str, overrides: Tuple[str, ...], as_json: bool) -> None:
    """Check that WORKFLOW can run, write its run files, and print the script path and arguments."""
    try:
        result = prepare(workflow, _read_args(args_source), Path.cwd(), overrides)
    except Refusal as exc:
        click.echo(str(exc), err=True)
        raise SystemExit(2)
    click.echo(json.dumps(result, indent=2 if as_json else None, sort_keys=True))
