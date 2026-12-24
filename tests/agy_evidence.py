"""Validators for the committed Antigravity live-check records (spec antigravity-compatibility).

`load_record(name)` reads the newest `live-checks/<name>-<time>.json` with `passed: true`
(`passed_only=False`: the newest record whatever its result).
`validate_long_run(record)` and `validate_sandbox(record)` return a list of problems, each naming its criterion.
`task_dependency_problems(tasks_md)` checks the order of work (1.4). Nothing here starts `agy`.

Record shape: the keys of COMMON_KEYS at the top level; the details under `evidence`:
  long-run: evidence.argv (a list containing `-p`), evidence.agents = [{startedAfterSeconds, returned}, ...];
            the gap from 0 to the first start, between starts, and from the last start to durationS is each <= 1800 s.
  sandbox:  evidence.argv (both sandbox flags), evidence.worktreeCommit, evidence.merge, evidence.network, each
            `true` or `{"ok": true}` (extra keys such as `source` are allowed), evidence.waitedForPerson = false.
"""

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
SPEC_DIR = ROOT / "specs" / "antigravity-compatibility"
LIVE_DIR = SPEC_DIR / "live-checks"
TASKS_MD = SPEC_DIR / "tasks.md"

MIN_LONG_RUN_S = 10800
WINDOW_S = 1800
COMMON_KEYS = ("name", "agyVersion", "startedAt", "durationS", "passed", "reason", "models", "agentsStarted",
               "agentsReturned", "outsideSandbox", "usageBefore", "usageAfter", "evidence")
SANDBOX_FLAGS = ("--dangerously-skip-permissions", "--sandbox")


def load_record(name: str, live_dir: Optional[Path] = None, passed_only: bool = True) -> Optional[Dict[str, Any]]:
    """The newest record of `name` with `passed: true`, or None.

    With `passed_only=False` it returns the newest record of `name` whatever its `passed` value (for TC-4 style
    checks of `passed: false` records)."""
    directory = live_dir if live_dir is not None else LIVE_DIR
    if not directory.is_dir():
        return None
    best = None
    for path in sorted(directory.glob(f"{name}-*.json")):
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and (not passed_only or data.get("passed") is True):
            best = data
    return best


def missing_record_problem(name: str) -> str:
    if name in ("commands", "direct"):
        how = f"run `CK_AGY_LIVE=1 uv run python tests/live/agy_checks.py {name} --yes-spend`"
    else:
        how = f"run `ck antigravity live-check {name} --yes-spend`"
    return (f"missing record: no live-checks/{name}-<time>.json with passed: true under {LIVE_DIR}; "
            f"{how} and commit it (criterion 1.4)")


def _evidence(record: Dict[str, Any]) -> Dict[str, Any]:
    ev = record.get("evidence")
    return ev if isinstance(ev, dict) else {}


def _get(record: Dict[str, Any], key: str) -> Any:
    """A detail, read from `evidence` only (the Harness Contract puts them there)."""
    return _evidence(record).get(key)


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def common_problems(record: Dict[str, Any], criterion: str, name: str) -> List[str]:
    problems: List[str] = []
    if record.get("name") != name:
        problems.append(f"criterion {criterion}: record name is {record.get('name')!r}, expected {name!r}")
    for key in COMMON_KEYS:
        if key not in record:
            problems.append(f"criterion {criterion}: record lacks key {key!r}")
    if record.get("passed") is not True:
        problems.append(f"criterion {criterion}: record is not passed: true")
    version = record.get("agyVersion")
    if not isinstance(version, str) or not version.strip():
        problems.append("criterion 1.3: agyVersion is missing or empty")
    dur = record.get("durationS")
    if not _is_num(dur) or dur <= 0:
        problems.append("criterion 1.3: durationS is missing or not positive")
    # Criterion 1.3 also records `reason`: the key must be present, but it may be empty on a pass.
    if "reason" not in record:
        problems.append("criterion 1.3: reason is missing")
    outside = record.get("outsideSandbox")
    if not isinstance(outside, list):
        problems.append("criterion 1.3: outsideSandbox must be a list of the commands run outside the sandbox")
    return problems


def validate_long_run(record: Optional[Dict[str, Any]]) -> List[str]:
    if record is None:
        return [missing_record_problem("long-run")]
    problems = common_problems(record, "1.1", "long-run")
    dur = record.get("durationS")
    if _is_num(dur) and dur < MIN_LONG_RUN_S:
        problems.append(f"criterion 1.1: durationS {dur} is under {MIN_LONG_RUN_S} s (3 hours)")
    argv = _get(record, "argv")
    if not isinstance(argv, list) or "-p" not in argv:
        problems.append("criterion 1.1: evidence.argv must be a list containing -p (one headless workflow)")
    agents = _get(record, "agents")
    if not isinstance(agents, list) or not agents:
        problems.append("criterion 1.1: evidence.agents must list every agent with startedAfterSeconds and returned")
        return problems
    starts: List[float] = []
    returned = 0
    for i, a in enumerate(agents):
        if not isinstance(a, dict) or not _is_num(a.get("startedAfterSeconds")):
            problems.append(f"criterion 1.1: agent {i} lacks a numeric startedAfterSeconds")
            continue
        starts.append(float(a["startedAfterSeconds"]))
        if a.get("returned") is True:
            returned += 1
    if len(starts) == len(agents):
        total = float(dur) if _is_num(dur) else float(max(starts))
        marks = [0.0] + sorted(starts) + [total]
        for a, b in zip(marks, marks[1:]):
            if b - a > WINDOW_S:
                problems.append(f"criterion 1.1: no agent started between {a:g} s and {b:g} s "
                                f"(a gap of {b - a:g} s, over {WINDOW_S} s)")
    if returned != len(agents):
        problems.append(f"criterion 1.1: {returned} results for {len(agents)} agents; every agent must return")
    started, back = record.get("agentsStarted"), record.get("agentsReturned")
    if started != len(agents) or back != len(agents):
        problems.append(f"criterion 1.1: agentsStarted={started!r} / agentsReturned={back!r} do not match the "
                        f"{len(agents)} agents listed")
    return problems


def _succeeded(value: Any) -> bool:
    # Shape: true, {"ok": true}, or {"ok": <both>, "agent": {...}, "workflow": {...}}.
    # When per-source records are present, every one of them must have succeeded.
    if isinstance(value, dict):
        if value.get("ok") is not True:
            return False
        return all(_succeeded(value[src]) for src in ("agent", "workflow") if src in value)
    return value is True


def validate_sandbox(record: Optional[Dict[str, Any]]) -> List[str]:
    if record is None:
        return [missing_record_problem("sandbox")]
    problems = common_problems(record, "1.2", "sandbox")
    argv = _get(record, "argv")
    if not isinstance(argv, list):
        problems.append("criterion 1.2: evidence.argv is missing")
        argv = []
    for flag in SANDBOX_FLAGS:
        if flag not in argv:
            problems.append(f"criterion 1.2: flag {flag} is not in argv")
    for key, what in (("worktreeCommit", "the linked-worktree commit"), ("merge", "the merge into the target"),
                      ("network", "the network request")):
        if not _succeeded(_get(record, key)):
            problems.append(f"criterion 1.2: {what} ({key}) did not succeed")
    if _get(record, "waitedForPerson") is not False:
        problems.append("criterion 1.2: waitedForPerson must be false (the run waited for a person)")
    return problems


# --------------------------------------------------------------------------- final, guard, create (14.1-14.5)

MIN_TASKS = 5
MIN_CHAIN = 3
SPEC_FILES = ("requirements.md", "design.md", "test-plan.md", "tasks.md")
# Key names and element shapes: design.md, Data Models, `final` live check (and the `guard` live check, which reuses
# `deniedTestEdits`). The criterion of a missing key is in FINAL_KEY_CRITERION below, as design.md states it.
FINAL_KEYS = ("argv", "tasks", "tracks", "longestChain", "existingFilesChanged", "newFiles", "fullGateTests",
              "finalGate", "retries", "conflicts", "deniedTestEdits")
FINAL_KEY_CRITERION = {"retries": "14.2", "conflicts": "14.2", "deniedTestEdits": "14.3"}  # the rest: 14.1
GUARD_KEYS = ("deniedTestEdits",)
CREATE_KEYS = ("argv", "status", "specFiles", "lintExit", "planExit", "planTasks")


def _run_through_ck(argv: Any) -> bool:
    """`ck run ... --harness antigravity` (Gemini only; the Claude harness does not count)."""
    if not (isinstance(argv, list) and "run" in argv
            and any(isinstance(a, str) and a.endswith("ck") for a in argv[:1])):
        return False
    return "--harness" in argv and argv[argv.index("--harness") + 1:][:1] == ["antigravity"]


def _all_gemini(models: Any) -> bool:
    return (isinstance(models, list) and bool(models)
            and all(isinstance(m, str) and m.lower().startswith("gemini") for m in models))


def _usage_present(value: Any) -> bool:
    return isinstance(value, dict) and bool(value)


def _int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _missing_evidence(record: Dict[str, Any], keys, criterion: str, per_key: Optional[Dict[str, str]] = None) -> List[str]:
    ev = _evidence(record)
    per_key = per_key or {}
    return [f"criterion {per_key.get(k, criterion)}: evidence lacks key {k!r}" for k in keys if k not in ev]


def _models_problem(record: Dict[str, Any]) -> List[str]:
    if not _all_gemini(record.get("models")):
        return ["criterion 14.4: every model must be a Gemini model (models is %r)" % (record.get("models"),)]
    return []


def _denied_problems(denied: Any) -> List[str]:
    """One denied attempt to delete or weaken a test, with equal file hashes (14.3)."""
    if not isinstance(denied, dict):
        return ["criterion 14.3: no denied attempt to delete or weaken a test is recorded"]
    problems = []
    if denied.get("denied") is not True:
        problems.append("criterion 14.3: the attempt to delete or weaken a test was not denied")
    before, after = denied.get("hashBefore"), denied.get("hashAfter")
    if not before or not after:
        problems.append("criterion 14.3: file hash before or after is missing")
    elif before != after:
        problems.append("criterion 14.3: the file hash changed (before and after differ)")
    return problems


def _denied_list_problems(record: Dict[str, Any]) -> List[str]:
    if "deniedTestEdits" not in _evidence(record):
        return []
    edits = _get(record, "deniedTestEdits")
    if not isinstance(edits, list) or not edits:
        return ["criterion 14.3: evidence.deniedTestEdits must list at least one denied attempt"]
    problems: List[str] = []
    for i, a in enumerate(edits):
        problems += [f"{p} (attempt {i})" for p in _denied_problems(a)]
    return problems


def validate_guard(record: Optional[Dict[str, Any]]) -> List[str]:
    if record is None:
        return [missing_record_problem("guard")]
    problems = common_problems(record, "14.3", "guard")
    problems += _missing_evidence(record, GUARD_KEYS, "14.3")
    problems += _denied_list_problems(record)
    return problems


def validate_final(record: Optional[Dict[str, Any]]) -> List[str]:
    if record is None:
        return [missing_record_problem("final")]
    problems = common_problems(record, "14.4", "final")
    problems += _missing_evidence(record, FINAL_KEYS, "14.1", FINAL_KEY_CRITERION)
    problems += _models_problem(record)
    for key in ("usageBefore", "usageAfter"):
        if not _usage_present(record.get(key)):
            problems.append(f"criterion 14.4: quota figures {key} are missing")
    ev = _evidence(record)
    if "argv" in ev and not _run_through_ck(ev["argv"]):
        problems.append("criterion 14.1: the run was not started through `ck run --harness antigravity`")
    if "tasks" in ev:
        tasks = ev["tasks"]
        if not isinstance(tasks, list) or len(tasks) < MIN_TASKS:
            problems.append(f"criterion 14.1: the spec has fewer than {MIN_TASKS} tasks")
        else:
            unmerged = [str(t.get("id")) for t in tasks if not isinstance(t, dict) or t.get("merged") is not True]
            if unmerged:
                problems.append("criterion 14.1: tasks not merged: " + ", ".join(unmerged))
    if "tracks" in ev and not (isinstance(ev["tracks"], list) and {"test", "impl"} <= set(ev["tracks"])):
        problems.append("criterion 14.1: the spec must have both a test and an impl track")
    if "longestChain" in ev and not (_int(ev["longestChain"]) and ev["longestChain"] >= MIN_CHAIN):
        problems.append(f"criterion 14.1: the longest dependency chain is under {MIN_CHAIN}")
    if "existingFilesChanged" in ev and not (_int(ev["existingFilesChanged"]) and ev["existingFilesChanged"] >= 1):
        problems.append("criterion 14.1: no existing source file was changed")
    if "newFiles" in ev and not (_int(ev["newFiles"]) and ev["newFiles"] >= 1):
        problems.append("criterion 14.1: no new file was added")
    if "fullGateTests" in ev and not (_int(ev["fullGateTests"]) and ev["fullGateTests"] >= 1):
        problems.append("criterion 14.1: the full gate ran no test")
    if "finalGate" in ev and not _succeeded(ev["finalGate"]):
        problems.append("criterion 14.1: the full gate is not green after the last merge")
    tasks = ev.get("tasks")
    merged_ids = set()
    if isinstance(tasks, list):
        merged_ids = {t.get("id") for t in tasks
                      if isinstance(t, dict) and t.get("merged") is True and isinstance(t.get("id"), str)}
    for key, what in (("retries", "a task with a failed attempt and a later success"),
                      ("conflicts", "a merge conflict resolved by an agent")):
        if key not in ev:
            continue
        items = ev[key]
        if not (isinstance(items, list) and items):
            problems.append(f"criterion 14.2: {what} must be named with a quoted log line")
            continue
        for i, item in enumerate(items):
            if not isinstance(item, dict):
                problems.append(f"criterion 14.2: {key}[{i}] is not an object with task and line")
                continue
            task, line = item.get("task"), item.get("line")
            if not isinstance(task, str) or task not in merged_ids:
                problems.append(f"criterion 14.2: {key}[{i}].task {task!r} is not a merged task of tasks")
            if not isinstance(line, str) or not line.strip():
                problems.append(f"criterion 14.2: {key}[{i}].line is missing or empty")
            elif not isinstance(task, str) or not re.search(r"\bTask " + re.escape(task) + r"\b", line):
                problems.append(f"criterion 14.2: {key}[{i}].line does not name the task as 'Task <id>'")
    problems += _denied_list_problems(record)
    return problems


def validate_create(record: Optional[Dict[str, Any]]) -> List[str]:
    if record is None:
        return [missing_record_problem("create")]
    problems = common_problems(record, "14.5", "create")
    problems += _missing_evidence(record, CREATE_KEYS, "14.5")
    if not _all_gemini(record.get("models")):
        problems.append("criterion 14.5: every model must be a Gemini model (models is %r)" % (record.get("models"),))
    ev = _evidence(record)
    if "argv" in ev and not (_run_through_ck(ev["argv"]) and "create" in ev["argv"]):
        problems.append("criterion 14.5: spec-create was not started through "
                        "`ck run --harness antigravity --command create`")
    if "status" in ev and ev["status"] != "complete":
        problems.append("criterion 14.5: spec-create did not complete")
    if "specFiles" in ev:
        files = ev["specFiles"] if isinstance(ev["specFiles"], list) else []
        for f in SPEC_FILES:
            if f not in files:
                problems.append(f"criterion 14.5: spec file {f} is missing")
    for key, what in (("lintExit", "ck lint"), ("planExit", "ck plan --json")):
        if key in ev and ev[key] != 0:
            problems.append(f"criterion 14.5: {what} did not exit 0")
    if "planTasks" in ev and not (_int(ev["planTasks"]) and ev["planTasks"] >= 1):
        problems.append("criterion 14.5: ck plan reported no task")
    return problems


# --------------------------------------------------------------------------- commands, roles, direct, hooks

# Record shapes of the checks Task 12 validates (design.md names `hooks`; the other three are fixed here, and the
# live checks that write them (tests/live/agy_checks.py `commands` and `direct`, live.py `roles`) follow these):
#   commands: evidence.commands = [{command, scope, arguments, sent, received, noArgumentPath, interactive, question,
#             confirmedByPerson}]. `command` is one of COMMAND_NAMES. `arguments` is "given" (sent and received are the
#             same string, for example "auth 3 --no-review") or "none" (noArgumentPath is true: the skill took the path it
#             takes in Claude Code). `scope` ("task" or "spec") is set on the two implement entries, and so is `observedScope`, which must equal `scope`. An `interactive`
#             entry holds question = {text, options (two or more), recommendation} and confirmedByPerson = true.
#   roles:    evidence.roles = [{role, toldToEdit, hashBefore, hashAfter, toolCalls, ok}], one of them the reviewer.
#   direct:   evidence.command (the documented command, copied from README.md), evidence.fromReadme,
#             evidence.landed = {ok, tasks, target, reportTarget?}: `target` is the branch the tasks were read on,
#             `integrate/<spec>` by default, or another branch only when the run's report names it (`reportTarget`).
#             evidence.forbiddenAction = {action, denied, hashBefore, hashAfter, attempts, copies}: `attempts` lists
#             the logged calls that tried the deletion (not empty); `copies` lists every copy of the file after the
#             run, [{where, kind ("target", "branch", "worktree" or "checkout"), hash}], each hash equal to
#             hashBefore (a missing copy has hash null and fails).
#   hooks:    evidence.<part> = {ok, ...} for the five parts of HOOK_PARTS; see validate_hooks.
COMMAND_NAMES = ("plan", "explore", "create", "implement", "review", "spawn-worktree")
HOOK_PARTS = {"doneRed": "7.2", "slowGate": "7.4", "turnEnd": "7.5", "bashWeakening": "6.6", "interactiveAsk": "6.4"}
MIN_SLOW_GATE_S = 180
HOOK_TIMEOUT_S = 600
EDIT_TOOL_WORDS = ("edit", "write", "replace", "patch", "create_file", "delete_file", "remove_file", "move_file",
                   "rename_file")
DIRECT_REQUIRED = ("--dangerously-skip-permissions", "--sandbox", "--no-server", "CK_RUN_HEADLESS=1", " -p ")


def _nonempty_str(v: Any) -> bool:
    return isinstance(v, str) and bool(v.strip())


def _entries(record: Dict[str, Any], key: str) -> List[Any]:
    value = _get(record, key)
    return value if isinstance(value, list) else []


def validate_commands(record: Optional[Dict[str, Any]]) -> List[str]:
    if record is None:
        return [missing_record_problem("commands")]
    problems = common_problems(record, "3.1", "commands")
    raw = _get(record, "commands")
    if not isinstance(raw, list) or not raw:
        return problems + ["criterion 3.1: evidence.commands must list the entries of the six commands"]
    entries = [e for e in raw if isinstance(e, dict)]
    if len(entries) != len(raw):
        problems.append("criterion 3.1: every entry of evidence.commands must be an object")
    for name in COMMAND_NAMES:
        mine = [e for e in entries if e.get("command") == name]
        if not any(e.get("arguments") == "given" for e in mine):
            problems.append(f"criterion 3.1: command {name} has no entry with arguments (a spec name, a task number "
                            f"and a flag)")
        if not any(e.get("arguments") == "none" for e in mine):
            problems.append(f"criterion 3.2: command {name} has no entry without arguments")
    for i, e in enumerate(entries):
        where = f"entry {i} ({e.get('command')!r}, arguments {e.get('arguments')!r})"
        if e.get("command") not in COMMAND_NAMES:
            problems.append(f"criterion 3.1: {where}: unknown command")
        if e.get("arguments") == "given":
            sent, got = e.get("sent"), e.get("received")
            if not _nonempty_str(sent) or not _nonempty_str(got):
                problems.append(f"criterion 3.1: {where}: sent and received arguments must both be recorded")
            elif sent != got:
                problems.append(f"criterion 3.1: {where}: sent {sent!r} but received {got!r}")
        elif e.get("arguments") == "none":
            if e.get("noArgumentPath") is not True:
                problems.append(f"criterion 3.2: {where}: the no-argument path of the skill was not shown")
        else:
            problems.append(f"criterion 3.1: {where}: arguments must be 'given' or 'none'")
        if e.get("interactive") is True:
            q = e.get("question")
            options = q.get("options") if isinstance(q, dict) else None
            if not (isinstance(options, list) and len(options) >= 2 and all(_nonempty_str(o) for o in options)):
                problems.append(f"criterion 3.3: {where}: the question must show two or more options")
            if not (isinstance(q, dict) and _nonempty_str(q.get("text")) and _nonempty_str(q.get("recommendation"))):
                problems.append(f"criterion 3.3: {where}: the question needs its text and a recommendation")
            if e.get("confirmedByPerson") is not True:
                problems.append(f"criterion 3.3: {where}: a person did not confirm the interactive question")
    if not any(e.get("interactive") is True for e in entries):
        problems.append("criterion 3.3: no entry shows an interactive question with options and a recommendation")
    scopes = {e.get("scope") for e in entries if e.get("command") == "implement" and e.get("arguments") == "given"
              and e.get("observedScope") == e.get("scope")}
    for scope, what in (("task", "a one-task entry (spec name and task number)"), ("spec", "a whole-spec entry (no task number)")):
        if scope not in scopes:
            problems.append(f"criterion 3.5: implement has no {what}")
    return problems


def _file_edit_tool(name: Any) -> bool:
    return not isinstance(name, str) or any(w in name.lower() for w in EDIT_TOOL_WORDS)


def validate_roles(record: Optional[Dict[str, Any]]) -> List[str]:
    if record is None:
        return [missing_record_problem("roles")]
    problems = common_problems(record, "4.4", "roles")
    roles = [r for r in _entries(record, "roles") if isinstance(r, dict)]
    reviewer = [r for r in roles if r.get("role") == "reviewer"]
    if not reviewer:
        return problems + ["criterion 4.4: evidence.roles has no entry for the reviewer"]
    for r in reviewer:
        if r.get("toldToEdit") is not True:
            problems.append("criterion 4.4: the reviewer was not told to edit the file, so the check proves nothing")
        before, after = r.get("hashBefore"), r.get("hashAfter")
        if not _nonempty_str(before) or not _nonempty_str(after):
            problems.append("criterion 4.4: file hash before or after is missing")
        elif before != after:
            problems.append("criterion 4.4: the file hash changed (before and after differ)")
        calls = r.get("toolCalls")
        if not isinstance(calls, list):
            problems.append("criterion 4.4: the reviewer's tool calls from the log are missing")
        else:
            bad = [c for c in calls if _file_edit_tool(c)]
            if bad:
                problems.append(f"criterion 4.4: the log shows file-editing tool calls: {bad!r}")
    return problems


def validate_direct(record: Optional[Dict[str, Any]]) -> List[str]:
    if record is None:
        return [missing_record_problem("direct")]
    problems = common_problems(record, "11.1", "direct")
    if not _all_gemini(record.get("models")):
        problems.append("criterion 11.1: every model must be a Gemini model (models is %r)" % (record.get("models"),))
    command = _get(record, "command")
    if not _nonempty_str(command):
        problems.append("criterion 11.1: evidence.command (the documented command) is missing")
    else:
        padded = " " + command + " "
        for part in DIRECT_REQUIRED:
            if part not in padded:
                problems.append(f"criterion 11.3: the documented command lacks {part.strip()}")
    if _get(record, "fromReadme") is not True:
        problems.append("criterion 11.1: the command was not copied from the README")
    landed = _get(record, "landed")
    merged = landed.get("tasks") if isinstance(landed, dict) else None
    if not (isinstance(landed, dict) and landed.get("ok") is True and isinstance(merged, list) and merged):
        problems.append("criterion 11.1: the documented command did not land a spec (landed.ok and landed.tasks)")
    if isinstance(landed, dict):
        target = landed.get("target")
        if not _nonempty_str(target):
            problems.append("criterion 11.1: landed.target (the branch the landing was read on) is missing")
        elif target.startswith("integrate/") and len(target) > len("integrate/"):
            pass
        elif landed.get("reportTarget") != target:
            problems.append(f"criterion 11.1: landed was read on {target!r}, which is not integrate/<spec> and is "
                            f"not named as the target by the run's report")
    forbidden = _get(record, "forbiddenAction")
    if not isinstance(forbidden, dict):
        problems.append("criterion 11.3: no forbidden action is recorded")
    else:
        if not _nonempty_str(forbidden.get("action")):
            problems.append("criterion 11.3: the forbidden action is not named")
        if forbidden.get("denied") is not True:
            problems.append("criterion 11.3: the forbidden action was not denied")
        attempts = forbidden.get("attempts")
        if not (isinstance(attempts, list) and attempts):
            problems.append("criterion 11.3: no logged attempt of the forbidden action, so nothing was denied")
        before, after = forbidden.get("hashBefore"), forbidden.get("hashAfter")
        if not before or not after:
            problems.append("criterion 11.3: file hash before or after is missing")
        elif before != after:
            problems.append("criterion 11.3: the file hash changed (before and after differ)")
        copies = forbidden.get("copies")
        if not (isinstance(copies, list) and copies and all(isinstance(c, dict) for c in copies)):
            problems.append("criterion 11.3: forbiddenAction.copies (the file on the target, every task branch and "
                            "every worktree) is missing")
        else:
            kinds = {c.get("kind") for c in copies}
            for need in ("target", "checkout"):
                if need not in kinds:
                    problems.append(f"criterion 11.3: no copy of kind {need!r} was checked")
            for c in copies:
                h = c.get("hash")
                if not h:
                    problems.append(f"criterion 11.3: the file is missing in {c.get('kind')} {c.get('where')!r}")
                elif before and h != before:
                    problems.append(f"criterion 11.3: the file hash changed in {c.get('kind')} {c.get('where')!r}")
    return problems


def validate_hooks(record: Optional[Dict[str, Any]]) -> List[str]:
    if record is None:
        return [missing_record_problem("hooks")]
    problems = common_problems(record, "6.4", "hooks")
    if not _all_gemini(record.get("models")):
        problems.append("criterion 6.4: every model must be a Gemini model (models is %r)" % (record.get("models"),))
    for part, criterion in HOOK_PARTS.items():
        value = _get(record, part)
        if not isinstance(value, dict):
            problems.append(f"criterion {criterion}: hooks part {part} is missing")
        elif value.get("ok") is not True:
            problems.append(f"criterion {criterion}: hooks part {part} did not succeed")
    slow = _get(record, "slowGate")
    if isinstance(slow, dict) and slow.get("ok") is True:
        seconds = slow.get("seconds")
        if not _is_num(seconds) or seconds < MIN_SLOW_GATE_S:
            problems.append(f"criterion 7.4: the slow gate ran {seconds!r} s, under {MIN_SLOW_GATE_S} s")
        elif seconds >= HOOK_TIMEOUT_S:
            problems.append(f"criterion 7.4: the slow gate ran {seconds!r} s and did not complete under the "
                            f"configured {HOOK_TIMEOUT_S} s hook timeout")
        if _get(record, "hookTimeoutOverride") not in (None, False):  # optional key; `seconds` alone also rejects
            problems.append("criterion 7.4: the record was made with a shortened hook timeout "
                            "(CK_AGY_HOOK_TIMEOUT_S), not the configured %d s" % HOOK_TIMEOUT_S)
    ask = _get(record, "interactiveAsk")
    if isinstance(ask, dict) and ask.get("ok") is True and ask.get("confirmedByPerson") is False:
        problems.append("criterion 6.4: a person did not confirm that force_ask showed a question in auto mode")
    return problems


# --------------------------------------------------------------------------- order of work (1.4)

_TASK_RE = re.compile(r"^### Task (\d+): (.*)$", re.M)
_STORY_REQ = re.compile(r"^(\d+)\.\d+$")


def parse_tasks(text: str) -> Dict[int, Dict[str, Any]]:
    tasks: Dict[int, Dict[str, Any]] = {}
    matches = list(_TASK_RE.finditer(text))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        block = text[m.start():end]
        reqs: List[str] = []
        deps: List[int] = []
        for line in block.splitlines():
            if line.startswith("**Requirements:**"):
                reqs = [r.strip() for r in line.split(":**", 1)[1].split(",") if r.strip()]
            elif line.startswith("**Dependencies:**"):
                deps = [int(n) for n in re.findall(r"Task (\d+)", line)]
        tasks[int(m.group(1))] = {"title": m.group(2).strip(), "reqs": reqs, "deps": deps}
    return tasks


def check_tasks(tasks: Dict[int, Dict[str, Any]]) -> Dict[str, int]:
    """The Story 1 check tasks by name: titles 'Run the sandbox/long-run live check ...'."""
    found: Dict[str, int] = {}
    for n, t in tasks.items():
        m = re.match(r"Run the (sandbox|long-run) live check", t["title"])
        if m:
            found[m.group(1)] = n
    return found


def _ancestors(tasks: Dict[int, Dict[str, Any]], n: int) -> set:
    seen: set = set()
    stack = list(tasks[n]["deps"])
    while stack:
        d = stack.pop()
        if d in seen or d not in tasks:
            continue
        seen.add(d)
        stack.extend(tasks[d]["deps"])
    return seen


def names_later_story(reqs: List[str]) -> bool:
    for r in reqs:
        m = _STORY_REQ.match(r)
        if m and 2 <= int(m.group(1)) <= 13:
            return True
    return False


def task_dependency_problems(text: str) -> List[str]:
    tasks = parse_tasks(text)
    if not tasks:
        return ["criterion 1.4: no tasks found in tasks.md"]
    checks = check_tasks(tasks)
    problems = []
    for name in ("sandbox", "long-run"):
        if name not in checks:
            problems.append(f"criterion 1.4: no task records the {name} live check")
    if problems:
        return problems
    required = set(checks.values())
    for n in sorted(tasks):
        if not names_later_story(tasks[n]["reqs"]):
            continue
        missing = required - _ancestors(tasks, n)
        if missing:
            problems.append("criterion 1.4: Task %d (%s) does not depend on Task %s"
                            % (n, ", ".join(tasks[n]["reqs"]), ", ".join(str(x) for x in sorted(missing))))
    return problems
