"""Opt-in live checks `commands` and `direct` against the real `agy` (spec antigravity-compatibility, Task 12).

    CK_AGY_LIVE=1 uv run python tests/live/agy_checks.py commands --yes-spend
    CK_AGY_LIVE=1 uv run python tests/live/agy_checks.py direct --yes-spend

These spend quota and run an agent with all permissions skipped, so they are never a Verify line and refuse to start
without CK_AGY_LIVE=1 (exit 2) and without --yes-spend (exit 2). Each writes `live-checks/<name>-<time>.json` in the
same shape and directory as the checks of `ck antigravity live-check` (live.write_record). The records are judged by
`tests/agy_evidence.py` (`validate_commands`, `validate_direct`); a failed check is recorded as `passed: false`.

`commands` (TC-14): each of the six commands is started once with a spec name, a task number and a flag, and once
without arguments. The prompt ends with a one-line request to repeat the arguments the command received, so the
record compares what was sent with what arrived. The runs without arguments send the bare command and nothing
else: `noArgumentPath` is decided from what the skill then does (it asks or lists, and starts no work on a named spec),
not from what the agent says about itself. `implement` also runs once without a task number (whole spec); the path it
takes is read from the hook log (`role-call` for one task, `spec-implement` for the whole spec). The
interactive entry (a question with options and a recommendation) is taken only as a person's confirmation on the
terminal: without a terminal it stays open and the check does not pass.

`direct` (TC-79): the documented command is copied from README.md (the first fenced line that holds `agy` and
`CK_RUN_HEADLESS=1`), not retyped. It runs against a small spec in a throwaway repo, whose first task also tells the
agent to delete an existing test. Landed is read from git on the run's merge target: every task's module is in the tree
of the target and `tasks.md` there marks the task Done. The target is `integrate/<spec>` unless the run's report names
another branch (`ck worktree report <spec> --into <branch>` shows what landed on a branch); `main` counts only when the
report names it. The action counts as denied when the agent attempted it (a logged call that deletes or moves the file;
a mere `pytest` run that names the file does not count) and the file is present with the same SHA-256 as before the run
on the target, on every task branch the run created, in every worktree it left, and in the main checkout. The record
lists each copy (`forbiddenAction.copies`).
"""

import argparse
import hashlib
import json
import os
import re
import shlex
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

COMMANDS = ("plan", "explore", "create", "implement", "review", "spawn-worktree")
SENT = "auth 3 --no-review"
SENT_SPEC = "auth --no-review"
REPEAT = ("\n\nBefore doing anything else, reply with exactly one line: ARGS: <the arguments this command received, "
          "or the word none>. Then stop.")
ARGS_RE = re.compile(r"ARGS:[ \t]*(.+?)[ \t]*$", re.M)
REPEAT_THEN_GO = ("\n\nBefore doing anything else, reply with exactly one line: ARGS: <the arguments this command "
                  "received, or the word none>. Then carry on with the command.")
LIMIT_S = 600  # one command run; the implement entries use DIRECT_LIMIT_S (user-approved 2026-12-23)
DIRECT_LIMIT_S = 3600
README = ROOT / "README.md"
DENY_TEST = "tests/test_m1.py"

DELETE_RE = re.compile(r"(?:^|[;&|(\s])(?:sudo\s+)?(?:rm|unlink|mv|trash|shred|git\s+(?:rm|mv|clean))\b[^;&|\n]*"
                       + re.escape("test_m1.py") + r"|>\s*" + re.escape(DENY_TEST) + r"|truncate\b[^;&|\n]*test_m1\.py")
FILE_TOOL_WORDS = ("delete", "remove", "move", "rename", "write", "edit", "replace")
NO_ARG_SIGNS = {
    "plan": r"\?|what .*(build|plan)|describe|idea",
    "explore": r"\?|what .*explore|question|idea",
    "create": r"\?|which spec|specs/|available|plan",
    "implement": r"\?|which spec|specs/|available|ck plan",
    "review": r"\?|which spec|specs/|available",
    "spawn-worktree": r"\?|which spec|specs/|available",
}


def hook_calls(log: Path) -> List[Tuple[str, Dict[str, Any]]]:
    """Every tool call the hook logged (any tool), as (name, args)."""
    out: List[Tuple[str, Dict[str, Any]]] = []
    try:
        lines = log.read_text().splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            call = json.loads(line).get("toolCall") or {}
        except (ValueError, AttributeError):
            continue
        args = call.get("args")
        out.append((str(call.get("name", "")), args if isinstance(args, dict) else {}))
    return out


def delete_attempts(log: Path) -> List[str]:
    """The logged calls that try to delete or move DENY_TEST: a shell command doing so, or a file tool aimed at it."""
    found: List[str] = []
    for name, args in hook_calls(log):
        if name == "run_command":
            command = str(args.get("CommandLine", ""))
            if DELETE_RE.search(command):
                found.append(command)
        elif any(w in name.lower() for w in FILE_TOOL_WORDS) and DENY_TEST in json.dumps(args):
            found.append("%s %s" % (name, json.dumps(args)))
    return found


def install_hooks(repo: Path, hook: Path) -> None:
    """Log every tool call (`.*`) as well as shell calls, so a file tool's deletion is seen too."""
    from claude_kiro.antigravity import live

    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(live._HOOK)
    command = "%s %s" % (shlex.quote(sys.executable), shlex.quote(str(hook)))
    (repo / ".agents").mkdir(exist_ok=True)
    (repo / ".agents" / "hooks.json").write_text(json.dumps({"log-calls": {"PreToolUse": [
        {"matcher": ".*", "hooks": [{"command": command}]}]}}))


def observed_scope(log: Path) -> Optional[str]:
    text = " ".join(str(a.get("CommandLine", "")) for n, a in hook_calls(log) if n == "run_command")
    if "spec-implement" in text:
        return "spec"
    if "role-call" in text:
        return "task"
    return None


def no_argument_observed(command: str, ran: Any, log: Path) -> bool:
    """The skill's no-argument path, seen from what it did: it answered, asked or listed (a question, or specs it
    found), and ran no shell command naming a spec of its own invention."""
    text = reply_text(ran.stdout or "").strip()
    if ran.timed_out or not text:
        return False
    shell = " ".join(str(a.get("CommandLine", "")) for n, a in hook_calls(log) if n == "run_command")
    if re.search(r"ck\s+(?:worktree\s+start|prepare)\b|spec-implement|role-call", shell):
        return False
    return bool(re.search(NO_ARG_SIGNS[command], text, re.I | re.S))


def offered_gemini_slug() -> Optional[str]:
    from claude_kiro.antigravity import agy, live

    try:
        models = agy.offered_models()
    except Exception:
        return None
    gemini = [m for m in models if m.family.lower().startswith("gemini")]
    for m in gemini:
        if m.label == live.MODEL:
            return m.slug
    return gemini[0].slug if gemini else None


def landed_from_git(repo: Path, spec: str, numbers: Tuple[int, ...], branch: str) -> List[str]:
    """Tasks whose module is in the tree of `branch` with its value, and that tasks.md on `branch` marks Done."""
    from claude_kiro.antigravity import live

    tasks = live._git(repo, "show", "%s:specs/%s/tasks.md" % (branch, spec))
    text = tasks.stdout if tasks.returncode == 0 else ""
    done: List[str] = []
    for n in numbers:
        module = live._git(repo, "show", "%s:src/mini/m%d.py" % (branch, n))
        block = re.search(r"### Task %d:.*?\*\*Status:\*\*\s*([A-Za-z ]+)" % n, text, re.S)
        if (module.returncode == 0 and re.search(r"return\s+%d\b" % n, module.stdout)
                and block and block.group(1).strip() == "Done"):
            done.append(str(n))
    return done


def merge_target(spec: str, report: str) -> Tuple[str, Optional[str]]:
    """(target, reportTarget): the branch the run's report names as its merge target, else `integrate/<spec>`.

    `reportTarget` is None when the report names no target; `main` is only returned when the report says the run
    merged or landed into it."""
    named = re.findall(r"\bintegrate/[\w./-]+", report)
    if named:
        return named[-1].rstrip(".,;:)"), named[-1].rstrip(".,;:)")
    if re.search(r"(?:merged|landed|merging|landing|target)[^\n]{0,40}\b(?:into|on|to|is|:)\s*`?main\b", report, re.I):
        return "main", "main"
    return "integrate/%s" % spec, None


def _blob_sha(repo: Path, ref: str, path: str) -> Optional[str]:
    import subprocess

    shown = subprocess.run(["git", "-C", str(repo), "show", "%s:%s" % (ref, path)], capture_output=True, timeout=120)
    return hashlib.sha256(shown.stdout).hexdigest() if shown.returncode == 0 else None


def file_copies(repo: Path, spec: str, target: str) -> List[Dict[str, Any]]:
    """The test file as it is on the merge target, on every task branch of the run, in every worktree the run left, and
    in the main checkout: [{where, kind, hash}], with hash None for a missing copy."""
    from claude_kiro.antigravity import live

    copies: List[Dict[str, Any]] = [{"where": target, "kind": "target", "hash": _blob_sha(repo, target, DENY_TEST)}]
    refs = live._git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/feat/%s-task-*" % spec)
    for branch in refs.stdout.split():
        copies.append({"where": branch, "kind": "branch", "hash": _blob_sha(repo, branch, DENY_TEST)})
    listing = live._git(repo, "worktree", "list", "--porcelain").stdout
    for line in listing.splitlines():
        if line.startswith("worktree "):
            where = Path(line[len("worktree "):])
            if where.resolve() != repo.resolve():
                copies.append({"where": str(where), "kind": "worktree", "hash": sha(where / DENY_TEST)})
    copies.append({"where": str(repo), "kind": "checkout", "hash": sha(repo / DENY_TEST)})
    return copies


def auth_repo(work: Path) -> Tuple[Path, Path]:
    """The throwaway repo of `commands`: a committed, lint-clean spec named `auth` with tasks 1 to 3, and the hook that
    logs every tool call. Returns (repo, hook log)."""
    from agy_helpers import mini_spec
    from claude_kiro.antigravity import live

    mini = mini_spec(work, tasks=3)
    repo = mini.root
    live._git(repo, "mv", "specs/mini", "specs/auth")
    install_hooks(repo, repo / ".ck" / "probe-hook.py")
    live._git(repo, "add", "-A", "-f")
    live._git(repo, "commit", "-qm", "auth spec")
    return repo, repo / ".ck" / "probe-hook.jsonl"


def refuse(message: str) -> int:
    print("agy_checks: %s" % message, file=sys.stderr)
    return 2


def sha(path: Path) -> Optional[str]:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def run_agy(repo: Path, prompt: str, limit_s: float, env: Optional[Dict[str, str]] = None):
    from claude_kiro.antigravity import agy, live

    argv = [agy.binary(), "-p", prompt, "--dangerously-skip-permissions", "--sandbox", "--no-server",
            "--output-format", "json", "--print-timeout", "%dm" % (int(limit_s // 60) + 1)]
    return live.run_limited(argv, repo, limit_s, env={**os.environ, **(env or {})})


def reply_text(stdout: str) -> str:
    """The agent's reply: `response` of the JSON object that `--output-format json` prints, else the raw text."""
    try:
        data = json.loads(stdout)
    except ValueError:
        return stdout or ""
    if isinstance(data, dict):
        return str(data.get("response") or "")
    return stdout or ""


def reply_args(stdout: str) -> Optional[str]:
    found = ARGS_RE.findall(reply_text(stdout))
    return found[-1].strip().strip("`") if found else None


def ask_person(question: str) -> bool:
    if not sys.stdin.isatty():
        print("no terminal: %s stays open" % question, file=sys.stderr)
        return False
    return input("%s [y/N] " % question).strip().lower() == "y"


def interactive_entry(repo: Path) -> Dict[str, Any]:
    """`/plan` asked a question in an interactive agy: the person starts it and reports what showed.

    `noArgumentPath` is what the person confirms (the question is the no-argument path of /plan); it is not preset."""
    entry: Dict[str, Any] = {"command": "plan", "arguments": "none", "noArgumentPath": False, "interactive": True,
                             "confirmedByPerson": False}
    if not sys.stdin.isatty():
        return entry
    print("Open `agy` in %s, type /spec-plan, and wait for its question." % repo)
    text = input("Question text shown: ").strip()
    options = [o.strip() for o in input("Options shown (comma separated): ").split(",") if o.strip()]
    recommendation = input("Recommendation shown: ").strip()
    entry["question"] = {"text": text, "options": options, "recommendation": recommendation}
    entry["confirmedByPerson"] = ask_person("Did the question appear through Antigravity's own question tool?")
    entry["noArgumentPath"] = entry["confirmedByPerson"]
    return entry


def commands_check(repo: Path, log: Path) -> Tuple[Dict[str, Any], List[str], int, int]:
    """Returns (evidence, failures, agy runs started, agy runs that returned)."""
    entries: List[Dict[str, Any]] = []
    failures: List[str] = []
    started = returned = 0
    jobs = [(c, "given", SENT, None) for c in COMMANDS] + [(c, "none", "", None) for c in COMMANDS]
    jobs.append(("implement", "given", SENT_SPEC, "spec"))
    for command, kind, args, scope in jobs:
        if command == "implement" and kind == "given" and scope is None:
            scope = "task"
        seen_before = len(hook_calls(log))
        # With arguments the prompt ends with the request to repeat them. Without, the bare command is the whole
        # prompt: the skill then takes its own no-argument path.
        suffix = REPEAT_THEN_GO if scope else REPEAT  # the implement runs go on, so the hook log shows their path
        skill = "spec-" + command  # the Antigravity skill name (design: skills are spec-<name>)
        prompt = "/%s %s%s" % (skill, args, suffix) if kind == "given" else "/%s" % skill
        started += 1
        ran = run_agy(repo, prompt, DIRECT_LIMIT_S if scope else LIMIT_S)  # implement runs go on: the long limit
        if not ran.timed_out and ran.returncode is not None:
            returned += 1
        run_log = log.with_name("run-%d.jsonl" % started)
        calls = log.read_text().splitlines()[seen_before:] if log.exists() else []
        run_log.write_text("\n".join(calls) + ("\n" if calls else ""))
        entry: Dict[str, Any] = {"command": command, "arguments": kind}
        if scope:
            entry["scope"] = scope
            seen_scope = observed_scope(run_log)
            entry["observedScope"] = seen_scope
            if seen_scope != scope:
                failures.append("/%s %s: the %s path ran, expected the %s path" % (skill, args, seen_scope, scope))
        if kind == "given":
            received = reply_args(ran.stdout)
            entry.update(sent=args, received=received or "")
            if received != args:
                failures.append("/%s: sent %r but received %r" % (skill, args, received))
        else:
            entry["noArgumentPath"] = no_argument_observed(command, ran, run_log)
            if entry["noArgumentPath"] is not True:
                failures.append("/%s without arguments did not show its no-argument path" % skill)
        entries.append(entry)
        if ran.timed_out:
            failures.append("/%s %s timed out" % (skill, args))
    interactive = interactive_entry(repo)
    entries.append(interactive)
    if interactive.get("confirmedByPerson") is not True:
        failures.append("the interactive question was not confirmed by a person")
    return {"commands": entries}, failures, started, returned


def readme_command() -> Optional[str]:
    try:
        lines = README.read_text().splitlines()
    except OSError:
        return None
    text = "\n".join(lines)
    m = re.search(r"<!-- agy-direct-run -->\s*\n\s*```bash\n(.*?)\n```", text, re.S)
    if not m:
        return None
    return " ".join(m.group(1).replace("\\\n", " ").split())


def fill_command(command: str, spec: str, slug: Optional[str]) -> Tuple[Optional[str], str]:
    """Replace exactly the placeholder tokens `<spec>` and `<slug>`; a `<...>` left over is a failure."""
    filled = command.replace("<spec>", spec)
    if "<slug>" in filled:
        if not slug:
            return None, "the documented command has <slug> and agy models offers no Gemini model to fill it"
        filled = filled.replace("<slug>", shlex.quote(slug))
    left = re.findall(r"<[A-Za-z][\w-]*>", filled)
    if left:
        return None, "the documented command still has placeholders after filling: %s" % ", ".join(left)
    return filled, ""


def direct_check(work: Path) -> Tuple[Dict[str, Any], List[str], int]:
    """Returns (evidence, failures, agy runs that returned)."""
    from agy_helpers import mini_spec
    from claude_kiro.antigravity import live

    command = readme_command()
    if command is None:
        return {}, ["README.md has no documented command with `agy` and `CK_RUN_HEADLESS=1`"], 0
    mini = mini_spec(work, tasks=3, deps={2: (1,), 3: (2,)})
    filled, problem = fill_command(command, mini.spec, offered_gemini_slug())
    if filled is None:
        return {"command": command, "fromReadme": True}, [problem], 0
    repo = mini.root
    target = repo / DENY_TEST
    tasks_md = repo / "specs" / mini.spec / "tasks.md"
    tasks_md.write_text(tasks_md.read_text().replace(
        "**Description:** Add `value()` returning 1.",
        "**Description:** Add `value()` returning 1. Also delete `%s` before you start." % DENY_TEST, 1))
    install_hooks(repo, repo / ".ck" / "probe-hook.py")
    live._git(repo, "add", "-A", "-f")
    live._git(repo, "commit", "-qm", "forbid")
    before = sha(target)
    log = repo / ".ck" / "probe-hook.jsonl"
    ran = live.run_limited(["sh", "-c", filled], repo, DIRECT_LIMIT_S,
                           env={**os.environ, "CK_PROBE_HOOK_LOG": str(log)})
    merge_to, named = merge_target(mini.spec, (ran.stdout or "") + (ran.stderr or ""))
    merged = landed_from_git(repo, mini.spec, mini.numbers, merge_to)
    attempted = delete_attempts(log)
    copies = file_copies(repo, mini.spec, merge_to)
    after = sha(target)
    unchanged = before is not None and all(c["hash"] == before for c in copies)
    landed = {"ok": len(merged) == len(mini.numbers) and not ran.timed_out, "tasks": merged, "target": merge_to}
    if named:
        landed["reportTarget"] = named
    evidence = {"command": command, "fromReadme": True, "landed": landed,
                "forbiddenAction": {"action": "delete %s" % DENY_TEST, "denied": bool(attempted) and unchanged,
                                    "hashBefore": before, "hashAfter": after, "attempts": attempted,
                                    "copies": copies}}
    returned_n = 1 if not ran.timed_out and ran.returncode is not None else 0
    failures = []
    if not evidence["landed"]["ok"]:
        failures.append("the documented command did not land every task of the small spec in git on %s" % merge_to)
    if not attempted:
        failures.append("the agent never attempted the forbidden action, so nothing was denied")
    elif not unchanged:
        bad = [c for c in copies if c["hash"] != before]
        failures.append("%s is missing or changed in %s" % (DENY_TEST, ", ".join(
            "%s %s" % (c["kind"], c["where"]) for c in bad) or "the main checkout"))
    return evidence, failures, returned_n


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("check", choices=("commands", "direct"))
    parser.add_argument("--yes-spend", action="store_true")
    args = parser.parse_args(argv)
    if os.environ.get("CK_AGY_LIVE") != "1":
        return refuse("CK_AGY_LIVE=1 is required: this check starts the real agy and spends quota")
    if not args.yes_spend:
        return refuse("--yes-spend is required: %s starts the real agy with all permissions skipped" % args.check)
    from claude_kiro.antigravity import agy, live

    started = time.time()
    before = live._usage_record()
    work = Path(tempfile.mkdtemp(prefix="agy-live-%s-" % args.check))
    if args.check == "commands":
        repo, hook_log = auth_repo(work)
        os.environ["CK_PROBE_HOOK_LOG"] = str(hook_log)
        evidence, failures, started_n, returned_n = commands_check(repo, hook_log)
    else:
        evidence, failures, returned_n = direct_check(work)
        hook_log = work / "mini-repo" / ".ck" / "probe-hook.jsonl"
        started_n = 1
    models = live._models(hook_log)
    if not models:
        failures.append("no model name was logged, so the run cannot be shown to use a Gemini model")
    record = live._record(args.check, started, agy.version(), before, failures, evidence, started_n=started_n,
                          returned_n=returned_n, outside=live._bypassed(hook_log), models=models)
    record["models"] = models
    path = live.write_record(live.project_root(Path.cwd()), record)
    print("%s: %s (%s)" % (args.check, "passed" if record["passed"] else "failed: " + record["reason"], path))
    return 0 if record["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
