"""TC-13, P-4 and P-5: comparing an install with its manifest, and rolling back a failed install.

P-4 (requirement 2.5): for any non-empty subset of items that `agy` fails to load, every one is named and the exit code
is non-zero, whatever exit code `agy` gave. Tested at the seam `compare_install(expected, found, validator)` and through
`ck antigravity install` against the stand-in.

P-5 (requirement 2.6): for any failing step of an install over a working one, the installed tree is unchanged. The step
is one of generate, write, `plugin install`, validate, list; the failure is exit 1, a crash, or exit 0 with bad output.
Generate fails on an unmapped tool or on a generated skill name over 64 characters; write fails because
`$HOME/.gemini/config/ck-staging` is a regular file or a directory without write permission, and `agy plugin install`
must never have run.

Shapes of the seam arguments (design.md, Data Models): `expected` is the InstalledManifest dict (every field; `skills` and
`agents` are name lists),
`found` is the entry of `agy plugin list --json` for the plugin (same two keys), `validator` is the report of
`agy plugin validate --json` (`errors` and `warnings`, each `{item, reason}`). A `Problem` has `.item`
("skills/<name>", "agents/<name>") and `.reason`.

Nothing here imports `claude_kiro.antigravity` at module level.
"""

import hashlib
import json
import shutil
from pathlib import Path

from hypothesis import example, given, settings, strategies as st

import agy_helpers as H

PROPERTIES = {
    "P-4": ["test_tc13_p4_seam_names_every_missing_item", "test_tc13_p4_seam_names_every_validator_error",
            "test_tc13_p4_seam_names_missing_and_invalid_together", "test_tc13_p4_seam_clean_load_has_no_problem",
            "test_tc13_p4_cli_names_every_validator_error", "test_tc13_p4_cli_names_every_dropped_item"],
    "P-5": ["test_tc13_p5_failed_install_leaves_tree_unchanged"],
}

PURE = dict(derandomize=True, max_examples=200, database=None, deadline=None)
CLI = dict(derandomize=True, max_examples=15, database=None, deadline=None)

SKILLS = sorted("spec-" + d.name for d in (H.REPO / "plugin" / "skills").iterdir() if d.is_dir())
AGENTS = sorted("ck-" + p.stem for p in (H.REPO / "plugin" / "agents").glob("*.md"))
ITEMS = ["skills/" + s for s in SKILLS] + ["agents/" + a for a in AGENTS]

# an item of the seam tests: a skill or an agent, with names of varied shape
NAMES = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789-_", min_size=1, max_size=18)


@st.composite
def plugins(draw):
    skills = draw(st.lists(NAMES, min_size=0, max_size=8, unique=True))
    agents = draw(st.lists(NAMES, min_size=0, max_size=8, unique=True))
    return skills, agents


def _manifest(skills, agents):
    """An InstalledManifest with every field of design.md (Data Models)."""
    digest = hashlib.sha256(json.dumps([list(skills), list(agents)]).encode()).hexdigest()
    files = {"skills/%s/SKILL.md" % s: hashlib.sha256(s.encode()).hexdigest() for s in skills}
    files.update({"agents/%s.md" % a: hashlib.sha256(a.encode()).hexdigest() for a in agents})
    return {"schema": "ck-antigravity-plugin/1", "ck_version": "0.0.0", "source_digest": digest, "files": files,
            "skills": list(skills), "agents": list(agents), "workflows": []}


def _found(skills, agents):
    return {"name": H.PLUGIN_NAME, "path": "/plugins/" + H.PLUGIN_NAME, "skills": list(skills), "agents": list(agents), "hooks": 1}


def _file(item):
    """The file a validator finding names for `item` (design: ValidatorReport, the shape agy 1.6.1 prints)."""
    return item + "/SKILL.md" if item.startswith("skills/") else (item + ".md" if item.startswith("agents/") else item)


def _report(errors):
    return {"findings": [{"severity": "error", "file": _file(i), "message": r} for i, r in errors]}


def _items(skills, agents):
    return ["skills/" + s for s in skills] + ["agents/" + a for a in agents]


@st.composite
def with_subset(draw):
    skills, agents = draw(plugins())
    items = _items(skills, agents)
    if not items:
        skills = ["only-skill"]
        items = _items(skills, agents)
    subset = draw(st.sets(st.sampled_from(items), min_size=1))
    return skills, agents, subset


def _named(problems):
    return sorted(p.item for p in problems)


# --------------------------------------------------------------------------- P-4, the seam


@settings(**PURE)
@given(with_subset())
def test_tc13_p4_seam_names_every_missing_item(case):
    skills, agents, subset = case
    compare_install = H.seam("compare_install")
    found = _found([s for s in skills if "skills/" + s not in subset], [a for a in agents if "agents/" + a not in subset])
    problems = compare_install(_manifest(skills, agents), found, _report([]))
    assert _named(problems) == sorted(subset)
    assert all(p.reason for p in problems)


@settings(**PURE)
@given(with_subset())
def test_tc13_p4_seam_names_every_validator_error(case):
    skills, agents, subset = case
    compare_install = H.seam("compare_install")
    report = _report([(item, "not valid") for item in sorted(subset)])
    problems = compare_install(_manifest(skills, agents), _found(skills, agents), report)
    assert _named(problems) == sorted(subset)


@settings(**PURE)
@given(with_subset(), st.data())
def test_tc13_p4_seam_names_missing_and_invalid_together(case, data):
    skills, agents, subset = case
    compare_install = H.seam("compare_install")
    missing = data.draw(st.sets(st.sampled_from(sorted(subset))))
    invalid = sorted(subset - missing)
    found = _found([s for s in skills if "skills/" + s not in missing], [a for a in agents if "agents/" + a not in missing])
    problems = compare_install(_manifest(skills, agents), found, _report([(i, "bad") for i in invalid]))
    assert _named(problems) == sorted(subset)


@settings(**PURE)
@given(plugins(), st.randoms(use_true_random=False))
def test_tc13_p4_seam_clean_load_has_no_problem(case, rnd):
    skills, agents = case
    compare_install = H.seam("compare_install")
    shuffled_s, shuffled_a = list(skills), list(agents)
    rnd.shuffle(shuffled_s)
    rnd.shuffle(shuffled_a)
    assert tuple(compare_install(_manifest(skills, agents), _found(shuffled_s, shuffled_a), _report([]))) == ()


# --------------------------------------------------------------------------- P-4, the CLI


def _install_env(tmp_path_factory, scenario):
    tmp = tmp_path_factory.mktemp("p4")
    env = H.agy_env(tmp, scenario)
    return env


def _output(proc):
    return proc.stdout + "\n" + proc.stderr


VALIDATE_WRAPPER = '''#!%(python)s
import json, os, subprocess, sys
state = os.environ["FAKE_AGY_STATE"]
argv = sys.argv[1:]
proc = subprocess.run([%(python)r, %(fake)r] + argv, capture_output=True, text=True)
sys.stdout.write(proc.stdout)
sys.stderr.write(proc.stderr)
if argv[:2] == ["plugin", "validate"]:
    try:
        override = json.load(open(os.path.join(state, "validate_exit.json")))
    except (OSError, ValueError):
        override = None
    if override is not None:
        sys.exit(int(override))      # the report keeps its errors; only the exit code is the scenario's
sys.exit(proc.returncode)
'''


def _validate_exit(env, code):
    """Make `agy plugin validate` exit with `code` whatever its report holds."""
    import sys
    env.state.mkdir(parents=True, exist_ok=True)
    (env.state / "validate_exit.json").write_text(json.dumps(code))
    env.agy_bin.write_text(VALIDATE_WRAPPER % {"python": sys.executable, "fake": str(H.FAKE_AGY)})


@settings(**CLI)
@given(st.sets(st.sampled_from(ITEMS), min_size=1, max_size=6), st.sampled_from([0, 1]), st.sampled_from([0, 1]))
@example({ITEMS[0]}, 0, 0)
@example({ITEMS[0], ITEMS[-1]}, 0, 1)
def test_tc13_p4_cli_names_every_validator_error(tmp_path_factory, subset, validate_exit, install_exit):
    env = _install_env(tmp_path_factory, {"install_exit": install_exit,
                                          "validate_errors": [[i, "frontmatter is not valid"] for i in sorted(subset)]})
    _validate_exit(env, validate_exit)         # exit 0 with a report that holds errors is the case that matters
    proc = env.ck(*H.CMD_INSTALL)
    assert proc.returncode == 1, _output(proc)
    out = _output(proc)
    for item in subset:
        assert item in out, "%s not named in: %s" % (item, out)


@settings(**CLI)
@given(st.sets(st.sampled_from(["skill", "agent"]), min_size=1), st.sampled_from([0, 1]))
def test_tc13_p4_cli_names_every_dropped_item(tmp_path_factory, which, install_exit):
    scenario = {"install_exit": install_exit}
    named = []
    if "skill" in which:
        scenario["drop_skill"] = True
        named.append("skills/" + SKILLS[0])
    if "agent" in which:
        scenario["drop_agent"] = True
        named.append("agents/" + AGENTS[0])
    env = _install_env(tmp_path_factory, scenario)
    proc = env.ck(*H.CMD_INSTALL)
    assert proc.returncode == 1, _output(proc)
    out = _output(proc)
    for name in named:
        assert name in out, "%s not named in: %s" % (name, out)


# --------------------------------------------------------------------------- P-5, the CLI

STEPS = ("generate", "write", "plugin install", "validate", "list")
MODES = ("exit1", "crash", "bad-output")

WRAPPER = '''#!%(python)s
import json, os, signal, subprocess, sys
state = os.environ["FAKE_AGY_STATE"]
argv = sys.argv[1:]
fake = [%(python)r, %(fake)r] + argv
try:
    cfg = json.load(open(os.path.join(state, "fail.json")))
except (OSError, ValueError):
    cfg = {}
step = cfg.get("step")
if step and len(argv) >= 2 and argv[0] == "plugin" and argv[1] == step.split()[-1]:
    marker = os.path.join(state, "fail.done")
    if not os.path.exists(marker):
        open(marker, "w").write("1")
        mode = cfg["mode"]
        if mode == "bad-output":
            sys.stdout.write("<<not what agy prints>>\\n")
            sys.exit(0)
        if step == "plugin install":
            subprocess.run(fake, capture_output=True)      # the install happened, then it failed
        if mode == "crash":
            os.kill(os.getpid(), signal.SIGKILL)
        sys.stderr.write("agy: %%s failed (scenario)\\n" %% step)
        sys.exit(1)
os.execv(%(python)r, fake)
'''


def _tree(root):
    files = {}
    if root.exists():
        for p in sorted(root.rglob("*")):
            rel = str(p.relative_to(root))
            if p.is_symlink():
                files[rel] = "link:" + str(p.readlink())
            elif p.is_file():
                files[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
            else:
                files[rel] = "dir"
    return files


def _wrap_agy(env, step, mode):
    import sys
    env.state.mkdir(parents=True, exist_ok=True)
    (env.state / "fail.json").write_text(json.dumps({"step": step, "mode": mode}))
    (env.state / "fail.done").unlink(missing_ok=True)
    env.agy_bin.write_text(WRAPPER % {"python": sys.executable, "fake": str(H.FAKE_AGY)})


def _break_source(copy, env, step, variant):
    skill = copy.plugin / "skills" / "implement" / "SKILL.md"
    skill.write_text(skill.read_text() + "\nA line added for the second install.\n")
    if step == "generate":
        if variant == "tool":
            # an agent with a tool that cannot be expressed: generation names it and stops
            (copy.plugin / "agents" / "zz-broken.md").write_text(
                "---\nname: zz-broken\ndescription: x\ntools: Reads, mcp__x__y\n---\nBody.\n")
        else:
            # a 60-character directory (under NAME_MAX): its generated name "spec-" + dir is over 64 characters
            long_dir = copy.plugin / "skills" / ("w" * 60)
            long_dir.mkdir()
            (long_dir / "SKILL.md").write_text("---\nname: w\ndescription: x\n---\nBody.\n")
    elif step == "write":
        # the source generates cleanly; the staging directory cannot be written
        staging = env.home / ".gemini" / "config" / "ck-staging"
        if staging.is_dir() and not any(staging.iterdir()):
            staging.rmdir()
        elif staging.exists():
            shutil.rmtree(staging)
        if variant == "file":
            staging.write_text("not a directory")
        else:
            staging.mkdir(parents=True)
            staging.chmod(0o500)


def _agy_calls(env):
    calls = []
    if env.records_path.exists():
        for line in env.records_path.read_text().splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("kind") == "invoke":
                calls.append(list(rec.get("argv", [])))
    return calls


WRAPPED = ("plugin install", "validate", "list")
# generate and write fail on their own; the mode only applies to the steps that run `agy`
CASES = st.one_of(st.tuples(st.just("generate"), st.sampled_from(["tool", "long-name"])),
                  st.tuples(st.just("write"), st.sampled_from(["file", "readonly-dir"])),
                  st.tuples(st.sampled_from(WRAPPED), st.sampled_from(MODES)))


@settings(**CLI)
@given(CASES)
@example(("generate", "tool"))
@example(("generate", "long-name"))
@example(("write", "file"))
@example(("write", "readonly-dir"))
@example(("plugin install", "exit1"))
@example(("plugin install", "crash"))
@example(("plugin install", "bad-output"))
@example(("validate", "exit1"))
@example(("validate", "crash"))
@example(("validate", "bad-output"))
@example(("list", "exit1"))
@example(("list", "crash"))
@example(("list", "bad-output"))
def test_tc13_p5_failed_install_leaves_tree_unchanged(tmp_path_factory, case):
    step, mode = case
    tmp = tmp_path_factory.mktemp("p5")
    copy = H.source_copy(tmp)
    env = H.agy_env(tmp, source=copy)
    first = env.ck(*H.CMD_INSTALL)
    assert first.returncode == 0, _output(first)
    before = _tree(env.plugins)
    assert before, "the first install left nothing to protect"
    calls_before = len(_agy_calls(env))

    _break_source(copy, env, step, mode)
    if step not in ("generate", "write"):
        _wrap_agy(env, step, mode)
    try:
        second = env.ck(*H.CMD_INSTALL)
    finally:
        staging = env.home / ".gemini" / "config" / "ck-staging"
        if staging.is_dir():
            staging.chmod(0o700)

    out = _output(second)
    assert second.returncode != 0, "step %s / %s did not fail the install: %s" % (step, mode, out)
    assert _tree(env.plugins) == before, "the installed tree changed after a failure in %s (%s)" % (step, mode)
    if step in WRAPPED:
        # the failure we injected really happened (a wrapper that never fired would leave a plain, working install)
        assert (env.state / "fail.done").exists(), "the injected %s failure never fired: %s" % (step, out)
    if step in ("generate", "write"):
        new_calls = _agy_calls(env)[calls_before:]
        assert not any(c[:2] == ["plugin", "install"] for c in new_calls), "agy plugin install ran: %s" % new_calls
    if step == "write":
        assert second.returncode == 1, out
        assert "could not write the rendered plugin" in out, out
    if step == "generate" and mode == "long-name":
        assert second.returncode == 1, out
        assert "spec-" + "w" * 60 in out and "64" in out, "the item and the limit are not named: %s" % out
    if step == "generate" and mode == "tool":
        assert "mcp__x__y" in out or "zz-broken" in out, out
    shutil.rmtree(tmp, ignore_errors=True)
