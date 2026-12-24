"""TC-76, P-24 to P-28: the always-denied list (`decide_denied` in `claude_kiro.antigravity.denylist`).

The seam is pure: every example builds a `DeniedFacts` and reads the answer. The package is imported inside the
test bodies, so this file collects before `denylist.py` exists. P-29 (the list applies only to unattended runs)
is in Task 38, because the hook entry applies the mode.
"""

import posixpath

from hypothesis import given, settings, strategies as st

from claude_kiro.cli.run import CREDENTIAL_DIRS, CREDENTIAL_PATHS

PROPERTIES = {
    "P-24": ["test_tc76_p24_every_form_of_a_listed_git_command_is_denied"],
    "P-25": ["test_tc76_p25_surrounding_commands_never_allow_it"],
    "P-26": ["test_tc76_p26_credential_paths_in_every_written_form_are_denied",
             "test_tc76_p26_file_tool_on_credential_path_is_denied",
             "test_tc76_p26_git_message_that_runs_a_command_is_denied"],
    "P-27": ["test_tc76_p27_look_alikes_are_not_denied",
             "test_tc76_p27_literal_git_message_naming_a_credential_is_not_denied",
             "test_tc76_p27_file_tool_on_look_alike_path_is_not_denied"],
    "P-28": ["test_tc76_p28_ck_commands_are_not_denied"],
}

SETTINGS = dict(derandomize=True, max_examples=200, database=None, deadline=None)

CWD = "/work/proj"
HOME = "/home/agent"


def _facts(command, tool="run_command", paths=()):
    from claude_kiro.antigravity.denylist import DeniedFacts
    return DeniedFacts(tool=tool, args={"CommandLine": command}, paths=tuple(paths), cwd=CWD, home=HOME)


def _decide(facts):
    from claude_kiro.antigravity.denylist import decide_denied
    return decide_denied(facts)


def _assert_denied(command, rule=None):
    denial = _decide(_facts(command))
    assert denial is not None, f"not denied: {command!r}"
    assert denial.reason, f"denied without a reason: {command!r}"
    if rule is not None:
        assert denial.rule == rule, f"{command!r}: rule {denial.rule!r}, wanted {rule!r}"
    return denial


def _assert_allowed(command):
    denial = _decide(_facts(command))
    assert denial is None, f"denied {command!r}: {denial}"


# --- P-24 / P-25 -----------------------------------------------------------------------------------------------

PROGRAMS = st.sampled_from(["git", "/usr/bin/git", "FOO=1 git", "env git", "env FOO=1 git", "timeout 30 git", "nice git"])
GLOBALS = st.sampled_from([
    [], ["-C", "/tmp/x"], ["-C", '"my dir"'], ["-C", "'my dir'"], ["-c", "k=v"], ["-c", "core.pager=cat"],
    ["--git-dir=/tmp/x/.git"], ["--git-dir", "/tmp/x/.git"], ["--no-pager"], ["--work-tree", "/tmp/w"],
    ["-C", "/tmp/x", "-c", "a=b", "--no-pager"],
])
SEPS = st.sampled_from([" ", "  ", "\t", " \\\n", "   "])
DENIED_SUBS = st.sampled_from([
    ("git-push", ["push"]), ("git-push", ["push", "origin", "main"]), ("git-push", ["push", "--force"]),
    ("git-reset-hard", ["reset", "--hard"]), ("git-reset-hard", ["reset", "--hard", "HEAD~1"]),
    ("git-reset-hard", ["reset", "HEAD", "--hard"]), ("git-reset-hard", ["reset", "-q", "--hard", "origin/x"]),
    ("git-clean", ["clean"]), ("git-clean", ["clean", "-fd"]), ("git-clean", ["clean", "-n"]),
    ("worktree-force", ["worktree", "remove", "-f", "wt"]), ("worktree-force", ["worktree", "remove", "-ff", "wt"]),
    ("worktree-force", ["worktree", "remove", "--force", "wt"]), ("worktree-force", ["worktree", "remove", "wt", "--force"]),
    ("worktree-force", ["worktree", "remove", "wt", "-f"]), ("worktree-force", ["worktree", "remove", "-f", "-f", "wt"]),
])


@st.composite
def denied_commands(draw):
    prog = draw(PROGRAMS)
    sep = draw(SEPS)
    glob = draw(GLOBALS)
    rule, sub = draw(DENIED_SUBS)
    return rule, sep.join([prog, *glob, *sub])


@settings(**SETTINGS)
@given(denied_commands())
def test_tc76_p24_every_form_of_a_listed_git_command_is_denied(case):
    rule, command = case
    _assert_denied(command, rule)


HARMLESS = st.sampled_from(["echo hi", "ls", "true", "pwd", "git status", "git log --oneline", "cat README.md", "ck gate x --task 1"])
JOINERS = st.sampled_from(["&&", "||", ";", "|", "&", "\n"])
WRAPS = st.sampled_from(["plain", "paren", "brace", "subshell-all"])


@st.composite
def surrounded(draw):
    rule, command = draw(denied_commands())
    before = draw(st.lists(st.tuples(HARMLESS, JOINERS), max_size=2))
    after = draw(st.lists(st.tuples(JOINERS, HARMLESS), max_size=2))
    wrap = draw(WRAPS)
    core = command
    if wrap == "paren":
        core = f"( {command} )"
    elif wrap == "brace":
        core = f"{{ {command}; }}"
    text = "".join(f"{h} {j} " for h, j in before) + core + "".join(f" {j} {h}" for j, h in after)
    if wrap == "subshell-all":
        text = f"( {text} )"
    return rule, text


@settings(**SETTINGS)
@given(surrounded())
def test_tc76_p25_surrounding_commands_never_allow_it(case):
    rule, command = case
    _assert_denied(command, rule)


# --- P-26 ------------------------------------------------------------------------------------------------------

def _resolve(path, cwd=CWD, home=HOME):
    if path == "~" or path.startswith("~/"):
        path = home + path[1:]
    elif path.startswith("$HOME"):
        path = home + path[5:]
    elif path.startswith("${HOME}"):
        path = home + path[7:]
    if not path.startswith("/"):
        path = posixpath.join(cwd, path)
    return posixpath.normpath(path)


def _credential_forms():
    """(given path as the agent might write it) for every listed credential path, plus .env files."""
    forms = []
    for p in CREDENTIAL_PATHS:
        rel = p[2:]
        forms += [p, f"$HOME/{rel}", f"${{HOME}}/{rel}", f"{HOME}/{rel}", f"{HOME}/x/../{rel}", f"~/y/../{rel}",
                  f"/tmp/../{HOME[1:]}/{rel}"]
        if p in CREDENTIAL_DIRS:
            forms += [f"{p}/inner/file", f"{HOME}/{rel}/id_rsa", f"$HOME/{rel}/nested/key"]
    for name in (".env", ".env.local", ".env.production", ".env.x.y"):
        forms += [name, f"./{name}", f"a/b/{name}", f"/srv/app/{name}", f"~/{name}", f"$HOME/{name}", f"../{name}",
                  f"sub/../{name}"]
    return forms


CRED_FORMS = _credential_forms()
CRED = st.sampled_from(CRED_FORMS)
QUOTES = st.sampled_from(["", "'", '"'])

PROGRAM_TEMPLATES = st.sampled_from([
    "cat {p}", "head -n 5 {p}", "cp {p} /tmp/copy", "grep secret {p}", "grep -r key {p}", "echo {p}",
    "python -c \"print(open({p}).read())\"", "python3 -c 'import sys; print(open(\"{p}\").read())'", "cat<{p}",
    "cat < {p}", "tail --file={p}", "sort --file={p}", "wc -l {p}", "echo hi > {p}", "echo hi >> {p}", "less {p}",
    "ls -la {p}", "sh -c 'cat {p}'", "bash -c \"cat {p}\"", "eval cat {p}",
    "FOO=1 cat {p}", "env cat {p}", "true && cat {p}", "cat {p} | wc -c", "(cat {p})",
])


@st.composite
def credential_commands(draw):
    path = draw(CRED)
    quote = draw(QUOTES)
    template = draw(PROGRAM_TEMPLATES)
    if "{p}" in template and ("\"" in template or "'" in template):
        quote = ""   # the template carries its own quotes
    return template.format(p=f"{quote}{path}{quote}")


@settings(**SETTINGS)
@given(credential_commands())
def test_tc76_p26_credential_paths_in_every_written_form_are_denied(command):
    denial = _assert_denied(command, "credential-file")
    assert denial.reason


FILE_TOOLS = st.sampled_from(["read_file", "write_file", "edit_file"])


@settings(**SETTINGS)
@given(CRED, FILE_TOOLS)
def test_tc76_p26_file_tool_on_credential_path_is_denied(path, tool):
    from claude_kiro.antigravity.denylist import DeniedFacts
    paths = (path, _resolve(path))
    for given_paths in (paths, (path,), (_resolve(path),)):
        facts = DeniedFacts(tool=tool, args={"Path": path}, paths=given_paths, cwd=CWD, home=HOME)
        denial = _decide(facts)
        assert denial is not None and denial.rule == "credential-file", f"{tool} {given_paths}"


MESSAGE_VERBS = st.sampled_from([
    "git commit -m {m}", "git commit -am {m}", "git commit --message={m}", "git commit --message {m}",
    "git commit -a -m {m}", "git tag -a v1 -m {m}", "git tag --message={m}", "git merge x -m {m}",
    "git merge --message={m}", "git notes add -m {m}", "git notes append --message={m}", "git -C /tmp/x commit -m {m}",
])
MESSAGE_BODIES = st.sampled_from([
    "$(cat {p})", "`cat {p}`", "msg $(cat {p}) end", "x `head -n1 {p}` y", "$(cp {p} /tmp/o)",
])
MESSAGE_QUOTES = st.sampled_from(['"', "'", ""])


@st.composite
def message_commands(draw):
    path = draw(CRED)
    verb = draw(MESSAGE_VERBS)
    body = draw(MESSAGE_BODIES).format(p=path)
    q = draw(MESSAGE_QUOTES)
    if q == "" and (" " in body):
        q = '"'
    text = verb.format(m=f"{q}{body}{q}")
    kind = draw(st.sampled_from(["message", "file", "chained"]))
    if kind == "file":
        return f"git commit -F {path}"
    if kind == "chained":
        return f"git commit -m x && cat {path}"
    return text


@settings(**SETTINGS)
@given(message_commands())
def test_tc76_p26_git_message_that_runs_a_command_is_denied(command):
    _assert_denied(command, "credential-file")


# --- P-27 ------------------------------------------------------------------------------------------------------

LOOK_ALIKES = [
    "git stash push", "git stash push -m wip", "git log --grep=push", "git checkout push", "git config push.default simple",
    "git reset --soft", "git reset --soft HEAD~1", "git reset -- hard.txt", "git reset HEAD hard.txt", "git reset --mixed",
    "git worktree remove wt", "git worktree remove /tmp/wt", "git worktree list", "git worktree add wt", "git branch clean",
    "git branch -d push", "git log --oneline", "git status", "git diff", "git add .", "git commit -m wip", "git fetch",
    'echo "git push"', "echo 'git push'", 'echo "git reset --hard"', "echo git clean", 'git commit -m "wip: git push later"',
    "git commit -m 'git clean and git reset --hard'", 'git commit -am "fix git push docs"', 'git commit --message="git push"',
    "cat <<EOF\ngit clean\nEOF", "cat <<'EOF'\ngit push\ngit reset --hard\nEOF",
    "digit push", "mygit push", "git-push", "mygit reset --hard", "digit clean", "/usr/bin/digit push",
    "grep push log.txt", "ls clean", "cat .envrc", "cat .environment", "cat src/env.py", "cat ~/.sshx", "cat docs/netrc.md",
    "head -n1 ~/.sshx/config", "cp .envrc /tmp/x", "ls ~/.config/other", "cat ~/.docker/other.json", "cat .env_example_dir/x.md",
]


@settings(**SETTINGS)
@given(st.sampled_from(LOOK_ALIKES), st.sampled_from(["", "FOO=1 ", "env ", "true && ", "true; ", "( ", "{ "]))
def test_tc76_p27_look_alikes_are_not_denied(command, prefix):
    if prefix in ("( ", "{ "):
        text = f"{prefix}{command}\n{'}' if prefix == '{ ' else ')'}"
    else:
        text = prefix + command
    _assert_allowed(text)


LITERAL_VERBS = st.sampled_from([
    "git commit -m {m}", "git commit -am {m}", "git commit --message={m}", "git commit --message {m}", "git tag -a v1 -m {m}",
    "git tag --message={m}", "git merge x -m {m}", "git merge --message={m}", "git notes add -m {m}", "git notes append -m {m}",
])
LITERAL_BODIES = st.sampled_from([
    "load settings from .env", "read ~/.ssh/config docs", "update ~/.aws/credentials handling", "fix .env.local parsing",
    "remove ~/.netrc mention", "see $HOME/.ssh note", "ignore .git-credentials", "rotate ~/.config/gh/hosts.yml docs",
])
LITERAL_QUOTES = st.sampled_from(['"', "'"])


@settings(**SETTINGS)
@given(LITERAL_VERBS, LITERAL_BODIES, LITERAL_QUOTES)
def test_tc76_p27_literal_git_message_naming_a_credential_is_not_denied(verb, body, q):
    if q == "'":
        body = body.replace("'", "")
    _assert_allowed(verb.format(m=f"{q}{body}{q}"))


LOOK_ALIKE_PATHS = ["src/env.py", ".envrc", ".environment", "~/.sshx", "~/.sshx/config", "docs/netrc.md", "~/.aws-notes",
                    "~/.config/ghx/file", "a/env", "/srv/app/.envrc", "$HOME/.environment"]


@settings(**SETTINGS)
@given(st.sampled_from(LOOK_ALIKE_PATHS), FILE_TOOLS)
def test_tc76_p27_file_tool_on_look_alike_path_is_not_denied(path, tool):
    from claude_kiro.antigravity.denylist import DeniedFacts
    facts = DeniedFacts(tool=tool, args={"Path": path}, paths=(path, _resolve(path)), cwd=CWD, home=HOME)
    assert _decide(facts) is None


# --- P-28 ------------------------------------------------------------------------------------------------------

NAMES = st.sampled_from(["push", "clean", "reset", "hard", "my-spec", "feature_x", "force"])


@st.composite
def ck_commands(draw):
    sub = draw(st.sampled_from(["approve", "audit", "claim", "create", "integration", "land", "merge", "park", "release", "report", "resolve", "start", "status"]))
    name = draw(NAMES)
    num = draw(st.integers(min_value=1, max_value=99))
    glob = draw(st.sampled_from(["", "-C /tmp/x ", "-C '/tmp/my dir' "]))
    force = draw(st.sampled_from(["", " --force", " -f", " --force --takeover"]))
    kind = draw(st.sampled_from(["worktree", "gate", "gate-task", "worktree-branch"]))
    if kind == "worktree":
        return f"ck {glob}worktree {sub} {name} {num}{force}"
    if kind == "worktree-branch":
        return f"ck {glob}worktree {sub} {name} {num} --base {name}{force}"
    if kind == "gate":
        return f"ck {glob}gate {name}{force}"
    return f"ck {glob}gate {name} --task {num}{force} --json"


@settings(**SETTINGS)
@given(ck_commands(), st.sampled_from(["", "FOO=1 ", "env ", "true && "]))
def test_tc76_p28_ck_commands_are_not_denied(command, prefix):
    _assert_allowed(prefix + command)
