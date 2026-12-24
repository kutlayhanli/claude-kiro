"""The `ck antigravity` group. Subcommands are looked up lazily by name, so a command whose module does not exist yet
is left out, and `ck antigravity hook` imports only its own module (NFR-3)."""

import importlib
import importlib.util
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import click

# command name -> (module, attribute). Later tasks add a command by creating its module.
COMMANDS: Dict[str, Tuple[str, str]] = {
    "install": ("claude_kiro.antigravity.install", "install_command"),
    "prepare": ("claude_kiro.antigravity.prepare", "prepare_command"),
    "finish": ("claude_kiro.antigravity.finish", "finish_command"),
    "hook": ("claude_kiro.antigravity.hook_entry", "hook_command"),
    "live-check": ("claude_kiro.cli.antigravity", "live_check"),
}


def _module_exists(module: str) -> bool:
    if module == __name__:
        return True
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


class LazyGroup(click.Group):
    def list_commands(self, ctx: click.Context) -> List[str]:
        return sorted(name for name, (module, _) in COMMANDS.items() if _module_exists(module))

    def get_command(self, ctx: click.Context, cmd_name: str) -> Optional[click.Command]:
        target = COMMANDS.get(cmd_name)
        if target is None or not _module_exists(target[0]):
            return None
        module = sys.modules[__name__] if target[0] == __name__ else importlib.import_module(target[0])
        return getattr(module, target[1], None)


@click.command("live-check")
@click.argument("name", type=click.Choice(["long-run", "sandbox", "roles", "guard", "hooks", "create", "final"]))
@click.option("--yes-spend", is_flag=True, help="Confirm that the check spends model quota.")
@click.option("--hours", type=float, default=3.0, show_default=True, help="Length of the long-run check.")
@click.option("--json", "as_json", is_flag=True, help="Print the record as JSON.")
def live_check(name: str, yes_spend: bool, hours: float, as_json: bool) -> None:
    """Run one live check against the real agy and save its record."""
    from ..antigravity import live

    check = live.CHECKS[name]
    if not yes_spend:
        click.echo("live-check %s would %s." % (name, check.summary))
        click.echo("It spends model quota and writes a record under %s." % live.LIVE_DIR)
        click.echo("Nothing was started. Add --yes-spend to run it.")
        sys.exit(2)
    root = live.project_root(Path.cwd())
    record, verdict = live.run_check(name, root, hours)
    path = live.write_record(root, record)
    if as_json:
        click.echo(json.dumps({"record": str(path), "passed": verdict.passed, "problems": list(verdict.problems)}))
    else:
        click.echo("live-check %s: %s (record %s)" % (name, "passed" if verdict.passed else "FAILED", path))
        for problem in verdict.problems:
            click.echo("  " + problem)
    if not verdict.passed:
        click.echo("The spec antigravity-compatibility is blocked: this check failed (%s). "
                   "The decision goes back to PLAN.md." % record.get("reason", ""), err=True)
        sys.exit(1)


@click.group("antigravity", cls=LazyGroup)
def antigravity() -> None:
    """Antigravity (agy) support."""
