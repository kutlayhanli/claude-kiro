"""The research ledger in Antigravity: agy calls translated into the Claude Code inputs that `hooks/research_ledger` reads.

Antigravity 1.6.1 lists `read_url_content` but does not let the model call it (checked live 2026-12-24), so researchers
and verifiers fetch a page with curl through `run_command`, in the one form of `generate.FETCH_SENTENCE`:

    curl -sL --max-time 60 -w '\\nck-fetch: %{http_code} %{url_effective}\\n' '<url>'

- `search_web` {query} is the ledger's `WebSearch` {query};
- `read_file` {Path} is its `Read` {file_path} (a ticket read binds the agent to its task);
- a fetch command is its `WebFetch` {url}; after it ran, the `ck-fetch:` trailer of the output gives the status code
  and final URL of the `result` event (no trailer: no code, so not a success);
- any other command that names curl or wget, or a shell's network form, is a `refused` fetch while a research run is
  active: the agent is told the form to use. Without an active run nothing here changes a call.

Pure functions; the launcher (`hook_entry`) runs the ledger with what they return.
"""

from __future__ import annotations

import re
import shlex
from typing import Any, Dict, Mapping, Optional, Tuple

#: The flags a fetch command may carry. `-w`/`--max-time` take a value.
_BARE_FLAGS = frozenset({"-s", "-S", "-L", "-sL", "-Ls", "-sSL", "-sLS", "-SsL", "-LsS", "-fsSL", "-sfL", "-f",
                         "--silent", "--show-error", "--location", "--fail", "--compressed"})
_VALUE_FLAGS = frozenset({"-w", "--write-out", "--max-time", "-m"})
_SHELL_CHARS = re.compile(r"[|;&<>`$\n\r\\(){}]")
_URL = re.compile(r"https?://[^\s'\"]+\Z")
_NETWORK_WORDS = re.compile(r"(?<![\w.-])(curl|wget|http|https|aria2c|lynx|w3m|links|nc|ncat|telnet)(?![\w.-])"
                            r"|urllib|requests\.get|http\.client|urlopen|fetch\(|/dev/tcp/|Invoke-WebRequest")
_TRAILER = re.compile(r"ck-fetch: (\d{3}) (\S+)\s*\Z")
FETCH_FORM = "curl -sL --max-time 60 -w '\\nck-fetch: %{http_code} %{url_effective}\\n' '<url>'"


def fetch_url(command: Any) -> Optional[str]:
    """The URL of a fetch command in the allowed form, or None for anything else."""
    if not isinstance(command, str):
        return None
    line = command.strip()
    # single-quoted text is literal in sh (the -w value, a URL with & or ?): only the rest can hold shell syntax
    probe = re.sub(r"'[^']*'", "Q", line)
    if _SHELL_CHARS.search(probe):
        return None
    try:
        words = shlex.split(line)
    except ValueError:
        return None
    if not words or words[0] != "curl":
        return None
    urls = []
    i = 1
    while i < len(words):
        w = words[i]
        if w in _BARE_FLAGS:
            i += 1
        elif w in _VALUE_FLAGS:
            if i + 1 >= len(words):
                return None
            i += 2
        elif w.startswith("-"):
            return None
        else:
            urls.append(w)
            i += 1
    if len(urls) != 1 or not _URL.match(urls[0]):
        return None
    return urls[0]


def reaches_network(command: Any) -> bool:
    """Whether a command that is not the allowed fetch form looks like it reaches the web (curl, wget, urllib...)."""
    return isinstance(command, str) and bool(_NETWORK_WORDS.search(command))


def trailer(result: Any) -> Tuple[Optional[int], Optional[str]]:
    """The status code and final URL of the `ck-fetch:` trailer that ends a fetch's output, or (None, None)."""
    if not isinstance(result, str):
        return None, None
    m = _TRAILER.search(result.rstrip())
    if not m:
        return None, None
    return int(m.group(1)), m.group(2)


def ledger_input(claude_input: Mapping[str, Any], payload: Mapping[str, Any]) -> Tuple[str, Optional[Dict[str, Any]]]:
    """What the research ledger sees of one agy call: ("call", input) for a call it reads, ("refuse", None) for a web
    reach outside the fetch form, ("none", None) for a call it ignores. `claude_input` is `payload.to_claude`'s."""
    call = payload.get("toolCall") or {}
    name = call.get("name")
    args = call.get("args") if isinstance(call.get("args"), Mapping) else {}
    event = claude_input.get("hook_event_name")
    base = {k: v for k, v in claude_input.items() if k not in ("tool_name", "tool_input")}
    if name == "search_web":
        if event != "PreToolUse":
            return "none", None
        query = args.get("query", args.get("Query"))
        return "call", dict(base, tool_name="WebSearch", tool_input={"query": query})
    if name == "read_file":
        if event != "PreToolUse":
            return "none", None
        return "call", dict(base, tool_name="Read", tool_input={"file_path": args.get("Path")})
    if name == "run_command":
        command = args.get("CommandLine")
        url = fetch_url(command)
        if url is None:
            return ("refuse", None) if event == "PreToolUse" and reaches_network(command) else ("none", None)
        out = dict(base, tool_name="WebFetch", tool_input={"url": url})
        if event == "PostToolUse":
            code, final = trailer(payload.get("result"))
            out["tool_response"] = {"code": code, "url": final}
        return "call", out
    return "none", None


def refusal_reason() -> str:
    return ("A research run is active: reach the web only with one fetch per command, exactly in this form: "
            + FETCH_FORM + ". Other network commands are refused so that every fetch is counted.")
