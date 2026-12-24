"""TC-13, P-1, P-2, P-3, P-6, P-7: the generated Antigravity plugin, against the seams `render_plugin`,
`find_problems` and `agent_tools` of `claude_kiro.antigravity.generate` (imported inside the test bodies, so this file
collects before the package exists).

Sources are temporary copies of `plugin/` with generated items added or removed. The real skills and resources stay in
every source: design.md gives each adaptation a block that must match exactly once, so a source without its skill
would fail for that reason, which is not what these properties are about. The other half of P-2 (the prompts of a
hosted run) is in Task 48.
"""

import importlib
import json
import os
import random
import re
import shutil
import tempfile
from functools import lru_cache
from pathlib import Path

from hypothesis import HealthCheck, given, settings, strategies as st

REPO = Path(__file__).resolve().parent.parent
REAL = REPO / "plugin"
RUNNER = REPO / "opencode" / "src" / "runner.mjs"
INSTALL_ROOT = Path("/home/agy/.gemini/config/plugins/claude-kiro")

PROPERTIES = {
    "P-1": ["test_tc13_p1_exactly_the_sources_items", "test_tc13_p1_real_source_lists_every_item_once"],
    "P-2": ["test_tc13_p2_injected_tokens_never_survive_render", "test_tc13_p2_find_problems_names_every_token_form",
            "test_tc13_p2_find_problems_keeps_plain_words", "test_tc13_p2_real_source_has_no_token"],
    "P-3": ["test_tc13_p3_every_bad_item_is_named", "test_tc13_p3_items_at_the_limits_and_quoted_values_render"],
    "P-6": ["test_tc13_p6_identical_bytes_in_any_order"],
    "P-7": ["test_tc13_p7_agent_tools_grant_exactly_the_sources_tools", "test_tc13_p7_rendered_agent_grants_match",
            "test_tc13_p7_every_real_role_keeps_its_grants"],
}

PURE = dict(derandomize=True, max_examples=200, database=None, deadline=None,
            suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large, HealthCheck.filter_too_much])
FILES = dict(PURE, max_examples=40)

SKILL_LIMIT = 46080
DESC_LIMIT = 1024
NAME_LIMIT = 64

REAL_SKILLS = sorted(d.name for d in (REAL / "skills").iterdir() if (d / "SKILL.md").is_file())
REAL_AGENTS = sorted(p.stem for p in (REAL / "agents").glob("*.md"))
REAL_WORKFLOWS = sorted(p.stem for p in (REAL / "workflows").glob("*.js"))

# design.md, Generated plugin: Tools
TOOL_MAP = {"Read": {"read_file"}, "Grep": {"read_file"}, "Glob": {"read_file"}, "Edit": {"edit_file"},
            "MultiEdit": {"edit_file"}, "Write": {"write_file"}, "Bash": {"run_command", "manage_task"},
            "WebSearch": {"search_web"}, "WebFetch": {"run_command"}}
FULL_SET = {"read_file", "edit_file", "write_file", "run_command", "manage_task", "search_web"}
EDIT_TOOLS = {"edit_file", "write_file"}
SHELL_TOOLS = {"run_command", "manage_task"}
SOURCE_TOOLS = ["Read", "Grep", "Glob", "Edit", "Write", "MultiEdit", "Bash"]


def gen():
    return importlib.import_module("claude_kiro.antigravity.generate")


def render(source: Path, runner: Path = RUNNER, root: Path = INSTALL_ROOT):
    return gen().render_plugin(source, runner, root)


# --------------------------------------------------------------------------- source building


def copy_plugin(dst: Path) -> Path:
    shutil.copytree(REAL, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return dst


def shuffled_copy(src: Path, dst: Path, seed: int) -> Path:
    """The same tree, files created in a shuffled order with different times."""
    files = sorted(p for p in src.rglob("*") if p.is_file())
    rnd = random.Random(seed)
    rnd.shuffle(files)
    for p in files:
        target = dst / p.relative_to(src)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(p.read_bytes())
        target.chmod(p.stat().st_mode & 0o777)
        t = 1_500_000_000 + rnd.randrange(10**8)
        os.utime(target, (t, t))
    return dst


def write_skill(plugin: Path, name: str, description: str = "A generated test skill", body: str = "Body.\n",
                hint: str = None) -> None:
    d = plugin / "skills" / name
    d.mkdir(parents=True, exist_ok=True)
    fm = ["---", "description: " + json.dumps(description)]
    if hint is not None:
        fm.append("argument-hint: " + json.dumps(hint))
    fm.append("---")
    (d / "SKILL.md").write_text("\n".join(fm) + "\n\n" + body, encoding="utf-8")


def write_agent(plugin: Path, name: str, tools: str = None, description: str = "A generated test role",
                body: str = "Do the work the prompt names.\n") -> None:
    fm = ["---", "name: " + name, "description: " + json.dumps(description), "model: sonnet"]
    if tools is not None:
        fm.append("tools: " + tools)
    fm.append("---")
    (plugin / "agents").mkdir(exist_ok=True)
    (plugin / "agents" / (name + ".md")).write_text("\n".join(fm) + "\n\n" + body, encoding="utf-8")


def write_workflow(plugin: Path, name: str) -> None:
    (plugin / "workflows" / (name + ".js")).write_text("export default async function run() { return '%s' }\n" % name)


def write_resource(plugin: Path, name: str, body: str) -> None:
    (plugin / "resources" / (name + ".md")).write_text(body, encoding="utf-8")


NEAR_MISSES = ["skills-readme", "skill-without-file", "agents-readme", "agent-backup", "workflow-backup",
               "workflow-readme"]


def add_near_miss(plugin: Path, kind: str) -> str:
    """Create a file or directory the generator must not take for an item; return a word no output path may hold."""
    if kind == "skills-readme":
        (plugin / "skills" / "README.md").write_text("# Skills\n")
        return "skills/README"
    if kind == "skill-without-file":
        (plugin / "skills" / "zznofile").mkdir()
        (plugin / "skills" / "zznofile" / "notes.md").write_text("notes\n")
        return "zznofile"
    if kind == "agents-readme":
        (plugin / "agents" / "README.md").write_text("# Agents\n")
        return "README"
    if kind == "agent-backup":
        (plugin / "agents" / "reviewer.md~").write_text("---\nname: reviewer\n---\nold\n")
        return "reviewer.md~"
    if kind == "workflow-backup":
        (plugin / "workflows" / "zzbackup.js~").write_text("old\n")
        return "zzbackup"
    (plugin / "workflows" / "README.md").write_text("# Workflows\n")
    return "workflows/README"


def listed(files):
    """The item names the rendered plugin lists: skills, agents, workflows, plus every path under those directories."""
    skills, agents, workflows, stray = set(), set(), set(), []
    for p in files:
        m = re.fullmatch(r"skills/spec-([^/]+)/SKILL\.md", p)
        a = re.fullmatch(r"agents/ck-([^/]+)\.md", p)
        w = re.fullmatch(r"workflows/([^/]+)\.js", p)
        if m:
            skills.add(m.group(1))
        elif a:
            agents.add(a.group(1))
        elif w:
            workflows.add(w.group(1))
        elif p.startswith(("skills/", "agents/", "workflows/")):
            stray.append(p)
    return skills, agents, workflows, stray


def text(files, path):
    return files[path].decode("utf-8")


# --------------------------------------------------------------------------- frontmatter reading


def split_fm(doc: str):
    m = re.match(r"---\n(.*?)\n---\n?", doc, re.S)
    assert m, "no frontmatter in: %r" % doc[:80]
    return m.group(1), doc[m.end():]


def fm_raw(doc: str, key: str):
    fm, _ = split_fm(doc)
    for line in fm.split("\n"):
        m = re.match(r"%s:[ \t]*(.*)$" % re.escape(key), line)
        if m:
            return m.group(1)
    return None


def decode_scalar(raw: str) -> str:
    if raw.startswith('"'):
        return json.loads(raw)
    if raw.startswith("'"):
        assert raw.endswith("'") and len(raw) >= 2, "bad single-quoted value %r" % raw
        return raw[1:-1].replace("''", "'")
    assert raw and raw[0] not in "[{&*!|>%@`#,?-:", "plain value %r would not load as the same text" % raw
    assert ": " not in raw and " #" not in raw and not raw.endswith(":"), "plain value %r would not load" % raw
    return raw


def parse_tools(doc: str):
    """The `tools` of a generated agent: a YAML list, inline or block. None when the line is missing."""
    fm, _ = split_fm(doc)
    lines = fm.split("\n")
    for i, line in enumerate(lines):
        m = re.match(r"tools:[ \t]*(.*)$", line)
        if not m:
            continue
        rest = m.group(1).strip()
        if rest.startswith("["):
            assert rest.endswith("]"), "unclosed tools list %r" % rest
            return [x.strip().strip("'\"") for x in rest[1:-1].split(",") if x.strip()]
        assert rest == "", "tools must be a YAML list, found %r" % rest
        out = []
        for nxt in lines[i + 1:]:
            mm = re.match(r"\s+-\s+(.*)$", nxt)
            if not mm:
                break
            out.append(mm.group(1).strip().strip("'\""))
        return out
    return None


def expected_grants(tools_line):
    if tools_line is None:
        return set(FULL_SET)
    out = set()
    for t in tools_line.split(","):
        out |= TOOL_MAP[t.strip()]
    return out


# --------------------------------------------------------------------------- generators

names_pattern = r"[a-z][a-z0-9]{0,5}(-[a-z0-9]{1,4}){0,2}"


def new_names(taken, max_size=3):
    base = st.from_regex(names_pattern, fullmatch=True)
    derived = st.sampled_from(sorted(taken)).flatmap(lambda n: st.sampled_from([n + "er", n + "-2", n + "s", n + "1"]))
    return st.lists(st.one_of(base, derived), min_size=0, max_size=max_size, unique=True).map(
        lambda xs: [x for x in xs if x not in taken])


@st.composite
def tools_lines(draw):
    chosen = draw(st.lists(st.sampled_from(SOURCE_TOOLS), min_size=1, max_size=7, unique=True))
    sep = draw(st.sampled_from([", ", ",", " , ", ",  ", ",\t"]))
    return sep.join(chosen)


@st.composite
def variants(draw):
    return {
        "drop_agents": draw(st.sets(st.sampled_from(REAL_AGENTS))),
        "drop_workflows": draw(st.sets(st.sampled_from(REAL_WORKFLOWS))),
        "skills": draw(new_names(set(REAL_SKILLS))),
        "agents": [(n, draw(st.one_of(st.none(), tools_lines()))) for n in draw(new_names(set(REAL_AGENTS)))],
        "workflows": draw(new_names(set(REAL_WORKFLOWS))),
        "near": draw(st.sets(st.sampled_from(NEAR_MISSES))),
    }


def build_variant(plugin: Path, v) -> list:
    for a in v["drop_agents"]:
        (plugin / "agents" / (a + ".md")).unlink()
    for w in v["drop_workflows"]:
        (plugin / "workflows" / (w + ".js")).unlink()
    for s in v["skills"]:
        write_skill(plugin, s, description="Generated skill " + s)
    for a, tools in v["agents"]:
        write_agent(plugin, a, tools)
    for w in v["workflows"]:
        write_workflow(plugin, w)
    return [add_near_miss(plugin, k) for k in sorted(v["near"])]


def expected_sets(v):
    skills = set(REAL_SKILLS) | set(v["skills"])
    agents = (set(REAL_AGENTS) - v["drop_agents"]) | {a for a, _ in v["agents"]}
    workflows = (set(REAL_WORKFLOWS) - v["drop_workflows"]) | set(v["workflows"])
    return skills, agents, workflows


def source_tools(path: Path):
    m = re.search(r"^tools:[ \t]*(.*)$", path.read_text(encoding="utf-8").split("\n---")[0], re.M)
    return m.group(1) if m else None


@lru_cache(maxsize=1)
def real_render():
    return render(REAL)


# --------------------------------------------------------------------------- P-1


@settings(**FILES)
@given(variants())
def test_tc13_p1_exactly_the_sources_items(v):
    with tempfile.TemporaryDirectory(prefix="agyprop-") as t:
        plugin = copy_plugin(Path(t) / "plugin")
        near_words = build_variant(plugin, v)
        files = render(plugin)
    want_skills, want_agents, want_workflows = expected_sets(v)
    skills, agents, workflows, stray = listed(files)
    assert skills == want_skills
    assert agents == want_agents
    assert workflows == want_workflows
    assert stray == []
    for word in near_words:
        assert not any(word in p for p in files), "near-miss %r reached the plugin" % word


def test_tc13_p1_real_source_lists_every_item_once():
    files = real_render()
    skills, agents, workflows, stray = listed(files)
    assert skills == set(REAL_SKILLS) and agents == set(REAL_AGENTS) and workflows == set(REAL_WORKFLOWS)
    assert stray == []
    assert list(files) == sorted(files)
    for p in (REAL / "resources").glob("*.md"):
        assert "resources/" + p.name in files
    for p in (REAL / "workflows").glob("*.js"):
        assert files["workflows/" + p.name] == p.read_bytes()
    assert files["bin/ck"] == (REAL / "bin" / "ck").read_bytes()
    assert files["scripts/runner.mjs"] == RUNNER.read_bytes()


# --------------------------------------------------------------------------- P-2

TOKENS = ["${CLAUDE_PLUGIN_ROOT}", "$CLAUDE_PLUGIN_ROOT", "<plugin-root>", "$ARGUMENTS", "AskUserQuestion", "SendMessage",
          "TaskCreate", "TaskUpdate", "TodoWrite", "Workflow tool", "/spec:implement", "/spec:plan", "spec:reviewer",
          "spec:auditor"]
TOKEN_RES = [r"\$\{CLAUDE_PLUGIN_ROOT\}", r"\$CLAUDE_PLUGIN_ROOT", r"<plugin-root>", r"\$ARGUMENTS",
             r"\bAskUserQuestion\b", r"\bSendMessage\b", r"\bTaskCreate\b", r"\bTaskUpdate\b", r"\bTodoWrite\b",
             r"\bWorkflow tool\b", r"(?<![\w])/spec:[a-z]", r"(?<![\w/-])spec:[a-z]"]
FORMS = {"plain": "{t}", "backtick": "`{t}`", "bold": "**{t}**", "call": "{t}(args)"}
PLAIN = "The agent can read the workflow notes and then read them again."
KINDS = {"skill": "skills/spec-zzinj/SKILL.md", "agent": "agents/ck-zzinj.md", "resource": "resources/zzinj.md"}


def leftover_tokens(files):
    hits = []
    for p, data in files.items():
        if not p.startswith(("skills/", "agents/", "resources/")):
            continue
        doc = data.decode("utf-8")
        for rx in TOKEN_RES:
            if re.search(rx, doc):
                hits.append((p, rx))
    return hits


def inject(plugin: Path, kind: str, body: str) -> None:
    if kind == "skill":
        write_skill(plugin, "zzinj", body=body)
    elif kind == "agent":
        write_agent(plugin, "zzinj", "Read, Grep", body=body)
    else:
        write_resource(plugin, "zzinj", "# Notes\n\n" + body)


@settings(**FILES)
@given(st.sampled_from(sorted(KINDS)), st.lists(st.tuples(st.sampled_from(TOKENS), st.sampled_from(sorted(FORMS))),
                                                min_size=1, max_size=4))
def test_tc13_p2_injected_tokens_never_survive_render(kind, picks):
    body = PLAIN + "\n\n" + "\n".join("Use %s here." % FORMS[f].format(t=t) for t, f in picks) + "\n"
    with tempfile.TemporaryDirectory(prefix="agyprop-") as t:
        plugin = copy_plugin(Path(t) / "plugin")
        inject(plugin, kind, body)
        try:
            files = render(plugin)
        except gen().GenerationError as e:
            # Stopping generation is the other way to keep a token out; it must name the file that holds it.
            assert any("zzinj" in p.item and p.reason for p in e.problems), e.problems
            return
    assert leftover_tokens(files) == []
    assert PLAIN in text(files, KINDS[kind])


@settings(**PURE)
@given(st.sampled_from(sorted(KINDS)), st.sampled_from(TOKENS), st.sampled_from(sorted(FORMS)))
def test_tc13_p2_find_problems_names_every_token_form(kind, token, form):
    files = dict(real_render())
    path = KINDS[kind]
    files[path] = ("---\nname: zzinj\ndescription: x\n---\n\nUse %s here.\n" % FORMS[form].format(t=token)).encode()
    problems = gen().find_problems(files)
    assert any("zzinj" in p.item and p.reason for p in problems), (path, token, form, problems)


@settings(**PURE)
@given(st.sampled_from(sorted(KINDS)), st.lists(st.sampled_from(["agent", "read", "workflow", "agents", "Read"]),
                                                min_size=1, max_size=6))
def test_tc13_p2_find_problems_keeps_plain_words(kind, words):
    files = dict(real_render())
    files[KINDS[kind]] = ("---\nname: zzinj\ndescription: x\n---\n\n%s %s\n" % (PLAIN, " ".join(words))).encode()
    problems = gen().find_problems(files)
    assert not any("zzinj" in p.item for p in problems), problems
    assert gen().find_problems(real_render()) == ()


def test_tc13_p2_real_source_has_no_token():
    files = real_render()
    assert leftover_tokens(files) == []
    assert gen().find_problems(files) == ()


# --------------------------------------------------------------------------- P-3

_S0 = {}


def base_size(name: str) -> int:
    """Bytes of a rewritten SKILL.md of this name with an empty padding line."""
    if name not in _S0:
        with tempfile.TemporaryDirectory(prefix="agyprop-") as t:
            plugin = copy_plugin(Path(t) / "plugin")
            write_skill(plugin, name, body="Sizing text.\n\n\n")
            _S0[name] = len(render(plugin)["skills/spec-%s/SKILL.md" % name])
    return _S0[name]


def write_sized_skill(plugin: Path, name: str, delta: int, pct: int) -> int:
    """A skill that rewrites to `limit + delta` bytes, its padding a mix of two-byte and one-byte characters."""
    k = SKILL_LIMIT + delta - base_size(name)
    assert k >= 0, "base skill is already over the limit"
    m = (k // 2) * pct // 100
    write_skill(plugin, name, body="Sizing text.\n\n" + "\u00e9" * m + "a" * (k - 2 * m) + "\n")
    return SKILL_LIMIT + delta


BAD_KINDS = ["size", "tool-a", "tool-b", "description", "name", "hook"]
BAD_TOKEN = {"size": "zzbad-size", "tool-a": "zzbad-tool-a", "tool-b": "zzbad-tool-b", "description": "zzbad-desc",
             "name": "zzbad-name", "hook": "zz-mystery-hook"}
GOOD_KINDS = ["below", "at", "desc1024", "quoted"]
QUOTED_VALUES = ["[a] [b]", "key: value", "uses # hash", "a: b # c [d]", "- leading dash", "{x}", "'single' and \"double\"",
                 "trailing colon:", "100% sure", "@home & *star"]


def apply_bad(plugin: Path, kind: str, pct: int) -> None:
    if kind == "size":
        write_sized_skill(plugin, "zzbad-size", 1, pct)
    elif kind == "tool-a":
        write_agent(plugin, "zzbad-tool-a", "Read, Reads")
    elif kind == "tool-b":
        write_agent(plugin, "zzbad-tool-b", "Edit, mcp__x__y, Bash")
    elif kind == "description":
        write_skill(plugin, "zzbad-desc", description="d" * (DESC_LIMIT - 3) + "\u00e9\u00e9\u00e9\u00e9")
    elif kind == "name":
        write_skill(plugin, "zzbad-name-" + "x" * 60)
    else:
        path = plugin / "hooks" / "hooks.json"
        data = json.loads(path.read_text())
        data["hooks"]["PostToolUse"].append({
            "matcher": "Bash", "hooks": [{"type": "command",
                                          "command": '"${CLAUDE_PLUGIN_ROOT}/bin/ck" --hook zz-mystery-hook --plugin-hook',
                                          "timeout": 5}]})
        path.write_text(json.dumps(data, indent=2))


def apply_good(plugin: Path, kind: str, pct: int, quoted: str) -> None:
    if kind == "below":
        write_sized_skill(plugin, "zzgood-below", -1, pct)
    elif kind == "at":
        write_sized_skill(plugin, "zzgood-at", 0, pct)
    elif kind == "desc1024":
        write_skill(plugin, "zzgood-desc", description="d" * (DESC_LIMIT - 4) + "\u00e9\u00e9\u00e9\u00e9")
    else:
        write_skill(plugin, "zzgood-quoted", description=quoted, hint=quoted)


@settings(**FILES)
@given(st.sets(st.sampled_from(BAD_KINDS), min_size=1), st.sets(st.sampled_from(GOOD_KINDS)), st.integers(0, 100),
       st.sampled_from(QUOTED_VALUES))
def test_tc13_p3_every_bad_item_is_named(bad, good, pct, quoted):
    with tempfile.TemporaryDirectory(prefix="agyprop-") as t:
        plugin = copy_plugin(Path(t) / "plugin")
        for k in sorted(good):
            apply_good(plugin, k, pct, quoted)
        for k in sorted(bad):
            apply_bad(plugin, k, pct)
        try:
            render(plugin)
        except gen().GenerationError as e:
            problems = e.problems
        else:
            raise AssertionError("generation succeeded with bad items %s" % sorted(bad))
    assert len(problems) >= len(bad)
    for k in sorted(bad):
        assert any(BAD_TOKEN[k] in p.item for p in problems), "%s not named; got %s" % (k, [p.item for p in problems])
    assert not any("zzgood" in p.item for p in problems), [p.item for p in problems]
    assert all(p.item and isinstance(p.reason, str) and p.reason for p in problems)


@settings(**FILES)
@given(st.sets(st.sampled_from(GOOD_KINDS), min_size=1), st.integers(0, 100), st.sampled_from(QUOTED_VALUES))
def test_tc13_p3_items_at_the_limits_and_quoted_values_render(good, pct, quoted):
    with tempfile.TemporaryDirectory(prefix="agyprop-") as t:
        plugin = copy_plugin(Path(t) / "plugin")
        for k in sorted(good):
            apply_good(plugin, k, pct, quoted)
        files = render(plugin)
    if "at" in good:
        assert len(files["skills/spec-zzgood-at/SKILL.md"]) == SKILL_LIMIT
    if "below" in good:
        assert len(files["skills/spec-zzgood-below/SKILL.md"]) == SKILL_LIMIT - 1
    if "desc1024" in good:
        assert len(decode_scalar(fm_raw(text(files, "skills/spec-zzgood-desc/SKILL.md"), "description"))) == DESC_LIMIT
    if "quoted" in good:
        doc = text(files, "skills/spec-zzgood-quoted/SKILL.md")
        assert decode_scalar(fm_raw(doc, "description")) == quoted
        assert decode_scalar(fm_raw(doc, "argument-hint")) == quoted


# --------------------------------------------------------------------------- P-6


@settings(**FILES)
@given(variants(), st.integers(0, 10**6))
def test_tc13_p6_identical_bytes_in_any_order(v, seed):
    with tempfile.TemporaryDirectory(prefix="agyprop-") as t:
        root = Path(t)
        first_src = copy_plugin(root / "one" / "plugin")
        build_variant(first_src, v)
        second_src = shuffled_copy(first_src, root / "two" / "plugin", seed)
        second_runner = root / "two" / "runner.mjs"
        second_runner.write_bytes(RUNNER.read_bytes())
        a = render(first_src)
        b = render(first_src)
        c = render(second_src, second_runner)
        assert a == b == c
        assert list(a) == list(b) == list(c) == sorted(a)
        for p, data in a.items():
            assert str(root).encode() not in data, "temporary path in %s" % p
        for p in ("ck-manifest.json", "plugin.json"):
            assert not re.search(rb"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", a[p]), "a date in %s" % p
            assert not re.search(rb"\b1[5-9]\d{8}\b", a[p]), "a timestamp in %s" % p


# --------------------------------------------------------------------------- P-7


def check_grants(granted, tools_line):
    want = expected_grants(tools_line)
    assert set(granted) == want, "granted %s, expected %s for %r" % (sorted(granted), sorted(want), tools_line)
    assert (set(granted) & EDIT_TOOLS != set()) == (want & EDIT_TOOLS != set())
    assert (set(granted) & SHELL_TOOLS != set()) == (want & SHELL_TOOLS != set())
    assert set(granted) <= FULL_SET


@settings(**PURE)
@given(st.one_of(st.none(), tools_lines()))
def test_tc13_p7_agent_tools_grant_exactly_the_sources_tools(tools_line):
    meta = {"name": "zzrole", "description": "A role"}
    if tools_line is not None:
        meta["tools"] = tools_line
    check_grants(gen().agent_tools(meta), tools_line)


@settings(**FILES)
@given(st.lists(st.one_of(st.none(), tools_lines()), min_size=1, max_size=4))
def test_tc13_p7_rendered_agent_grants_match(lines):
    with tempfile.TemporaryDirectory(prefix="agyprop-") as t:
        plugin = copy_plugin(Path(t) / "plugin")
        for i, line in enumerate(lines):
            write_agent(plugin, "zzrole-%d" % i, line)
        files = render(plugin)
    for i, line in enumerate(lines):
        granted = parse_tools(text(files, "agents/ck-zzrole-%d.md" % i))
        assert granted is not None, "the generated agent has no tools list"
        check_grants(granted, line)


def test_tc13_p7_every_real_role_keeps_its_grants():
    files = real_render()
    for role in REAL_AGENTS:
        line = source_tools(REAL / "agents" / (role + ".md"))
        meta = {"name": role, "description": "x"}
        if line is not None:
            meta["tools"] = line
        check_grants(gen().agent_tools(meta), line)
        granted = parse_tools(text(files, "agents/ck-%s.md" % role))
        assert granted is not None, "ck-%s has no tools list" % role
        check_grants(granted, line)
