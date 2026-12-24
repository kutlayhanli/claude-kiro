"""Fixtures: a real git project with a spec, a committed test suite, and a feature branch."""

import json
import os
import subprocess
import uuid
from pathlib import Path

import pytest

CALC = "def add(a, b):\n    return a + b\n"


@pytest.fixture(autouse=True)
def _isolated_preferences(tmp_path_factory, monkeypatch):
    """Never read the developer's real ~/.config/claude-kiro (ck init/upgrade resolve agent settings)."""
    monkeypatch.setenv("CK_CONFIG_HOME", str(tmp_path_factory.mktemp("ck-prefs")))


@pytest.fixture(autouse=True)
def _isolated_data_home(tmp_path_factory, monkeypatch):
    """`ck run` auto-collects run analytics: never let a test touch the developer's real ~/.local/share."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path_factory.mktemp("xdg-parent") / "xdg-data"))
    monkeypatch.delenv("CK_DATA_HOME", raising=False)
    monkeypatch.delenv("CK_RUN_SANDBOXED", raising=False)
    monkeypatch.delenv("CK_STATS_DRAFTER", raising=False)
    # A suite run inside `ck run` inherits its child markers: CK_RUN_NOTIFY=parent would queue every notification
    # for an outer `ck run` instead of sending it, and CK_PROGRESS_DIR would point progress at the outer spool.
    monkeypatch.delenv("CK_RUN_NOTIFY", raising=False)
    monkeypatch.delenv("CK_PROGRESS_DIR", raising=False)


@pytest.fixture(autouse=True)
def _no_real_claude_home(tmp_path_factory, monkeypatch):
    """Default to an empty Claude home; a test that needs one sets CLAUDE_CONFIG_DIR itself afterwards."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path_factory.mktemp("claude-parent") / "empty-claude-home"))


@pytest.fixture(autouse=True)
def _isolated_git_identity(tmp_path_factory, monkeypatch):
    """Never read the developer's git config; give every test a fixed identity."""
    cfg = tmp_path_factory.mktemp("git-parent") / "gitconfig"
    cfg.write_text("[user]\n\tname = Test User\n\temail = test@example.com\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


@pytest.fixture(autouse=True)
def _isolated_gate_registry(tmp_path_factory, monkeypatch):
    """This suite itself runs under xdist inside a `ck gate`: never inherit the outer gate's
    worker cap, and give every test its own gate registry so parallel workers' gates never count each other."""
    monkeypatch.delenv("PYTEST_XDIST_AUTO_NUM_WORKERS", raising=False)
    monkeypatch.setenv("CK_GATE_REGISTRY", str(tmp_path_factory.mktemp("gates")))


_HEADLESS_VARS = ("CK_RUN_HEADLESS", "CLAUDE_CODE_ENTRYPOINT")
_RUN_CHILD_ENV: list = []  # computed once per process; [] until then


def _run_child_env_names() -> list:
    """The variables `ck run` sets for its child, read from `ck run --dry-run --json`'s `env`.

    Empty when the dry run fails (a no-op, never an error): the suite must not depend on `ck run` working."""
    if _RUN_CHILD_ENV:
        return _RUN_CHILD_ENV[0]
    import sys
    import tempfile

    names: list = []
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            (root / "specs" / "demo").mkdir(parents=True)
            (root / "specs" / "demo" / "tasks.md").write_text("# Tasks\n\n### Task 1: a\n**Status:** Not Started\n**Dependencies:** None\n")
            subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True)
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir()
            for tool in ("bwrap", "socat"):
                (bin_dir / tool).write_text("#!/bin/sh\nexit 0\n")
                (bin_dir / tool).chmod(0o755)
            env = {k: v for k, v in os.environ.items() if k not in _HEADLESS_VARS}
            env.update(HOME=str(Path(tmp) / "home"), PATH=str(bin_dir) + os.pathsep + os.environ.get("PATH", ""), XDG_DATA_HOME=str(Path(tmp) / "xdg"))
            (Path(tmp) / "home").mkdir()
            out = subprocess.run([sys.executable, "-m", "claude_kiro.cli", "run", "demo", "--dry-run", "--json"], cwd=root, env=env,
                                 capture_output=True, text=True, timeout=60)
            if out.returncode == 0:
                plan_env = json.loads(out.stdout).get("env", {})
                names = [k for k in plan_env if isinstance(k, str)]
    except Exception:
        names = []
    _RUN_CHILD_ENV.append(names)
    return names


@pytest.fixture(autouse=True)
def _not_headless(monkeypatch):
    """A suite run inside `ck run` or `claude -p` must not classify every main-session test as a task agent:
    remove the headless markers and every variable `ck run` sets for its child."""
    for name in (*_HEADLESS_VARS, *_run_child_env_names()):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def tripwire_agy(request, tmp_path_factory, monkeypatch):
    """No test may reach an `agy` other than the stand-in (NFR-5), whatever its file is called.

    Unsets CK_AGY_BIN, CK_ANTIGRAVITY_RUN and CK_AGY_HOOK_TIMEOUT_S and puts a failing `agy` first on PATH. A call to it
    is logged and fails the test at teardown. A test that needs a machine without `agy` builds its own PATH. Only
    tests/test_agy_live.py is exempt, and only with CK_AGY_LIVE=1."""
    from agy_helpers import install_tripwire, tripwire_exempt

    if tripwire_exempt(str(request.node.fspath)):
        yield
        return
    log = install_tripwire(tmp_path_factory.mktemp("tripwire"), monkeypatch)
    yield
    if log.exists() and log.read_text().strip():
        pytest.fail("agy tripwire: this test reached an agy other than the stand-in:\n" + log.read_text(), pytrace=False)


NETGUARD_DIR = Path(__file__).parent / "netguard"


@pytest.fixture
def no_network(tmp_path_factory, monkeypatch):
    """Block the network in this process and (through tests/netguard/sitecustomize.py) in every Python child.

    The in-process guard raises AssertionError("network"); the child guard appends a line to $CK_TEST_NET_LOG.
    Unix sockets stay allowed. Non-Python children (git, gh) get a dead proxy and file-only git protocols.
    """
    import socket

    real_connect, real_connect_ex, real_create = socket.socket.connect, socket.socket.connect_ex, socket.create_connection

    def _is_net(sock) -> bool:
        return sock.family in (socket.AF_INET, socket.AF_INET6)

    def connect(self, *a, **k):
        if _is_net(self):
            raise AssertionError("network")
        return real_connect(self, *a, **k)

    def connect_ex(self, *a, **k):
        if _is_net(self):
            raise AssertionError("network")
        return real_connect_ex(self, *a, **k)

    def create_connection(*a, **k):
        raise AssertionError("network")

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket, "create_connection", create_connection)
    log = tmp_path_factory.mktemp("netlog") / "net.log"
    monkeypatch.setenv("CK_TEST_NET_LOG", str(log))
    existing = os.environ.get("PYTHONPATH")
    monkeypatch.setenv("PYTHONPATH", str(NETGUARD_DIR) + (os.pathsep + existing if existing else ""))
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    for var in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
        monkeypatch.setenv(var, "http://127.0.0.1:9")
    yield log

CALC_TEST = """from calc import add


def test_add():
    assert add(1, 2) == 3


def test_add_negative():
    assert add(-1, -1) == -2
"""

TASKS = """# Implementation Tasks: Calc

**Status:** In Progress

## Task Breakdown

### Task 1: Integration tests for subtract
**Status:** {t1}
**Track:** test
**Verifies:** Task 2
**Files:**
- `tests/test_subtract.py` - subtract behaviour through the public API
**Verify:** `python -m pytest -q tests/test_subtract.py`

**Acceptance:**
- [{a1}] Tests cover 1.1 and 1.2

---

### Task 2: Implement subtract
**Status:** {t2}
**Track:** impl
**Verified by:** Task 1
**Files:**
- `calc.py` - add subtract()

**Acceptance:**
- [{a2}] subtract() implemented

## Parallel Groups
Wave 1: Task 1 · Wave 2: Task 2
"""


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Project on branch `feature`, branched from `main` with calc + tests committed."""
    root = tmp_path / "proj"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "Test")

    (root / "calc.py").write_text(CALC)
    (root / "tests").mkdir()
    (root / "tests" / "test_calc.py").write_text(CALC_TEST)
    (root / "conftest.py").write_text("import sys, pathlib\nsys.path.insert(0, str(pathlib.Path(__file__).parent))\n")
    spec = root / "specs" / "calc"
    spec.mkdir(parents=True)
    (spec / "requirements.md").write_text("# Feature: Calc\n- 1.1 WHEN ... THE SYSTEM SHALL subtract\n")
    write_tasks(root)
    (root / "specs" / "ck.json").write_text(json.dumps({"verify": ["python -m pytest -q tests/test_calc.py"]}))
    git(root, "add", "-A")
    git(root, "commit", "-qm", "base")
    git(root, "checkout", "-qb", "feature")
    return root


def write_tasks(root: Path, t1="Not Started", t2="Not Started", a1=" ", a2=" ") -> None:
    (root / "specs" / "calc" / "tasks.md").write_text(TASKS.format(t1=t1, t2=t2, a1=a1, a2=a2))


@pytest.fixture
def session() -> str:
    return f"test-{uuid.uuid4().hex}"


def pytest_configure(config):
    config.addinivalue_line("markers", "serial: timing-sensitive; specs/ck.json runs these in a separate, non-parallel verify step")
    config.addinivalue_line("markers", "evidence: reads the recorded results of the paid equity reruns (Task 104); the merge checks in specs/ck.json leave these out")
    config.addinivalue_line("markers", "deferred: checks a task the user deferred (tests/deferred.json); the merge checks in specs/ck.json leave these out")


_DEFERRED = Path(__file__).with_name("deferred.json")


def pytest_collection_modifyitems(config, items):
    """Mark the tests of deferred tasks (tests/deferred.json, user decision 2026-12-24) `deferred`."""
    try:
        listed = json.loads(_DEFERRED.read_text()).get("tests") or {}
    except (OSError, ValueError):
        return
    for item in items:
        if item.nodeid in listed:
            item.add_marker(pytest.mark.deferred)
