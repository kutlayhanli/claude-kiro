"""`ck run --harness antigravity`: the pure decisions and the dry run (design.md, Unattended runs).

`decide_options`, `build_argv` and `decide_outcome` are pure: no files, clock, environment or network. The caller
gathers the facts. The unattended start itself is added by the task that completes `run_antigravity`.
"""

import dataclasses
import json
import shlex
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import click

HARNESS = "antigravity"
SLASH_COMMANDS = {
    "implement": "/spec-implement {spec} all",
    "create": "/spec-create {spec}",
    "review": "/spec-review {spec}",
}
ENV = {"CK_RUN_HEADLESS": "1"}
QUOTA_EXIT = 4

# Options of `ck run` that have no meaning for `agy`, with the reason that is printed.
REFUSED_OPTIONS = {
    "--budget": "agy has no spend cap, so the run cannot be stopped at a budget",
    "--max-turns": "agy has no turn limit",
    "--session-id": "agy does not take a session ID",
    "--unsandboxed": "an Antigravity run is always sandboxed and never runs without the sandbox",
}
# Settings that are read for Claude Code and have no effect with `agy`.
IGNORED_SETTINGS = {
    "run.budget_usd": "agy has no spend cap",
    "run.budget_per_task_usd": "agy has no spend cap",
    "run.allowed_domains": "the sandbox of agy has its own network rules",
}


@dataclass(frozen=True)
class OptionVerdict:
    refusals: Tuple[str, ...]  # one text per refused option, each naming the option; empty: accepted
    notices: Tuple[str, ...]   # one text per configured setting without effect, each naming it


@dataclass(frozen=True)
class RunVerdict:
    ok: bool
    reason: str
    exit_code: int


def decide_options(given: Mapping[str, Any], configured: Mapping[str, Any]) -> OptionVerdict:
    """`given`: long option name ("--budget") to its value, for options typed on the command line.
    `configured`: dotted config key ("run.budget_usd") to its value, only keys set in a config file."""
    refusals = tuple("%s: %s" % (name, why) for name, why in REFUSED_OPTIONS.items() if name in given)
    notices = tuple("%s is set but has no effect with the antigravity harness: %s" % (key, why)
                    for key, why in IGNORED_SETTINGS.items() if key in configured)
    return OptionVerdict(refusals, notices)


def build_argv(request: Any, slug: str) -> Tuple[str, ...]:
    """The `agy` command. Arguments after `--` are shell-quoted into the prompt, so none can become an `agy` option."""
    prompt = " ".join([SLASH_COMMANDS[request.command].format(spec=request.spec),
                       *(shlex.quote(a) for a in request.extra)])
    return ("agy", "-p", prompt, "--dangerously-skip-permissions", "--sandbox", "--no-server", "--model", slug)


def decide_outcome(exit_code: int, result: Optional[Mapping[str, Any]]) -> RunVerdict:
    """Exit 0 only with a complete result; 4 for a quota stop; 1 when agy exited 0 and there is no usable result."""
    status = result.get("status") if isinstance(result, dict) else None
    if status == "quota":
        return RunVerdict(False, "stopped for quota", QUOTA_EXIT)
    if status == "complete" and exit_code == 0:
        return RunVerdict(True, "complete", 0)
    if exit_code != 0:
        return RunVerdict(False, "agy exited %d" % exit_code, exit_code)
    if status == "failed":
        return RunVerdict(False, "the workflow reported a failure", 1)
    return RunVerdict(False, "agy exited 0 but the run produced no workflow result", 1)


def _given(request: Any) -> Dict[str, Any]:
    """The options typed on the command line, by long name."""
    names = {"log_path": "--log", "as_json": "--json", "harness_name": "--harness"}
    given = {}
    for param in sorted(getattr(request, "given", ())):
        given[names.get(param, "--" + param.replace("_", "-"))] = getattr(request, param, True)
    return given


def _configured(cwd: Path) -> Dict[str, Any]:
    from .. import agents as ag

    try:
        resolved = ag.resolve(cwd)
    except ag.AgentConfigError:
        return {}
    return {key: resolved["roles"]["run"][key[len("run."):]] for key in IGNORED_SETTINGS
            if resolved["sources"].get(key, "default") != "default"}


def _resolve_slug(request: Any) -> str:
    """The `--model` slug of the session. Raises ValueError with a text for the user."""
    from . import agy, models

    mapping = models.load_mapping(request.cwd)
    role = "orchestrator" if request.command == "implement" else "planning"
    configured = mapping.roles[role]
    family = request.model or configured.model
    family = mapping.aliases.get(family.lower(), family)
    effort = request.effort or configured.effort
    what = "--model/--effort" if (request.model or request.effort) else "the %s role" % role
    try:
        offered = agy.offered_models()
    except agy.AgyError as exc:
        raise ValueError("cannot list the models of agy: %s" % exc)
    for item in offered:
        if item.family == family and item.effort == effort and family.startswith("Gemini "):
            return item.slug
    labels = ", ".join(o.label for o in offered if o.family.startswith("Gemini "))
    raise ValueError("%s: %s (%s) is not an offered Gemini model (offered: %s)" % (what, family, effort, labels))


def run_antigravity(request: Any) -> int:
    """The Antigravity harness of `ck run`; `request.cwd` is the main checkout."""
    from ..cli.run import RunRefused, spec_preflight

    verdict = decide_options(_given(request), _configured(request.cwd))
    if verdict.refusals:
        click.echo("❌ `ck run --harness antigravity` refuses these options:\n  " + "\n  ".join(verdict.refusals))
        return 2
    try:
        target = spec_preflight(request.cwd, request.spec, request.command)
    except RunRefused as exc:
        click.echo("❌ %s" % exc.reason)
        return 2
    try:
        slug = _resolve_slug(request)
    except ValueError as exc:
        click.echo("❌ %s" % exc)
        return 2
    request = dataclasses.replace(request, spec=target.name)
    argv = list(build_argv(request, slug))
    log = (Path(request.log_path).absolute() if request.log_path else
           request.cwd / ".claude" / "ck-runs" / ("%s-%s.log" % (target.name, time.strftime("%Y%m%d-%H%M%S"))))
    err = Path("%s.stderr" % log) if request.output_format != "text" else None
    warnings: List[str] = list(verdict.notices)
    if not request.dry_run:
        click.echo("❌ `ck run --harness antigravity` can only print its plan for now: use --dry-run")
        return 2
    if request.as_json:
        click.echo(json.dumps({"harness": HARNESS, "argv": argv, "env": dict(ENV), "unset": [],
                               "cwd": str(request.cwd), "log": str(log), "stderr": err and str(err),
                               "isolation": "sandbox", "settings": None, "warnings": warnings}, indent=2))
        return 0
    for w in warnings:
        click.echo("⚠ %s" % w)
    click.echo("harness: %s" % HARNESS)
    click.echo("isolation: sandbox")
    click.echo("env " + " ".join("%s=%s" % kv for kv in ENV.items()) + " " + " ".join(shlex.quote(a) for a in argv))
    click.echo("log: %s" % log)
    if err:
        click.echo("stderr: %s" % err)
    return 0
