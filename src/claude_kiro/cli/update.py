"""`ck update`: reinstall ck, add any missing global files, and (when asked) upgrade this project.

By default only the machine changes: ck itself, plus the spec plugin at user scope
(~/.claude/settings.json). The project in the current directory is upgraded only with
--project, or after a yes at the prompt in an interactive terminal. A plain `ck update`
used to switch a stale checkout to plugin mode without saying so.
"""

import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import List

import click

DEFAULT_SOURCE = "git+https://github.com/kutlayhanli/claude-kiro"
SETUP_NOTICE = ("`ck setup` installs and enables the spec plugin at user scope (`claude plugin install` edits "
                "~/.claude/settings.json) and adds ~/.claude/CLAUDE.md if missing")


def _run(cmd, cwd=None) -> int:
    click.echo(f"$ {' '.join(cmd)}")
    return subprocess.run(cmd, cwd=cwd).returncode


def _interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


# ck subcommands that a spec run keeps open for minutes; hooks (`ck --hook ...`) are short and not listed.
BUSY_SUBCOMMANDS = {"run", "gate", "worktree", "testfix", "arbiter", "relink"}


def _ck_processes() -> List[str]:
    """`pid command` lines for running ck commands a spec run uses (Linux /proc; elsewhere none are found)."""
    out = []
    skip = {os.getpid(), os.getppid()}
    try:
        entries = os.listdir("/proc")
    except OSError:
        return out
    for entry in entries:
        if not entry.isdigit() or int(entry) in skip:
            continue
        try:
            with open(f"/proc/{entry}/cmdline", "rb") as fh:
                argv = [a.decode("utf-8", "replace") for a in fh.read().split(b"\0") if a]
        except OSError:
            continue
        for i, arg in enumerate(argv[:3]):
            if Path(arg).name == "ck" and i + 1 < len(argv) and argv[i + 1] in BUSY_SUBCOMMANDS:
                out.append(f"{entry} {' '.join(argv[i:i + 4])}")
                break
    return sorted(out)


def _busy() -> List[str]:
    """What an update could break right now: spec runs still recording progress, and running ck commands."""
    from .. import progress

    lines = []
    try:
        runs = progress.running_runs(now=datetime.now(timezone.utc))
    except Exception:  # noqa: BLE001 - the check never blocks an update by failing
        runs = []
    for r in runs:
        lines.append(f"spec run {r['spec'] or r['key']} in {r['root'] or '?'} (last progress {r['last']:%H:%M} UTC)")
    lines.extend(f"ck command running: {p}" for p in _ck_processes())
    return lines


def _is_ck_project(path: Path) -> bool:
    from ..plugin import mode

    return (path / ".claude" / "ck-manifest.json").exists() or mode(path) is not None


@click.command()
@click.option("--ref", default=None, help="Branch, tag, or commit to install (default: the repository's default branch)")
@click.option("--source", envvar="CK_SOURCE", default=DEFAULT_SOURCE, show_default=True, help="Where to install ck from (env: CK_SOURCE)")
@click.option("--project/--no-project", default=None,
              help="Also run `ck upgrade` here if this is a claude-kiro project (default: ask in a terminal, skip otherwise)")
@click.option("--dry-run", is_flag=True, help="Print the commands without running them")
@click.option("--force", is_flag=True, help="Update even while a spec run or ck command is still running")
def update(ref, source, project, dry_run, force):
    """Update ck (and, if you ask, this project) in one step.

    \b
    1. Reinstall ck with uv from SOURCE (at --ref, if given)
    2. `ck setup`: install or update the spec plugin at user scope (edits
       ~/.claude/settings.json), and add ~/.claude/CLAUDE.md if missing
       (never overwrites; review changes with `ck setup --diff`)
    3. `ck upgrade` in the current directory, if it is a claude-kiro project and
       you pass --project or say yes when asked (skipped without a terminal).
       A project with copies from ck 0.8 or earlier moves to the plugin.

    Wait until any running /spec:implement workflow has finished: its agents call ck. ck update checks first:
    while a spec run is still recording progress or a ck command (gate, worktree, run, ...) is running, it asks
    in a terminal and stops otherwise, unless you pass --force.
    """
    spec = f"{source}@{ref}" if ref else source
    install = ["uv", "tool", "install", "--force", "--reinstall", spec]
    here = Path.cwd()
    ck_project = _is_ck_project(here)

    busy = [] if force else _busy()
    if busy:
        click.echo("⚠️  ck is in use; updating now can break these (wait for them to finish):")
        for line in busy:
            click.echo(f"  - {line}")
    if dry_run:
        click.echo(" ".join(install))
        click.echo(f"ck setup     ({SETUP_NOTICE})")
        if ck_project and project:
            click.echo(f"ck upgrade   (in {here})")
        elif ck_project and project is None:
            click.echo(f"ck upgrade   (in {here}, only with --project or if you confirm)")
        return

    if busy:
        if not _interactive():
            click.echo("❌ Not updated. Run again once they finish, or pass --force.")
            sys.exit(3)
        if not click.confirm("Update anyway?", default=False):
            click.echo("Not updated.")
            sys.exit(3)
    if not shutil.which("uv"):
        click.echo("❌ uv is not on PATH. Install it (https://docs.astral.sh/uv/), or reinstall ck by hand.")
        sys.exit(2)
    if _run(install) != 0:
        click.echo("❌ Reinstalling ck failed; nothing else was changed.")
        sys.exit(1)

    ck = shutil.which("ck") or "ck"  # the freshly installed one
    click.echo(f"ℹ️  Next: {SETUP_NOTICE}.")
    _run([ck, "setup"])
    click.echo("  A changed ~/.claude/CLAUDE.md is not overwritten. Review it with: ck setup --diff")

    upgrade_here = bool(project) and ck_project
    if ck_project and project is None:
        if _interactive():
            from ..plugin import mode

            upgrade_here = click.confirm(
                f"Also upgrade the claude-kiro project in {here} (mode: {mode(here) or 'unknown'}) with `ck upgrade`?",
                default=False,
            )
        if not upgrade_here:
            click.echo(f"  Left the project in {here} alone. To upgrade it too: ck update --project (or run ck upgrade there).")

    if upgrade_here:
        if _run([ck, "upgrade"], cwd=here) != 0:
            click.echo("❌ ck upgrade failed in this project; see above.")
            sys.exit(1)
        click.echo("  Commit what changed: git status && git add -A .claude specs")
    elif not ck_project and project is not False:
        click.echo("  Not a claude-kiro project here; run `ck upgrade` in each project set up by ck 0.8 or earlier.")
    click.echo("✓ Updated. Restart open Claude Code sessions so they load the new plugin version.")
