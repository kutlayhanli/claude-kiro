"""TC-98 and TC-99: speed and deadline of the installed Antigravity guard (NFR-3, NFR-4).

Both run the command line of the INSTALLED `hooks.json`, so the times include the shell, the launcher and the `ck`
start. Marked `serial`: wall-clock cases do not run next to other tests.
"""

import math
import subprocess

import pytest

import agy_helpers as H
import agy_hooks as K
from guard_helpers import big_repo

CALLS = 100
P95_LIMIT_S = 1.0
MARGIN_S = 5.0


def _install(tmp_path):
    env = H.agy_env(tmp_path)
    done = env.ck("antigravity", "install")
    assert done.returncode == 0, "install failed: %s %s" % (done.stdout, done.stderr)
    return env


def _guard_runs(env, repo, *, n, unattended, extra_env=None):
    payload = K.hook_payload(K.PRE_EVENT, "edit_file",
                             {"Path": "tests/test_mod_001.py", "Target": "assert 1 == 1", "Replacement": "assert True"},
                             sub=True, cwd=repo)
    runs = []
    for _ in range(n):
        runs.append(K.run_hooks(env, K.PRE_EVENT, payload, unattended, extra_env=extra_env, cwd=repo))
    return runs


def _project_repo(tmp_path):
    """`big_repo` made a claude-kiro project (specs/ck.json committed), so the installed guard really runs there:
    design.md Security lets the guard act only in claude-kiro projects."""
    repo = big_repo(tmp_path)
    (repo / "specs").mkdir(exist_ok=True)
    (repo / "specs" / "ck.json").write_text("{}\n")
    subprocess.run(["git", "-C", str(repo), "add", "specs/ck.json"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "commit", "-qm", "ck project"], check=True, capture_output=True)
    return repo


@pytest.mark.serial
def test_tc98_guard_p95_under_one_second(tmp_path):
    env = _install(tmp_path)
    repo = _project_repo(tmp_path)
    assert K.installed_entries(env, K.PRE_EVENT, "edit_file"), "the installed hooks.json has no PreToolUse entry for edit_file"
    times = []
    for runs in _guard_runs(env, repo, n=CALLS, unattended=False, extra_env={"CK_AGY_HOOK_TIMEOUT_S": None}):
        assert runs, "no installed hook matched the call"
        times.append(sum(r.elapsed for r in runs))
    assert len(times) == CALLS
    times.sort()
    p95 = times[math.ceil(0.95 * CALLS) - 1]
    assert p95 < P95_LIMIT_S, "p95 of %d guard calls was %.3f s (limit %.1f s); max %.3f s" % (CALLS, p95, P95_LIMIT_S, times[-1])


@pytest.mark.serial
def test_tc99_hanging_git_is_answered_well_before_the_timeout(tmp_path):
    env = _install(tmp_path)
    repo = _project_repo(tmp_path)
    entries = K.installed_entries(env, K.PRE_EVENT, "edit_file")
    assert entries, "the installed hooks.json has no PreToolUse entry for edit_file"
    extra = {**K.hanging_git(env), "CK_AGY_HOOK_TIMEOUT_S": None}
    (runs,) = _guard_runs(env, repo, n=1, unattended=True, extra_env=extra)
    for run in runs:
        assert not run.timed_out, "the hook ran into the %s s timeout of hooks.json" % run.timeout
        assert run.elapsed <= run.timeout - MARGIN_S, \
            "answer after %.1f s; timeout in hooks.json is %s s, needs a margin of %.0f s" % (run.elapsed, run.timeout, MARGIN_S)
    answer = K._combine(runs)
    assert answer.get("decision") == "deny", "unattended, a guard that cannot run must deny; got %r" % (answer,)
