"""TC-75: the Antigravity section of the committed README (10.7, 11.2).

Reads the real README.md of the repository, not a copy."""

import re
import shlex

import agy_helpers as H

README = H.REPO / "README.md"
MARKER = "<!-- agy-direct-run -->"


def _section() -> str:
    text = README.read_text(encoding="utf-8")
    lines = text.splitlines()
    # Lines inside fenced code blocks (``` or ~~~) are never headings: a bash
    # comment such as "# Install" must not start or end the section.
    in_fence = False
    heading = []
    for l in lines:
        if re.match(r"^\s*(```|~~~)", l):
            in_fence = not in_fence
            heading.append(None)
            continue
        m = None if in_fence else re.match(r"^(#{1,6})\s(.*)", l)
        heading.append(m)
    start = next(
        (i for i, m in enumerate(heading) if m and re.search("antigravity", m.group(2), re.I)),
        None,
    )
    assert start is not None, "README.md has no Antigravity section heading"
    level = len(heading[start].group(1))
    end = len(lines)
    for j in range(start + 1, len(lines)):
        m = heading[j]
        if m and len(m.group(1)) <= level:
            end = j
            break
    return "\n".join(lines[start:end])


def _direct_command(section: str) -> tuple[str, str]:
    """Returns (command, section text outside the fenced block)."""
    assert section.count(MARKER) == 1, f"expected exactly one {MARKER} marker"
    m = re.search(re.escape(MARKER) + r"\s*\n\s*```bash\n(.*?)\n```", section, re.S)
    assert m, "the direct command is not in a fenced bash block right after the marker"
    prose = section[: m.start()] + section[m.end():]
    return m.group(1), prose


def _flat(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("\\\n", " ")).lower()


def test_always_denied_list_and_its_limit_are_documented():
    section = _section()
    flat = _flat(section)
    assert "always-denied" in flat or "always denied" in flat
    assert "git push" in flat
    assert "git reset --hard" in flat
    assert "git clean" in flat
    assert "credential" in flat
    assert "matches command text" in flat
    assert "determined workaround" in flat
    assert re.search(r"(does not|doesn't|cannot|can't) stop a determined workaround", flat)


def test_direct_command_is_complete_with_only_the_spec_placeholder():
    command, _ = _direct_command(_section())
    assert "<spec>" in command
    placeholders = set(re.findall(r"<[^<>\s]+>", command))
    assert placeholders == {"<spec>"}, f"unexpected placeholders: {placeholders - {'<spec>'}}"
    assert not re.search(r"[A-Z_]+_HERE|\bTODO\b|\.\.\.", command)

    tokens = shlex.split(command.replace("\\\n", " "))
    assert "CK_RUN_HEADLESS=1" in tokens
    assert tokens.index("CK_RUN_HEADLESS=1") < tokens.index("agy")
    assert "-p" in tokens
    assert "--dangerously-skip-permissions" in tokens
    assert "--sandbox" in tokens
    assert "--no-server" in tokens
    prompt = tokens[tokens.index("-p") + 1]
    assert prompt == "/spec-implement <spec> all"
    assert "--model" in tokens
    slug = tokens[tokens.index("--model") + 1]
    assert re.fullmatch(r"[a-z0-9][a-z0-9.\-]*", slug), f"model slug is not a real value: {slug!r}"


def test_direct_command_limits_are_stated():
    _, prose = _direct_command(_section())
    flat = _flat(prose)
    assert re.search(r"no ck pre-?checks?,? logs?,? (or|and) notifications?", flat), (
        "the text must say the direct command has no ck pre-checks, logs or notifications"
    )


def test_missing_marker_warning_is_stated():
    _, prose = _direct_command(_section())
    flat = _flat(prose)
    assert "without `ck_run_headless=1`" in flat or "without ck_run_headless=1" in flat
    warn = re.search(r"without `?ck_run_headless=1`?[^.]*\.", flat)
    assert warn, "no sentence warns about a missing CK_RUN_HEADLESS=1"
    after = flat[warn.start():warn.start() + 400]
    assert re.search(r"always-denied list (is|stays|are|remains) (off|switched off|turned off)", after)
    assert re.search(r"failing guard (lets|allows) (\w+ )?(calls|tool calls) through", after)
