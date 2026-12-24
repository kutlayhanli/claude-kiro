"""TC-57, P-18: for any branch that changes an Antigravity file able to run commands, landing is refused; for any
branch that does not, this rule does not refuse it.

The decision seam is the protected-path check that `claude_kiro.worktrees` and `claude_kiro.protect` share:
`worktrees.protected_changes` (real git per example, so added, changed, deleted and renamed files are real diffs),
`protect.is_protected` and `protect.refuse_paths`. Product modules are imported inside the test bodies.
"""

import subprocess
import tempfile
from pathlib import Path

from hypothesis import given, settings, strategies as st

PROPERTIES = {"P-18": ["test_tc57_p18_protected_changes_refuses_exactly_agy_files",
                       "test_tc57_p18_agy_paths_are_protected",
                       "test_tc57_p18_near_misses_are_not_protected",
                       "test_tc57_p18_is_protected_and_refuse_paths_agree",
                       "test_tc57_p18_both_protected_lists_are_equal_and_cover_agy_paths",
                       "test_tc57_p18_allow_paths_still_lets_a_named_file_through"]}

PURE = dict(derandomize=True, max_examples=200, database=None, deadline=None)
GIT = dict(derandomize=True, max_examples=40, database=None, deadline=None)

NAMES = st.text(alphabet="abcxyz019-_ äéß世😀", min_size=1, max_size=6).filter(lambda s: s.strip() == s and s not in ("agents",))
EXT = st.sampled_from(["", ".json", ".md", ".py", ".yaml"])
DIRS = st.lists(st.sampled_from(["sub", "a b", "ä", "x", "deep", "世界"]), max_size=3)
AGY_ROOTS = [".agents", ".gemini"]
AGY_KINDS = [("hooks.json",), ("agents", "x.md"), ("skills", "s", "SKILL.md"), ("workflows", "w.md"),
             ("mcp.json",), ("settings.json",), ("config", "plugins", "p", "hooks.json")]


@st.composite
def protected_paths(draw):
    """Antigravity files that can run commands, at the root and nested; `.antigravity-plugin/` only at the root."""
    if draw(st.integers(0, 5)) == 0:
        return ".antigravity-plugin/" + "/".join(draw(st.sampled_from(AGY_KINDS)))
    prefix = "/".join(draw(DIRS))
    rest = "/".join(draw(st.sampled_from(AGY_KINDS)))
    leaf = draw(NAMES) + draw(EXT)
    root = draw(st.sampled_from(AGY_ROOTS))
    parts = [p for p in (prefix, root, rest, leaf if draw(st.booleans()) else "") if p]
    return "/".join(parts)


NEAR_MISSES = ["docs/agents/hooks.json", ".agents.md", "src/agents/x.py", "my.agents/hooks.json", "agents/hooks.json",
               ".geminirc", "gemini/config.json", "my.gemini/x.json", "docs/gemini/x.md", "antigravity-plugin/hooks.json",
               ".antigravity-plugins/x.json", "x.antigravity-plugin/hooks.json", "agents.json", "src/.agent/x.py"]


@st.composite
def plain_paths(draw):
    if draw(st.booleans()):
        return draw(st.sampled_from(NEAR_MISSES))
    prefix = "/".join(draw(DIRS))
    leaf = draw(NAMES) + draw(EXT)
    base = "/".join(p for p in (prefix, leaf) if p)
    if draw(st.booleans()):
        base = draw(st.sampled_from(["docs", "src", "my.agents", "agents", "gemini"])) + "/" + base
    return base


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def _write(root, rel, text):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _commit(root, message):
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)


def _branch_changing(op, path):
    """A real repo whose `feat` branch changes `path` the way `op` says; returns (tmp dir object, root)."""
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name) / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "core.quotepath", "off")
    other = "plain/" + "moved-file.txt"
    _write(root, "README.md", "base\n")
    if op in ("change", "delete", "rename_out"):
        _write(root, path, "one\n")
    if op == "rename_in":
        _write(root, other, "payload that is long enough to be a rename\n" * 5)
    _commit(root, "base")
    _git(root, "checkout", "-q", "-b", "feat")
    if op == "add":
        _write(root, path, "one\n")
    elif op == "change":
        _write(root, path, "two\n")
    elif op == "delete":
        _git(root, "rm", "-q", "--", path)
    elif op == "rename_in":
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        _git(root, "mv", other, path)
    elif op == "rename_out":
        (root / other).parent.mkdir(parents=True, exist_ok=True)
        _git(root, "mv", path, other)
    _commit(root, "change")
    return tmp, root


OPS = ["add", "change", "delete", "rename_in", "rename_out"]


LABELLED = st.one_of(protected_paths().map(lambda p: (p, True)), plain_paths().map(lambda p: (p, False)))


@settings(**GIT)
@given(case=LABELLED, op=st.sampled_from(OPS))
def test_tc57_p18_protected_changes_refuses_exactly_agy_files(case, op):
    from claude_kiro.worktrees import protected_changes

    path, expect = case  # the label comes from the generator, not from the code under test
    tmp, root = _branch_changing(op, path)
    with tmp:
        got = protected_changes(root, "main", "feat")
    assert got == ([path] if expect else []), f"{op} {path!r}: protected_changes returned {got}, expected refusal={expect}"


@settings(**PURE)
@given(path=protected_paths())
def test_tc57_p18_agy_paths_are_protected(path):
    from claude_kiro.protect import is_protected, refuse_paths

    assert is_protected(path), f"{path!r} can run commands in a later session and must be protected"
    assert refuse_paths("refs/heads/integrate/demo", [path], []) == [path]


@settings(**PURE)
@given(path=plain_paths())
def test_tc57_p18_near_misses_are_not_protected(path):
    from claude_kiro.protect import is_protected, refuse_paths

    assert not is_protected(path), f"{path!r} is not an Antigravity file and must not be protected"
    assert refuse_paths("refs/heads/integrate/demo", [path], []) == []


@settings(**PURE)
@given(path=st.one_of(protected_paths(), plain_paths()))
def test_tc57_p18_is_protected_and_refuse_paths_agree(path):
    from claude_kiro.protect import is_protected, refuse_paths

    quoted = '"' + "".join(f"\\{b:03o}" if b > 127 or b == 34 or b == 92 else chr(b) for b in path.encode("utf-8")) + '"'
    for form in (path, quoted):
        assert is_protected(form) == is_protected(path), f"{form!r} and {path!r} are decided differently"
        assert refuse_paths("refs/heads/integrate/demo", [form], []) == ([path] if is_protected(path) else [])
    assert refuse_paths("refs/heads/feat/demo-task-1", [path], []) == [], "only integrate/* refs refuse here"


def test_tc57_p18_both_protected_lists_are_equal_and_cover_agy_paths():
    from claude_kiro import protect, worktrees

    assert tuple(protect.PROTECTED_PATHS) == tuple(worktrees.PROTECTED_PATHS), "the two PROTECTED_PATHS lists differ"
    for pattern in (".agents/**", "**/.agents/**", ".gemini/**", "**/.gemini/**", ".antigravity-plugin/**"):
        assert pattern in worktrees.PROTECTED_PATHS, f"{pattern} is not protected"
    for pattern in (".claude/**", "**/.claude/**", ".mcp.json", "**/.mcp.json", ".githooks/**", ".husky/**",
                    ".git-hooks/**", ".pre-commit-config.yaml", ".envrc", "specs/ck.json"):
        assert pattern in worktrees.PROTECTED_PATHS, f"existing rule {pattern} was dropped"


@settings(**GIT)
@given(path=protected_paths(), op=st.sampled_from(OPS))
def test_tc57_p18_allow_paths_still_lets_a_named_file_through(path, op):
    from claude_kiro.worktrees import protected_changes

    tmp, root = _branch_changing(op, path)
    with tmp:
        assert protected_changes(root, "main", "feat") == [path]
        assert protected_changes(root, "main", "feat", [path]) == []
        assert protected_changes(root, "main", "feat", ["**/.agents/**", ".agents/**", ".gemini/**", "**/.gemini/**",
                                                        ".antigravity-plugin/**"]) == []
