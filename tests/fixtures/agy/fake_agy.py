#!/usr/bin/env python3
"""Stand-in for the Antigravity CLI (`agy`), for tests. Standard library only; no network of its own.

It proves nothing about the real `agy` (TC-3 compares the two validators). Everything it serves is documented here.

State, all under the throwaway HOME the test built (`tests/agy_helpers.py` sets these variables):
- `FAKE_AGY_STATE`    directory with `scenario.json` and `records.jsonl` (default `$HOME/.fake-agy`)
- `FAKE_AGY_PLUGINS`  where installed plugins live (default `$HOME/.gemini/config/plugins`)

Every invocation appends one line to `records.jsonl`: `{"kind": "invoke", "argv", "cwd", "env"}` (env: HOME and CK_*).
Each agent() call of a hosted workflow appends `{"kind": "agent_call", "n", "role", "type_name", "model", "workspace", "prompt"}`.

Commands: `--version`, `models`, `usage [--json]`, `agents [--json]`, `plugin install DIR | uninstall NAME | list [--json]
| validate DIR|NAME [--json]`, and `-p PROMPT` (`--output-format json|stream-json` prints the envelope {status: SUCCESS|ERROR|QUOTA, response, error, structured_output, usage}; any other flags are recorded and ignored).

Scenario keys (all optional): `models` (list of [slug, display]), `models_fail`, `usage` (object), `usage_fail`,
`install_fail`, `install_exit`, `drop_skill`, `drop_agent`, `validate_errors` (list of [item, reason] added to every
validate), `reply`, `status` ("ok"|"error"|"quota"), `exit_code`, `stderr`, `side_effects`
(list of {"write": path, "text": s} | {"append": path, "text": s} | {"run": [argv], "cwd": dir}), and for a
`/run-workflow` prompt: `lose_agent` (agent number or list of numbers that never return), `refuse_commit`,
`refuse_merge`, `refuse_network`, `agent_delay_s`.

Fake agent() of a hosted workflow. It reads its prompt like this (the contract the probes and tests rely on):
Where it works: `workspace`, else the directory named by "In the directory <path>" in the prompt (how the probes
name it: real agy refuses a path as workspace).
- with a `workspace` and the word "commit" in the prompt: writes `agent-<n>.txt` there, commits it, returns `commit`
- with a `workspace` and `ck worktree land <branch>` in the prompt: runs that command there (refuse_merge applies), returns `merge`
- with a `workspace` and "merge <branch>" in the prompt: runs `git merge --no-edit <branch>` there, returns `merge`
- with a URL in the prompt: requests it, returns `network` (`{"ok", "status" | "error"}`)
The result is `{"ok", "text", ...}`. A lost agent returns None.
"""
import ast
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

VERSION = "1.6.1"
KNOWN_TOOLS = ("read_file", "edit_file", "write_file", "run_command", "manage_task", "search_web")
VALID_TIERS = ("inherit", "flash", "pro")
SKILL_MAX_BYTES = 46080
NAME_MAX = 64
DESCRIPTION_MAX = 1024

HOME = Path(os.environ.get("HOME", "."))
STATE = Path(os.environ.get("FAKE_AGY_STATE") or HOME / ".fake-agy")
PLUGINS = Path(os.environ.get("FAKE_AGY_PLUGINS") or HOME / ".gemini" / "config" / "plugins")


def default_model_rows():
    rows = []
    for family, efforts in (("Hydrogen", ("low", "medium", "high", "xhigh")), ("Carbon", ("low", "medium", "high")),
                            ("Neon", ("low", "medium", "high", "xhigh"))):
        for effort in efforts:
            label = {"xhigh": "XHigh"}.get(effort, effort.capitalize())
            rows.append(["gemini-4-%s-%s" % (family.lower(), effort), "Gemini %s (%s)" % (family, label)])
    for effort in ("low", "medium", "high", "xhigh"):     # agy's real slug for Helium has no "4-"
        rows.append(["gemini-helium-%s" % effort, "Gemini Helium (%s)" % {"xhigh": "XHigh"}.get(effort, effort.capitalize())])
    rows.append(["claude-sonnet-4-5-thinking", "Claude Sonnet 4.5 (Thinking)"])
    rows.append(["claude-opus-4-5-thinking", "Claude Opus 4.5 (Thinking)"])
    rows.append(["gpt-oss-120b-medium", "GPT-OSS 120B (Medium)"])
    return rows


def default_usage():
    return {"windows": [
        {"name": "Gemini weekly", "gemini": True, "remainingFraction": 0.83, "resetsAt": "2026-12-27T00:00:00Z"},
        {"name": "Claude and GPT weekly", "gemini": False, "remainingFraction": 0.5, "resetsAt": "2026-12-27T00:00:00Z"},
    ]}


def scenario():
    path = STATE / "scenario.json"
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def record(entry):
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / "records.jsonl", "a") as fh:
        fh.write(json.dumps(entry) + "\n")


# --------------------------------------------------------------------------- validation (Q1 rules of EXPLORE.md)


def parse_frontmatter(text):
    """A small YAML subset. Returns (meta or None, problems); a problem is a reason such as 'argument-hint is not valid YAML'."""
    if not text.startswith("---"):
        return None, ["frontmatter missing"]
    lines = text.split("\n")
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return None, ["frontmatter is not closed"]
    meta, problems, key = {}, [], None
    for ln in lines[1:end]:
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        item = re.match(r"^\s*-\s+(.*)$", ln)
        if item and key is not None:
            if meta[key] is None:
                meta[key] = []
            if isinstance(meta[key], list):
                meta[key].append(item.group(1).strip().strip("'\""))
            else:
                problems.append("%s is not valid YAML" % key)
            continue
        if ln[:1].isspace() and key is not None and isinstance(meta.get(key), str):
            meta[key] += " " + ln.strip()
            continue
        mk = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", ln)
        if not mk:
            problems.append("line is not valid YAML: %s" % ln.strip()[:40])
            continue
        key, val = mk.group(1), mk.group(2).strip()
        if val == "":
            meta[key] = None
        elif val[0] in "\"'":
            if len(val) >= 2 and val[-1] == val[0]:
                meta[key] = val[1:-1]
            else:
                meta[key] = val
                problems.append("%s is not valid YAML" % key)
        elif val[0] == "[":
            if re.fullmatch(r"\[[^\[\]]*\]", val):
                meta[key] = [x.strip().strip("'\"") for x in val[1:-1].split(",") if x.strip()]
            else:
                meta[key] = val
                problems.append("%s is not valid YAML" % key)
        else:
            meta[key] = val
    return meta, problems


def validate_plugin(root):
    """Returns (errors, warnings), each a list of (item, reason)."""
    errors, warnings = [], []
    root = Path(root)
    manifest = root / "plugin.json"
    if not manifest.is_file():
        errors.append(("plugin.json", "missing"))
    else:
        try:
            data = json.loads(manifest.read_text())
            if not isinstance(data, dict) or not data.get("name"):
                errors.append(("plugin.json", "name is required"))
        except ValueError:
            errors.append(("plugin.json", "not valid JSON"))
    skills = root / "skills"
    for d in sorted(p for p in skills.iterdir() if p.is_dir()) if skills.is_dir() else []:
        item = "skills/" + d.name
        md = d / "SKILL.md"
        if not md.is_file():
            errors.append((item, "SKILL.md missing"))
            continue
        raw = md.read_bytes()
        if len(raw) > SKILL_MAX_BYTES:
            warnings.append((item, "SKILL.md over %d bytes" % SKILL_MAX_BYTES))   # the real validator warns
        meta, problems = parse_frontmatter(raw.decode("utf-8", "replace"))
        errors.extend((item, p) for p in problems)
        if meta is None:
            continue
        name = meta.get("name")
        if not name:
            warnings.append((item, "no name in the frontmatter"))   # the real validator warns
        elif len(str(name)) > NAME_MAX:
            errors.append((item, "name over %d characters" % NAME_MAX))
        desc = meta.get("description")
        if not desc:
            errors.append((item, "description is required"))
        elif len(str(desc)) > DESCRIPTION_MAX:
            errors.append((item, "description over %d characters" % DESCRIPTION_MAX))
    agents = root / "agents"
    for f in sorted(agents.glob("*.md")) if agents.is_dir() else []:
        item = "agents/" + f.stem
        meta, problems = parse_frontmatter(f.read_text(errors="replace"))
        errors.extend((item, p) for p in problems)
        if meta is None:
            continue
        if not meta.get("name"):
            errors.append((item, "name is required"))
        if not meta.get("description"):
            warnings.append((item, "description is missing"))
        tools = meta.get("tools")
        if "tools" in meta and not isinstance(tools, list):
            errors.append((item, "tools must be a YAML list"))
        else:
            for tool in tools or []:
                if tool not in KNOWN_TOOLS:
                    warnings.append((item, "unknown tool %s" % tool))   # the real validator does not fail on it
        if meta.get("model") is not None and meta["model"] not in VALID_TIERS:
            errors.append((item, "model %s is not a valid model tier" % meta["model"]))
    hooks = root / "hooks.json"
    if hooks.is_file():
        try:
            data = json.loads(hooks.read_text())
        except ValueError:
            errors.append(("hooks.json", "not valid JSON"))
        else:
            # Antigravity form: named groups at the top level, each an object of events.
            if not isinstance(data, dict) or not all(isinstance(g, dict) for g in data.values()):
                errors.append(("hooks.json", "hooks must be an object of events"))
            else:
                for groups in data.values():
                    for event, entries in groups.items():
                        for entry in entries if isinstance(entries, list) else []:
                            for h in entry.get("hooks", []) if isinstance(entry, dict) else []:
                                if not (isinstance(h, dict) and h.get("command")):
                                    errors.append(("hooks/" + event, "hook has no command"))
    return errors, warnings


def plugin_summary(path):
    path = Path(path)
    skills = sorted(d.name for d in (path / "skills").iterdir() if (d / "SKILL.md").is_file()) if (path / "skills").is_dir() else []
    agents = []
    for f in sorted((path / "agents").glob("*.md")) if (path / "agents").is_dir() else []:
        meta, _ = parse_frontmatter(f.read_text(errors="replace"))
        agents.append(str((meta or {}).get("name") or f.stem))
    hooks = 0
    try:
        data = json.loads((path / "hooks.json").read_text())
        hooks = sum(len(e.get("hooks", [])) for groups in data.values() for entries in groups.values() for e in entries)
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    name = path.name
    try:
        name = json.loads((path / "plugin.json").read_text()).get("name") or name
    except (OSError, ValueError, AttributeError):
        pass
    return {"name": name, "path": str(path), "skills": skills, "agents": agents, "hooks": hooks}


# --------------------------------------------------------------------------- commands


def cmd_plugin(argv, sc):
    sub = argv[0] if argv else ""
    rest = [a for a in argv[1:] if a != "--json"]
    as_json = "--json" in argv
    if sub == "install":
        if sc.get("install_fail"):
            print("plugin install failed (scenario)", file=sys.stderr)
            return 1
        src = Path(rest[0]) if rest else None
        if src is None or not (src / "plugin.json").is_file():
            print("plugin.json not found in %s" % src, file=sys.stderr)
            return 1
        name = plugin_summary(src)["name"]
        dest = PLUGINS / name
        if dest.exists():
            shutil.rmtree(dest)
        PLUGINS.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dest)
        for key, sub_dir, leaf in (("drop_skill", "skills", True), ("drop_agent", "agents", False)):
            if sc.get(key):
                entries = sorted((dest / sub_dir).iterdir()) if (dest / sub_dir).is_dir() else []
                if entries:
                    shutil.rmtree(entries[0]) if entries[0].is_dir() else entries[0].unlink()
        s = plugin_summary(dest)
        print("installed %s: %d skills, %d agents, %d hooks" % (name, len(s["skills"]), len(s["agents"]), s["hooks"]))
        return int(sc.get("install_exit", 0))
    if sub == "uninstall":
        target = PLUGINS / (rest[0] if rest else "")
        if not rest or not target.is_dir():
            print("plugin not installed: %s" % (rest[0] if rest else ""), file=sys.stderr)
            return 1
        shutil.rmtree(target)
        print("uninstalled %s" % rest[0])
        return 0
    if sub == "list":
        items = [plugin_summary(p) for p in sorted(PLUGINS.iterdir()) if p.is_dir()] if PLUGINS.is_dir() else []
        if as_json:
            print(json.dumps(items))
        else:
            for s in items:
                print("%s\tskills: %s\tagents: %s\thooks: %d" % (s["name"], ", ".join(s["skills"]), ", ".join(s["agents"]), s["hooks"]))
        return 0
    if sub == "validate":
        arg = rest[0] if rest else ""
        path = Path(arg) if Path(arg).is_dir() else PLUGINS / arg
        if not path.is_dir():
            print("no such plugin: %s" % arg, file=sys.stderr)
            return 2
        errors, warnings = validate_plugin(path)
        errors += [tuple(e) for e in sc.get("validate_errors", [])]
        if as_json:
            # agy 1.6.1's shape: a findings list; items become the files they name
            def as_file(item):
                if item.startswith("skills/") and item.count("/") == 1:
                    return item + "/SKILL.md"
                return item + ".md" if item.startswith("agents/") else item
            print(json.dumps({"dir": str(path), "name": path.name,
                              "findings": [{"severity": "error", "file": as_file(i), "message": r} for i, r in errors]
                              + [{"severity": "warning", "file": as_file(i), "message": r} for i, r in warnings]}))
        else:
            for i, r in errors:
                print("error: %s: %s" % (i, r))
            for i, r in warnings:
                print("warning: %s: %s" % (i, r))
            print("%d errors, %d warnings" % (len(errors), len(warnings)))
        return 1 if errors else 0
    print("unknown plugin command: %s" % sub, file=sys.stderr)
    return 2


def cmd_agents(argv):
    items = []
    for p in sorted(PLUGINS.iterdir()) if PLUGINS.is_dir() else []:
        s = plugin_summary(p)
        items += [{"name": a, "plugin": s["name"]} for a in s["agents"]]
    if "--json" in argv:
        print(json.dumps(items))
    else:
        for it in items:
            print("%s\t%s" % (it["name"], it["plugin"]))
    return 0


# --------------------------------------------------------------------------- hosted workflows


class _Done:
    """Awaitable that finishes at once, so a script may call phase() and log() with or without `await`."""

    def __await__(self):
        return iter(())


def _git(cwd, *args):
    env = dict(os.environ)
    for k, v in (("GIT_AUTHOR_NAME", "Stand-in"), ("GIT_AUTHOR_EMAIL", "agy@example.com"),
                 ("GIT_COMMITTER_NAME", "Stand-in"), ("GIT_COMMITTER_EMAIL", "agy@example.com")):
        env.setdefault(k, v)
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, env=env)


class Runtime:
    def __init__(self, sc):
        self.sc = sc
        self.n = 0

    async def agent(self, prompt, schema=None, role=None, type_name=None, workspace=None, model=None, **_):
        self.n += 1
        n = self.n
        record({"kind": "agent_call", "n": n, "role": role, "type_name": type_name, "model": model,
                "workspace": workspace, "prompt": prompt})
        await asyncio.sleep(float(self.sc.get("agent_delay_s", 0)))
        lost = self.sc.get("lose_agent")
        if n == lost or (isinstance(lost, list) and n in lost):
            return None
        result = {"ok": True, "text": "agent %d done" % n}
        named = re.search(r"\bin the directory (\S+?)[.,;:]?(?:\s|$)", prompt, re.I)
        workspace = workspace or (named.group(1) if named else None)
        if workspace and re.search(r"\bcommit\b", prompt, re.I):
            if self.sc.get("refuse_commit"):
                return {"ok": False, "text": "commit refused", "error": "commit refused: the repository is read-only"}
            (Path(workspace) / ("agent-%d.txt" % n)).write_text("agent %d\n" % n)
            _git(workspace, "add", "-A")
            done = _git(workspace, "commit", "-q", "-m", "agent %d" % n)
            if done.returncode != 0:
                return {"ok": False, "text": "commit failed", "error": done.stderr.strip() or done.stdout.strip()}
            result["commit"] = _git(workspace, "rev-parse", "HEAD").stdout.strip()
        land = re.search(r"\bck\s+worktree\s+land\s+(?:--\S+\s+)*([\w./-]+)", prompt)
        if workspace and land:
            if self.sc.get("refuse_merge"):
                return {"ok": False, "text": "merge refused", "error": "merge refused"}
            done = subprocess.run(["ck", "worktree", "land", land.group(1)], cwd=workspace, capture_output=True, text=True)
            if done.returncode != 0:
                return {"ok": False, "text": "merge failed", "error": done.stderr.strip() or done.stdout.strip()}
            result["merge"] = _git(workspace, "rev-parse", "HEAD").stdout.strip()
        merge = None if land else re.search(r"\bmerge\s+(?:branch\s+)?([\w./-]+)", prompt, re.I)
        if workspace and merge:
            if self.sc.get("refuse_merge"):
                return {"ok": False, "text": "merge refused", "error": "merge refused"}
            done = _git(workspace, "merge", "--no-edit", merge.group(1))
            if done.returncode != 0:
                return {"ok": False, "text": "merge failed", "error": done.stderr.strip() or done.stdout.strip()}
            result["merge"] = _git(workspace, "rev-parse", "HEAD").stdout.strip()
        url = re.search(r"https?://[^\s\"')]+", prompt)
        if url:
            if self.sc.get("refuse_network"):
                result["ok"] = False
                result["network"] = {"ok": False, "error": "network refused"}
            else:
                try:
                    with urllib.request.urlopen(url.group(0), timeout=10) as resp:
                        result["network"] = {"ok": 200 <= resp.status < 300, "status": resp.status}
                except Exception as exc:  # the result reports it; the workflow decides
                    result["ok"] = False
                    result["network"] = {"ok": False, "error": str(exc)}
        return result

    def phase(self, name, *a, **k):
        record({"kind": "phase", "name": str(name)})
        return _Done()

    def log(self, *parts, **k):
        print(" ".join(str(p) for p in parts), flush=True)
        return _Done()

    async def parallel(self, *aws):
        flat = list(aws[0]) if len(aws) == 1 and isinstance(aws[0], (list, tuple)) else list(aws)
        return await asyncio.gather(*flat)


def run_workflow(prompt, sc):
    m = re.search(r"saved script (\S+) exactly as it is, passing the arguments (.*?)\.\s*Wait for it to finish", prompt, re.S)
    if not m:
        print("run-workflow prompt not understood", file=sys.stderr)
        return 2
    script, args = m.group(1), json.loads(m.group(2))
    rt = Runtime(sc)
    ns = {"__name__": "__main__", "args": args, "agent": rt.agent, "phase": rt.phase, "log": rt.log, "parallel": rt.parallel}
    code = compile(Path(script).read_text(), script, "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
    result = eval(code, ns)
    if asyncio.iscoroutine(result):
        asyncio.run(result)
    return 0


def run_side_effects(sc):
    for fx in sc.get("side_effects", []):
        if "write" in fx:
            Path(fx["write"]).parent.mkdir(parents=True, exist_ok=True)
            Path(fx["write"]).write_text(fx.get("text", ""))
        elif "append" in fx:
            with open(fx["append"], "a") as fh:
                fh.write(fx.get("text", ""))
        elif "run" in fx:
            subprocess.run(fx["run"], cwd=fx.get("cwd"), check=False)


# --------------------------------------------------------------------------- slash commands (installed plugin, launch blocks)

LAUNCH_RE = re.compile(r"<!-- ck-launch: ([a-z-]+) -->\n```sh\n(.*?)\n```", re.S)
PLACEHOLDER_RE = re.compile(r'"<([A-Za-z][A-Za-z0-9]*)>"')


class CommandError(Exception):
    pass


def _find_skill(name):
    for plugin in sorted(PLUGINS.iterdir()) if PLUGINS.is_dir() else []:
        for md in sorted((plugin / "skills").glob("*/SKILL.md")):
            meta, _ = parse_frontmatter(md.read_text(errors="replace"))
            if name in (md.parent.name, (meta or {}).get("name")):
                return md
    return None


def _pick_block(blocks, command, has_task):
    names = [n for n, _ in blocks]
    if not names:
        raise CommandError("the installed skill of /%s has no launch block" % command)
    short = command.split("-", 1)[1] if command.startswith("spec-") else command
    if short == "implement":
        want = "single-task" if has_task else "whole-spec"
    elif short in names:
        want = short
    elif len(names) == 1:
        want = names[0]
    else:
        raise CommandError("cannot choose among the launch blocks %s of /%s" % (names, command))
    for n, body in blocks:
        if n == want:
            return n, body
    raise CommandError("the installed skill of /%s has no launch block %s (has %s)" % (command, want, names))


def _ck_json(args, cwd):
    done = subprocess.run(["ck", *args], cwd=cwd, capture_output=True, text=True)
    if done.returncode != 0:
        raise CommandError("ck %s failed: %s" % (" ".join(args), (done.stderr or done.stdout).strip()))
    return json.loads(done.stdout)


def _fill(body, command_args, cwd):
    tokens = command_args.split()
    spec = next((t for t in tokens if not t.startswith("-")), None)
    task = next((t for t in tokens[1:] if t.isdigit()), None)
    cache = {}

    def source(key):
        if key not in cache:
            if key == "plan":
                cache[key] = _ck_json(["plan", spec, "--json"], cwd)
            elif key == "agents":
                cache[key] = _ck_json(["agents", "--json"], cwd)
            elif key == "integration":
                done = subprocess.run(["ck", "worktree", "integration", spec], cwd=cwd, capture_output=True, text=True)
                m = re.search(r"integration (\S+) \((\S+)\)", done.stdout)
                if done.returncode != 0 or not m:
                    raise CommandError("ck worktree integration failed: %s" % (done.stderr or done.stdout).strip())
                cache[key] = {"into": m.group(2), "targetDir": str((Path(cwd) / m.group(1)).resolve())}
            elif key == "lint":
                done = subprocess.run(["ck", "lint", spec], cwd=cwd, capture_output=True, text=True)
                if done.returncode != 0:
                    raise CommandError("ck lint %s failed: %s" % (spec, (done.stdout + done.stderr).strip()))
                cache[key] = True
            elif key == "root":
                common = subprocess.run(["git", "-C", cwd, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                        capture_output=True, text=True).stdout.strip()
                cache[key] = str(Path(common).parent)
        return cache[key]

    def value(name):
        if name == "spec":
            return spec
        if name == "task":
            return task
        if name in ("root", "projectRoot"):
            return source("root")
        if name in ("into", "targetDir"):
            source("lint")
            return source("integration")[name]
        if name in ("worktreeDir", "wave", "titles", "tracks", "risk", "complexity", "deps", "remaining", "verifiedBy"):
            source("lint")
            return source("plan")[name]
        if name == "agentSlots":
            return source("agents")["runtime"]["agentSlots"]
        if name in ("finishFirst", "maxConcurrent"):
            return source("agents")["roles"]["run"]["finish_first" if name == "finishFirst" else "max_concurrent"]
        if name == "agents":
            return source("agents")["roles"]
        if name == "implementRole":
            return "test_writer" if source("plan")["tracks"].get(task) == "test" else "implementer"
        if name == "auditPrompt":
            return "Audit the tests that task %s of spec %s selects against the spec. Change no file." % (task, spec)
        if name == "implementPrompt":
            return "Implement Task %s of spec %s. Work in the directory %s." % (task, spec, source("root"))
        if name == "reviewPrompt":
            return "Review the changes of task %s of spec %s. Edit nothing." % (task, spec)
        if name in ("interactive",):
            return False
        if name in ("progressRun", "etaLine", "evolvesFrom"):
            return None
        if name in ("feature", "description"):
            return command_args.strip()
        if name == "specDir":
            return str(Path(source("root")) / "specs" / command_args.strip())
        if name == "planPath":
            return str(Path(source("root")) / "specs" / command_args.strip() / "PLAN.md")
        if name in ("context",):
            return ""
        if name == "date":
            return time.strftime("%Y-%m-%d")
        if name == "cuts":
            return []
        if name == "arbiterRole":
            return "arbiter"
        raise CommandError("unknown placeholder <%s> in the launch block" % name)

    return PLACEHOLDER_RE.sub(lambda m: json.dumps(value(m.group(1))), body)


def run_command_prompt(prompt, sc):
    m = re.match(r"/([A-Za-z0-9_:-]+)\s*(.*)$", prompt, re.S)
    command, command_args = m.group(1), m.group(2)
    md = _find_skill(command)
    if md is None:
        raise CommandError("unknown command: /%s" % command)
    blocks = LAUNCH_RE.findall(md.read_text(errors="replace"))
    tokens = command_args.split()
    name, body = _pick_block(blocks, command, any(t.isdigit() for t in tokens[1:]))
    cwd = os.getcwd()
    filled = _fill(body, command_args, cwd)
    done = subprocess.run(["sh", "-c", filled], cwd=cwd, capture_output=True, text=True)
    record({"kind": "launch", "command": command, "block": name, "exit": done.returncode, "script": filled})
    if done.returncode != 0:
        raise CommandError("launch block %s failed (exit %d): %s" % (name, done.returncode, (done.stderr or done.stdout).strip()))
    try:
        out = json.loads(done.stdout[done.stdout.index("{"):])
    except ValueError:
        raise CommandError("launch block %s printed no JSON: %s" % (name, done.stdout.strip()[:200]))
    script = out.get("scriptPath") or out.get("script")
    if not script:
        raise CommandError("the prepare output names no script")
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import agy_runtime as R

    env = R.env_from_process()
    agents = R.scripted_agents(Path(cwd), R.plan_from_json(sc.get("agent_scripts")), env=env,
                               unattended=bool(os.environ.get("CK_RUN_HEADLESS")))
    run = R.run_host(env, script, out.get("args") or {}, agents, cwd=Path(cwd))
    record({"kind": "host", "script": script, "ok": run.ok, "error": repr(run.error) if run.error else None,
            "phases": run.phases})
    for line in run.logs:
        print(line, flush=True)
    if run.error is not None:
        raise CommandError("hosted workflow failed: %r" % (run.error,))
    return 0


def cmd_print(argv, sc):
    prompt = argv[argv.index("-p") + 1] if "-p" in argv and argv.index("-p") + 1 < len(argv) else ""
    if prompt.startswith("/") and not prompt.startswith("/run-workflow"):
        try:
            return run_command_prompt(prompt, sc)
        except CommandError as exc:
            print("error: %s" % exc, file=sys.stderr)
            return 2
    if prompt.startswith("/run-workflow"):
        return run_workflow(prompt, sc)
    run_side_effects(sc)
    status, reply = sc.get("status", "ok"), sc.get("reply", "ok")
    if sc.get("stderr"):
        print(sc["stderr"], file=sys.stderr)
    fmt = argv[argv.index("--output-format") + 1] if "--output-format" in argv and argv.index("--output-format") + 1 < len(argv) else None
    if fmt in ("json", "stream-json"):
        print(json.dumps({"status": {"ok": "SUCCESS", "error": "ERROR", "quota": "QUOTA"}.get(status, status.upper()),
                          "response": reply, "error": None if status == "ok" else reply,
                          "structured_output": None, "usage": {}}))
    elif "--json" in argv:
        print(json.dumps({"type": "result", "result": reply, "status": status}))
    else:
        print(reply)
    return int(sc.get("exit_code", 0))


def main(argv):
    record({"kind": "invoke", "argv": argv, "cwd": os.getcwd(),
            "env": {k: v for k, v in os.environ.items() if k == "HOME" or k.startswith("CK_")}, "at": time.time()})
    sc = scenario()
    if argv[:1] in (["--version"], ["version"]):
        print(VERSION)
        return 0
    if "-p" in argv:
        return cmd_print(argv, sc)
    cmd = argv[0] if argv else ""
    if cmd == "models":
        if sc.get("models_fail"):
            print("cannot list models (scenario)", file=sys.stderr)
            return 1
        for slug, display in sc.get("models") or default_model_rows():
            print("%s\t%s" % (slug, display))
        return 0
    if cmd == "usage":
        if sc.get("usage_fail"):
            print("cannot read usage (scenario)", file=sys.stderr)
            return 1
        data = sc.get("usage") or default_usage()
        if "--json" in argv:
            print(json.dumps(data))
        else:
            for w in data.get("windows", []):
                print("%s: %d%% left" % (w["name"], round(w["remainingFraction"] * 100)))
        return 0
    if cmd == "agents":
        return cmd_agents(argv[1:])
    if cmd == "plugin":
        return cmd_plugin(argv[1:], sc)
    print("unknown command: %s" % " ".join(argv), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
