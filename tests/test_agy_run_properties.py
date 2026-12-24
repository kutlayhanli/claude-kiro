"""P-19 (TC-68): for any valid option set of `ck run`, the dry run without a harness equals the one with
`--harness claude` (criterion 9.2).

The decision seam is the CLI: `ck run demo ... --dry-run --json` through click's runner, in a real git project with
the clean environment of the baseline (`test_agy_run.apply_baseline_env`). Output is compared apart from the time
in the default log name. 15 examples, derandomized.
"""

import atexit
import json
import shlex
import shutil
import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given, settings, strategies as st

import test_agy_run as R

PROPERTIES = {
    "P-19": ["test_tc68_p19_no_harness_equals_harness_claude"],
    "P-20": ["test_tc68_p20_options_table_covers_every_option_of_the_command",
             "test_tc68_p20_every_option_has_an_effect_or_is_refused_by_name",
             "test_tc68_p20_seam_refusals_name_every_refused_option"],
    "P-21": ["test_tc68_p21_both_flags_exactly_once_or_refused", "test_tc68_p21_seam_both_flags_exactly_once"],
    "P-22": ["test_tc68_p22_extra_arguments_arrive_unchanged_and_in_order",
             "test_tc68_p22_seam_extra_arguments_arrive_unchanged_and_in_order"],
    "P-23": ["test_tc68_p23_no_agent_starts_after_any_failed_precheck",
             "test_tc68_p23_no_agent_starts_for_an_unknown_harness_name"],
}

SETTINGS = dict(derandomize=True, max_examples=15, database=None, deadline=None)

_WORK = Path(tempfile.mkdtemp(prefix="agy-p19-"))
atexit.register(shutil.rmtree, str(_WORK), True)

UUID = "11111111-2222-3333-4444-555555555555"

# Every `ck run` option except the output switches: each with a valid, mostly non-default value.
OPTIONS = {
    "--model": st.sampled_from(["haiku", "sonnet", "opus", "sonnet[1m]"]),
    "--effort": st.sampled_from(["low", "medium", "high", "xhigh", "max"]),
    "--budget": st.sampled_from(["0.5", "7", "12.5", "100"]),
    "--max-turns": st.sampled_from(["1", "50", "60", "1000"]),
    "--command": st.sampled_from(["implement", "create", "review"]),
    "--output-format": st.sampled_from(["text", "json", "stream-json"]),
    "--session-id": st.just(UUID),
    "--log": st.sampled_from(["<PROJECT>/custom-run.log", "<PROJECT>/sub/dir/all.log", "<PROJECT>/a b.log"]),
}

TOKENS = st.sampled_from(["--escalate", "sonnet,opus", "--max-concurrent", "6", "a b", "x=1", "$x", "`id`", "-v",
                          "--harness-not", "ünï", "'q'", '"dq"', "--", ""])


@st.composite
def option_sets(draw):
    chosen = draw(st.lists(st.sampled_from(sorted(OPTIONS)), unique=True, max_size=len(OPTIONS)))
    args = []
    for name in chosen:
        args += [name, draw(OPTIONS[name])]
    if draw(st.booleans()):
        args.append("--unsandboxed")
    extra = draw(st.lists(TOKENS, max_size=4))
    if extra:
        args += ["--"] + extra
    return args


@settings(**SETTINGS)
@given(args=option_sets())
def test_tc68_p19_no_harness_equals_harness_claude(args):
    with pytest.MonkeyPatch.context() as mp:
        home = R.apply_baseline_env(mp, _WORK)
        root = _WORK / "proj"
        if not root.exists():
            R.project(_WORK)
        root = root.resolve()
        plain = R.dry_run(root, home, args)
        claude = R.dry_run(root, home, args, "--harness", "claude")
        assert plain == claude, "options %r: the dry run changed with --harness claude" % (args,)


# --------------------------------------------------------------------------------------------------------------
# Task 56: P-20, P-21, P-22 with the Antigravity harness (criteria 9.8, 10.1, 10.6, 9.1, 3.1)
#
# CLI properties run `ck run demo --harness antigravity ... --dry-run [--json]` as a subprocess against the stand-in
# `agy` (15 examples). The seams are `decide_options(given, configured)` and `build_argv(request, slug)` of
# `claude_kiro.antigravity.run` (200 examples). Shapes these tests rely on, as design.md names them:
#   decide_options: `given` maps an option name ("--budget") to its value, `configured` maps a setting
#       ("run.budget_usd") to its value; the verdict has `refusals` and `notices` (strings or tuples of strings).
#   build_argv: `request` has the attributes of `ck run`'s parameters (spec, command, model, effort, output_format,
#       log_path, extra); the result is the argv, `-p` followed by the prompt.
# --------------------------------------------------------------------------------------------------------------

SEAM_SETTINGS = dict(derandomize=True, max_examples=200, database=None, deadline=None)

_AGY = {}


def agy_world():
    """One stand-in environment and project for all examples of this module (built on first use)."""
    if not _AGY:
        env, root = R.agy_project(_WORK / "agy")
        _AGY.update(env=env, root=root)
    return _AGY["env"], _AGY["root"]


def seam_of(name):
    import agy_helpers as H
    return H.seam(name)


def text_of(value) -> str:
    return value if isinstance(value, str) else " ".join(str(v) for v in value)


# Every option of `ck run`, each with a valid non-default value for the Antigravity harness (a Gemini model that
# is not the orchestrator default).
VALUES = {
    "--model": ["Gemini Hydrogen"],
    "--effort": ["high"],
    "--budget": ["7"],
    "--max-turns": ["60"],
    "--unsandboxed": [],
    "--command": ["create"],
    "--output-format": ["json"],
    "--session-id": [UUID],
    "--log": ["<PROJECT>/custom-run.log"],
    "--json": [],
}
REFUSED = {"--budget", "--max-turns", "--session-id", "--unsandboxed"}
# Options of the command that are not tested for an effect: the harness choice, help, and the switch for the dry run.
EXEMPT = {"--harness", "--help", "--dry-run"}


def click_options():
    from claude_kiro.cli.run import run as command
    names = set()
    for param in command.params:
        names.update(o for o in param.opts if o.startswith("--"))
    return names


def run_dry(args, *, as_json=True):
    env, root = agy_world()
    real = [a.replace("<PROJECT>", str(root)) for a in args]
    at = real.index("--") if "--" in real else len(real)
    tail = ["--dry-run", "--json"] if as_json else ["--dry-run"]
    done = env.ck("run", "demo", *R.AGY, *real[:at], *tail, *real[at:], cwd=root)
    return done, done.stdout + done.stderr


def stable(text: str) -> str:
    return R.TIME.sub("<TIME>", text)


def test_tc68_p20_options_table_covers_every_option_of_the_command():
    assert click_options() <= set(VALUES) | EXEMPT, "the run command has an option this property does not know"


@settings(**SETTINGS)
@given(option=st.sampled_from(sorted(VALUES)))
def test_tc68_p20_every_option_has_an_effect_or_is_refused_by_name(option):
    env, root = agy_world()
    value = VALUES[option]
    if option == "--json":
        plain, plain_out = run_dry([], as_json=False)
        with_json, json_out = run_dry([])
        assert plain.returncode == 0 and with_json.returncode == 0, (plain_out, json_out)
        assert stable(plain_out) != stable(json_out), "--json changed nothing"
        return
    base, base_out = run_dry([])
    assert base.returncode == 0, base_out
    done, out = run_dry([option, *value])
    if done.returncode != 0:
        assert option in out, "%s was refused without naming it:\n%s" % (option, out)
    else:
        assert option not in REFUSED, "%s must be refused with the Antigravity harness" % option
        assert stable(out) != stable(base_out), "%s was silently ignored" % option
    assert R.started_agents(env) == []


@settings(**SEAM_SETTINGS)
@given(given_=st.lists(st.sampled_from(sorted(VALUES)), unique=True, max_size=len(VALUES)),
       configured=st.lists(st.sampled_from(["run.budget_usd", "run.budget_per_task_usd", "run.allowed_domains"]),
                           unique=True))
def test_tc68_p20_seam_refusals_name_every_refused_option(given_, configured):
    decide_options = seam_of("decide_options")
    given = {o: (True if not VALUES[o] else VALUES[o][0]) for o in given_}
    cfg = {"run.budget_usd": 9, "run.budget_per_task_usd": 3, "run.allowed_domains": ["example.com"]}
    verdict = decide_options(given, {k: cfg[k] for k in configured})
    refusals = text_of(verdict.refusals)
    for option in given:
        assert (option in refusals) == (option in REFUSED), (given, refusals)
    if not REFUSED & set(given):
        assert not verdict.refusals
    notices = text_of(verdict.notices)
    for name in configured:
        assert name in notices, "configured %s was ignored without a notice" % name
        assert name not in refusals


# --- P-21 ------------------------------------------------------------------------------------------------------

AGY_OPTIONS = {
    "--model": st.sampled_from(["Gemini Hydrogen", "Gemini Carbon", "gemini-helium", "Gemini Neon"]),
    "--effort": st.sampled_from(["low", "medium", "high"]),
    "--budget": st.sampled_from(["0.5", "7"]),
    "--max-turns": st.sampled_from(["1", "60"]),
    "--command": st.sampled_from(["implement", "create", "review"]),
    "--output-format": st.sampled_from(["text", "json", "stream-json"]),
    "--session-id": st.just(UUID),
    "--log": st.sampled_from(["<PROJECT>/custom-run.log", "<PROJECT>/sub/dir/all.log"]),
}

DANGEROUS_EXTRA = ["--sandbox=false", "--no-sandbox", "--sandbox", "--dangerously-skip-permissions=false",
                   "--no-server", "--model", "x y", "$x", "-p", "--", ""]


@st.composite
def agy_option_sets(draw):
    chosen = draw(st.lists(st.sampled_from(sorted(AGY_OPTIONS)), unique=True, max_size=len(AGY_OPTIONS)))
    args = []
    for name in chosen:
        args += [name, draw(AGY_OPTIONS[name])]
    if draw(st.booleans()):
        args.append("--unsandboxed")
    extra = draw(st.lists(st.sampled_from(DANGEROUS_EXTRA), max_size=4))
    if extra:
        args += ["--"] + extra
    return args


def prompt_of(argv):
    assert "-p" in argv, argv
    return argv[argv.index("-p") + 1]


def check_flags_once(argv):
    assert argv.count("--dangerously-skip-permissions") == 1, argv
    assert argv.count("--sandbox") == 1, argv
    prompt_at = argv.index("-p") + 1
    others = [a for i, a in enumerate(argv) if i != prompt_at]
    for a in others:
        assert not a.startswith("--sandbox=") and a not in ("--no-sandbox", "--sandbox=false"), argv
        assert not a.startswith("--dangerously-skip-permissions="), argv


@settings(**SETTINGS)
@given(args=agy_option_sets())
def test_tc68_p21_both_flags_exactly_once_or_refused(args):
    env, root = agy_world()
    done, out = run_dry(args)
    if done.returncode != 0:
        assert R.started_agents(env) == []
        return
    argv = json.loads(done.stdout)["argv"]
    check_flags_once(argv)
    assert R.started_agents(env) == []


class Request:
    """A stand-in for the run request with the attributes of `ck run`'s parameters."""
    def __init__(self, spec="demo", command="implement", extra=(), model=None, effort=None, output_format="text",
                 log_path=None):
        self.spec, self.command, self.extra = spec, command, tuple(extra)
        self.model, self.effort, self.output_format, self.log_path = model, effort, output_format, log_path
        self.harness = "antigravity"
        self.dry_run = False


@settings(**SEAM_SETTINGS)
@given(command=st.sampled_from(["implement", "create", "review"]),
       output_format=st.sampled_from(["text", "json", "stream-json"]),
       extra=st.lists(st.sampled_from(DANGEROUS_EXTRA + ["a b", "'q'", '"dq"', "`id`", ";", "ünï"]), max_size=6),
       unsandboxed=st.booleans())
def test_tc68_p21_seam_both_flags_exactly_once(command, output_format, extra, unsandboxed):
    decide_options, build_argv = seam_of("decide_options"), seam_of("build_argv")
    given = {"--unsandboxed": True} if unsandboxed else {}
    verdict = decide_options(given, {})
    if unsandboxed:
        assert "--unsandboxed" in text_of(verdict.refusals)
        return
    assert not verdict.refusals
    argv = list(build_argv(Request(command=command, output_format=output_format, extra=extra),
                           "gemini-helium-low"))
    check_flags_once(argv)


# --- P-22 ------------------------------------------------------------------------------------------------------

EXTRA_TOKENS = st.sampled_from(["a b", "'q'", '"dq"', "$x", "$(id)", "`id`", ";", "&&", "|", ">", "-x", "--foo",
                                "--sandbox=false", "ünï", "日本", "", " ", "a\tb", "\\", "*", "~", "#c", "x=1"])
SKELETON = {"implement": 3, "create": 2, "review": 2}      # words of the slash command before the extra arguments


@settings(**SETTINGS)
@given(extra=st.lists(EXTRA_TOKENS, min_size=1, max_size=5))
def test_tc68_p22_extra_arguments_arrive_unchanged_and_in_order(extra):
    env, root = agy_world()
    done, out = run_dry(["--", *extra])
    assert done.returncode == 0, out
    argv = json.loads(done.stdout)["argv"]
    words = shlex.split(prompt_of(argv))
    assert words[SKELETON["implement"]:] == extra, (prompt_of(argv), extra)
    assert R.started_agents(env) == []


@settings(**SEAM_SETTINGS)
@given(command=st.sampled_from(["implement", "create", "review"]),
       extra=st.lists(EXTRA_TOKENS, max_size=8))
def test_tc68_p22_seam_extra_arguments_arrive_unchanged_and_in_order(command, extra):
    build_argv = seam_of("build_argv")
    argv = list(build_argv(Request(command=command, extra=extra), "gemini-helium-low"))
    words = shlex.split(prompt_of(argv))
    assert words[SKELETON[command]:] == extra, (prompt_of(argv), extra)
    assert words[0].startswith("/spec") and "demo" in words[:2]


# --------------------------------------------------------------------------------------------------------------
# P-23 (TC-68, Task 64): no agent starts after any failed pre-check, or for an unknown harness name (9.3, 9.4)
# The decision seam is the CLI: the real `ck run` as a subprocess against the stand-in `agy`, with the real checks
# broken the way TC-61 breaks them.
# --------------------------------------------------------------------------------------------------------------

import itertools

_COUNTER = itertools.count()
FAILURES = ("unknown-spec", "linked-worktree", "no-agy", "no-plugin", "stale-plugin", "no-node")
BREAKS = {"no-agy": R.break_no_agy, "no-plugin": R.break_no_plugin, "stale-plugin": R.break_stale_plugin,
          "no-node": R.break_no_node, "linked-worktree": R.break_linked_worktree}
HARNESS_NAMES = ["Antigravity", "agy", "claude ", "", "opencode", "ANTIGRAVITY", "antigravity "]


def _world(case: str):
    import agy_helpers as H
    tmp = _WORK / ("p23-%s-%d" % (case, next(_COUNTER)))
    tmp.mkdir(parents=True)
    env = H.agy_env(tmp, source=H.source_copy(tmp))
    done = env.ck(*H.CMD_INSTALL)
    assert done.returncode == 0, "install must work before `ck run` can be tested:\n%s%s" % (done.stdout, done.stderr)
    return env, H.mini_spec(tmp, 2)


def _no_claude_calls(env) -> list:
    log = env.state / "claude-calls.jsonl"
    return log.read_text().splitlines() if log.exists() else []


@settings(**SETTINGS)
@given(failed=st.sets(st.sampled_from(FAILURES), min_size=1))
@example(failed={"unknown-spec"})
@example(failed={"linked-worktree"})
@example(failed={"no-agy"})
@example(failed={"no-plugin"})
@example(failed={"stale-plugin"})
@example(failed={"no-node"})
def test_tc68_p23_no_agent_starts_after_any_failed_precheck(failed):
    env, ms = _world("pre")
    cwd, spec = ms.root, ms.spec
    if "unknown-spec" in failed:
        spec = "nosuchspec"
    # the plugin checks first, the PATH change last: it replaces the whole PATH
    for name in ("stale-plugin", "no-plugin", "no-agy", "linked-worktree", "no-node"):
        if name in failed:
            moved = BREAKS[name](env, ms.root)
            cwd = moved or cwd
    done = env.ck("run", spec, "--harness", "antigravity", cwd=cwd)
    out = done.stdout + done.stderr
    assert done.returncode != 0, "pre-checks %s all failed but the run went on:\n%s" % (sorted(failed), out)
    assert not [c for c in env.invocations() if "-p" in c["argv"] or "--print" in c["argv"]], \
        "an agent was started after the failed pre-checks %s" % (sorted(failed),)
    assert env.agent_calls() == []


@settings(**SETTINGS)
@given(name=st.sampled_from(HARNESS_NAMES))
@example(name="Antigravity")
@example(name="agy")
@example(name="claude ")
@example(name="")
@example(name="opencode")
def test_tc68_p23_no_agent_starts_for_an_unknown_harness_name(name):
    env, ms = _world("name")
    R.stand_in(env, "claude", mode="envelope")
    R.stand_in(env, "agy", mode="delegate")
    done = env.ck("run", ms.spec, "--harness", name, cwd=ms.root)
    out = done.stdout + done.stderr
    assert done.returncode != 0, "--harness %r was accepted:\n%s" % (name, out)
    assert "claude" in out and "antigravity" in out, "the refusal does not list the valid names:\n" + out
    assert not [c for c in env.invocations() if "-p" in c["argv"] or "--print" in c["argv"]], \
        "an agent was started for --harness %r" % (name,)
    assert _no_claude_calls(env) == [], "claude was started for --harness %r" % (name,)
