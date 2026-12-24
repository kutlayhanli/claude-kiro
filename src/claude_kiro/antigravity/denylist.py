"""The always-denied list for unattended Antigravity runs (`decide_denied`).

Pure: no file, environment or clock access. The caller resolves the paths of a file tool and passes `cwd` and
`home`. The function does not know whether a run is unattended; the hook entry decides when to call it.
"""

import posixpath
import re
from dataclasses import dataclass, replace
from typing import Dict, List, Optional, Sequence

from claude_kiro.cli.run import CREDENTIAL_PATHS
from claude_kiro.hooks._shared.guard_policy import _scan, _strip_prefix

SHELL_KEYS = ("CommandLine", "command", "Command", "cmd", "script")
PATH_KEYS = ("Path", "AbsolutePath", "TargetFile", "file_path", "path", "File", "filePath")

_GIT_VALUE_GLOBALS = frozenset(
    ["-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env", "--attr-source"]
)
_SHELLS = frozenset(["sh", "bash", "zsh", "dash", "ksh"])
# wrappers that run the next program: {name: options that take a separate value}
_RUN_WRAPPERS: Dict[str, frozenset] = {
    "timeout": frozenset(["-k", "-s", "--kill-after", "--signal"]),
    "nice": frozenset(["-n", "--adjustment"]),
    "setsid": frozenset(),
    "xargs": frozenset(["-I", "-n", "-P", "-d", "-E", "-L", "-s", "-a"]),
}
_MESSAGE_SUBS = frozenset(["commit", "tag", "merge", "notes"])
_SPLIT = re.compile(r"""[\s'"=:,@\[\](){}<>;|&`]+""")


@dataclass(frozen=True)
class DeniedFacts:
    tool: str
    args: Dict[str, object]
    paths: tuple
    cwd: str
    home: str


@dataclass(frozen=True)
class Denial:
    rule: str
    reason: str


_REASONS = {
    "git-push": "We never push from an unattended run. You should leave the branch committed and let me push it.",
    "git-reset-hard": "We never run `git reset --hard` unattended: it throws work away. You should use `git restore`, "
                      "`git revert` or a new commit, or ask me.",
    "git-clean": "We never run `git clean` unattended: it deletes untracked files for good. You should remove the "
                 "named files yourself, or ask me.",
    "worktree-force": "We never force-remove a worktree unattended. You should remove it without --force, or let "
                      "`ck worktree release` do it.",
    "credential-file": "We keep credential files out of reach in unattended runs ({what}). You should not read, write "
                       "or name them in a command; ask me if the task needs one.",
}


def _denial(rule: str, what: str = "") -> Denial:
    return Denial(rule, _REASONS[rule].format(what=what))


# --- credential paths -----------------------------------------------------------------------------------------

def _resolve(token: str, cwd: str, home: str) -> str:
    token = token.replace("${HOME}", home).replace("$HOME", home)
    if token == "~" or token.startswith("~/"):
        token = home + token[1:]
    if not token.startswith("/"):
        token = posixpath.join(cwd or "/", token)
    return posixpath.normpath(token)


def _is_credential(path: str, home: str) -> bool:
    for p in CREDENTIAL_PATHS:
        ap = home + p[1:]
        if path == ap or path.startswith(ap + "/"):
            return True
    base = posixpath.basename(path)
    return base == ".env" or base.startswith(".env.")


def _credential_in_text(text: str, facts: DeniedFacts) -> Optional[str]:
    text = text.replace("${HOME}", facts.home).replace("$HOME", facts.home)
    for tok in _SPLIT.split(text):
        if tok and _is_credential(_resolve(tok, facts.cwd, facts.home), facts.home):
            return tok
    return None


# --- git ------------------------------------------------------------------------------------------------------

def _is_long(word: str, full: str) -> bool:
    return word.startswith("--") and len(word) > 2 and full.startswith(word.split("=", 1)[0])


def _git_denial(words: Sequence[str]) -> Optional[str]:
    """The rule a `git ...` command (git removed) breaks, or None."""
    i = 0
    while i < len(words):
        w = words[i]
        if w in _GIT_VALUE_GLOBALS:
            i += 2
        elif w.startswith("-"):
            i += 1
        else:
            break
    if i >= len(words):
        return None
    sub, args = words[i], list(words[i + 1:])
    if "--" in args:
        args = args[: args.index("--")]
    if sub == "push":
        return "git-push"
    if sub == "clean":
        return "git-clean"
    if sub == "reset" and any(_is_long(a, "--hard") for a in args):
        return "git-reset-hard"
    if sub == "worktree" and args and args[0] == "remove":
        for a in args[1:]:
            if _is_long(a, "--force") or (a.startswith("-") and not a.startswith("--") and "f" in a[1:]):
                return "worktree-force"
    return None


def _git_message_indexes(words: Sequence[str]) -> Dict[int, str]:
    """Indexes (in `words`, git removed) of message values and the value text, for commit/tag/merge/notes."""
    i = 0
    while i < len(words):
        w = words[i]
        if w in _GIT_VALUE_GLOBALS:
            i += 2
        elif w.startswith("-"):
            i += 1
        else:
            break
    if i >= len(words) or words[i] not in _MESSAGE_SUBS:
        return {}
    found: Dict[int, str] = {}
    j = i + 1
    while j < len(words):
        w = words[j]
        if w == "--":
            break
        if w.startswith("--message="):
            found[j] = w.split("=", 1)[1]
        elif w == "--message" and j + 1 < len(words):
            found[j + 1] = words[j + 1]
            j += 1
        elif w.startswith("-") and not w.startswith("--"):
            k = w.find("m", 1)
            if k > 0:
                if k + 1 < len(w):
                    found[j] = w[k + 1:]
                elif j + 1 < len(words):
                    found[j + 1] = words[j + 1]
                    j += 1
        j += 1
    return found


# --- shell text -----------------------------------------------------------------------------------------------

def _skip_wrapper(words: List[str]) -> List[str]:
    name = posixpath.basename(words[0])
    values = _RUN_WRAPPERS[name]
    rest = words[1:]
    while rest and rest[0].startswith("-") and rest[0] != "-":
        flag = rest.pop(0)
        if flag == "--":
            break
        if flag in values and rest:
            rest.pop(0)
    if name == "timeout" and rest:
        rest.pop(0)  # the duration
    return rest


def _program_start(words: List[str]) -> int:
    """Index in `words` of the program, past prefix words and the run wrappers."""
    rest = _strip_prefix(words)
    while rest and posixpath.basename(rest[0]) in _RUN_WRAPPERS:
        rest = _strip_prefix(_skip_wrapper(rest))
    return len(words) - len(rest)


def _analyze(text: str, facts: DeniedFacts, depth: int = 0) -> Optional[Denial]:
    if depth > 6 or not text:
        return None
    for seg in _scan(text):
        words = seg.words
        for target in seg.writes:
            tok = _credential_in_text(target, facts)
            if tok:
                return _denial("credential-file", tok)
        if not words:
            continue
        start = _program_start(words)
        prog = posixpath.basename(words[start]) if start < len(words) else ""
        skip: Dict[int, str] = {}
        if prog == "git":
            gwords = words[start + 1:]
            rule = _git_denial(gwords)
            if rule:
                return _denial(rule)
            skip = {start + 1 + k: v for k, v in _git_message_indexes(gwords).items()}
        elif prog in _SHELLS:
            for k in range(start + 1, len(words)):
                w = words[k]
                if w.startswith("-") and not w.startswith("--") and "c" in w[1:] and k + 1 < len(words):
                    hit = _analyze(words[k + 1], facts, depth + 1)
                    if hit:
                        return hit
                    break
        elif prog == "eval":
            hit = _analyze(" ".join(words[start + 1:]), facts, depth + 1)
            if hit:
                return hit
        for idx, w in enumerate(words):
            if idx in skip:
                if "$(" not in w and "`" not in w:
                    continue  # a literal message
                hit = _analyze(w, facts, depth + 1)
                if hit:
                    return hit
            if "$(" in w or "`" in w:
                hit = _analyze(w.replace("`", " ; "), facts, depth + 1)
                if hit:
                    return hit
            tok = _credential_in_text(w, facts)
            if tok:
                return _denial("credential-file", tok)
    return None


def decide_denied(call: DeniedFacts) -> Optional[Denial]:
    """The denial for a tool call, or None. `ck` commands are never denied by the git rules."""
    if call.home:
        call = replace(call, home=posixpath.normpath(call.home))
    args = call.args if isinstance(call.args, dict) else {}
    candidates: List[str] = [str(p) for p in call.paths]
    candidates += [args[k] for k in PATH_KEYS if isinstance(args.get(k), str)]
    for path in candidates:
        if _is_credential(_resolve(path, call.cwd, call.home), call.home):
            return _denial("credential-file", path)
    texts = [args[k] for k in SHELL_KEYS if isinstance(args.get(k), str)]
    if call.tool == "manage_task":
        texts += [v for v in args.values() if isinstance(v, str)]
    for text in texts:
        hit = _analyze(text, call)
        if hit:
            return hit
    return None
