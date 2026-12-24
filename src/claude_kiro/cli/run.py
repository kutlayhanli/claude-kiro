"""`ck run`: start a whole-spec /spec:implement run headless and unattended.

A spec run takes hours; it should not stall on a permission prompt. This starts
`claude -p` in the main checkout in auto permission mode with no prompts, inside
Claude Code's OS-level Bash sandbox: every shell command runs with the home
directory hidden (toolchains apart), credential files and credential-shaped
environment variables removed, and the network limited to `run.allowed_domains`.
Sandboxed commands are auto-allowed, so agents can type whatever shell they need
(`cd wt && ...`, `FOO=1 python ...`) without an allow list; the sandbox, not
command-text rules, is the boundary. It keeps the process open until the
workflow finishes. Run it from the main checkout, not from a worktree:
worktree-isolated sessions refuse commands they cannot prove stay inside that
worktree, and the workflow makes its own task worktrees anyway.

Nobody watches an unattended run, so it carries guards: the sandbox (mandatory;
`--unsandboxed` is an explicit, loudly warned opt-out), a spend cap, a turn cap,
a few deny rules for destructive git and for credential files, and
`ck worktree land` refusing branches that change .claude/**, .mcp.json or git
hooks (files that would run outside the sandbox later).

CLAUDE_CODE_SUBPROCESS_ENV_SCRUB is removed from the child environment: on Claude
Code 2.1.29x it makes <repo>/.git/worktrees read-only for every shell command
(anthropics/claude-code#101546) and forces the permission mode to default
(#51258). `sandbox.credentials` does the same job for sandboxed commands.

Claude Code docs these settings follow (checked October 2026):
  https://code.claude.com/docs/en/cli-reference     --max-budget-usd, --max-turns, --disallowedTools, --settings
  https://code.claude.com/docs/en/permissions       rule syntax; a Bash deny rule matches the command text as written
  https://code.claude.com/docs/en/sandboxing        sandbox.* keys, "Protect credentials", bubblewrap + socat on Linux/WSL2
  https://code.claude.com/docs/en/settings-reference  sandbox.credentials.files / .envVars, strictAllowlist (--settings ok)
"""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import click

from .. import agents as ag
from ..paths import LEGACY_SPECS_DIR, SPECS_DIR

# --- SECURITY -----------------------------------------------------------------

PERMISSION_MODE = "auto"

# Tools the orchestrating session, the workflow's agents and the /spec:implement skill use.
# Read-only tools are allowed everywhere: the brief and the workflow live in the plugin
# directory, outside the project; deny rules keep credential files out. Edits are allowed
# only inside the project (see file_rules); an Edit rule covers Write and NotebookEdit too.
# Bash needs no rule: sandboxed commands are auto-allowed (autoAllowBashIfSandboxed).
SESSION_TOOLS = ("Workflow", "Agent", "Read", "Glob", "Grep", "TodoWrite", "TaskCreate", "TaskUpdate", "SendMessage")

# Credential files and directories. Hidden from sandboxed commands (sandbox.credentials.files)
# and from the Read/Edit tools (deny rules); `ck doctor --unattended` reports the readable ones.
CREDENTIAL_DIRS = ("~/.ssh", "~/.aws", "~/.config/gcloud", "~/.config/gh", "~/.azure", "~/.kube")
CREDENTIAL_FILES = ("~/.docker/config.json", "~/.netrc", "~/.git-credentials", "~/.npmrc", "~/.pypirc")
CREDENTIAL_PATHS = CREDENTIAL_DIRS + CREDENTIAL_FILES

# git forms nobody in a spec run needs and that destroy work or leave the machine. Deny rules
# hold in every permission mode and win over allow rules; they match the command text as
# written, so each is listed bare and with `-C <dir>`. A backstop for what agents normally
# type (`sh -c 'git push'` is not matched): the sandbox's network allowlist and credential
# removal are what stop a push. ck's own git (land, worktree removal) runs as a subprocess.
_GIT_DENIED = ("push", "reset --hard", "clean", "worktree remove --force", "worktree remove -f")
DISALLOWED_TOOLS = (
    [f"Bash(git {g} *)" for g in _GIT_DENIED] + [f"Bash(git {g})" for g in _GIT_DENIED]
    + [f"Bash(git -C * {g} *)" for g in _GIT_DENIED] + [f"Bash(git -C * {g})" for g in _GIT_DENIED]
    + [f"{tool}({path})" for path in (*(f"{d}/**" for d in CREDENTIAL_DIRS), *CREDENTIAL_FILES, "**/.env", "**/.env.*")
       for tool in ("Read", "Edit")]
    + ["Edit(**/.claude/settings*.json)", "WebFetch"]
)

ENV = {
    # Keep the process open until the background workflow finishes.
    "CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS": "0",
}


def gate_timeout_env(project: Path, environ: Mapping[str, str]) -> Dict[str, str]:
    """BASH_MAX_TIMEOUT_MS for the child session, long enough for one whole attributed gate.

    The workflow's lean runner holds a gate in one foreground Bash command (it has at most 5 turns, and its
    background commands die when it returns), so the session's Bash ceiling must cover the gate. Above 2 hours it
    also becomes the background-command limit of an unattended session. A larger value already set is kept."""
    from ..config import load_config

    try:
        need = ag.gate_wait_ms(load_config(project))
    except Exception:  # noqa: BLE001 - an unreadable config is reported elsewhere; fall back to the default steps
        need = ag.gate_wait_ms({})
    return {"BASH_MAX_TIMEOUT_MS": str(max(need, ag.bash_timeout_ms(environ)))}


# Removed from the child environment if the user's shell sets them (see the module docstring).
ENV_UNSET = ("CLAUDE_CODE_SUBPROCESS_ENV_SCRUB",)

# Environment variable names that look like credentials. Each one present when `ck run`
# starts is unset inside the sandbox (sandbox.credentials.envVars, mode deny). This only
# affects sandboxed shell commands: Claude Code itself keeps ANTHROPIC_API_KEY,
# CLAUDE_CODE_OAUTH_TOKEN etc. to authenticate.
CREDENTIAL_ENV = re.compile(
    r"TOKEN|SECRET|KEY|PASSWORD|PASSWD|CREDENTIAL|PRIVATE|COOKIE|^AWS_|^GH_|^GITHUB_|DATABASE_URL|_DSN$|^SSH_AUTH_SOCK$",
    re.IGNORECASE,
)
# Names that match the pattern but hold no secret, and that tools need inside the sandbox.
CREDENTIAL_ENV_KEEP = frozenset({"KEYTIMEOUT"})

# Kept at $40: in bench v2 (62-task spec, Haiku implementer with escalation, Sonnet/Opus review) the
# run spent $36.10 by Claude Code's count, about $1.34 per merged task, and stopped on blocked tasks,
# not on the cap. A spec with many tasks left needs more: set run.budget_usd, or run.budget_per_task_usd
# (about 1.5 for that mix) to scale the cap with the tasks not Done.
DEFAULT_BUDGET_USD = 40.0
DEFAULT_MAX_TURNS = 400


def run_budget(run_role: Mapping[str, Any], spec_dir: Path) -> float:
    """The spend cap: run.budget_usd, else run.budget_per_task_usd x tasks not Done, else the default."""
    if run_role.get("budget_usd"):
        return float(run_role["budget_usd"])
    per_task = run_role.get("budget_per_task_usd")
    if per_task:
        from ..hooks._shared.spec_parser import parse_tasks

        tasks_md = spec_dir / "tasks.md"
        left = sum(1 for t in parse_tasks(tasks_md) if not t.done) if tasks_md.exists() else 1
        return round(float(per_task) * max(left, 1), 2)
    return DEFAULT_BUDGET_USD


def spend_report(cwd: Path, session_id: Optional[str], started: float) -> List[str]:
    """`ck cost` for the session `ck run` just ran: found by id, else the newest session started in cwd."""
    from .. import bench

    try:
        home = bench.claude_home()
        sid = session_id or bench.latest_session(home, cwd, since=started - 5)
        if not sid:
            return []
        s = bench.session_spend(home, sid)
        return bench.spend_lines(s) if s["transcripts"] else []
    except Exception as e:  # a report must never fail the run
        return [f"Spend: could not read the transcripts ({e})"]

def _collect_line(run_id: str, text: str, retry_cmd: Optional[str] = None) -> str:
    """One log line from what `ck stats collect --auto` printed for a run."""
    retry = f"retry: {retry_cmd or f'ck stats collect --run {run_id}'}"
    text = text.strip()
    marker = f"✓ {run_id}: wrote "
    if text.startswith(marker):
        return f"stats: {run_id} collected -> {text[len(marker):].strip()}"
    if "has not finished" in text:
        return f"stats: {run_id} not collected (not finished); {retry}"
    prefix = f"⚠ could not collect {run_id}: "
    if text.startswith(prefix):
        reason = text[len(prefix):]
        cut = reason.rfind("; retry:")
        reason = (reason[:cut] if cut >= 0 else reason).strip().replace("\n", " ")
        return f"stats: {run_id} not collected ({reason}); {retry}"
    return f"stats: {run_id} not collected (unexpected result); {retry}"


def auto_collect_after_run(cwd: Path, session_id: Optional[str], started: float, log: Optional[Path] = None) -> List[str]:
    """Collect the analytics records of the runs the session just started. Never raises."""
    import contextlib
    import io

    from .. import bench
    from ..analytics import collect as col
    from ..analytics import runfile, store
    from . import stats as st

    lines: List[str] = []
    try:
        try:
            enabled = col.auto_collect_enabled(ag.resolve(cwd)["roles"]["run"])
        except ag.AgentConfigError:
            enabled = True
        if not enabled:
            return []
        home = bench.claude_home()
        sid = session_id or bench.latest_session(home, cwd, since=started - 5)
        if not sid:
            return []
        ids, unreadable = runfile.session_run_ids(home, sid, since_ms=int(started * 1000) - 5000)
        for rid in ids:
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    st.collect_auto(rid, home=home)
                lines.append(_collect_line(rid, buf.getvalue()))
            except Exception as e:  # noqa: BLE001
                lines.append(f"stats: {rid} not collected ({type(e).__name__}); retry: ck stats collect --run {rid}")
        if unreadable:
            noun = "1 run file" if unreadable == 1 else f"{unreadable} run files"
            lines.append(f"stats: {noun} in this session could not be read; retry: ck stats collect --all")
            for _ in range(unreadable):
                try:
                    store.append_collect_log(f"{st._utc_iso()} - unrecognised")
                except Exception:  # noqa: BLE001
                    break
        lines.extend(_collect_agent_runs_after_run(home, sid, started))
    except Exception as e:  # a collection failure must never change the run
        lines.append(f"stats: could not collect this session's runs ({type(e).__name__}); retry: ck stats collect --all")
    return lines


def _collect_agent_runs_after_run(home: Path, sid: str, started: float) -> List[str]:
    """Collect the session's agent-mode runs that have a manifest. Never raises."""
    import contextlib
    import io

    from ..analytics import agentcollect
    from . import stats as st

    lines: List[str] = []
    try:
        ids = agentcollect.session_agent_runs(home, sid, int(started * 1000) - 5000)
    except Exception:  # noqa: BLE001
        return lines
    for rid in ids:
        buf = io.StringIO()
        saved = os.environ.pop("CK_RUN_SANDBOXED", None)
        try:
            with contextlib.redirect_stdout(buf):
                st.collect_agents_auto(rid, home=home)
            lines.append(_collect_line(rid, buf.getvalue(), f"ck stats collect --agents {rid}"))
        except Exception as e:  # noqa: BLE001
            lines.append(f"stats: {rid} not collected ({type(e).__name__}); retry: ck stats collect --agents {rid}")
        finally:
            if saved is not None:
                os.environ["CK_RUN_SANDBOXED"] = saved
    return lines


SANDBOX_TOOLS = ("bwrap", "socat")
APT_INSTALL = "sudo apt-get install bubblewrap socat"
# The sandbox hides the home directory from shell commands. Toolchains live there too
# (uv and ck in ~/.local, caches in ~/.cache, nvm, cargo...), so these stay readable.
# None of them should hold credentials; ~/.npmrc and ~/.pypirc deliberately aren't here.
SANDBOX_HOME_READABLE = ("~/.local", "~/.cache", "~/.config/claude-kiro", "~/.config/git", "~/.gitconfig",
                         "~/.nvm", "~/.npm", "~/.cargo", "~/.rustup", "~/.pyenv", "~/.bun")
# Package caches written by `uv sync`, `npm install`; the repo itself is writable by default.
SANDBOX_HOME_WRITABLE = ("~/.cache", "~/.npm")


def file_rules(project: Path, worktree_dir: Optional[Path] = None) -> List[str]:
    """Edit allow rules: the project, plus the task worktree directory if it lies outside it.

    `//` marks an absolute path in a permission rule (a single `/` is relative to the
    settings source). Covers Edit, Write and NotebookEdit.
    """
    dirs = [project.resolve()]
    if worktree_dir is not None:
        wd = worktree_dir.resolve()
        if not wd.is_relative_to(dirs[0]):
            dirs.append(wd)
    return [f"Edit(/{d}/**)" for d in dirs]


def _data_dir() -> Path:
    from ..analytics import store

    return store.data_dir()


def credential_env_names(environ: Mapping[str, str]) -> List[str]:
    """Names (never values) of credential-shaped variables in `environ`."""
    return sorted(n for n in environ if CREDENTIAL_ENV.search(n) and n not in CREDENTIAL_ENV_KEEP)


def _ck_denied_paths(project: Path) -> List[str]:
    try:
        from .. import protect

        ck = protect.ck_dir(project)
        return [str(ck / "hooks"), str(ck / "key")]
    except Exception:  # noqa: BLE001 - not a git repository: nothing of ck's to protect
        return []


def sandbox_settings(project: Path, allowed_domains: List[str], worktree_dir: Optional[Path] = None,
                     environ: Optional[Mapping[str, str]] = None) -> Dict[str, Any]:
    """`--settings` JSON for an unattended run: the Bash sandbox on, no way around it.

    Key names follow https://code.claude.com/docs/en/sandboxing and the sandbox rows of
    https://code.claude.com/docs/en/settings-reference. Paths are absolute or `~/`:
    a relative path in --settings would not resolve against the project. strictAllowlist
    and credentials are honoured from --settings (not from a repository's settings files).
    """
    project = project.resolve()
    extra = []
    if worktree_dir is not None and not worktree_dir.resolve().is_relative_to(project):
        extra = [str(worktree_dir.resolve())]  # the project itself is writable by default
    env_names = credential_env_names(os.environ if environ is None else environ)
    deny_write = _ck_denied_paths(project)
    return {
        "sandbox": {
            "enabled": True,
            "failIfUnavailable": True,  # exit at startup instead of silently running unsandboxed
            "allowUnsandboxedCommands": False,  # ignore dangerouslyDisableSandbox retries
            "autoAllowBashIfSandboxed": True,
            "filesystem": {
                "denyRead": ["~/"],
                "allowRead": [str(project), *extra, *SANDBOX_HOME_READABLE],
                "allowWrite": [*extra, *SANDBOX_HOME_WRITABLE],
                # hook code, chain.json, the interpreter record and the key: never editable from inside;
                # <common>/ck/tokens and <common>/ck/<spec> stay writable (landings need them).
                "denyWrite": deny_write,
            },
            "network": {
                "allowedDomains": list(allowed_domains),
                "strictAllowlist": True,  # refuse other hosts instead of asking (nobody can answer)
            },
            # denyRead ~/ already hides these; listing them also blocks a repository's
            # settings from re-opening them with allowRead (a --settings lock).
            "credentials": {
                "files": [{"path": p, "mode": "deny"} for p in [*CREDENTIAL_PATHS, str(_data_dir())]],
                "envVars": [{"name": n, "mode": "deny"} for n in env_names],
            },
        }
    }


def missing_sandbox_tools() -> List[str]:
    return [t for t in SANDBOX_TOOLS if not shutil.which(t)]


def readable_credentials() -> List[str]:
    """Credential files and directories under HOME that exist and this user can read (existence only)."""
    home = Path.home()
    found = []
    for rel in CREDENTIAL_PATHS:
        path = home / rel[2:]
        if path.exists() and os.access(path, os.R_OK):
            found.append(rel)
    return found


def trust_warning(project: Path) -> Optional[str]:
    """Claude Code skips a project's settings.local.json (hooks, allow rules) in an untrusted workspace."""
    data_file = Path.home() / ".claude.json"
    try:
        data = json.loads(data_file.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    projects = data.get("projects") if isinstance(data, dict) else None
    if not isinstance(projects, dict):
        return None
    resolved = project.resolve()
    for path in (resolved, *resolved.parents):  # trusting a parent directory trusts what is below it
        entry = projects.get(str(path))
        if isinstance(entry, dict) and entry.get("hasTrustDialogAccepted"):
            return None
    return (f"{project} is not a trusted workspace in ~/.claude.json: Claude Code skips the project's "
            "settings.local.json (ck hooks, allow rules) there. Open `claude` in it once and accept the trust dialog.")


def sandbox_refusal(missing: List[str]) -> str:
    return (f"Claude Code's Bash sandbox needs {' and '.join(SANDBOX_TOOLS)} on PATH; missing: {', '.join(missing)}. "
            f"`ck run` only runs sandboxed: install them ({APT_INSTALL}; Ubuntu 24.04+ also needs bubblewrap "
            "user namespaces allowed in AppArmor, see https://code.claude.com/docs/en/sandboxing), "
            "or pass --unsandboxed to run without it (not recommended).")


UNSANDBOXED_WARNING = ("UNSANDBOXED run (--unsandboxed): shell commands can read every file this user can, see every "
                       "environment variable (API keys, tokens), and reach any host. Only the auto-mode classifier "
                       "and a few deny rules stand in the way.")


def _git(cwd: Path, *args: str) -> str:
    out = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    return out.stdout.strip() if out.returncode == 0 else ""


def _linked_worktree(cwd: Path) -> bool:
    git_dir, common = _git(cwd, "rev-parse", "--absolute-git-dir"), _git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return bool(git_dir and common) and Path(git_dir).resolve() != Path(common).resolve()


def _number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


COMMAND_PROMPTS = {
    "implement": "/spec:implement {spec} all",
    "create": "/spec:create {spec}",
    "review": "/spec:review {spec}",
}

# The workflow each command launches. Claude Code also lists a plugin workflow as a skill (`spec:spec-implement`), and an
# orchestrator once called it directly with only spec and root, skipping the command's setup (integration branch,
# roles, review, plan). The prompt is the slash command itself (text after it would become its arguments), so the
# instruction goes in the system prompt, worded the same for every command (only the prompt and model differ, TC-45).
COMMAND_SYSTEM_PROMPT = (
    "`ck run` started this session to run the /spec: slash command in your prompt. Follow that command's instructions "
    "step by step: they prepare the workflow's args (for /spec:implement: `ck lint`, `ck plan --json`, "
    "`ck worktree integration`, `ck agents --json`) and then launch the workflow with them. Never invoke the "
    "`spec:spec-implement` or `spec:spec-create` skill or workflow (spec-implement.js, spec-create.js) directly or with "
    "args you assembled yourself: without the command's setup the run merges into the wrong branch with no review, and "
    "spec-implement refuses such a bare launch.")


class RunRefused(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class RunPlan:
    name: str
    command: str
    cwd: Path
    spec_dir: Path
    sandboxed: bool
    wt_dir: Optional[Path]
    run_role: Dict[str, Any]
    warnings: List[str] = field(default_factory=list)


def _find_spec_dir(cwd: Path, spec: str, command: str) -> Optional[Path]:
    """The spec directory: with tasks.md for implement and review, any existing directory for create."""
    from ..paths import spec_roots

    candidate = Path(spec) if Path(spec).is_absolute() else cwd / spec
    candidates = [candidate, *(root / spec for root in spec_roots(cwd))]
    for c in candidates:
        if (c / "tasks.md").exists():
            return c
    if command == "create":
        for c in [*(root / spec for root in spec_roots(cwd)), *([candidate] if Path(spec).is_absolute() else [])]:
            if c.is_dir():
                return c
    return None


@dataclass
class SpecTarget:
    name: str
    command: str
    spec_dir: Path


@dataclass
class RunRequest:
    """The options of one `ck run`. `given` names the options typed on the command line (not defaults), so that a
    harness can refuse an option by name."""
    cwd: Path
    spec: str
    extra: tuple
    model: Optional[str]
    effort: Optional[str]
    budget: Optional[float]
    max_turns: int
    unsandboxed: bool
    command: str
    dry_run: bool
    as_json: bool
    output_format: str
    session_id: Optional[str]
    log_path: Optional[str]
    harness: str = "claude"
    given: frozenset = frozenset()


def spec_preflight(cwd: Path, spec: str, command: str) -> SpecTarget:
    """The command, main-checkout and spec checks shared by every harness. Raises RunRefused(reason)."""
    if command not in COMMAND_PROMPTS:
        raise RunRefused(f"unknown command {command!r}: use implement, create or review")
    if _linked_worktree(cwd):
        raise RunRefused("Run `ck run` from the main checkout, not from a worktree: a worktree-isolated session refuses "
                         "the commands the workflow needs, and the workflow creates its own task worktrees.")
    spec_dir = _find_spec_dir(cwd, spec, command)
    if spec_dir is None:
        need = "a spec directory" if command == "create" else "tasks.md"
        raise RunRefused(f"No {need} found for '{spec}' (looked in {SPECS_DIR}/ and {LEGACY_SPECS_DIR}/)")
    return SpecTarget(spec_dir.name, command, spec_dir)


def preflight(cwd: Path, spec: str, command: str, unsandboxed: bool) -> RunPlan:
    """Every check before a run starts. Raises RunRefused(reason); trust and path problems stay warnings."""
    target = spec_preflight(cwd, spec, command)
    spec_dir = target.spec_dir
    warnings: List[str] = []
    missing = missing_sandbox_tools()
    if missing and not unsandboxed:
        raise RunRefused(sandbox_refusal(missing))
    try:
        from ..worktrees import WorktreeError, main_root, worktrees_dir
        wt_dir: Optional[Path] = worktrees_dir(main_root(cwd), spec_dir.name)
    except WorktreeError:
        wt_dir = None
    if wt_dir is not None and (wt_dir.resolve() / "x").is_relative_to(cwd.resolve() / ".claude"):
        warnings.append(f"Task worktrees go to {wt_dir}, under .claude/, which Claude Code's Bash sandbox keeps "
                        "read-only: agents cannot commit or test there. Set \"worktree_dir\" in specs/ck.json "
                        "(default .ck/worktrees) once this spec's old worktrees are landed or removed.")
    try:
        run_role = ag.resolve(cwd)["roles"]["run"]
    except ag.AgentConfigError as e:
        raise RunRefused(str(e))
    return RunPlan(spec_dir.name, command, cwd, spec_dir, not unsandboxed, wt_dir, run_role, warnings)


def session_model(cwd: Path, command: str, model: Optional[str], effort: Optional[str]) -> Tuple[str, str]:
    """The orchestrating session's model and effort. Create and review agents inherit it, so they get the planning minimum."""
    if command in ("create", "review"):
        try:
            planning = ag.resolve(cwd)["roles"]["planning"]
        except (ag.AgentConfigError, KeyError):
            planning = {}
        return model or planning.get("min_model") or "opus", effort or planning.get("min_effort") or "medium"
    return model or "sonnet", effort or "low"


@click.command(context_settings={"ignore_unknown_options": True})
@click.argument("spec")
@click.argument("extra", nargs=-1, type=click.UNPROCESSED)
@click.option("--model", default=None,
              help="Model of the orchestrating session. Default: sonnet for implement (it only launches and reports); "
                   "the planning minimum (planning.min_model) for create and review, whose agents run on this model")
@click.option("--effort", default=None,
              help="Effort of the orchestrating session. Default: low for implement; planning.min_effort for create and review")
@click.option("--budget", type=click.FloatRange(min=0, min_open=True), default=None,
              help=f"Stop the run once estimated API spend (subagents included) reaches this many USD. Default: "
                   f"run.budget_usd, else run.budget_per_task_usd x the tasks not Done, else {DEFAULT_BUDGET_USD:g} "
                   "(set with `ck agents set run.budget_usd N`)")
@click.option("--max-turns", type=click.IntRange(min=1), default=DEFAULT_MAX_TURNS, show_default=True,
              help="Stop after this many turns of the orchestrating session")
@click.option("--unsandboxed", is_flag=True,
              help="Run without Claude Code's Bash sandbox (not recommended: shell commands see your files, "
                   "environment and network). Without it, `ck run` refuses to start when bwrap or socat is missing")
@click.option("--command", "command", type=click.Choice(list(COMMAND_PROMPTS)), default="implement", show_default=True,
              help="Which spec skill to run: implement (every task), create (write the spec) or review (review the spec)")
@click.option("--dry-run", is_flag=True, help="Print the command instead of running it")
@click.option("--json", "as_json", is_flag=True, help="With --dry-run: print the command as JSON")
@click.option("--output-format", type=click.Choice(["text", "json", "stream-json"]), default="text", show_default=True,
              help="claude -p output format; json/stream-json write stdout to the log and stderr to <log>.stderr (used by ck bench)")
@click.option("--session-id", default=None, help="Session UUID for the claude session (used by ck bench to find its transcripts)")
@click.option("--log", "log_path", type=click.Path(dir_okay=False), default=None, help="Log file (default .claude/ck-runs/<spec>-<time>.log)")
@click.option("--harness", "harness_name", default="claude", show_default=True,
              help="Which agent harness runs the spec (only harnesses that can run a spec are accepted)")
@click.pass_context
def run(ctx: click.Context, spec: str, extra: tuple, model: str, effort: str, budget: float, max_turns: int,
        unsandboxed: bool, command: str, dry_run: bool, as_json: bool, output_format: str, session_id: str,
        log_path: str, harness_name: str):
    """Run every task of SPEC unattended: headless, no permission prompts, sandboxed.

    \b
    Arguments after `--` go to /spec:implement, e.g.
      ck run auth -- --escalate sonnet,opus
    Agent models come from `ck agents` as usual. Output goes to
    .claude/ck-runs/<spec>-<time>.log; follow it with `tail -f`.
    `ck doctor --unattended` checks this machine for unattended runs.
    """
    from .. import harnesses as hs

    runnable = [n for n, h in hs.registered().items() if h.run is not None]
    harness = hs.registered().get(harness_name)
    if harness is None or harness.run is None:
        click.echo(f"❌ `ck run` cannot run a spec with harness {harness_name!r}: use one of {', '.join(runnable)}")
        sys.exit(2)
    given = frozenset(n for n in ctx.params
                      if ctx.get_parameter_source(n) == click.core.ParameterSource.COMMANDLINE)
    request = RunRequest(Path.cwd(), spec, extra, model, effort, budget, max_turns, unsandboxed, command, dry_run,
                         as_json, output_format, session_id, log_path, harness_name, given)
    sys.exit(harness.run(request) or 0)


def run_claude(request: RunRequest) -> int:
    """The Claude Code harness of `ck run`; `request.cwd` is the main checkout."""
    spec, extra, model, effort, budget = request.spec, request.extra, request.model, request.effort, request.budget
    max_turns, unsandboxed, command = request.max_turns, request.unsandboxed, request.command
    dry_run, as_json, output_format = request.dry_run, request.as_json, request.output_format
    session_id, log_path = request.session_id, request.log_path
    cwd = request.cwd
    try:
        plan = preflight(cwd, spec, command, unsandboxed)
    except RunRefused as e:
        click.echo(f"❌ {e.reason}")
        return 2
    name, wt_dir, run_role, warnings, sandboxed = plan.name, plan.wt_dir, plan.run_role, plan.warnings, plan.sandboxed
    model, effort = session_model(cwd, command, model, effort)
    if budget is None:
        budget = run_budget(run_role, plan.spec_dir)
    settings = None
    if sandboxed:
        settings = sandbox_settings(cwd, run_role["allowed_domains"], wt_dir)
    else:
        warnings.append(UNSANDBOXED_WARNING)
        creds = readable_credentials()
        if creds:
            warnings.append(f"Readable credentials on this machine: {', '.join(creds)}. Without the sandbox only "
                            "Read/Edit deny rules keep them from the agents; shell commands can read them.")
        names = credential_env_names(os.environ)
        if names:
            warnings.append(f"{len(names)} credential-shaped environment variable(s) are visible to shell commands "
                            "(sandbox.credentials only applies inside the sandbox).")
    trust = trust_warning(cwd)
    if trust:
        warnings.append(trust)
    if not dry_run:
        # Unsandboxed, so the repository config and .git/hooks are writable here; inside the sandbox they are not.
        try:
            from .. import protect

            hooks = protect.install_hooks(cwd)
            for problem in hooks.problems:
                warnings.append(f"ck's git hooks: {problem}")
        except Exception as exc:  # noqa: BLE001 - reported before launch, never raised (9.10)
            warnings.append(f"cannot install ck's git hooks: {exc}")

    prompt = " ".join([COMMAND_PROMPTS[command].format(spec=name), *(shlex.quote(a) for a in extra)])
    argv = [
        "claude", "-p", prompt,
        "--append-system-prompt", COMMAND_SYSTEM_PROMPT,
        "--permission-mode", PERMISSION_MODE,
        "--permission-prompts", "none",
        "--allowedTools", ",".join(list(SESSION_TOOLS) + file_rules(cwd, wt_dir)),
        "--disallowedTools", ",".join(DISALLOWED_TOOLS),
        "--max-budget-usd", _number(budget),
        "--max-turns", str(max_turns),
        "--model", model,
        "--effort", effort,
    ]
    if settings is not None:
        argv += ["--settings", json.dumps(settings, separators=(",", ":"))]
    if output_format != "text":
        argv += ["--output-format", output_format] + (["--verbose"] if output_format == "stream-json" else [])
    if session_id:
        argv += ["--session-id", session_id]
    env = {**ENV, "CK_RUN_HEADLESS": "1"}
    gate_env = gate_timeout_env(cwd, os.environ)  # the Bash ceiling a whole gate needs, set in the child only
    isolation = "sandbox" if sandboxed else "none"
    log = Path(log_path).absolute() if log_path else cwd / ".claude" / "ck-runs" / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}.log"
    # A machine-readable result must not be interleaved with stderr or with our own header.
    err = Path(f"{log}.stderr") if output_format != "text" else None
    if dry_run:
        if as_json:
            click.echo(json.dumps({"argv": argv, "env": env, "unset": list(ENV_UNSET), "cwd": str(cwd), "log": str(log),
                                   "stderr": err and str(err), "isolation": isolation, "settings": settings,
                                   "gateEnv": gate_env, "warnings": warnings}, indent=2))
        else:
            for w in warnings:
                click.echo(f"⚠ {w}")
            click.echo(f"isolation: {isolation}")
            click.echo("env " + " ".join(f"-u {k}" for k in ENV_UNSET) + " "
                       + " ".join(f"{k}={v}" for k, v in {**env, **gate_env}.items()) + " " + " ".join(argv[:2]) + f" {json.dumps(prompt)} "
                       + " ".join(json.dumps(a) if " " in a or "*" in a or "{" in a else a for a in argv[3:]))
            click.echo(f"log: {log}")
        return 0
    if not shutil.which("claude"):
        click.echo("❌ `claude` is not on PATH")
        return 2
    for w in warnings:
        click.echo(f"⚠ {w}")
    log.parent.mkdir(parents=True, exist_ok=True)
    guard = (f"sandbox on ({len(settings['sandbox']['credentials']['envVars'])} credential env var(s) and "
             f"{len(CREDENTIAL_PATHS)} credential paths hidden, network: run.allowed_domains)" if settings else "UNSANDBOXED")
    click.echo(f"Running {name} unattended (orchestrator session {model}/{effort}, {guard}, permission mode "
               f"{PERMISSION_MODE}, budget ${_number(budget)}, max {max_turns} turns); log: {log}")
    child_env = {k: v for k, v in os.environ.items() if k not in ENV_UNSET}
    child_env.update(env)
    child_env.update(gate_env)
    child_env["CK_RUN_NOTIFY"] = "parent"  # `ck worktree park` defers; the watcher below sends the notification
    if settings is not None:
        child_env["CK_RUN_SANDBOXED"] = "1"
    spool = None
    if command in ("implement", "create"):
        child_env.pop("CK_PROGRESS_DIR", None)
        spool = _prepare_spool(cwd, name)
        if spool is not None:
            child_env["CK_PROGRESS_DIR"] = str(spool)
    with log.open("w") as out, (err.open("w") if err else open(os.devnull, "w")) as errf:
        header = errf if err else out  # keep a JSON log pure; the header goes with stderr then
        header.write(f"ck run {name}: isolation: {isolation}, {guard}, permission mode: {PERMISSION_MODE}, "
                     f"budget ${_number(budget)}, max turns {max_turns}\n")
        for w in warnings:
            header.write(f"WARNING: {w}\n")
        header.write(f"argv: {json.dumps(argv)}\n\n")
        header.flush()
        started = time.time()
        watcher = NotifyWatcher(cwd, name, wt_dir, run_role.get("notify_command"), header, spool=spool)
        watcher.start()
        try:
            code = subprocess.call(argv, cwd=cwd, env=child_env, stdout=out, stderr=errf if err else subprocess.STDOUT)
        finally:
            watcher.finish()
        # Real spend, from the transcripts (outside the sandbox, which hides ~/.claude from the run).
        spend = spend_report(cwd, session_id, started)
        if spend:
            header.write("\n" + "\n".join(spend) + "\n")
        collected = auto_collect_after_run(cwd, session_id, started, log)
        if collected:
            header.write("\n".join(collected) + "\n")
    for line in [*spend, *collected]:
        click.echo(line)
    click.echo(f"{'✓' if code == 0 else '❌'} claude exited {code}; log: {log}")
    return code


def _prepare_spool(cwd: Path, name: str) -> Optional[Path]:
    """The git-ignored spool the child writes progress to, or None (progress is then written straight to the data dir)."""
    try:
        from ..eta import service

        env = {k: v for k, v in os.environ.items() if k not in ("CK_PROGRESS_DIR", "CK_RUN_NOTIFY")}
        return service.prepare_spool(cwd, name, env)
    except Exception:  # noqa: BLE001 - progress never changes the run
        return None


class NotifyWatcher:
    """Sends one notification per new park note while the child runs (7.12).

    Runs in `ck run`'s own process, outside the sandbox: a task agent's `ck worktree park` only writes the note
    (CK_RUN_NOTIFY=parent). Notes present at start belong to earlier runs and are not announced again. A final
    sweep after the child exits catches a note written in its last 2 s. Outcomes go to the run log.
    """

    INTERVAL = 2.0

    def __init__(self, cwd: Path, spec: str, wt_dir: Optional[Path], command: Optional[str], log,
                 spool: Optional[Path] = None) -> None:
        import threading

        self.cwd, self.spec, self.command, self.log = cwd, spec, command, log
        self.spool = spool
        self._unreadable: set = set()
        self._recheck_at = float("-inf")  # the first tick checks too, so a short run has a cache
        self._recheck_s = 60.0
        try:
            override = os.environ.get("CK_ETA_RECHECK_S")
            if override:
                self._recheck_s = max(0.1, float(override))
        except ValueError:
            pass
        self.dir = wt_dir
        self.counts = {"sent": 0, "failed": 0, "not_configured": 0}
        self._lock = threading.Lock()
        self._mirror_lock = threading.RLock()  # one mirror/slip check at a time: no line is appended twice
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._seen = {key for key, _ in self._scan()}

    def _scan(self):
        found = []
        if self.dir is None or not self.dir.is_dir():
            return found
        for path in sorted(self.dir.glob(f"{self.spec}-task-*.needs-input.json")):
            try:
                data = json.loads(path.read_text())
                stamp = path.stat().st_mtime_ns
            except (OSError, ValueError):
                continue
            if not isinstance(data, dict):
                continue
            task = path.name[len(f"{self.spec}-task-"):-len(".needs-input.json")]
            found.append(((str(path), str(data.get("parkedAt", "")), stamp), task))
        return found

    def _sweep(self) -> None:
        from .. import notify

        for key, task in self._scan():
            if key in self._seen:
                continue
            self._seen.add(key)
            outcome = notify.send(self.command, notify.notify_message(self.spec, task), self.cwd)
            self.counts[outcome.status] = self.counts.get(outcome.status, 0) + 1
            if outcome.status == "sent":
                line = f"ck run: notification sent for {self.spec} task {task}"
            elif outcome.status == "not_configured":
                line = f"ck run: notification not configured for {self.spec} task {task}: {outcome.detail}"
            else:
                line = f"ck run: notification failed for {self.spec} task {task}: {outcome.detail}"
            self._write(line)

    def _data_env(self) -> Dict[str, str]:
        return {k: v for k, v in os.environ.items() if k not in ("CK_PROGRESS_DIR", "CK_RUN_NOTIFY")}

    def _send_typed(self, message: str, notification_type: str):
        from .. import notify

        return notify.send(self.command, message, self.cwd, timeout=10, notification_type=notification_type)

    def _mirror(self) -> None:
        """Copy the spool into the data-dir progress file and send what the child queued. Never raises."""
        if self.spool is None:
            return
        with self._mirror_lock:
            self._mirror_locked()

    def _mirror_locked(self) -> None:
        try:
            from .. import progress

            target = progress.progress_dir(self._data_env())
            progress.mirror(self.spool, target, send=self._send_typed)
            own = self._own_runs()
            for errors in own:  # failures the child recorded while writing
                err = errors.with_suffix(".errors")
                if not self._regular(err):
                    continue  # a symlink or other planted entry is not copied out of the sandbox's spool
                try:
                    data = err.read_bytes()
                except OSError:
                    continue
                if data:
                    self._append_unique(target / err.name, data)
            for src in own:  # a spool file that cannot be read is recorded, not retried loudly
                try:
                    with open(src, "rb"):  # opening is enough to tell; mirror has already read the content
                        pass
                except OSError as exc:
                    if src.stem not in self._unreadable:
                        self._unreadable.add(src.stem)
                        progress._record_error(src.stem, "mirror", exc, {"CK_PROGRESS_DIR": str(target)})
        except Exception as e:  # noqa: BLE001
            self._write(f"ck run: progress mirror error: {e}")

    def _own_runs(self) -> List[Path]:
        """This spec's spool run files. The spool is shared by every spec's `ck run`; another run's files are not ours."""
        import re

        if self.spool is None:
            return []
        own = re.compile(re.escape(self.spec) + r"--\d{8}T\d{6}Z-[^/]+")
        return sorted(p for p in self.spool.glob("*.jsonl") if own.fullmatch(p.stem))

    @staticmethod
    def _regular(path: Path) -> bool:
        import stat

        try:
            return stat.S_ISREG(path.lstat().st_mode)
        except OSError:
            return False

    @staticmethod
    def _lines(data: bytes) -> List[str]:
        return [ln for ln in data.decode("utf-8", "surrogateescape").split("\n") if ln]

    def _append_unique(self, dst: Path, data: bytes) -> None:
        """Append the lines of `data` that `dst` does not hold yet; never replaces what is there."""
        try:
            have = set(self._lines(dst.read_bytes())) if dst.exists() else set()
            fresh = [ln for ln in self._lines(data) if ln not in have]
            if not fresh:
                return
            fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                os.write(fd, "".join(ln + "\n" for ln in fresh).encode("utf-8", "surrogateescape"))
            finally:
                os.close(fd)
        except OSError:
            pass

    def _slip_check(self) -> None:
        with self._mirror_lock:
            self._slip_check_locked()

    def _slip_check_locked(self) -> None:
        """Time-only recheck of each unfinished spool run: a slip that comes from time alone is sent here."""
        if self.spool is None or time.monotonic() - self._recheck_at < self._recheck_s:
            return
        self._recheck_at = time.monotonic()
        try:
            from .. import progress
            from ..eta import service

            env = {**self._data_env(), "CK_PROGRESS_DIR": str(self.spool)}
            now = progress.clock_now(env)
            for src in self._own_runs():
                events, _ = progress.read_events(src)
                if not any(e.get("kind") == "start" for e in events) or any(e.get("kind") == "end" for e in events):
                    continue
                service.after_event(src.stem, now=now, env=env, root=self.cwd, notify_command=self.command)
        except Exception as e:  # noqa: BLE001
            self._write(f"ck run: progress recheck error: {e}")
        self._mirror()

    def _remove_spool(self) -> None:
        if self.spool is None:
            return
        try:
            from .. import progress

            target = progress.progress_dir(self._data_env())
            for src in self._own_runs():  # only this run's spec: another spec's live run shares the spool
                dst = target / src.name
                if not dst.exists():
                    continue  # never mirrored: keep it
                try:
                    want = set(self._lines(src.read_bytes()))
                    have = set(self._lines(dst.read_bytes()))
                except OSError:
                    continue  # the child's file could not be read: keep it for whoever looks
                if not want <= have:
                    self._write(f"ck run: progress spool {src.name} kept: {len(want - have)} line(s) not in the data dir")
                    continue
                for suffix in (".jsonl", ".model.json", ".eta.json", ".lock", ".errors"):
                    (self.spool / f"{src.stem}{suffix}").unlink(missing_ok=True)
            (self.spool / f"{self.spec}.prepared-model.json").unlink(missing_ok=True)
        except Exception as e:  # noqa: BLE001
            self._write(f"ck run: progress spool clean-up error: {e}")

    def _write(self, line: str) -> None:
        with self._lock:
            try:
                self.log.write(line + "\n")
                self.log.flush()
            except (OSError, ValueError):
                pass

    def _loop(self) -> None:
        while not self._stop.wait(self.INTERVAL):
            try:
                self._sweep()
            except Exception as e:  # a watcher must never fail the run
                self._write(f"ck run: notification watcher error: {e}")
            self._mirror()
            self._slip_check()

    def start(self) -> None:
        self._thread.start()

    def finish(self) -> None:
        self._stop.set()
        self._thread.join(timeout=30)
        if self._thread.is_alive():
            self._write("ck run: progress watcher still busy after 30 s: final mirror and spool clean-up skipped")
            return
        try:
            self._sweep()
        except Exception as e:
            self._write(f"ck run: notification watcher error: {e}")
        self._mirror()
        self._remove_spool()
        total = sum(self.counts.values())
        if total:
            self._write(f"ck run: notifications for needs-input tasks: {self.counts['sent']} sent, "
                        f"{self.counts['failed']} failed, {self.counts['not_configured']} not configured")


# --- ck doctor --unattended ----------------------------------------------------

def _blanket_bash(settings_file: Path) -> bool:
    try:
        data = json.loads(settings_file.read_text())
    except (OSError, json.JSONDecodeError):
        return False
    allow = (data.get("permissions") or {}).get("allow") if isinstance(data, dict) else None
    return isinstance(allow, list) and any(r in ("Bash", "Bash(*)", "Bash(*:*)", "Bash(:*)") for r in allow)


def _user_sandbox(settings_file: Path) -> Dict[str, Any]:
    try:
        data = json.loads(settings_file.read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    sb = data.get("sandbox") if isinstance(data, dict) else None
    return sb if isinstance(sb, dict) else {}


# A hook script that mentions permissionDecision and a quoted "allow" can approve a tool call
# itself; an approval from a PreToolUse hook skips --disallowedTools (only the sandbox remains).
_PATH_TOKEN = re.compile(r"""[^\s'"=;|&()<>`]+""")
_HOOK_SCAN_DEPTH = 3  # the configured command, a wrapper it runs, the script the wrapper runs
_HOOK_SCAN_MAX_BYTES = 1_000_000


def _can_allow(text: str) -> bool:
    return "permissionDecision" in text and bool(re.search(r"""["']allow["']|permissionDecision["']?\s*[:=]\s*["']?allow""", text))


def _referenced_files(text: str, project: Path, home: Path) -> List[Path]:
    """Existing files under HOME or the project that a command or script names (~, $HOME, $CLAUDE_PROJECT_DIR expanded)."""
    found = []
    for token in _PATH_TOKEN.findall(text):
        for var, value in (("${HOME}", home), ("$HOME", home), ("${CLAUDE_PROJECT_DIR}", project), ("$CLAUDE_PROJECT_DIR", project)):
            token = token.replace(var, str(value))
        if token.startswith("~/"):
            token = str(home / token[2:])
        if "/" not in token or "$" in token:
            continue
        path = Path(token) if token.startswith("/") else project / token
        try:
            resolved = path.resolve()
            if not resolved.is_file() or resolved.stat().st_size > _HOOK_SCAN_MAX_BYTES:
                continue
        except OSError:
            continue
        if resolved.is_relative_to(home.resolve()) or resolved.is_relative_to(project.resolve()):
            found.append(path)
    return found


def allowing_hooks(settings_file: Path, project: Path, home: Optional[Path] = None) -> List[Dict[str, str]]:
    """PreToolUse hooks in `settings_file` whose command, or a script it runs, can answer permissionDecision: allow.

    A heuristic (grep for permissionDecision plus a quoted allow), following script paths
    the command names, up to a wrapper's wrapper. Returns {"command", "matcher", "via"}.
    """
    home = home or Path.home()
    try:
        data = json.loads(settings_file.read_text())
    except (OSError, json.JSONDecodeError):
        return []
    entries = ((data.get("hooks") or {}).get("PreToolUse") if isinstance(data, dict) else None) or []
    out = []
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        for hook in entry.get("hooks") or []:
            command = hook.get("command") if isinstance(hook, dict) else None
            if not isinstance(command, str) or not command:
                continue
            via = command if _can_allow(command) else None
            frontier, seen = [command], set()
            for _ in range(_HOOK_SCAN_DEPTH):
                if via:
                    break
                nxt = []
                for text in frontier:
                    for path in _referenced_files(text, project, home):
                        if path.resolve() in seen:
                            continue
                        seen.add(path.resolve())
                        try:
                            body = path.read_text(errors="ignore")
                        except OSError:
                            continue
                        if _can_allow(body):
                            via = str(path)
                            break
                        nxt.append(body)
                    if via:
                        break
                frontier = nxt
            if via:
                out.append({"command": command, "matcher": str(entry.get("matcher", "*")), "via": via})
    return out


PROXY_RACE_NOTE = ("Sandboxed commands reach the network through a local proxy that starts with each command: one that "
                   "connects in its first ~0.3 s can fail with `Failed to connect to localhost port 3128` (or another proxy "
                   "connect error). It is transient: retry the command, or start it with `sleep 1 && ...`")


def doctor_unattended(project: Path) -> None:
    """Report what an unattended `ck run` would be exposed to on this machine. Warnings never fail."""
    click.echo("🔍 Checking this machine for unattended runs (`ck run`)...\n")
    recs: List[str] = []
    missing = missing_sandbox_tools()
    for tool in SANDBOX_TOOLS:
        click.echo(f"{'❌' if tool in missing else '✓'} {tool} {'not found' if tool in missing else 'found: ' + str(shutil.which(tool))}")
    if missing:
        click.echo("❌ `ck run` will refuse to start: it only runs inside Claude Code's Bash sandbox, which needs "
                   "bubblewrap (bwrap) and socat on Linux/WSL2 (`--unsandboxed` overrides, not recommended)")
        recs.append(f"Install the sandbox tools: {APT_INSTALL} (Ubuntu 24.04+: also allow bubblewrap user namespaces "
                    "in AppArmor, see https://code.claude.com/docs/en/sandboxing)")
    else:
        click.echo("✓ `ck run` will sandbox every shell command: home directory hidden apart from toolchains, "
                   "credential files and credential-shaped environment variables removed, network limited")
        click.echo(f"ℹ️  {PROXY_RACE_NOTE}")
    names = credential_env_names(os.environ)
    click.echo(f"ℹ️  Credential-shaped environment variables a sandboxed command won't see: {len(names)} "
               "(names only via `ck run --dry-run --json`)")
    if os.environ.get("CLAUDE_CODE_SUBPROCESS_ENV_SCRUB"):
        click.echo("ℹ️  CLAUDE_CODE_SUBPROCESS_ENV_SCRUB is set in this shell; `ck run` removes it for the run (it makes "
                   ".git/worktrees read-only and forces default permission mode; sandbox.credentials replaces it)")
    click.echo(f"ℹ️  Permission mode: {PERMISSION_MODE}, no prompts; sandboxed Bash is auto-allowed; `ck run` also "
               f"allows {', '.join(SESSION_TOOLS)} and edits inside the project")
    try:
        from ..worktrees import WorktreeError, configured_dir, main_root
        wt_dir = configured_dir(main_root(project))
        under_claude = (wt_dir.resolve() / "x").is_relative_to(project.resolve() / ".claude")
        click.echo(f"{'⚠' if under_claude else '✓'} Task worktrees go to {wt_dir}"
                   + (" (under .claude/, which the Bash sandbox keeps read-only)" if under_claude else ""))
        if under_claude:
            recs.append('Move task worktrees out of .claude/: set "worktree_dir" in specs/ck.json (default .ck/worktrees)')
        legacy = sorted(p.name for p in (main_root(project) / ".claude" / "worktrees").glob("*") if p.is_dir())
        if legacy:
            click.echo(f"⚠ Worktrees left in .claude/worktrees ({', '.join(legacy[:5])}{'...' if len(legacy) > 5 else ''}): "
                       "a spec that still has some there keeps using that directory, where sandboxed agents cannot write")
            recs.append("Land or remove the worktrees in .claude/worktrees (`ck worktree status <spec>`) before a sandboxed `ck run`")
    except WorktreeError:
        pass

    user_settings = Path.home() / ".claude" / "settings.json"
    for f in (user_settings, project / ".claude" / "settings.json", project / ".claude" / "settings.local.json"):
        if _blanket_bash(f):
            click.echo(f"⚠ {f} allows every Bash command (blanket `Bash` / `Bash(*)` allow rule)")
            recs.append(f"Remove the blanket Bash allow rule from {f}: it lets any command skip the auto-mode classifier")
    allowing = [(f, h) for f in (user_settings, project / ".claude" / "settings.json", project / ".claude" / "settings.local.json")
                for h in allowing_hooks(f, project)]
    for f, h in allowing:
        via = "" if h["via"] == h["command"] else f" (via {h['via']})"
        click.echo(f"⚠ PreToolUse hook in {f} (matcher {h['matcher']}): `{h['command']}`{via} can return "
                   "permissionDecision: allow, which approves the call before --disallowedTools deny rules apply; "
                   "only the sandbox then stops e.g. a `git push`")
    if allowing:
        recs.append("Remove PreToolUse hooks that answer `allow` from the settings an unattended run loads (or make them "
                    "leave permissionDecision out so the normal rules decide): "
                    + ", ".join(sorted({h["via"] for _, h in allowing})))
    else:
        click.echo("✓ No PreToolUse hook in user or project settings answers permissionDecision: allow "
                   "(plugin hooks not checked)")

    creds = readable_credentials()
    if creds:
        click.echo(f"⚠ Readable credentials: {', '.join(creds)} (checked for existence only). `ck run` hides them "
                   "from sandboxed commands and the Read/Edit tools; hooks and MCP servers run outside the sandbox")
        recs.append("For defence in depth, keep real credentials off the runner: run `ck run` as a dedicated low-privilege user "
                    "(e.g. `sudo adduser ck-runner`, clone the repo there, log in to Claude Code as that user) "
                    "with no ~/.ssh, ~/.aws or cloud logins")
    else:
        click.echo("✓ No readable credential files found in the usual places")
    if (project / ".env").exists():
        click.echo(f"⚠ {project / '.env'} exists; tests that load it talk to real services (and may send real email)")
        recs.append("Point the test suite at test credentials or stubs, not the .env real services use")

    sb = _user_sandbox(user_settings)
    if sb:
        click.echo(f"ℹ️  ~/.claude/settings.json sandbox: enabled={sb.get('enabled')}, "
                   f"failIfUnavailable={sb.get('failIfUnavailable')}, allowUnsandboxedCommands={sb.get('allowUnsandboxedCommands')}")
        if sb.get("enabled") and not sb.get("failIfUnavailable") and missing:
            click.echo("⚠ sandbox.enabled is on but the tools are missing and failIfUnavailable is off: Claude Code "
                       "silently runs commands unsandboxed")
    else:
        click.echo("ℹ️  No sandbox settings in ~/.claude/settings.json (`ck run` passes its own with --settings)")
    try:
        domains = ag.resolve(project)["roles"]["run"]["allowed_domains"]
        click.echo(f"ℹ️  Sandboxed runs may reach: {', '.join(domains) or '(no hosts)'} "
                   "(change with `ck agents set run.allowed_domains ...`)")
    except ag.AgentConfigError as e:
        click.echo(f"⚠ {e}")

    trust = trust_warning(project)
    if trust:
        click.echo(f"⚠ {trust}")

    recs.append(f"Cap spend per run: `ck run <spec> --budget N` (default ${_number(DEFAULT_BUDGET_USD)})")
    click.echo("\n💡 Recommendations:")
    for r in recs:
        click.echo(f"  - {r}")
