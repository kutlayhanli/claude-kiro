"""Contract tests over the shipped research route text (research-track Task 47).

TC-1, TC-2, TC-5, TC-6, TC-7, TC-8, TC-9, TC-12 (doc part), TC-13 (skill text), TC-81, TC-83.

These read the real shipped files (plugin skills, output style, guides, README, docs site, plugin.json), never the
vendored `.claude/commands/spec/*.md` copies. They prove the shipped text says these things, not that a session
obeys it. Where a criterion is about order, the assertion compares positions in the text. Project modules are
imported inside the test body so a missing module fails one test, not collection.
"""

import json
import re
from pathlib import Path
from typing import List, Optional

REPO = Path(__file__).resolve().parent.parent
PLAN_SKILL = REPO / "plugin" / "skills" / "plan" / "SKILL.md"
CREATE_SKILL = REPO / "plugin" / "skills" / "create" / "SKILL.md"
EXPLORE_SKILL = REPO / "plugin" / "skills" / "explore" / "SKILL.md"
RESEARCH_SKILL = REPO / "plugin" / "skills" / "research" / "SKILL.md"
STYLE = REPO / "plugin" / "output-styles" / "spec-driven.md"
GUIDE = REPO / "plugin" / "resources" / "without-workflow-tool.md"
PLUGIN_JSON = REPO / "plugin" / ".claude-plugin" / "plugin.json"
README = REPO / "README.md"
COMMANDS_HTML = REPO / "docs" / "commands.html"

ARROW = r"(?:->|→|-&gt;|&rarr;|&#8594;|&#x2192;)"
ROUTE = re.compile(
    r"plan\s*" + ARROW + r"\s*research\s*" + ARROW + r"\s*\(?\s*back to plan\s*\|\s*create\s*\)?", re.I
)


def read(path: Path) -> str:
    assert path.is_file(), f"shipped file missing: {path}"
    return path.read_text(encoding="utf-8")


def split_fences(text: str):
    """Return (prose, template): template is the content of fenced blocks, prose everything else."""
    parts = re.split(r"^```[^\n]*\n(.*?)^```[ \t]*$", text, flags=re.S | re.M)
    return "".join(parts[0::2]), "\n".join(parts[1::2])


def strip_frontmatter(text: str) -> str:
    m = re.match(r"\A---\n.*?\n---[ \t]*\n", text, flags=re.S)
    return text[m.end():] if m else text


def first(pattern: str, text: str, start: int = 0) -> Optional[int]:
    m = re.compile(pattern, re.I | re.S).search(text, start)
    return m.start() if m else None


def paragraphs(text: str) -> List[str]:
    return [p for p in re.split(r"\n\s*\n|\n(?=\s*(?:\d+\.|-)\s)", text) if p.strip()]


def para_with(text: str, *patterns: str) -> Optional[str]:
    for p in paragraphs(text):
        if all(re.search(pat, p, re.I | re.S) for pat in patterns):
            return p
    return None


def strip_tags(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html)


def prose_of(path: Path) -> str:
    return split_fences(strip_frontmatter(read(path)))[0]


def section(text: str, heading_pattern: str) -> str:
    """The text from a `## ` heading matching the pattern up to the next `## ` heading."""
    m = re.search(r"^##\s+[^\n]*(?:" + heading_pattern + r")[^\n]*$", text, re.I | re.M)
    assert m, f"no `## ` heading matching {heading_pattern!r}"
    nxt = re.search(r"^## ", text[m.end():], re.M)
    return text[m.start(): m.end() + nxt.start()] if nxt else text[m.start():]


# ---------------------------------------------------------------- TC-1


def test_tc1_plan_skill_offers_research_section_with_fields_and_documented_defaults():
    text = read(PLAN_SKILL)
    prose, _ = split_fences(strip_frontmatter(text))
    para = para_with(
        prose, r"## Research", r"question", r"scope", r"depth", r"cap", r"search", r"fetch", r"verifier", r"Informs"
    )
    assert para, "the plan skill must offer a `## Research` section listing question, scope, depth, caps and Informs"
    assert para_with(prose, r"spend cap"), "the plan skill must offer a run spend cap"
    shown = para_with(prose, r"default", r"cap", r"\bshow|\bshown|\btell me|\bsay\b")
    assert shown, "the plan skill must say missing caps get the documented defaults, shown to me"

    from claude_kiro import research_tasks

    for depth, cap in research_tasks.DEFAULT_CAPS.items():
        assert re.search(rf"\b{depth}\b[^\n]{{0,40}}\b{cap}\b", prose, re.I), (
            f"the skill must state the default cap {cap} for depth {depth}"
        )
    spend = research_tasks.DEFAULT_SPEND_CAP_USD
    spend_re = re.escape(f"{spend:g}")
    assert re.search(rf"spend cap[^\n]{{0,80}}\$?{spend_re}\b|\$?{spend_re}\b[^\n]{{0,80}}spend cap", prose, re.I), (
        f"the skill must state the default run spend cap {spend}"
    )


def test_tc1_plan_skill_research_template_passes_the_readiness_parser():
    _, template = split_fences(read(PLAN_SKILL))
    m = re.search(r"^## Research\s*$", template, re.M)
    assert m, "the plan skill's fenced PLAN.md template lacks a `## Research` section"
    rest = template[m.start():]
    nxt = re.search(r"^## (?!Research\s*$)", rest[len("## Research"):], re.M)
    sec = rest[: len("## Research") + nxt.start()] if nxt else rest
    assert re.search(r"^### Q\d+:", sec, re.M), "the template's `## Research` section holds no `### Q<n>:` question"

    from claude_kiro import research_tasks

    plan = "# Plan: demo\n\n**Status:** Research planned\n\n" + sec.rstrip() + "\n"
    readiness = research_tasks.research_readiness(plan)
    assert readiness.ok, f"the template's Research section is refused by research_readiness: {readiness}"


# ---------------------------------------------------------------- TC-2


def test_tc2_research_planned_status_check_order_and_next_step():
    prose = prose_of(PLAN_SKILL)
    assert "Research planned" in prose, "the plan skill never names Status `Research planned`"
    change = first(r"status to `?Research planned`?", prose)
    assert change is not None, "no step sets Status to `Research planned`"
    plain = [
        m.start() for m in re.finditer(r"ck principles check(?![^\n]{0,40}--research)", prose) if m.start() < change
    ]
    assert plain, "plain `ck principles check` must be required before Status becomes `Research planned`"
    para = para_with(prose, r"Research planned", r"ck principles check", r"Decided|same")
    assert para, "the skill must require the same `ck principles check` for `Research planned` as for `Decided`"
    research_check = first(r"ck principles check[^\n]{0,60}--research", prose)
    assert research_check is not None and research_check > change, (
        "the `--research` check must come after the status change"
    )
    nxt = first(r"/spec:research (\[?<?\[?feature-name\]?>?|<spec>|\[?spec\]?)", prose, change)
    assert nxt is not None, "the skill must tell me to run `/spec:research <spec>` after the status change"
    ask = para_with(
        prose, r"\bask\b|AskUserQuestion", r"which decision", r"question", r"feed|inform"
    )
    assert ask, "the skill must ask which decision a question feeds"
    assert prose.find(ask) < change, "the ask for an orphan question's decision must precede the status change"


# ---------------------------------------------------------------- TC-5


def test_tc5_plan_resume_reads_research_md_and_cites_findings_and_unknowns():
    prose = prose_of(PLAN_SKILL)
    para = para_with(prose, r"RESEARCH\.md", r"resume|resuming|read", r"findings?", r"unknown", r"rationale")
    assert para, "the resume step must read RESEARCH.md and cite findings and the still-unknown list in rationale"


# ---------------------------------------------------------------- TC-6


def test_tc6_create_skill_treats_research_planned_as_not_decided():
    prose = prose_of(CREATE_SKILL)
    para = para_with(prose, r"Research planned", r"open (decisions|items|questions)", r"/spec:research", r"/spec:plan")
    assert para, "create must treat `Research planned` as not Decided, list open decisions, and point to /spec:research or /spec:plan"
    assert re.search(r"not\s+`?Decided`?|isn'?t\s+`?Decided`?|undecided", para, re.I) or re.search(
        r"open (decisions|items|questions)", para, re.I
    )
    decided = [p for p in paragraphs(prose) if re.match(r"\s*(?:[-*]\s*)?\*\*Status\s+`?Decided`?", p)]
    assert decided, "cannot find the `Decided` branch of create's PLAN.md step"
    for p in decided:
        assert "Research planned" not in p, "the `Decided` branch must not match `Research planned`: " + p


# ---------------------------------------------------------------- TC-7


def test_tc7_explore_is_for_experiments_and_research_for_questions_from_sources():
    prose = prose_of(EXPLORE_SKILL)
    assert para_with(prose, r"experiments?", r"\bcode\b", r"systems?"), (
        "the explore skill must describe itself as experiments on code and systems"
    )
    assert para_with(prose, r"/spec:research", r"sources?"), (
        "the explore skill must name /spec:research as the route for answering questions from sources"
    )


def test_tc7_output_style_routes_research_and_explore():
    prose = prose_of(STYLE)
    assert para_with(prose, r"Research planned", r"/spec:research"), (
        "the output style must suggest /spec:research after a `Research planned` plan"
    )
    assert para_with(prose, r"/spec:explore", r"experiments?"), (
        "the output style must suggest /spec:explore for experiments"
    )


# ---------------------------------------------------------------- TC-8


def test_tc8_research_skill_writes_tasks_file_shows_it_and_waits_for_approval():
    prose = prose_of(RESEARCH_SKILL)
    assert para_with(
        prose, r"research-tasks\.md", r"question", r"informs", r"dependenc", r"depth", r"cap", r"spend cap"
    ), "the skill must write research-tasks.md with question, informs, dependencies, depth, caps and the spend cap"
    assert para_with(prose, r"research-tasks\.md", r"\bshow\b"), "the skill must show research-tasks.md to me"
    approval = para_with(prose, r"approv", r"\bwait|\buntil|\bbefore|\bonly after", r"\bworkflow\b")
    assert approval, "the skill must wait for my approval before the Workflow call"
    a_start = prose.find(approval)
    launches = [
        m.start()
        for m in re.finditer(
            r"\b(call|launch|start)\w*\b[^.\n]{0,60}\bWorkflow\b|\bWorkflow\b\s+(tool\s+)?(call|launch)", prose, re.I
        )
        if not (a_start <= m.start() < a_start + len(approval))
    ]
    assert launches, "cannot locate the Workflow launch in the skill"
    assert min(launches) > a_start, "the approval text must precede the Workflow launch"
    assert para_with(prose, r"\b(change|changes|edit|edits|revis)", r"\brevise|\brevising", r"\bshow\b.{0,40}\bagain|\bagain\b"), (
        "on requested changes the skill must revise research-tasks.md and show it again"
    )


# ---------------------------------------------------------------- TC-9


def test_tc9_research_skill_refusals_and_keep_or_regenerate():
    prose = prose_of(RESEARCH_SKILL)
    assert para_with(prose, r"PLAN\.md", r"missing|no PLAN|does not exist|doesn'?t exist", r"refus|stop", r"/spec:plan"), (
        "the skill must refuse when PLAN.md is missing and point to /spec:plan"
    )
    assert para_with(prose, r"Status", r"Research planned", r"Decided", r"refus|stop", r"/spec:plan"), (
        "the skill must refuse when Status is neither `Research planned` nor `Decided`, pointing to /spec:plan"
    )
    assert para_with(prose, r"## Research", r"refus|stop", r"without|no |missing|lacks"), (
        "the skill must refuse without a `## Research` section"
    )
    keep = para_with(prose, r"research-tasks\.md", r"\bkeep\b", r"regenerat", r"\bask\b|AskUserQuestion")
    assert keep, "the skill must ask keep-or-regenerate when research-tasks.md exists"
    write = para_with(prose, r"\bwrite|\bwrites|\bcreate", r"research-tasks\.md", r"PLAN\.md")
    assert write, "cannot locate where the skill writes research-tasks.md"
    assert prose.find(keep) < prose.find(write) or write == keep, (
        "keep-or-regenerate must be asked before research-tasks.md is written"
    )
    assert re.search(r"before[^.\n]{0,80}(writ|overwrit)|never overwrit|without (asking|overwrit)", keep, re.I) or (
        prose.find(keep) < prose.find(write)
    )


# ---------------------------------------------------------------- TC-12 (doc)


def test_tc12_without_workflow_guide_documents_the_research_path():
    sec = section(read(GUIDE), r"research")
    assert "ck stats begin --kind research" in sec, "the research section must name `ck stats begin --kind research`"
    assert "spec:researcher" in sec and "spec:verifier" in sec, (
        "the research section must name the agent types spec:researcher and spec:verifier"
    )
    assert para_with(sec, r"\bRead\b", r"ticket", r"first"), "the section must tell each agent to Read its ticket first"
    assert para_with(sec, r"unattributed", r"prove|proves|proof", r"nothing"), (
        "the section must say a fetch the main session makes is unattributed and proves nothing"
    )


# ---------------------------------------------------------------- TC-13 (text)


def test_tc13_research_skill_summary_lists_outcomes_and_asks_where_next():
    prose = prose_of(RESEARCH_SKILL)
    assert para_with(prose, r"answered", r"unverified-heavy", r"failed", r"unstarted"), (
        "the skill's summary must list answered, unverified-heavy, failed and unstarted tasks"
    )
    assert para_with(prose, r"back to (/spec:)?plan", r"on to (/spec:)?create", r"\bask\b|AskUserQuestion"), (
        "the skill must ask back-to-plan versus on-to-create"
    )


# ---------------------------------------------------------------- TC-81


def test_tc81_each_doc_shows_spec_research_and_the_route():
    plugin = json.loads(read(PLUGIN_JSON))["description"]
    docs = {
        "README.md": read(README),
        "plugin/output-styles/spec-driven.md": read(STYLE),
        "plugin/resources/without-workflow-tool.md": read(GUIDE),
        "plugin/.claude-plugin/plugin.json description": plugin,
        "docs/commands.html": strip_tags(read(COMMANDS_HTML)),
    }
    for name, text in docs.items():
        assert "/spec:research" in text, f"{name} does not mention /spec:research"
        assert ROUTE.search(text.replace("`", "")), (
            f"{name} does not show the route `plan -> research -> (back to plan | create)`"
        )


# ---------------------------------------------------------------- TC-83


def _allow_rule_near_webfetch(text: str) -> bool:
    return any(
        re.search(r"allow", text[max(0, m.start() - 300): m.end() + 300], re.I) for m in re.finditer(r"WebFetch", text)
    )


def test_tc83_readme_and_research_skill_say_in_session_only_and_give_webfetch_rule():
    for path in (README, RESEARCH_SKILL):
        text = read(path)
        window = [
            text[max(0, m.start() - 300): m.end() + 300] for m in re.finditer(r"in-session", text, re.I)
        ]
        assert any(
            re.search(r"only", w, re.I) and re.search(r"\bnot\b[^\n]{0,40}ck run|ck run[^\n]{0,60}\bnot\b|never[^\n]{0,40}ck run", w, re.I)
            for w in window
        ), f"{path.name} must say research runs in-session only, not under `ck run`"
        assert _allow_rule_near_webfetch(text), f"{path.name} must give the WebFetch permission allow rule"
