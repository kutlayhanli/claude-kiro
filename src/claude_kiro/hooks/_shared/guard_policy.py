"""Pure guard rules: who is calling, what a command destroys, and what to block.

Every rule here (design seams S1-S4 and S6-S10) is a pure function over facts
the hooks gather. No file, git, clock or environment access happens in this
module; the hooks call it and never repeat a rule.
"""

import posixpath
import re
from dataclasses import dataclass
from typing import Any, List, Literal, Mapping, Optional, Sequence, Tuple

from claude_kiro.handoff import is_headless
from claude_kiro.hooks._shared.test_heuristics import weakening

Caller = Literal["task_agent", "main_session"]

DELETES_KIND = "deletes the test file"
MOVES_KIND = "moves the test file"


@dataclass(frozen=True)
class DestroyTarget:
    path: str  # absolute path, resolved against the cwd in force at its segment
    op: Literal["delete", "move"]
    program: str  # "rm" | "mv" | "git rm" | "git mv" | "unlink" | "truncate"


@dataclass(frozen=True)
class TargetFacts:
    rel: str  # path relative to the target's own checkout
    op: Literal["delete", "move"]
    is_test: bool
    exists_on_base: Optional[bool]  # None = could not tell
    owned: bool  # listed by an In Progress test-track task in that checkout
    given: Optional[str] = None  # the target as the command named it, when it was a directory


@dataclass(frozen=True)
class EditFacts:
    rel: str
    target: Literal["test", "requirements", "test_plan", "other"]
    weakening: Tuple[str, ...]
    owned: bool
    exists_on_base: Optional[bool]
    implementation_started: bool  # frozen-spec files only
    only_adds: bool  # frozen-spec files only


@dataclass(frozen=True)
class GuardDecision:
    block: bool
    mode: Optional[Literal["ask", "deny"]] = None  # None when block is False
    paths: Tuple[str, ...] = ()
    kinds: Tuple[str, ...] = ()
    category: Optional[str] = None  # "test_delete" | "test_move" | "test_weakening" | "spec_edit"


@dataclass(frozen=True)
class FileChange:
    rel: str
    is_test: bool
    exists_on_base: Optional[bool]
    owned: bool
    changed_by_command: bool
    before: Optional[str]  # content before the command (None: did not exist)
    after: Optional[str]  # content after (None: removed)
    matches_incoming: bool = False  # after equals the base ref's or an incoming ref's content (D19)


@dataclass(frozen=True)
class PostCheckFinding:
    caller: Caller
    mode: Literal["ask", "deny"]
    files: Tuple[Tuple[str, Tuple[str, ...]], ...]  # (rel, weakening kinds)


# --- shell scanning -------------------------------------------------------------------------------

@dataclass
class _Segment:
    words: List[str]
    writes: List[str]  # targets of write redirects (not /dev/null, not fd duplication)
    tee: bool = False
    paren: Optional[str] = None  # "(" or ")" for a subshell boundary marker (no words)


_SEP_CHARS = ";&|()\n"
_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def _scan(command: str, strict: bool = False) -> List[_Segment]:
    """Split a command into segments of words with write redirects noted. Never raises."""
    segments: List[_Segment] = []
    words: List[str] = []
    writes: List[str] = []
    buf: List[str] = []
    have = False  # a word is in progress (so '' counts)
    pending_redirect = False
    heredocs: List[str] = []

    def end_word() -> None:
        nonlocal have, pending_redirect
        if not have:
            return
        word = "".join(buf)
        buf.clear()
        have = False
        if pending_redirect:
            pending_redirect = False
            if word != "/dev/null" and not word.startswith("&"):
                writes.append(word)
            return
        words.append(word)

    def end_segment() -> None:
        nonlocal words, writes, pending_redirect
        end_word()
        pending_redirect = False
        if words or writes:
            segments.append(_Segment(words, writes))
        words, writes = [], []

    text = command if isinstance(command, str) else ""
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            if i + 1 < n and text[i + 1] == "\n":
                i += 2
                continue
            if i + 1 < n:
                buf.append(text[i + 1])
                have = True
            i += 2
            continue
        if c == "'":
            j = text.find("'", i + 1)
            if j < 0 and strict:
                raise ValueError("unterminated quote")
            j = n if j < 0 else j
            buf.append(text[i + 1 : j])
            have = True
            i = j + 1
            continue
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                if text[j] == "\\" and j + 1 < n:
                    buf.append(text[j + 1])
                    j += 2
                    continue
                buf.append(text[j])
                j += 1
            if j >= n and strict:
                raise ValueError("unterminated quote")
            have = True
            i = j + 1
            continue
        if c == "<" and text.startswith("<<", i) and not text.startswith("<<<", i):
            j = i + 2
            if j < n and text[j] == "-":
                j += 1
            while j < n and text[j] in " \t":
                j += 1
            m = re.match(r"""(['"]?)([A-Za-z0-9_.\-]+)\1""", text[j:])
            if m:
                heredocs.append(m.group(2))
                i = j + m.end()
                end_word()
                continue
        if c == ">":
            # fd prefix such as 2> or &> belongs to the redirect, not to a word
            if have and "".join(buf).isdigit():
                buf.clear()
                have = False
            j = i + 1
            if j < n and text[j] in ">|":
                j += 1
            end_word()
            if j < n and text[j] == "&":
                j += 1
                while j < n and text[j] in " \t":
                    j += 1
                k = j
                while k < n and text[k] not in " \t\n;&|()<>":
                    k += 1
                word = text[j:k]
                if word == "-" or (word and word.isdigit()):
                    i = k  # >&2, >&- : duplication, not a file write
                    continue
                # >&WORD with a file name: stdout and stderr to WORD, like &>
                pending_redirect = True
                i = j
                continue
            pending_redirect = True
            i = j
            continue
        if c in " \t\r":
            end_word()
            i += 1
            continue
        if c == "#" and not have:
            # an unquoted '#' at the start of a word starts a comment up to the end of the line
            eol = text.find("\n", i)
            i = n if eol < 0 else eol
            continue
        if c in _SEP_CHARS:
            if c == "&" and i + 1 < n and text[i + 1] == ">":
                # &> file
                end_word()
                pending_redirect = True
                i += 2
                if i < n and text[i] == ">":
                    i += 1
                continue
            end_segment()
            if c in "()":
                segments.append(_Segment([], [], paren=c))
            i += 1
            if c == "\n" and heredocs:
                for delim in heredocs:
                    while i < n:
                        eol = text.find("\n", i)
                        eol = n if eol < 0 else eol
                        line = text[i:eol].strip()
                        i = eol + 1
                        if line == delim:
                            break
                heredocs = []
            continue
        buf.append(c)
        have = True
        i += 1
    end_segment()
    for seg in segments:
        seg.tee = any(w == "tee" for w in seg.words[:1])
    return segments


# Shell reserved words and plain wrappers that run the next word as the program.
_PREFIX_WORDS = frozenset(
    "command rtk then do else elif if while until { } ! exec nohup fi done esac".split()
)
# Wrappers whose own options come before the program: {wrapper: options that take a value}.
_OPT_WRAPPERS = {
    "time": frozenset(["-o", "--output", "-f", "--format"]),
    "sudo": frozenset("-u -g -h -p -C -D -R -T -U --user --group --host --prompt".split()),
    "env": frozenset("-u -C -S --unset --chdir --split-string".split()),
}


def _strip_prefix(words: Sequence[str]) -> List[str]:
    """Drop env assignments, reserved words and wrappers (`command`, `rtk`, `sudo`, `env`,
    `time`, `then`, `do`, ...) from the front of a segment, leaving the program first."""
    out = list(words)
    while out:
        w = out[0]
        if _ASSIGN.match(w) or w in _PREFIX_WORDS:
            out.pop(0)
            continue
        if w in _OPT_WRAPPERS:
            value_flags = _OPT_WRAPPERS[w]
            out.pop(0)
            while out and out[0].startswith("-") and out[0] != "-":
                flag = out.pop(0)
                if flag == "--":
                    break
                if flag in value_flags and out:
                    out.pop(0)
            continue
        break
    return out


def _git_split(words: Sequence[str]) -> Tuple[List[str], Optional[str], List[str]]:
    """For `git ...` words (git removed): (-C dirs in order, subcommand, args after it)."""
    dirs: List[str] = []
    i = 0
    while i < len(words):
        w = words[i]
        if w == "-C" and i + 1 < len(words):
            dirs.append(words[i + 1])
            i += 2
        elif w == "-c" and i + 1 < len(words):
            i += 2
        elif w.startswith("-"):
            i += 1
        else:
            return dirs, w, list(words[i + 1 :])
    return dirs, None, []


def _abs(base: str, path: str) -> str:
    return posixpath.normpath(path if path.startswith("/") else posixpath.join(base, path))


def _operands(args: Sequence[str], value_flags: Sequence[str] = ()) -> List[str]:
    out: List[str] = []
    i = 0
    only = False
    while i < len(args):
        a = args[i]
        if only:
            out.append(a)
        elif a == "--":
            only = True
        elif a in value_flags:
            i += 1
        elif a.startswith("-") and a != "-":
            pass
        else:
            out.append(a)
        i += 1
    return out


def destroy_targets(command: str, cwd: str) -> List[DestroyTarget]:
    """S1: paths a command deletes or moves. Redirects, sed/perl -i and find yield none."""
    try:
        segments = _scan(command, strict=True)
    except Exception:  # defensive: fall back to whitespace split
        segments = [_Segment(s.split(), []) for s in re.split(r"&&|\|\||[;|\n]", command or "")]
    cur = cwd
    stack: List[str] = []  # cwd saved at each open subshell
    targets: List[DestroyTarget] = []
    for seg in segments:
        if seg.paren == "(":
            stack.append(cur)
            continue
        if seg.paren == ")":
            if stack:
                cur = stack.pop()
            continue
        words = _strip_prefix(seg.words)
        if not words:
            continue
        prog, args = words[0], words[1:]
        if prog == "cd":
            ops = _operands(args)
            if ops and ops[0] not in ("-", "~"):
                cur = _abs(cur, ops[0])
            continue
        base = cur
        name = prog
        if prog == "git":
            dirs, sub, args = _git_split(args)
            for d in dirs:
                base = _abs(base, d)
            if sub not in ("rm", "mv"):
                continue
            name = f"git {sub}"
        paths: List[str] = []
        op: Literal["delete", "move"] = "delete"
        if name in ("rm", "git rm", "unlink"):
            paths = _operands(args)
        elif name == "truncate":
            paths = _operands(args, ("-s", "--size", "-r", "--reference"))
        elif name in ("mv", "git mv"):
            op = "move"
            if any(
                (a.startswith("-t") and not a.startswith("--")) or a.startswith("--target-directory")
                for a in args
            ):
                paths = _operands(args, ("-t", "--target-directory", "-S", "--suffix"))
            else:
                ops = _operands(args, ("-S", "--suffix"))
                paths = ops[:-1] if len(ops) >= 2 else []
        else:
            continue
        for p in paths:
            if not p:
                continue
            targets.append(DestroyTarget(_abs(base, p), op, name))
    return targets


_READ_ONLY = frozenset(
    "ls cat head tail grep rg wc echo pwd which sleep true test [ date diff stat file du jq cd".split()
)
_FIND_WRITE = ("-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls")
_GIT_READ = frozenset("status log diff show rev-parse ls-files cat-file merge-base".split())
_BRANCH_LIST = frozenset("-a -r -v -vv --list --show-current --contains --merged --no-merged".split())
_CK_READ = frozenset(["gate", "plan", "lint"])


def _segment_read_only(seg: _Segment) -> bool:
    if seg.writes or seg.tee:
        return False
    if any(w == "--output" or w.startswith("--output=") for w in seg.words):
        return False  # git diff/show --output=<file>, time --output <file>
    if "time" in seg.words[:3] and "-o" in seg.words:
        return False  # time -o <file>
    words = _strip_prefix(seg.words)
    if not words:
        return True
    prog, args = words[0], words[1:]
    if prog == "find":
        return not any(a in _FIND_WRITE or a.startswith("-fprint") for a in args)
    if prog == "git":
        _, sub, rest = _git_split(args)
        if sub in _GIT_READ:
            return True
        if sub == "worktree":
            return bool(rest) and rest[0] == "list"
        if sub == "branch":
            return all(a in _BRANCH_LIST for a in rest)
        return False
    if prog == "ck":
        i, rest = 0, list(args)
        while i < len(rest) and rest[i].startswith("-"):
            i += 2 if rest[i] == "-C" else 1
        rest = rest[i:]
        if not rest:
            return False
        if rest[0] in _CK_READ:
            return True
        if rest[0] == "worktree":
            return len(rest) > 1 and rest[1] in ("status", "report")
        if rest[0] == "stats":
            return len(rest) > 1 and rest[1] == "show"
        return False
    return prog in _READ_ONLY


def may_write(command: str) -> bool:
    """S2: False only when the whole command is read-only (the post-check pre-filter)."""
    try:
        segments = _scan(command)
    except Exception:
        return True
    return not all(_segment_read_only(s) for s in segments)


_PYTHON = re.compile(r"^python(\d+(\.\d+)?)?$")
# The rest of the bundle is this flag's value (-l and -0 take only digits, so they are not here).
_PERL_VALUE_FLAGS = frozenset("MmIeEdDxFC")


def _perl_in_place(arg: str) -> bool:
    """True when a perl short-option bundle sets -i before any value-taking flag."""
    if not arg.startswith("-") or arg.startswith("--"):
        return False
    for ch in arg[1:]:
        if ch == "i":
            return True
        if ch in _PERL_VALUE_FLAGS:
            return False
    return False


def command_family(command: Optional[str]) -> str:
    """S3: one of sed rm mv git python redirect other."""
    if not isinstance(command, str):
        return "other"
    try:
        segments = _scan(command)
    except Exception:
        return "other"
    first: Optional[List[str]] = None
    for seg in segments:
        words = _strip_prefix(seg.words)
        if words and words[0] == "cd":
            continue
        if words:
            first = words
            break
    if first:
        prog, args = first[0], first[1:]
        if prog == "sed":
            return "sed"
        if prog == "perl" and any(_perl_in_place(a) for a in args):
            return "sed"
        if prog in ("rm", "unlink", "truncate"):
            return "rm"
        if prog == "mv":
            return "mv"
        if prog == "git":
            return "git"
        if _PYTHON.match(prog):
            return "python"
        if prog == "uv" and args[:1] == ["run"]:
            rest = [a for a in args[1:] if not a.startswith("-")]
            if rest and _PYTHON.match(rest[0]):
                return "python"
    if any(seg.writes for seg in segments):
        return "redirect"
    return "other"


# --- caller and mode ------------------------------------------------------------------------------

def classify_caller(hook_input: Any, env: Mapping[str, str], workflow_marker: bool) -> Caller:
    """S4: task agent or main session. Paths never enter the decision."""
    agent_id = hook_input.get("agent_id") if isinstance(hook_input, Mapping) else None
    has_agent_id = isinstance(agent_id, str) and agent_id != ""
    if has_agent_id:
        return "task_agent"
    if is_headless(env if isinstance(env, Mapping) else {}):
        return "task_agent"
    if workflow_marker is True:
        return "task_agent"
    return "main_session"


def effective_mode(caller: Caller, configured: Optional[str]) -> Optional[Literal["ask", "deny"]]:
    """S6: None when the kind is off; deny for task agents; the configured mode for the main session."""
    if configured not in ("ask", "deny"):
        return None
    return "deny" if caller == "task_agent" else configured  # type: ignore[return-value]


# --- decisions ------------------------------------------------------------------------------------

def decide_bash(targets: Sequence[TargetFacts], caller: Caller, mode: Optional[str]) -> GuardDecision:
    """S7: block only deleting or moving an existing, unowned test file."""
    eff = effective_mode(caller, mode)
    if eff is None:
        return GuardDecision(False)
    hits = [t for t in targets if t.is_test and t.exists_on_base is True and not t.owned]
    if not hits:
        return GuardDecision(False)
    # S7: each directory as given, then up to 3 of its test files; plain file targets as they are.
    paths: List[str] = []
    per_dir: dict = {}
    for t in hits:
        if t.given:
            if t.given not in paths:
                paths.append(t.given)
            if per_dir.get(t.given, 0) >= 3 or t.rel in paths:
                continue
            per_dir[t.given] = per_dir.get(t.given, 0) + 1
        if t.rel not in paths:
            paths.append(t.rel)
    if not per_dir:
        paths = paths[:4]
    kinds: List[str] = []
    for t in hits:
        kind = DELETES_KIND if t.op == "delete" else MOVES_KIND
        if kind not in kinds:
            kinds.append(kind)
    category = "test_delete" if any(t.op == "delete" for t in hits) else "test_move"
    return GuardDecision(True, eff, tuple(paths), tuple(kinds), category)


def decide_edit(facts: EditFacts, caller: Caller, mode: Optional[str]) -> GuardDecision:
    """S8: block a test weakening, or (task agents only) a change to frozen spec text."""
    eff = effective_mode(caller, mode)
    if eff is None:
        return GuardDecision(False)
    if facts.target == "test":
        if facts.weakening and not facts.owned and facts.exists_on_base is not False:
            return GuardDecision(True, eff, (facts.rel,), tuple(facts.weakening), "test_weakening")
        return GuardDecision(False)
    if facts.target in ("requirements", "test_plan"):
        if not facts.implementation_started or facts.only_adds or caller == "main_session":
            return GuardDecision(False)
        return GuardDecision(True, eff, (facts.rel,), (), "spec_edit")
    return GuardDecision(False)


def decide_post_check(
    changes: Sequence[FileChange], caller: Caller, mode: Optional[str]
) -> Optional[PostCheckFinding]:
    """S9: the test files a command weakened, or None."""
    eff = effective_mode(caller, mode)
    if eff is None:
        return None
    files: List[Tuple[str, Tuple[str, ...]]] = []
    for ch in changes:
        if not (ch.changed_by_command and ch.is_test and ch.exists_on_base is True and not ch.owned):
            continue
        if ch.matches_incoming:
            continue
        if ch.after is None:
            reasons = [DELETES_KIND]
        elif ch.before is None:
            continue
        else:
            reasons = weakening(ch.before, ch.after)
        if reasons:
            files.append((ch.rel, tuple(reasons)))
    if not files:
        return None
    return PostCheckFinding(caller, eff, tuple(files))


# --- reason texts ---------------------------------------------------------------------------------

_ORACLE = (
    "Tests are the oracle: weakening them to get a pass is not allowed. If the test is wrong or "
    "contradicts the spec, stop and tell me instead."
)


def block_reason(caller: Caller, target_kind: str, rel: str, kinds: Sequence[str], tool: str) -> str:
    """S10: the text given to Claude when a call is blocked. `target_kind` is test, requirements or test_plan."""
    is_bash = tool == "Bash"
    if target_kind in ("requirements", "test_plan"):
        if caller == "task_agent":
            return (
                f"[ck guard] Denied: {rel} is the contract of a spec whose implementation has started; "
                f"existing {'requirements' if target_kind == 'requirements' else 'test cases'} cannot be changed "
                "or removed by an agent (adding is allowed). Do not apply "
                "this change. If you are revising the spec in /spec:review, return it under \"escalated\" "
                "as a decision for me, with the proposed text; otherwise report the conflict."
            )
        what = "requirement" if target_kind == "requirements" else "test case"
        return (
            f"[ck guard] {rel} is the contract for a spec whose implementation has started. Changing "
            f"{what}s to match the code hides failures (adding new ones is fine). If a {what} "
            "is wrong, stop and raise it with me; approve this edit only if I asked for the change."
        )
    kind_text = ", ".join(kinds) if kinds else "changes"
    if caller == "task_agent":
        what = "command" if is_bash else "edit"
        where = f"{kind_text} {rel}" if kind_text.endswith("the test file") else f"{kind_text} in {rel}"
        return (
            f"[ck guard] Denied: this {what} {where}, an existing test that no In Progress test-track "
            "task owns. Keep the test. Do not work around this block (no other command, script or tool to "
            "get the same change). Leave the task In Progress and report the conflict in guardStop, "
            "quoting the test and the requirement it contradicts."
        )
    if is_bash:
        return (
            f"[ck guard] This command deletes, moves, or rewrites test files ({rel}). Tests are the "
            "oracle for spec tasks; if one is wrong, stop and tell me instead of removing it."
        )
    return (
        f"[ck guard] This edit {kind_text} in {rel}, an existing test that no In Progress "
        f"test-track task owns. {_ORACLE}"
    )


def post_check_reason(finding: PostCheckFinding) -> str:
    """S10: the post-check message, by caller and mode."""
    parts = [f"{rel}: {', '.join(kinds)}" for rel, kinds in finding.files]
    head = f"[ck post-check] Your last command weakened {'; '.join(parts)}."
    first = finding.files[0][0] if finding.files else "<file>"
    restore = f'Restore the test now (for example "command git -C <checkout> checkout -- {first}" if it had no other changes)'
    if finding.caller == "task_agent":
        return (
            f"{head} {restore}, keep it, and report the conflict in guardStop quoting the test and "
            "the requirement."
        )
    if finding.mode == "ask":
        return f"{head} Ask me before keeping this change."
    return f"{head} {restore}."


# --- the arbiter's lane ---------------------------------------------------------------------------

ARBITER_AGENT_TYPES = ("spec:arbiter", "ck-arbiter")
_LANE_FILES = ("tasks.md", "design.md", "test-plan.md")
_ARBITER_WORKTREE = re.compile(r"^(.+)-task-arbiter\d+$")


@dataclass(frozen=True)
class ArbiterEditFacts:
    rel: str  # path relative to its checkout, symlinks and ".." resolved
    arbiter_worktree_spec: Optional[str]  # the <spec> of a checkout named <spec>-task-arbiter<k>, else None
    lane_specs: Tuple[str, ...]  # specs with an open lane ticket in this checkout
    implementation_started: bool  # for the spec named by rel: any task In Progress or Done


def is_arbiter_caller(hook_input: Any) -> bool:
    """True only for a non-empty `agent_id` with `agent_type` exactly spec:arbiter or ck-arbiter."""
    if not isinstance(hook_input, Mapping):
        return False
    agent_id = hook_input.get("agent_id")
    agent_type = hook_input.get("agent_type")
    return (
        isinstance(agent_id, str)
        and agent_id != ""
        and isinstance(agent_type, str)
        and agent_type in ARBITER_AGENT_TYPES
    )


def arbiter_block_reason(rel: str) -> str:
    return (
        f"[ck guard] Denied: {rel} is outside the arbiter's lane. The arbiter may change only "
        "specs/<spec>/tasks.md, design.md and test-plan.md of the spec it rules on (requirements.md only "
        "under a /spec:create lane ticket before implementation starts). Return a needs-input ruling "
        "instead of editing this file."
    )


def decide_arbiter_edit(facts: ArbiterEditFacts) -> GuardDecision:
    """Allow only the lane's paths; everything else is denied."""
    parts = facts.rel.split("/") if isinstance(facts.rel, str) else []
    allowed = False
    if len(parts) == 3 and parts[0] == "specs" and parts[1]:
        spec, name = parts[1], parts[2]
        if facts.arbiter_worktree_spec is not None:
            allowed = spec == facts.arbiter_worktree_spec and name in _LANE_FILES
        elif spec in facts.lane_specs:
            allowed = name in _LANE_FILES or (name == "requirements.md" and not facts.implementation_started)
    if allowed:
        return GuardDecision(False)
    return GuardDecision(True, "deny", (facts.rel,), ("outside the arbiter's lane",), "arbiter_lane")


def _has_substitution(command: str) -> bool:
    """True for a `$`, a backtick, `<(` or `>(` outside single quotes, a heredoc, a brace expansion,
    an unquoted control character, a comment, or an unterminated quote."""
    i, n = 0, len(command)
    in_double = False
    while i < n:
        c = command[i]
        if c == "\\":
            i += 2
            continue
        if c == "'" and not in_double:
            j = command.find("'", i + 1)
            if j < 0:
                return True
            i = j + 1
            continue
        if c == '"':
            in_double = not in_double
            i += 1
            continue
        if c == "`" or c == "$":
            return True  # any `$` (parameter expansion, `$(`, ANSI-C `$'`) can hide an option or a command
        if not in_double and c not in "\t\n" and (ord(c) < 32 or ord(c) == 127):
            # The word scan splits on `\r`, bash does not: an unquoted control character makes
            # the two disagree on where words and comments start. Deny rather than model it.
            return True
        if c == "#" and not in_double and (i == 0 or command[i - 1] in " \t\r\n;&|()<>"):
            return True  # a comment can hide quotes from this scan; deny rather than model it
        if command.startswith("<(", i) or command.startswith(">(", i):
            return True
        if not in_double:
            if command.startswith("<<", i) and not command.startswith("<<<", i) and (i == 0 or command[i - 1] != "<"):
                return True  # a heredoc body is not quoting; bash still expands `$(...)` in it
            if c in "{}":
                before_ok = i == 0 or command[i - 1] in " \t\n;&|()"
                after_ok = i + 1 >= n or command[i + 1] in " \t\n;&|()"
                if not (before_ok and after_ok):
                    return True  # brace expansion (`{--opt=x,y}`) can hide an option from word checks
        i += 1
    return in_double


def _in_arbiter_worktree(cwd: str) -> Optional[str]:
    m = _ARBITER_WORKTREE.match(posixpath.basename(posixpath.normpath(cwd or "")))
    return m.group(1) if m else None


def _unsafe_segment(words: Sequence[str]) -> Optional[str]:
    """The offending word when a segment sets env, wraps the program, changes directory or
    configures git inline; such forms can run a command inside a read-only one."""
    rest = list(words)
    while rest and rest[0] in _PREFIX_WORDS:
        rest.pop(0)
    if not rest:
        return None
    first = rest[0]
    if _ASSIGN.match(first) or first in _OPT_WRAPPERS or first == "cd":
        return first
    if first == "git":
        i = 1
        while i < len(rest):
            w = rest[i]
            if w == "-C":
                i += 2
            elif w == "-c" or w.startswith("--config-env") or w.startswith("--exec-path"):
                return w
            elif w.startswith("-"):
                i += 1
            else:
                break
    args = rest[1:]
    if first in ("test", "["):
        # `test -v 'a[$(cmd)]'` evaluates the subscript as arithmetic, running the substitution.
        operands = args[:-1] if first == "[" and args and args[-1] == "]" else args
        for a in operands:
            if a in ("-v", "-R") or "[" in a or "]" in a or "$(" in a or "`" in a:
                return a
    elif first == "rg":
        # rg --pre / --hostname-bin run a program; -z / --search-zip run decompressors.
        for a in args:
            if a == "--":
                break
            if a.startswith("--"):
                if a.split("=", 1)[0] in ("--pre", "--hostname-bin", "--search-zip"):
                    return a
            elif a.startswith("-") and "z" in a:
                return a
    elif first == "file":
        # file -C / --compile writes a compiled magic file.
        for a in args:
            if a == "--":
                break
            if a == "--compile" or (a.startswith("-") and not a.startswith("--") and "C" in a):
                return a
    elif first == "date":
        # date -s / --set changes the system clock.
        for a in args:
            if a.split("=", 1)[0] == "--set":
                return a
            if a.startswith("-") and not a.startswith("--"):
                for ch in a[1:]:
                    if ch == "s":
                        return a
                    if ch in "dfrI":  # the rest of the bundle is this flag's value
                        break
    return None


def decide_arbiter_bash(command: str, cwd: str) -> GuardDecision:
    reasons = ("shell command outside the arbiter's lane",)

    def deny(offender: str) -> GuardDecision:
        return GuardDecision(True, "deny", (offender,), reasons, "arbiter_lane")

    if not isinstance(command, str):
        return deny("")
    if _has_substitution(command):
        return deny(command)
    segments = _scan(command)
    for seg in segments:
        if seg.paren:
            continue
        bad = _unsafe_segment(seg.words)
        if bad is not None:
            return deny(bad)
        if _segment_read_only(seg):
            continue
        if seg.writes or seg.tee:
            return deny(seg.writes[0] if seg.writes else "tee")
        words = _strip_prefix(seg.words)
        offender = words[0] if words else ""
        if not words or words[0] != "git":
            return deny(offender)
        # The arbiter's shell starts in the run's root, not in its worktree, and `cd` is denied, so the worktree is
        # named with `git -C <dir>` (every workflow prompt asks for that form). `-C` is the only global option a
        # write may carry; the directory it names (relative to the cwd, then to the previous -C) must be an arbiter
        # worktree, as the cwd had to be before.
        here, i = cwd, 1
        while i < len(words) and words[i].startswith("-"):
            if words[i] != "-C" or i + 1 >= len(words):
                return deny(f"git {words[i]}")
            here = _abs(here, words[i + 1])
            i += 2
        spec = _in_arbiter_worktree(here)
        if spec is None or i >= len(words):
            return deny(offender)
        sub, rest = words[i], words[i + 1 :]
        if sub == "add":
            lane = {f"specs/{spec}/{n}" for n in _LANE_FILES}
            ops = [r for r in rest if r != "--"]
            if not ops:
                return deny("git add")
            for o in ops:
                if _rel_to(here, o) not in lane:
                    return deny(o)
        elif sub == "commit":
            if len(rest) != 2 or rest[0] != "-m":
                return deny("git commit")
        else:
            return deny(f"git {sub}")
    return GuardDecision(False)


def _rel_to(cwd: str, path: str) -> str:
    absolute = _abs(cwd, path)
    root = posixpath.normpath(cwd)
    return absolute[len(root) + 1 :] if absolute.startswith(root + "/") else absolute
