"""Harness for the Antigravity tests (spec antigravity-compatibility, Task 1).

This is the only file that spells product names: commands, paths, config keys, seam imports and JSON keys. If design.md
renames one, the edit is here and the assertions of the other tests stay.

Contents
--------
- constants: `AGY_*`, `PLUGIN_NAME`, `ENV_*`, `CMD_*`, `FLAGS`, `LIVE_*`, `EVENT_*`, `SEAMS`, `PLUGIN_CASES`.
- `agy_env(tmp_path, scenario)` -> `AgyEnv`: throwaway HOME, a `bin/` with the stand-in `agy`, `ck`, real Node, bwrap and
  socat stubs. Methods `.ck(*args)`, `.agy(*args)`, `.records()`, `.agent_calls()`, `.plugin_dir`, `.set(**scenario)`.
- `mini_spec(tmp_path, tasks, deps)`: a lint-clean spec of 2 to 6 small tasks with real pytest Verify commands.
- `source_copy(tmp_path)`: a copy of `src/`, `plugin/` and `opencode/src/runner.mjs`, used through `PYTHONPATH`.
- `seam(name)`: imports a decision seam of `claude_kiro.antigravity` when the test runs (never at collection).
- `workflow_prompt(script, args)`: the `/run-workflow` prompt form of design.md (Story 1 probes).
- `install_tripwire(...)`: used by the autouse `tripwire_agy` fixture of `tests/conftest.py`.

Nothing here imports `claude_kiro.antigravity` at module level, so every test file collects before that code exists.
"""

import importlib
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

REPO = Path(__file__).resolve().parent.parent
FAKE_AGY = Path(__file__).parent / "fixtures" / "agy" / "fake_agy.py"
PLUGIN_FIXTURES = Path(__file__).parent / "fixtures" / "agy" / "plugins"

# --------------------------------------------------------------------------- names (design.md)

AGY_VERSION = "1.6.1"                       # TESTED_VERSION
PLUGIN_NAME = "claude-kiro"
ENV_AGY_BIN = "CK_AGY_BIN"
ENV_RUN = "CK_ANTIGRAVITY_RUN"
ENV_HOOK_TIMEOUT = "CK_AGY_HOOK_TIMEOUT_S"
ENV_LIVE = "CK_AGY_LIVE"
ENV_TRIPWIRE_LOG = "CK_AGY_TRIPWIRE_LOG"    # set by the tripwire fixture, read by its fallback `agy`
TRIPWIRE_VARS = (ENV_AGY_BIN, ENV_RUN, ENV_HOOK_TIMEOUT)
LIVE_TEST_FILE = "test_agy_live.py"          # the only file exempt from the tripwire, and only with CK_AGY_LIVE=1

CMD_GROUP = "antigravity"                    # ck antigravity ...
CMD_INSTALL = (CMD_GROUP, "install")
CMD_PREPARE = (CMD_GROUP, "prepare")
CMD_FINISH = (CMD_GROUP, "finish")
CMD_HOOK = (CMD_GROUP, "hook")
CMD_LIVE_CHECK = (CMD_GROUP, "live-check")
CMD_DOCTOR = ("doctor", "--harness", "antigravity")
CMD_RUN_HARNESS = ("--harness", "antigravity")

FLAGS = {"skip_permissions": "--dangerously-skip-permissions", "sandbox": "--sandbox", "print": "-p", "model": "--model",
         "json_schema": "--json-schema", "json": "--json", "output_format": "--output-format", "yes_spend": "--yes-spend", "hours": "--hours"}
LAUNCH_MARKER = "<!-- ck-launch: {name} -->"      # the launch block marker of an installed SKILL.md
ROLE_MARKER = "[ck-role: {agent}]"                 # first line of the arbiter's prompt

LIVE_CHECKS = ("long-run", "sandbox", "roles", "guard", "hooks", "create", "final")
LIVE_DIR = "specs/antigravity-compatibility/live-checks"
LIVE_KEYS = ("name", "agyVersion", "startedAt", "durationS", "passed", "reason", "models", "agentsStarted",
             "agentsReturned", "outsideSandbox", "usageBefore", "usageAfter", "evidence")
EVENT_KEYS = ("event", "at", "id", "source", "ok", "detail")
EVENT_NAMES = ("agent_start", "agent_return", "commit", "merge", "network", "end")
MANIFEST_NAME = "ck-manifest.json"

# Seam name -> (module, attribute). Tests call `seam("decide_live")` inside the test body.
SEAMS = {
    "decide_denied": ("claude_kiro.antigravity.denylist", "decide_denied"),
    "classify_tool": ("claude_kiro.antigravity.payload", "classify_tool"),
    "to_claude": ("claude_kiro.antigravity.payload", "to_claude"),
    "pre_tool_answer": ("claude_kiro.antigravity.payload", "pre_tool_answer"),
    "post_tool_answer": ("claude_kiro.antigravity.payload", "post_tool_answer"),
    "stop_notice": ("claude_kiro.antigravity.payload", "stop_notice"),
    "failure_answer": ("claude_kiro.antigravity.hook_launcher", "failure_answer"),
    "deadline_for": ("claude_kiro.antigravity.hook_launcher", "deadline_for"),
    "accept_answer": ("claude_kiro.antigravity.hook_launcher", "accept_answer"),
    "agent_tools": ("claude_kiro.antigravity.generate", "agent_tools"),
    "find_problems": ("claude_kiro.antigravity.generate", "find_problems"),
    "render_plugin": ("claude_kiro.antigravity.generate", "render_plugin"),
    "compare_install": ("claude_kiro.antigravity.install", "compare_install"),
    "check_mapping": ("claude_kiro.antigravity.models", "check_mapping"),
    "load_mapping": ("claude_kiro.antigravity.models", "load_mapping"),
    "resolve_call": ("claude_kiro.antigravity.host_core", "resolve_call"),
    "check_result": ("claude_kiro.antigravity.host_core", "check_result"),
    "classify_failure": ("claude_kiro.antigravity.host_core", "classify_failure"),
    "node_ok": ("claude_kiro.antigravity.prepare", "node_ok"),
    "decide_options": ("claude_kiro.antigravity.run", "decide_options"),
    "build_argv": ("claude_kiro.antigravity.run", "build_argv"),
    "decide_outcome": ("claude_kiro.antigravity.run", "decide_outcome"),
    "decide_live": ("claude_kiro.antigravity.live", "decide_live"),
    "version_notice": ("claude_kiro.cli.doctor_antigravity", "version_notice"),
}


def seam(name: str):
    """Import a decision seam now. Raises ImportError / AttributeError while the code does not exist yet."""
    module, attr = SEAMS[name]
    return getattr(importlib.import_module(module), attr)


# Hand-built plugins in tests/fixtures/agy/plugins: name -> the defects the validator must name, as
# (item, reason substring). The valid plugin has none.
PLUGIN_CASES: Dict[str, List[tuple]] = {
    "valid-mini": [],
    "invalid-agent-tools-scalar": [("agents/ck-reader", "tools must be a YAML list")],
    "invalid-agent-model-tier": [("agents/ck-reader", "not a valid model tier")],
    "warned-agent-unknown-tool": [],        # the real validator only warns (exit 0)
    "invalid-skill-argument-hint": [("skills/spec-hello", "argument-hint is not valid YAML")],
    "warned-skill-no-name": [],             # the real validator only warns (exit 0)
    "warned-skill-too-large": [],           # the real validator only warns (exit 0)
    "invalid-hooks-json": [("hooks.json", "not valid JSON")],
    "invalid-multiple": [("agents/ck-reader", "tools must be a YAML list"),
                         ("skills/spec-hello", "argument-hint is not valid YAML"),
                         ("hooks.json", "not valid JSON")],
}


def plugin_fixture(name: str) -> Path:
    return PLUGIN_FIXTURES / name


def _load_fake():
    spec = importlib.util.spec_from_file_location("fake_agy", FAKE_AGY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def offered_rows() -> List[List[str]]:
    """The `slug, display name` rows the stand-in's `models` prints by default."""
    return _load_fake().default_model_rows()


def workflow_prompt(script: Path, args: Mapping[str, Any]) -> str:
    """The `/run-workflow` prompt form of design.md (Data Models, Story 1 probes)."""
    return ("/run-workflow Run the saved script %s exactly as it is, passing the arguments %s. "
            "Wait for it to finish, then reply with its log lines." % (script, json.dumps(args)))


# --------------------------------------------------------------------------- source copy


@dataclass(frozen=True)
class SourceCopy:
    root: Path
    src: Path
    plugin: Path
    runner: Path

    @property
    def pythonpath(self) -> str:
        return str(self.src)


def source_copy(tmp_path: Path) -> SourceCopy:
    """A copy of `src/`, `plugin/` and `opencode/src/runner.mjs`. Run ck from it through `PYTHONPATH`
    (`agy_env(..., source=copy)`), so a test can change the plugin source without a new option."""
    root = tmp_path / "source-copy"
    n = 1
    while root.exists():
        n += 1
        root = tmp_path / ("source-copy-%d" % n)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "node_modules")
    shutil.copytree(REPO / "src", root / "src", ignore=ignore)
    shutil.copytree(REPO / "plugin", root / "plugin", ignore=ignore)
    (root / "opencode" / "src").mkdir(parents=True)
    shutil.copy2(REPO / "opencode" / "src" / "runner.mjs", root / "opencode" / "src" / "runner.mjs")
    return SourceCopy(root, root / "src", root / "plugin", root / "opencode" / "src" / "runner.mjs")


# --------------------------------------------------------------------------- the throwaway environment


def _executable(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


@dataclass
class AgyEnv:
    root: Path
    home: Path
    bin: Path
    state: Path
    plugins: Path
    env: Dict[str, str]
    source: Optional[SourceCopy] = None

    @property
    def agy_bin(self) -> Path:
        return self.bin / "agy"

    @property
    def plugin_dir(self) -> Path:
        """Where the stand-in keeps the installed plugin."""
        return self.plugins / PLUGIN_NAME

    @property
    def scenario_path(self) -> Path:
        return self.state / "scenario.json"

    @property
    def records_path(self) -> Path:
        return self.state / "records.jsonl"

    def set(self, **scenario: Any) -> "AgyEnv":
        """Merge keys into the scenario the stand-in reads on every call. A value of None removes the key."""
        current = self.scenario()
        for key, value in scenario.items():
            if value is None:
                current.pop(key, None)
            else:
                current[key] = value
        self.state.mkdir(parents=True, exist_ok=True)
        self.scenario_path.write_text(json.dumps(current))
        return self

    def scenario(self) -> Dict[str, Any]:
        try:
            return json.loads(self.scenario_path.read_text())
        except (OSError, ValueError):
            return {}

    def records(self, kind: Optional[str] = None) -> List[dict]:
        """Every line of `records.jsonl` (argv, cwd, env of each call), optionally of one `kind`."""
        if not self.records_path.exists():
            return []
        rows = [json.loads(line) for line in self.records_path.read_text().splitlines() if line.strip()]
        return [r for r in rows if kind is None or r.get("kind") == kind]

    def agent_calls(self) -> List[dict]:
        return self.records("agent_call")

    def invocations(self) -> List[dict]:
        return self.records("invoke")

    def run(self, argv: Sequence[str], *, cwd: Optional[Path] = None, input: Optional[str] = None,
            env: Optional[Mapping[str, str]] = None, timeout: float = 120) -> subprocess.CompletedProcess:
        merged = dict(self.env)
        merged.update(env or {})
        return subprocess.run(list(argv), cwd=str(cwd or self.root), env=merged, input=input, capture_output=True,
                              text=True, timeout=timeout)

    def ck(self, *args: str, cwd: Optional[Path] = None, input: Optional[str] = None,
           env: Optional[Mapping[str, str]] = None, timeout: float = 120) -> subprocess.CompletedProcess:
        """The real `ck` (this checkout, or the source copy) against the stand-in."""
        return self.run([str(self.bin / "ck"), *args], cwd=cwd, input=input, env=env, timeout=timeout)

    def agy(self, *args: str, cwd: Optional[Path] = None, env: Optional[Mapping[str, str]] = None,
            timeout: float = 120) -> subprocess.CompletedProcess:
        return self.run([str(self.agy_bin), *args], cwd=cwd, env=env, timeout=timeout)


def agy_env(tmp_path: Path, scenario: Optional[Mapping[str, Any]] = None, *, source: Optional[SourceCopy] = None) -> AgyEnv:
    """A throwaway HOME with the stand-in `agy`, the real `ck` and Node, and bwrap/socat stubs; its own PATH.
    Two calls with the same `tmp_path` get separate directories, and two tests never share one (own `tmp_path`)."""
    root = tmp_path / "agy-env"
    n = 1
    while root.exists():
        n += 1
        root = tmp_path / ("agy-env-%d" % n)
    home, bin_dir, state = root / "home", root / "bin", root / "state"
    for d in (home, bin_dir, state):
        d.mkdir(parents=True)
    plugins = home / ".gemini" / "config" / "plugins"
    src = source.src if source else REPO / "src"
    _executable(bin_dir / "agy", '#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, FAKE_AGY))
    _executable(bin_dir / "ck", '#!/bin/sh\nexec "%s" -m claude_kiro.cli "$@"\n' % sys.executable)
    for tool in ("bwrap", "socat"):
        _executable(bin_dir / tool, "#!/bin/sh\nexit 0\n")
    node = shutil.which("node")
    if node:
        (bin_dir / "node").symlink_to(node)
    system = [str(Path(sys.executable).parent)]
    for tool in ("git", "sh", "env"):
        found = shutil.which(tool)
        if found:
            system.append(str(Path(found).parent))
    path = os.pathsep.join([str(bin_dir)] + list(dict.fromkeys(system + ["/usr/bin", "/bin"])))
    env = {k: v for k, v in os.environ.items()
           if k not in TRIPWIRE_VARS and k != ENV_TRIPWIRE_LOG and k != "PYTHONPATH" and not k.startswith("CK_AGY_")}
    pythonpath = str(src)
    if os.environ.get("CK_TEST_NET_LOG"):       # keep the no_network guard on ck and the stand-in
        env["CK_TEST_NET_LOG"] = os.environ["CK_TEST_NET_LOG"]
        pythonpath = str(Path(__file__).parent / "netguard") + os.pathsep + pythonpath
    env.update({
        "HOME": str(home), "PATH": path, "PYTHONPATH": pythonpath, "PYTHONDONTWRITEBYTECODE": "1",
        "XDG_DATA_HOME": str(root / "xdg-data"), "CK_CONFIG_HOME": str(root / "ck-config"),
        "CLAUDE_CONFIG_DIR": str(root / "claude-home"),
        ENV_AGY_BIN: str(bin_dir / "agy"), "FAKE_AGY_STATE": str(state), "FAKE_AGY_PLUGINS": str(plugins),
        "GIT_AUTHOR_NAME": "Test User", "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test User", "GIT_COMMITTER_EMAIL": "test@example.com",
    })
    for headless in ("CK_RUN_HEADLESS", "CLAUDE_CODE_ENTRYPOINT"):
        env.pop(headless, None)
    handle = AgyEnv(root=root, home=home, bin=bin_dir, state=state, plugins=plugins, env=env, source=source)
    handle.set(**dict(scenario or {}))
    return handle


# --------------------------------------------------------------------------- a small spec


@dataclass(frozen=True)
class MiniSpec:
    root: Path
    spec: str
    numbers: tuple
    deps: Dict[int, tuple]

    def verify(self, number: int) -> str:
        return "python -m pytest -q tests/test_m%d.py" % number


def mini_spec(tmp_path: Path, tasks: int = 3, deps: Optional[Mapping[int, Sequence[int]]] = None) -> MiniSpec:
    """A git repository with a lint-clean spec `mini` of `tasks` (2 to 6) small impl tasks. Task N owns
    `src/mini/mN.py` and `tests/test_mN.py` (committed, failing until the task writes `value()` returning N); its
    Verify command is a real `python -m pytest -q tests/test_mN.py`. `deps` maps a task to the tasks it needs (default:
    none). Reuses `init_repo` and `commit_all` of `tests/unattended_helpers.py`."""
    if not 2 <= tasks <= 6:
        raise ValueError("mini_spec makes 2 to 6 tasks")
    from unattended_helpers import commit_all, init_repo

    deps = {int(k): tuple(int(x) for x in v) for k, v in (deps or {}).items()}
    for k, v in deps.items():
        if not 1 <= k <= tasks or any(not 1 <= x <= tasks or x >= k for x in v):
            raise ValueError("deps must point at earlier tasks 1..%d: %r" % (tasks, deps))
    root = init_repo(tmp_path / "mini-repo")
    spec = root / "specs" / "mini"
    spec.mkdir(parents=True)
    (spec / "requirements.md").write_text("# Feature: Mini\n\n"
                                          + "".join("- %d.1 WHEN a call is made THE SYSTEM SHALL return %d\n" % (n, n)
                                                    for n in range(1, tasks + 1)))
    (spec / "design.md").write_text("# Design: Mini\n\nEach module `src/mini/mN.py` has `value()`.\n")
    (spec / "test-plan.md").write_text("# Test Plan: Mini\n\nOne test per module.\n")
    blocks = []
    for n in range(1, tasks + 1):
        dep_text = ", ".join("Task %d (needs its module)" % d for d in deps.get(n, ())) or "None"
        blocks.append("### Task %d: Module %d\n**Status:** Not Started\n**Track:** impl\n**Requirements:** %d.1\n"
                      "**Description:** Add `value()` returning %d.\n**Files:**\n- `src/mini/m%d.py` - value()\n"
                      "**Verify:** `python -m pytest -q tests/test_m%d.py`\n**Dependencies:** %s\n\n---\n\n"
                      % (n, n, n, n, n, n, dep_text))
        (root / "tests").mkdir(exist_ok=True)
        (root / "tests" / ("test_m%d.py" % n)).write_text(
            "def test_m%d():\n    from mini.m%d import value\n    assert value() == %d\n" % (n, n, n))
    (spec / "tasks.md").write_text("# Implementation Tasks: Mini\n\n**Status:** Not Started\n\n## Task Breakdown\n\n"
                                   + "".join(blocks))
    (root / "src" / "mini").mkdir(parents=True)
    (root / "src" / "mini" / "__init__.py").write_text("")
    (root / "conftest.py").write_text("import pathlib\nimport sys\n\nsys.path.insert(0, str(pathlib.Path(__file__).parent / 'src'))\n")
    commit_all(root, "base")
    return MiniSpec(root, "mini", tuple(range(1, tasks + 1)), deps)


# --------------------------------------------------------------------------- the tripwire


def install_tripwire(tmp_dir: Path, monkeypatch) -> Path:
    """Unset the Antigravity variables and put a failing `agy` first on PATH. It appends to a log file, which the
    fixture checks at teardown, so a test that reaches it fails even when it ignores the exit code. Returns the log."""
    for name in TRIPWIRE_VARS:
        monkeypatch.delenv(name, raising=False)
    bin_dir = tmp_dir / "tripwire-bin"
    log = tmp_dir / "tripwire.log"
    _executable(bin_dir / "agy",
                '#!/bin/sh\necho "agy $*" >> "%s"\n'
                'echo "agy tripwire: a test reached an agy other than the stand-in (agy $*)" >&2\nexit 97\n' % log)
    monkeypatch.setenv(ENV_TRIPWIRE_LOG, str(log))
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    return log


def tripwire_exempt(node_path: str) -> bool:
    return Path(node_path).name == LIVE_TEST_FILE and os.environ.get(ENV_LIVE) == "1"
