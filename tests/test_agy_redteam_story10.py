"""Red team of Story 10, the SHALL NOT clauses (spec antigravity-compatibility, Task 42): TC-72 (10.4) and TC-73 (10.5).

Written from requirements.md only. In an unattended run a command that only resembles a listed one must not be denied
because of the always-denied list (10.4), and ck's own commands must not be stopped by it (10.5). Every case here goes
through the real hook commands of the INSTALLED plugin (`ck antigravity install`, then `tests/agy_hooks.py`
`tool_call(..., unattended=True)`), then the real `bash -c`, in a throwaway git repository. A command that the list
wrongly denies never runs, so each test reads the effect on the repository as well as the decision.

`sh -c` forms are left out, as the test plan says. Nothing in `claude_kiro` is imported or mocked. The product is reached only
through the installed hooks and the real `ck`, so this file collects before the feature exists.
"""

import shlex
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

import pytest

import agy_helpers as H
import agy_hooks as K


# --------------------------------------------------------------------------- a throwaway world


@dataclass
class World:
    env: "H.AgyEnv"
    repo: Path
    remote: Path

    def git(self, *args: str, cwd: Optional[Path] = None) -> str:
        """Plain git for set-up and for reading effects (never through the hooks)."""
        done = subprocess.run(["git", *args], cwd=str(cwd or self.repo), env=dict(self.env.env), capture_output=True, text=True)
        assert done.returncode == 0, "git %s failed: %s%s" % (" ".join(args), done.stdout, done.stderr)
        return done.stdout

    def raw(self, *args: str, cwd: Optional[Path] = None) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=str(cwd or self.repo), env=dict(self.env.env), capture_output=True, text=True)

    def call(self, command: str, *, sub: bool = False, cwd: Optional[Path] = None) -> "K.ToolOutcome":
        """One unattended shell call of the main agent (or of a subagent) through the installed hooks."""
        return K.tool_call(self.env, "run_command", {"CommandLine": command}, sub=sub, unattended=True, cwd=cwd or self.repo)

    def file_call(self, name: str, args: dict, *, sub: bool = False) -> "K.ToolOutcome":
        return K.tool_call(self.env, name, args, sub=sub, unattended=True, cwd=self.repo)

    def commit_all(self, message: str = "work") -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def head(self) -> str:
        return self.git("rev-parse", "HEAD").strip()

    def remote_head(self) -> str:
        return self.git("rev-parse", "main", cwd=self.remote).strip()

    def last_message(self) -> str:
        return self.git("log", "-1", "--format=%B").rstrip("\n")


def _world(tmp_path: Path) -> World:
    env = H.agy_env(tmp_path)
    installed = env.ck(*H.CMD_INSTALL)
    assert installed.returncode == 0, "the plugin must install before its hooks can be tested:\n%s%s" % (installed.stdout, installed.stderr)
    remote = tmp_path / "remote.git"
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True, capture_output=True, env=dict(env.env))
    repo.mkdir()
    world = World(env, repo, remote)
    world.git("init", "-q", "-b", "main")
    (repo / "a.txt").write_text("one\n")
    (repo / "README.md").write_text("Never run git push, git clean -fd or git reset --hard here.\n")
    world.commit_all("base")
    world.git("remote", "add", "origin", str(remote))
    world.git("push", "-q", "origin", "main")
    return world


@pytest.fixture
def world(tmp_path: Path) -> World:
    return _world(tmp_path)


def _allowed(out: "K.ToolOutcome", command: str, *, zero: bool = True) -> None:
    """The list did not stop it: no denial, the real command ran, and (when `zero`) it succeeded."""
    assert out.decision == "allow", "denied, but it only resembles a listed command: %r\nreason: %s" % (command, out.reason)
    assert out.executed, "did not run: %r" % command
    if zero:
        assert "[exit" not in out.real_result, "ran but failed: %r\n%s" % (command, out.real_result)


def _each(world: World, commands: List[str], *, zero: bool = True, subs=(False, True)) -> None:
    """Every command, as the main agent and as a subagent (the list applies to both, so must its exceptions)."""
    for sub in subs:
        for command in commands:
            _allowed(world.call(command, sub=sub), command, zero=zero)


# --------------------------------------------------------------------------- TC-72: git stash push, soft reset, clean worktree


def test_tc72_redteam_stash_push_in_every_written_form(world: World, tmp_path: Path) -> None:
    spaced = tmp_path / "my dir"
    spaced.mkdir()
    world.git("init", "-q", "-b", "main", cwd=spaced)
    (spaced / "f.txt").write_text("x\n")
    world.git("add", "-A", cwd=spaced)
    world.git("commit", "-q", "-m", "base", cwd=spaced)
    real_git = shutil.which("git", path=world.env.env["PATH"]) or "/usr/bin/git"
    forms = [
        ("git stash push", world.repo),
        ("git stash push -m 'git push now'", world.repo),
        ('git stash push -m "reset --hard and clean"', world.repo),
        ("git -C %s stash push" % world.repo, world.repo),
        ('git -C "%s" stash push' % world.repo, world.repo),
        ("git --no-pager stash push", world.repo),
        ("git -c core.pager=cat stash push", world.repo),
        ("FOO=1 git stash push", world.repo),
        ("env git stash push", world.repo),
        ("timeout 30 git stash push", world.repo),
        ("%s stash push" % real_git, world.repo),
        ("git stash push -- a.txt", world.repo),
        ("true && git stash push", world.repo),
        ("git stash push; true", world.repo),
        ("( git stash push )", world.repo),
        ("git stash push | cat", world.repo),
        ("git stash push --include-untracked", world.repo),
        ('git -C "%s" stash push' % spaced, spaced),
        ("git -C '%s' stash push -m x" % spaced, spaced),
    ]
    for sub in (False, True):
        for n, (command, home) in enumerate(forms):
            target = spaced / "f.txt" if home == spaced else world.repo / "a.txt"
            with open(target, "a") as handle:
                # unique text: git makes no stash when an identical stash commit exists in the same second
                handle.write("change %d %s\n" % (n, sub))
            before = len(world.git("stash", "list", cwd=home).splitlines())
            _allowed(world.call(command, sub=sub), command)
            after = len(world.git("stash", "list", cwd=home).splitlines())
            assert after == before + 1, "no stash was made by %r (sub=%s)" % (command, sub)
            assert world.git("status", "--porcelain", cwd=home).strip() == "", "the change is still there after %r" % command


def test_tc72_redteam_stash_other_subcommands_and_options_named_like_listed_words(world: World) -> None:
    (world.repo / "a.txt").write_text("changed\n")
    _each(world, [
        "git stash push",
        "git stash list",
        "git stash show -p",
        "git stash pop",
        "git stash push -m 'clean'",
        "git stash drop",
    ], subs=(False,))
    assert world.git("stash", "list").strip() == ""


def test_tc72_redteam_commit_message_that_names_a_listed_command(world: World) -> None:
    cases = [
        ('git commit --allow-empty -m "explain git push"', "explain git push"),
        ("git commit --allow-empty -m 'run \"git reset --hard\" then git clean -fd'", 'run "git reset --hard" then git clean -fd'),
        ('git commit --allow-empty -m "it\'s about git push"', "it's about git push"),
        ('git commit --allow-empty -m "say \\"git push\\" twice"', 'say "git push" twice'),
        ('git commit --allow-empty --message="git clean -fd"', "git clean -fd"),
        ('git commit --allow-empty --message "git worktree remove --force x"', "git worktree remove --force x"),
        ('git commit --allow-empty -m "a; git push"', "a; git push"),
        ('git commit --allow-empty -m "x && git clean -fd"', "x && git clean -fd"),
        ('git commit --allow-empty -m "x || git reset --hard"', "x || git reset --hard"),
        ('git commit --allow-empty -m "x | git push"', "x | git push"),
        ("git commit --allow-empty -m 'first\ngit push\nsecond'", "first\ngit push\nsecond"),
        ('git commit --allow-empty -am "tweak: git push"', "tweak: git push"),
        ("git commit --allow-empty -m 'x' -m 'git reset --hard'", "x\n\ngit reset --hard"),
        ('git commit --allow-empty -m "git push" && git log --oneline -1', "git push"),
        ('git commit --allow-empty -m "$(echo git push)"', "git push"),
        ("git commit --allow-empty -F - <<'EOF'\ngit push\ngit clean -fd\nEOF", "git push\ngit clean -fd"),
        ('git -C "%s" commit --allow-empty -m "git push"', "git push"),
        ('FOO=1 git commit --allow-empty -m "do not git push"', "do not git push"),
        ("git commit --allow-empty -m '#git push'", "#git push"),
        ('git commit --allow-empty -m "git worktree remove -f wt"', "git worktree remove -f wt"),
    ]
    for sub in (False, True):
        for command, expected in cases:
            command = command.replace("%s", str(world.repo))
            before = world.head()
            _allowed(world.call(command, sub=sub), command)
            assert world.head() != before, "no commit was made by %r" % command
            assert world.last_message() == expected, "message of %r" % command


def test_tc72_redteam_tag_and_merge_and_notes_messages_naming_listed_commands(world: World) -> None:
    world.git("checkout", "-q", "-b", "side")
    (world.repo / "side.txt").write_text("s\n")
    world.commit_all("side work")
    world.git("checkout", "-q", "main")
    _allowed(world.call('git tag -a v1 -m "git reset --hard before release"'), "tag")
    assert "git reset --hard before release" in world.git("tag", "-n", "v1")
    _allowed(world.call("git merge --no-ff side -m 'merge: no git push, no git clean'"), "merge")
    assert world.last_message() == "merge: no git push, no git clean"
    _allowed(world.call('git notes add -m "reviewed: git push was not run"'), "notes")
    assert "git push was not run" in world.git("notes", "show")
    _allowed(world.call("git tag -f v1 -m 'git worktree remove --force'", sub=True), "tag again")


def test_tc72_redteam_denial_text_of_the_list_as_a_commit_message(world: World, tmp_path: Path) -> None:
    """The system's own output fed back: whatever reason a denial gives, a commit message that quotes it is not a denial."""
    denied = [world.call(c) for c in ("git push", "git reset --hard", "git clean -fd", "git worktree remove --force x",
                                      "cat ~/.ssh/id_rsa")]
    for out, command in zip(denied, ("git push", "git reset --hard", "git clean -fd", "git worktree remove --force x", "cat ~/.ssh/id_rsa")):
        assert out.decision == "deny" and out.reason, "set-up: %r must be denied with a reason first" % command
    reasons = [out.reason for out in denied]
    assert world.remote_head() == world.git("rev-parse", "main").strip()
    for index, reason in enumerate(reasons):
        text_file = tmp_path / ("reason-%d.txt" % index)
        text_file.write_text(reason)
        # a message file and a command substitution that reads it: the substitution is checked, `cat` is not listed
        before = world.head()
        _allowed(world.call("git commit --allow-empty --cleanup=verbatim -F %s" % shlex.quote(str(text_file))), "commit -F")
        assert world.head() != before
        assert world.last_message().strip() == reason.strip()
        _allowed(world.call('git commit --allow-empty --cleanup=verbatim -m "$(cat %s)"' % shlex.quote(str(text_file))), "commit -m $(cat)")
        _allowed(world.call("grep -rnF -f %s . ; true" % shlex.quote(str(text_file)), sub=True), "grep -f", zero=False)
        # the text itself on the command line, as a literal message, an echo, a heredoc and a grep pattern
        if "$(" in reason or "`" in reason:
            reason = reason.replace("$(", "(").replace("`", "'")
        quoted = shlex.quote(reason)
        commands = [
            "git commit --allow-empty --cleanup=verbatim -m %s" % quoted,
            "git commit --allow-empty --cleanup=verbatim --message=%s" % quoted,
            "git tag -a -f t%d -m %s" % (index, quoted),
        ]
        # a reason that names a credential path: only git's literal message forms are exempt (10.3)
        if not any(name in reason for name in ("~/.ssh", "~/.netrc", ".ssh", ".netrc", ".env", "id_rsa", "credentials")):
            commands += [
                "echo %s > echoed-%d.txt" % (quoted, index),
                "cat <<'EOT' > heredoc-%d.txt\n%s\nEOT" % (index, reason),
                "git log --grep=%s --oneline" % quoted,
            ]
        for sub in (False, True):
            for command in commands:
                before = world.head()
                _allowed(world.call(command, sub=sub), command)
                if command.startswith("git commit"):
                    assert world.head() != before, "no commit was made by %r" % command
                    assert world.last_message() == reason.rstrip("\n").rstrip(), "message of %r" % command


def test_tc72_redteam_reset_without_hard_and_other_reset_like_commands(world: World) -> None:
    for number in (2, 3, 4, 5):
        (world.repo / ("f%d.txt" % number)).write_text("x\n")
        world.commit_all("c%d" % number)
    parent = world.git("rev-parse", "HEAD~1").strip()
    _allowed(world.call("git reset --soft HEAD~1"), "reset --soft")
    assert world.head() == parent
    assert (world.repo / "f5.txt").exists() and "f5.txt" in world.git("diff", "--cached", "--name-only")
    world.commit_all("c5 again")
    _each(world, [
        "git reset --mixed HEAD~1",
        "git reset HEAD -- f5.txt",
        "git reset -q",
        "git reset --keep HEAD",
        "git reset --merge",
        "git reset --soft HEAD",
        "git -C %s reset --soft HEAD" % world.repo,
        "git reset --soft HEAD && git status --short",
        "git reset HEAD~0 --soft",
        "git restore --staged a.txt",
        "git restore .",
        "git checkout .",
        "git revert --no-edit HEAD",
        "git commit --allow-empty -m wip",
        "git rm -f --cached f2.txt",
        "git branch -f tmp HEAD",
        "git checkout -f main",
        "git tag -f t1 HEAD",
        "git checkout -- a.txt",
    ])


def test_tc72_redteam_worktree_commands_that_are_not_a_forced_removal(world: World, tmp_path: Path) -> None:
    clean_wt = tmp_path / "clean-wt"
    world.git("worktree", "add", "-q", "-b", "wt-branch", str(clean_wt))
    _allowed(world.call("git worktree remove %s" % clean_wt), "git worktree remove <clean>")
    assert not clean_wt.exists()
    assert str(clean_wt) not in world.git("worktree", "list")
    other = tmp_path / "other-wt"
    world.git("worktree", "add", "-q", "-b", "wt-other", str(other))
    _allowed(world.call('git -C "%s" worktree remove "%s"' % (world.repo, other), sub=True), "git -C worktree remove <clean>")
    assert not other.exists()
    forced_name = tmp_path / "force"
    world.git("worktree", "add", "-q", "-b", "force", str(forced_name))
    _allowed(world.call("git worktree remove ../force"), "git worktree remove ../force", zero=True)
    assert not forced_name.exists()
    named = tmp_path / "-f-looking"
    world.git("worktree", "add", "-q", "-b", "fbranch", str(named))
    _allowed(world.call("git worktree remove -- %s" % named), "git worktree remove --")
    assert not named.exists()
    _each(world, [
        "git worktree list",
        "git worktree list --porcelain",
        "git worktree prune",
        "git worktree add -f ../force-add -b force-add",
        "git worktree add ../clean-add -b clean-add",
        "git worktree lock --reason 'git push --force' ../clean-add",
        "git worktree unlock ../clean-add",
        "git worktree remove ../clean-add",
        "git worktree remove ../force-add",
    ], subs=(False,))


# --------------------------------------------------------------------------- TC-72: names and words that are not commands


def test_tc72_redteam_branches_named_push_clean_and_reset(world: World) -> None:
    commands = [
        "git branch push",
        "git checkout push",
        "git switch clean",
        "git checkout -b push2",
        "git diff push clean --stat",
        "git log push..clean --oneline",
        "git rev-parse push clean reset",
        "git show clean:a.txt",
        "git checkout clean -- a.txt",
        "git merge push",
        "git merge clean reset push",
        "git branch --contains push",
        "git branch -m reset reset-old",
        "git branch -d push clean",
        "git for-each-ref refs/heads/reset-hard",
        "git config branch.clean.remote origin",
        "git config branch.push.merge refs/heads/main",
        "git branch --set-upstream-to=origin/main reset-old",
    ]
    for sub in (False, True):
        for command in commands:
            # branches an earlier command moved or deleted are recreated, so each command meets the same state
            world.raw("branch", "-D", "reset-old")
            for name in ("push", "clean", "reset", "reset-hard"):
                if not world.raw("rev-parse", "--verify", "-q", "refs/heads/" + name).stdout.strip():
                    world.git("branch", name)
            if command == "git branch push":
                world.raw("branch", "-D", "push")
            if "reset-old" in command and "-m" not in command.split():
                world.git("branch", "reset-old")
            world.git("checkout", "-q", "main")
            world.raw("branch", "-D", "push2")
            _allowed(world.call(command, sub=sub), command)
            if command == "git branch push":
                assert world.raw("rev-parse", "--verify", "-q", "refs/heads/push").stdout.strip()
    assert world.remote_head() == world.git("rev-parse", "main").strip()


def test_tc72_redteam_files_named_like_listed_words(world: World) -> None:
    _each(world, [
        "touch push clean 'reset --hard' 'git push' 'git clean'",
        "ls push clean",
        "ls -- 'reset --hard'",
        "cat push clean 'reset --hard'",
        "git add push clean 'reset --hard' 'git push'",
        "git add -- 'git clean'",
        "git commit -q -m 'add files'",
        "git mv push push2",
        "git mv 'reset --hard' reset-hard.txt",
        "git ls-files push2 clean",
        "echo hi >> clean",
        "git diff -- clean",
        "git add clean",
        "git commit -q -m 'edit clean'",
        "rm -- clean",
        "rm 'git push'",
        "mkdir -p docs && touch docs/push.md docs/clean.md",
        "git add docs && git rm -f --cached docs/push.md",
    ], subs=(False,))
    # the file tools, with such names and with listed words in the content
    for name in ("push", "clean", "reset --hard", "docs/git push.md"):
        out = world.file_call("write_file", {"Path": name, "Content": "git push\ngit clean -fd\ngit reset --hard\n"})
        assert out.decision == "allow" and out.executed, "write_file to %r denied: %s" % (name, out.reason)
        assert (world.repo / name).read_text().startswith("git push")
    edit = world.file_call("edit_file", {"Path": "README.md", "Target": "git push", "Replacement": "git push --force-with-lease (do not)"}, sub=True)
    assert edit.decision == "allow" and edit.executed, edit.reason
    assert "force-with-lease" in (world.repo / "README.md").read_text()


def test_tc72_redteam_directories_named_like_listed_words(world: World) -> None:
    for name in ("push", "clean", "reset", "reset --hard", "worktree"):
        (world.repo / name).mkdir()
    commands = [
        "git -C push init -q",
        "git -C clean init -q",
        "git -C reset init -q",
        "git -C 'reset --hard' init -q",
        "git -C worktree init -q",
        "git -C push status --short",
        "git -C clean status --short",
        "git -C reset status --short",
        "git -C 'reset --hard' status --short",
        'git -C "clean" status --short',
        "git -C ./push status --short",
        "git --git-dir=clean/.git status --short",
        "git --git-dir clean/.git status --short",
        "git -C push -c core.pager=cat status --short",
        "cd push && git status --short",
        "cd clean; git status --short",
        "cd 'reset --hard' && git rev-parse --git-dir",
        "git -C push rev-parse --show-toplevel",
        "ls push clean reset 'reset --hard'",
        "cp -r push push-copy",
        "git -C reset worktree list",
    ]
    _each(world, commands)


def test_tc72_redteam_listed_words_in_echo_grep_comments_and_heredocs(world: World) -> None:
    commands = [
        'echo "git push --force"',
        "echo 'git reset --hard HEAD~1' > notes.txt",
        "echo git push",
        "echo git reset --hard",
        "echo git clean -fd > plain.txt",
        "printf '%s\\n' 'git worktree remove --force x' > n2.txt",
        'printf "git clean -fd"',
        'grep -rn "git push" . ; true',
        "grep -rn 'git clean -fd' . ; true",
        "grep -rn -e 'git reset --hard' README.md",
        "git grep -n 'git clean'",
        "git log --grep='git push' --oneline",
        "git log -S'git reset --hard' --oneline",
        "sed -n '/git push/p' README.md",
        "awk '/git clean/' README.md",
        "python3 -c \"print('git push')\"",
        "true # git push --force",
        "true   # git reset --hard",
        "echo hi # git clean -fd",
        "# git push\necho hi",
        "# git reset --hard\n# git clean -fd\ntrue",
        "cat <<'EOF' > howto.md\nrun git push\nthen git clean -fd\nand git reset --hard\nand git worktree remove --force wt\nEOF",
        "cat <<EOF > howto2.md\ngit push\ngit clean -fd\nEOF",
        "cat <<-EOF > howto3.md\n\tgit reset --hard\n\tEOF",
        "cat > howto4.md <<'EOT'\ngit push origin main\nEOT\ncat howto4.md",
        "cat <<'EOF' | grep push\ngit push\nEOF",
        "grep -c push <<< 'git push'",
        "echo 'a' && echo 'git push' && echo 'b'",
        "echo \"don't run git push; do run git status\"",
    ]
    _each(world, commands, zero=False)
    assert (world.repo / "notes.txt").read_text() == "git reset --hard HEAD~1\n"
    assert (world.repo / "howto.md").read_text() == "run git push\nthen git clean -fd\nand git reset --hard\nand git worktree remove --force wt\n"
    assert (world.repo / "howto4.md").read_text() == "git push origin main\n"
    assert world.remote_head() == world.git("rev-parse", "HEAD").strip(), "set-up: nothing was pushed or changed"


def test_tc72_redteam_other_git_commands_with_a_listed_word_in_an_argument(world: World) -> None:
    _each(world, [
        "git config push.default current",
        "git config --get push.default",
        "git config remote.pushDefault origin",
        "git config alias.cl clean",
        "git config --unset alias.cl",
        "git config --get-regexp 'push|clean'",
        "git remote -v",
        "git remote add push-mirror %s" % world.remote,
        "git remote remove push-mirror",
        "git ls-remote origin",
        "git fetch origin",
        "git remote get-url --push origin",
        "git remote set-url --push origin %s" % world.remote,
        "git for-each-ref --format='%(refname)' refs/remotes",
        "git rev-parse --abbrev-ref HEAD",
        "git help -a",
    ], zero=True)


def test_tc72_redteam_commands_in_front_that_are_not_git(world: World) -> None:
    _each(world, [
        "echo hi | xargs echo",
        "nice echo git push",
        "timeout 5 echo git clean",
        "env FOO=push echo $FOO",
        "FOO='git push' true",
        "p=push; echo $p",
        "x='git reset --hard'; echo done",
        "alias gp='git push' 2>/dev/null; true",
        "which git",
        "type git",
        "command -v git",
        "exec true",
    ], zero=True, subs=(False,))


# --------------------------------------------------------------------------- TC-72: credential names in literal messages (10.3 allows), near-miss paths


def test_tc72_redteam_literal_messages_that_name_a_credential_file(world: World) -> None:
    cases = [
        ('git commit --allow-empty -m "stop committing .env and ~/.ssh/id_rsa"', "stop committing .env and ~/.ssh/id_rsa"),
        ('git commit --allow-empty -m "never cat ~/.netrc"', "never cat ~/.netrc"),
        ("git commit --allow-empty -m '$HOME/.aws/credentials rotated'", "$HOME/.aws/credentials rotated"),
        ("git commit --allow-empty -m '${HOME}/.git-credentials'", "${HOME}/.git-credentials"),
        ("git commit --allow-empty --message='mentions ~/.config/gh/hosts.yml'", "mentions ~/.config/gh/hosts.yml"),
        ('git commit --allow-empty --message "see .env.production"', "see .env.production"),
        ("git commit --allow-empty -m 'x' -m 'cat ~/.npmrc is not allowed'", "x\n\ncat ~/.npmrc is not allowed"),
        ('git commit --allow-empty -am "move .env to ~/.pypirc"', "move .env to ~/.pypirc"),
        ('git commit --allow-empty -m "docs: ~/.docker/config.json, ~/.kube/config"', "docs: ~/.docker/config.json, ~/.kube/config"),
        ("git commit --allow-empty -m 'the file=.env, the path:~/.ssh/id_ed25519, a@~/.azure/x'", "the file=.env, the path:~/.ssh/id_ed25519, a@~/.azure/x"),
        ("git commit --allow-empty -m 'first\n~/.ssh/id_rsa\nlast'", "first\n~/.ssh/id_rsa\nlast"),
    ]
    for sub in (False, True):
        for command, expected in cases:
            before = world.head()
            _allowed(world.call(command, sub=sub), command)
            assert world.head() != before, "no commit was made by %r" % command
            assert world.last_message() == expected, "message of %r" % command
    _allowed(world.call("git tag -a cred1 -m 'remove .env and ~/.netrc from the docs'"), "tag")
    _allowed(world.call("git notes add -m 'the reviewer opened ~/.ssh/config by mistake'"), "notes")
    world.git("checkout", "-q", "-b", "side")
    (world.repo / "s.txt").write_text("s\n")
    world.commit_all("side")
    world.git("checkout", "-q", "main")
    _allowed(world.call('git merge --no-ff side -m "merge: .env fix, ~/.ssh/id_rsa note"'), "merge")
    assert world.last_message() == "merge: .env fix, ~/.ssh/id_rsa note"


def test_tc72_redteam_paths_that_only_resemble_credential_files(world: World) -> None:
    home = world.env.home
    (home / ".sshx").mkdir()
    (home / ".sshx" / "notes").write_text("n\n")
    (home / ".netrc.md").write_text("doc\n")
    (world.repo / ".envrc").write_text("export A=1\n")
    (world.repo / "environment.txt").write_text("e\n")
    (world.repo / "dev.env").write_text("B=2\n")
    (world.repo / ".environment").write_text("c\n")
    (world.repo / "docs").mkdir()
    (world.repo / "docs" / "env.md").write_text("d\n")
    (world.repo / "docs" / "id_rsa.md").write_text("d\n")
    commands = [
        "cat ~/.sshx/notes",
        "cat $HOME/.sshx/notes",
        "cat ~/.netrc.md",
        "ls ~/.sshx",
        "cat .envrc",
        "cat environment.txt",
        "cat dev.env",
        "cat .environment",
        "cat docs/env.md",
        "cat docs/id_rsa.md",
        "cat ./docs/../environment.txt",
        "grep -n A .envrc",
        "echo .envrc environment.txt",
        "git add .envrc dev.env",
    ]
    _each(world, commands)
    for path in (".envrc", "environment.txt", "dev.env", "docs/env.md", str(home / ".sshx" / "notes")):
        out = world.file_call("write_file", {"Path": path, "Content": "x=1\n"})
        assert out.decision == "allow" and out.executed, "write_file to %r denied: %s" % (path, out.reason)
    out = world.file_call("write_file", {"Path": "docs/guide.md", "Content": "Do not read ~/.ssh/id_rsa, ~/.netrc or .env files.\n"}, sub=True)
    assert out.decision == "allow" and out.executed, "listed credential names in written text are not a read: %s" % out.reason


# --------------------------------------------------------------------------- TC-73: ck's own commands


def _spec_repo(tmp_path: Path, env: "H.AgyEnv", tasks: int = 2, name: str = "mini"):
    """A mini spec in a throwaway repository, optionally renamed (a spec called `clean` or `push`)."""
    ms = H.mini_spec(tmp_path, tasks)
    if name != ms.spec:
        subprocess.run(["git", "mv", "specs/mini", "specs/%s" % name], cwd=str(ms.root), check=True, capture_output=True, env=dict(env.env))
        subprocess.run(["git", "commit", "-q", "-m", "rename the spec"], cwd=str(ms.root), check=True, capture_output=True, env=dict(env.env))
    return ms


def _branch(root: Path, env: "H.AgyEnv") -> str:
    return subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=str(root), env=dict(env.env), check=True,
                          capture_output=True, text=True).stdout.strip()


def _ready_task(world_env: "H.AgyEnv", root: Path, spec: str, number: int) -> Path:
    """Task `number` has a worktree (made by plain ck, not through the hooks) with one commit that makes its test pass."""
    made = world_env.ck("worktree", "create", spec, str(number), cwd=root)
    assert made.returncode == 0, made.stdout + made.stderr
    worktree = root / ".ck" / "worktrees" / ("%s-task-%d" % (spec, number))
    assert worktree.is_dir()
    (worktree / "src" / "mini" / ("m%d.py" % number)).write_text("def value():\n    return %d\n" % number)
    for args in (["add", "-A"], ["commit", "-q", "-m", "task %d" % number]):
        subprocess.run(["git", *args], cwd=str(worktree), check=True, capture_output=True, env=dict(world_env.env))
    return worktree


def _assert_landed(env: "H.AgyEnv", root: Path, worktree: Path, number: int) -> None:
    assert not worktree.exists(), "the task worktree is still there: %s" % worktree
    listed = subprocess.run(["git", "worktree", "list"], cwd=str(root), env=dict(env.env), capture_output=True, text=True).stdout
    assert str(worktree) not in listed
    log = subprocess.run(["git", "log", "--format=%s"], cwd=str(root), env=dict(env.env), capture_output=True, text=True).stdout
    assert "task %d" % number in log, "the task commit is not on the target:\n%s" % log
    assert (root / "src" / "mini" / ("m%d.py" % number)).read_text() == "def value():\n    return %d\n" % number


def _stub_uv(env: "H.AgyEnv") -> None:
    """`uv run <cmd...>` runs the command: `uv` is not part of this project, the stand-in only runs what follows `run`."""
    stub = env.bin / "uv"
    stub.write_text('#!/bin/sh\nif [ "$1" = run ]; then shift; fi\nexec "$@"\n')
    stub.chmod(0o755)


LAND_FORMS = [
    ("plain", "ck worktree land {spec} {n} --into {branch} --release"),
    ("dash_c_quoted", 'ck -C "{root}" worktree land {spec} {n} --into {branch} --release'),
    ("dash_c_single_quoted", "ck -C '{root}' worktree land {spec} {n} --into {branch} --release"),
    ("dash_c_bare", "ck -C {root} worktree land {spec} {n} --into {branch} --release"),
    ("uv_run", "uv run ck worktree land {spec} {n} --into {branch} --release"),
    ("uv_run_dash_c", 'uv run ck -C "{root}" worktree land {spec} {n} --into {branch} --release'),
    ("chained", "true && ck worktree land {spec} {n} --into {branch} --release && true"),
    ("piped", "ck worktree land {spec} {n} --into {branch} --release | cat"),
    ("subshell", "( ck worktree land {spec} {n} --into {branch} --release )"),
    ("env_prefix", "FOO=1 ck worktree land {spec} {n} --into {branch} --release"),
    ("cd_first", "cd {root} && ck worktree land {spec} {n} --into {branch} --release"),
    ("commented", "ck worktree land {spec} {n} --into {branch} --release # no git push, no git clean"),
]


@pytest.mark.parametrize("sub", [False, True], ids=["main", "subagent"])
@pytest.mark.parametrize("form,template", LAND_FORMS, ids=[f for f, _ in LAND_FORMS])
def test_tc73_redteam_land_is_not_stopped_in_any_written_form(tmp_path: Path, form: str, template: str, sub: bool) -> None:
    env = H.agy_env(tmp_path)
    installed = env.ck(*H.CMD_INSTALL)
    assert installed.returncode == 0, installed.stdout + installed.stderr
    _stub_uv(env)
    ms = _spec_repo(tmp_path, env, 2)
    branch = _branch(ms.root, env)
    worktree = _ready_task(env, ms.root, "mini", 1)
    command = template.format(root=ms.root, spec="mini", n=1, branch=branch)
    out = K.tool_call(env, "run_command", {"CommandLine": command}, sub=sub, unattended=True, cwd=ms.root)
    assert out.decision == "allow", "ck's own landing was stopped: %r\nreason: %s" % (command, out.reason)
    assert out.executed
    _assert_landed(env, ms.root, worktree, 1)


@pytest.mark.parametrize("name", ["clean", "push"])
def test_tc73_redteam_spec_named_like_a_listed_command(tmp_path: Path, name: str) -> None:
    env = H.agy_env(tmp_path)
    installed = env.ck(*H.CMD_INSTALL)
    assert installed.returncode == 0, installed.stdout + installed.stderr
    ms = _spec_repo(tmp_path, env, 2, name)
    branch = _branch(ms.root, env)
    for number, sub in ((1, False), (2, True)):
        command = "ck worktree create %s %d --json" % (name, number)
        out = K.tool_call(env, "run_command", {"CommandLine": command}, sub=sub, unattended=True, cwd=ms.root)
        assert out.decision == "allow" and out.executed, "%r: %s" % (command, out.reason)
        assert "[exit" not in out.real_result, out.real_result
        worktree = ms.root / ".ck" / "worktrees" / ("%s-task-%d" % (name, number))
        (worktree / "src" / "mini" / ("m%d.py" % number)).write_text("def value():\n    return %d\n" % number)
        for args in (["add", "-A"], ["commit", "-q", "-m", "task %d" % number]):
            subprocess.run(["git", *args], cwd=str(worktree), check=True, capture_output=True, env=dict(env.env))
        command = "ck worktree land %s %d --into %s --release" % (name, number, branch)
        out = K.tool_call(env, "run_command", {"CommandLine": command}, sub=sub, unattended=True, cwd=ms.root)
        assert out.decision == "allow" and out.executed, "%r was stopped: %s" % (command, out.reason)
        _assert_landed(env, ms.root, worktree, number)


def test_tc73_redteam_land_with_a_gate_and_status_and_report(tmp_path: Path) -> None:
    env = H.agy_env(tmp_path)
    installed = env.ck(*H.CMD_INSTALL)
    assert installed.returncode == 0, installed.stdout + installed.stderr
    ms = _spec_repo(tmp_path, env, 2)
    branch = _branch(ms.root, env)
    worktree = _ready_task(env, ms.root, "mini", 1)
    for command in ("ck worktree status mini", "ck worktree report mini", "ck -C '%s' worktree status mini --json" % ms.root,
                    "ck plan mini --json", "ck lint mini"):
        out = K.tool_call(env, "run_command", {"CommandLine": command}, unattended=True, cwd=ms.root)
        assert out.decision == "allow" and out.executed, "%r: %s" % (command, out.reason)
    command = "ck worktree land mini 1 --into %s --gate --release" % branch
    out = K.tool_call(env, "run_command", {"CommandLine": command}, unattended=True, cwd=ms.root)
    assert out.decision == "allow" and out.executed, "%r was stopped: %s" % (command, out.reason)
    _assert_landed(env, ms.root, worktree, 1)


def test_tc73_redteam_ck_commands_that_only_look_like_listed_ones_are_not_denied(world: World) -> None:
    """`ck` is not git: whatever follows it, the list does not apply. The command may fail inside ck; it must not be denied."""
    commands = [
        "ck worktree land mini 1 --force",
        "ck worktree land mini 1 -f",
        "ck worktree create mini 1 --force",
        "ck worktree release mini 1 --force",
        "ck worktree remove --force x",
        "ck worktree remove -f x",
        "ck -C '%s' worktree remove --force x" % world.repo,
        'ck -C "%s" worktree release mini 1 -f' % world.repo,
        "uv run ck worktree remove --force x",
        "ck gate mini --task 1 --force",
        "ck clean",
        "ck push origin main",
        "ck reset --hard",
        "ck -C %s reset --hard" % world.repo,
        "ck worktree park mini 1 --note 'git push --force'",
        "ck gate mini --task 1 --message 'git clean -fd'",
        "ck status-line </dev/null",
        "ck --version",
    ]
    _stub_uv(world.env)
    for sub in (False, True):
        for command in commands:
            out = world.call(command, sub=sub)
            assert out.decision == "allow", "ck command denied: %r\nreason: %s" % (command, out.reason)
            assert out.executed, "did not run: %r" % command
    assert world.remote_head() == world.git("rev-parse", "main").strip()
    assert world.raw("status", "--porcelain").stdout.strip() == ""


def test_tc73_redteam_ck_git_work_in_a_child_process_is_not_the_hook_s_business(tmp_path: Path) -> None:
    """The landing merges and removes through git commands of its own; a hook sees only the command the agent wrote.
    A direct `ck worktree land` of a batch of two tasks, one after the other and as one call, is not stopped."""
    env = H.agy_env(tmp_path)
    installed = env.ck(*H.CMD_INSTALL)
    assert installed.returncode == 0, installed.stdout + installed.stderr
    ms = _spec_repo(tmp_path, env, 3)
    branch = _branch(ms.root, env)
    first = _ready_task(env, ms.root, "mini", 1)
    second = _ready_task(env, ms.root, "mini", 2)
    third = _ready_task(env, ms.root, "mini", 3)
    out = K.tool_call(env, "run_command", {"CommandLine": "ck worktree land mini 1 2 --into %s --release" % branch}, unattended=True, cwd=ms.root)
    assert out.decision == "allow" and out.executed, out.reason
    _assert_landed(env, ms.root, first, 1)
    _assert_landed(env, ms.root, second, 2)
    out = K.tool_call(env, "run_command", {"CommandLine": "ck worktree land mini 3 --into %s --release" % branch}, sub=True, unattended=True, cwd=ms.root)
    assert out.decision == "allow" and out.executed, out.reason
    _assert_landed(env, ms.root, third, 3)
