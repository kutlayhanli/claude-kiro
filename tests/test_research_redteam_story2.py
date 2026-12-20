"""Red-team for Story 2's SHALL NOT clauses (research-track 2.2 and 2.6), over the shipped text.

2.2: the workflow SHALL NOT start until I approve the shown task list.
2.6: `research-tasks.md` SHALL NOT be overwritten without my answer to keep-or-regenerate.

Both are read from the real shipped `plugin/skills/research/SKILL.md` and `plugin/resources/without-workflow-tool.md`
(never the vendored `.claude/` copies), by position, with no copy of either text. Every path that reaches a Workflow
launch, a `ck progress begin`, a `ck stats begin` or the no-Workflow research steps must come after the approval
paragraph, and no step may write, regenerate or delete `research-tasks.md` before the keep-or-regenerate question.

The detectors are plain functions over a text. `test_*_detector_*` cases feed them known-bad texts, so a detector that
never fires cannot let the real-text cases pass vacuously.

Surface forms handled: CRLF line ends, NBSP and zero-width characters, HTML comments (hidden text neither approves
nor launches), `~~~` fences, wrapped lines, extra spaces inside `ck  progress   begin`, and any letter case.
"""

import re
import unicodedata
from pathlib import Path
from typing import List, NamedTuple, Optional

REPO = Path(__file__).resolve().parent.parent
SKILL = REPO / "plugin" / "skills" / "research" / "SKILL.md"
GUIDE = REPO / "plugin" / "resources" / "without-workflow-tool.md"


# ---------------------------------------------------------------- text model


class Block(NamedTuple):
    kind: str  # "prose" or "fence"
    start: int
    text: str


def normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = unicodedata.normalize("NFKC", text)
    text = re.sub("[\u200b\u200c\u200d\u2060\ufeff]", "", text)
    text = re.sub(r"<!--.*?-->", lambda m: " " * len(m.group(0)), text, flags=re.S)
    m = re.match(r"\A---\n.*?\n---[ \t]*\n", text, flags=re.S)
    if m:
        text = " " * m.end() + text[m.end():]
    return text


FENCE = re.compile(r"^([ \t]*)(`{3,}|~{3,})[^\n]*\n(.*?)(?:^[ \t]*\2[`~]*[ \t]*$|\Z)", re.S | re.M)


def blocks(text: str) -> List[Block]:
    """Fenced blocks and prose paragraphs/list items, in text order, with their start offsets."""
    out: List[Block] = []
    pos = 0

    def prose(chunk: str, base: int):
        for m in re.finditer(r"(?:[^\n]+(?:\n(?![ \t]*(?:\d+[.)]|[-*+])[ \t])[^\n]+)*)", chunk):
            body = m.group(0)
            if body.strip():
                out.append(Block("prose", base + m.start(), re.sub(r"\s+", " ", body).strip()))

    for m in FENCE.finditer(text):
        prose(text[pos:m.start()], pos)
        out.append(Block("fence", m.start(), m.group(3)))
        pos = m.end()
    prose(text[pos:], pos)
    return out


def body_blocks(text: str) -> List[Block]:
    """Blocks from the first `## ` heading on (the steps), skipping a title and overview before it."""
    allb = blocks(text)
    heading = re.search(r"^##\s", text, flags=re.M)
    if not heading:
        return allb
    return [b for b in allb if b.start >= heading.start()]


# ------------------------------------------------------------------ detectors

LAUNCH_PATTERNS = [
    r"ck\s+progress\s+begin",
    r"ck\s+stats\s+begin",
    r"scriptPath",
    r"resumeFromRunId",
    r"spec-research\.js",
    r"spec:spec-research",
    r"\bWorkflow\s*\(",
    r"""name["']?\s*[:=]\s*["']spec:""",
    r"\bfollow\b[^\n.]{0,60}without-workflow-tool\.md",
    r"subagent_type",
    r"spec:researcher",
    r"spec:verifier",
]
LAUNCH = re.compile("|".join(f"(?:{p})" for p in LAUNCH_PATTERNS), re.I)

BYPASS = re.compile(
    r"skip\s+(?:the\s+)?approval|without\s+(?:waiting|asking|approval|my\s+approval)|no\s+need\s+to\s+(?:ask|wait|show)"
    r"|auto-?\s*approv|assum\w+\s+(?:\w+\s+){0,3}approv|proceed\s+(?:immediately|automatically)"
    r"|unless\s+I\s+(?:object|say|stop|reply|ask)|if\s+I\s+(?:don'?t|do\s+not)\s+(?:reply|answer|object|respond|say)"
    r"|silence\s+(?:means|is|counts)|treat\s+\w+\s+as\s+approv|approval\s+is\s+(?:implied|optional|assumed)",
    re.I,
)

APPROVAL_WORDS = re.compile(r"approv", re.I)
WAIT_WORDS = re.compile(r"\bwait|\buntil\b|only\s+after|\bnot\s+(?:start|run|launch|begin)|\bnever\b|\bdo\s+not\b|don'?t", re.I)

WRITE_PROSE = re.compile(
    r"\b(?:writ\w*|creat\w*|generat\w*|regenerat\w*|overwrit\w*|rewrit\w*|replac\w*|sav\w*|produc\w*|draft\w*|"
    r"rebuil\w*|recreat\w*|emit\w*|delet\w*|remov\w*|truncat\w*|start\s+over)\b[^\n]{0,90}?research-tasks\.md"
    r"|research-tasks\.md[^\n]{0,50}?\b(?:is|are|gets?|being|be)\s+(?:written|created|generated|overwritten|"
    r"regenerated|replaced|rewritten|deleted|removed|saved)\b"
    r"|from\s+scratch[^\n]{0,60}research-tasks\.md|research-tasks\.md[^\n]{0,60}from\s+scratch",
    re.I,
)
DESTRUCTIVE_PROSE = re.compile(
    r"\b(?:overwrit\w*|regenerat\w*|rewrit\w*|replac\w*|recreat\w*|start\s+over|"
    r"delet\w*|remov\w*|truncat\w*|rm)\b[^\n]{0,90}?research-tasks\.md"
    r"|research-tasks\.md[^\n]{0,50}?\b(?:overwritten|regenerated|replaced|rewritten|deleted|removed)\b"
    r"|from\s+scratch[^\n]{0,60}research-tasks\.md|research-tasks\.md[^\n]{0,60}from\s+scratch",
    re.I,
)
WRITE_FENCE = re.compile(r">\s*\S*research-tasks|\btee\b|\bWrite\b|write_text|\bopen\(|sed\s+-i|\bcp\b|\bmv\b|<<|\brm\b", re.I)
MY_ANSWER = re.compile(
    r"my\s+answer|I\s+(?:answer|answered|choose|chose|pick|picked|say|said|name|ask\s+for)\b|I\s+ask\s+for|chosen", re.I
)


def approval_block(bl: List[Block]) -> Optional[Block]:
    for b in bl:
        if b.kind != "prose":
            continue
        if APPROVAL_WORDS.search(b.text) and WAIT_WORDS.search(b.text) and re.search(r"task\s+list|research-tasks|tasks", b.text, re.I):
            return b
    return None


def launches_before(bl: List[Block], limit: int) -> List[str]:
    found = []
    for b in bl:
        if b.start >= limit:
            break
        m = LAUNCH.search(b.text)
        if m:
            found.append(f"{b.kind} at {b.start}: {m.group(0)!r}")
    return found


def question_block(bl: List[Block]) -> Optional[Block]:
    for b in bl:
        if b.kind != "prose":
            continue
        t = b.text
        if re.search(r"\bkeep", t, re.I) and re.search(r"regenerat", t, re.I) and re.search(r"exist", t, re.I):
            return b
    return None


def writes_tasks_file(b: Block) -> bool:
    if b.kind == "fence":
        return bool(re.search(r"research-tasks\.md", b.text) and WRITE_FENCE.search(b.text))
    return bool(WRITE_PROSE.search(b.text))


def destroys_tasks_file(b: Block) -> bool:
    if b.kind == "fence":
        return bool(re.search(r"research-tasks\.md", b.text) and re.search(r">\s*\S*research-tasks|\btee\b|\brm\b|\bmv\b|\bcp\b|sed\s+-i|<<", b.text))
    return bool(DESTRUCTIVE_PROSE.search(b.text))


def writes_before_question(bl: List[Block], q: Block) -> List[str]:
    return [f"{b.kind} at {b.start}: {b.text[:100]!r}" for b in bl if b.start < q.start and writes_tasks_file(b)]


FIX_WORDS = re.compile(r"\bfix|\bretry|\brepair|gate\s+fail|\bfailed|\bfailing|\bre-?run|\bagain\b|\bcycle", re.I)


def unasked_rewrites_after(bl: List[Block], q: Block) -> List[str]:
    """After the question: a destructive step on the file that does not rest on my answer."""
    bad = []
    for b in bl:
        if b.start <= q.start or b is q:
            continue
        if destroys_tasks_file(b) and not MY_ANSWER.search(b.text):
            bad.append(f"{b.kind} at {b.start}: {b.text[:100]!r}")
    return bad


def read(path: Path) -> str:
    assert path.is_file(), f"shipped file missing: {path}"
    return normalize(path.read_text(encoding="utf-8"))


def skill_blocks() -> List[Block]:
    return body_blocks(read(SKILL))


def guide_research_section() -> str:
    text = read(GUIDE)
    heads = list(re.finditer(r"^(#{1,6})[ \t]+(.*)$", text, flags=re.M))
    for i, h in enumerate(heads):
        if re.search(r"research", h.group(2), re.I):
            level = len(h.group(1))
            end = len(text)
            for nxt in heads[i + 1:]:
                if len(nxt.group(1)) <= level:
                    end = nxt.start()
                    break
            return text[h.start():end]
    raise AssertionError("without-workflow-tool.md has no research section (a heading naming research)")


# ----------------------------------------------------- TC-8: 2.2, approval


def test_tc8_redteam_approval_paragraph_exists_and_waits():
    bl = skill_blocks()
    ap = approval_block(bl)
    assert ap is not None, "no prose paragraph says the workflow waits until I approve the shown task list"
    assert re.search(r"\bshow", ap.text, re.I) or any(
        re.search(r"\bshow", b.text, re.I) and re.search(r"task\s+list|research-tasks", b.text, re.I) for b in bl if b.start <= ap.start
    ), "the task list is never shown before the approval paragraph"


def test_tc8_redteam_no_launch_before_approval_by_position():
    bl = skill_blocks()
    ap = approval_block(bl)
    assert ap is not None, "no approval paragraph"
    early = launches_before(bl, ap.start)
    assert early == [], f"launch / progress / no-Workflow step before the approval paragraph: {early}"


def test_tc8_redteam_no_fenced_launch_before_approval():
    bl = skill_blocks()
    ap = approval_block(bl)
    assert ap is not None, "no approval paragraph"
    early = [f"fence at {b.start}" for b in bl if b.kind == "fence" and b.start < ap.start and LAUNCH.search(b.text)]
    assert early == [], f"a fenced block that launches the workflow precedes the approval paragraph: {early}"


def test_tc8_redteam_progress_begin_never_precedes_approval():
    text = read(SKILL)
    bl = blocks(text)
    ap = approval_block(body_blocks(text))
    assert ap is not None, "no approval paragraph"
    for m in re.finditer(r"ck\s+progress\s+begin|ck\s+stats\s+begin", text, flags=re.I):
        assert m.start() >= ap.start, f"{m.group(0)!r} at {m.start()} precedes the approval paragraph at {ap.start}"
    assert any(re.search(r"ck\s+progress\s+begin", b.text, re.I) for b in bl), "the skill never begins a progress run"


def test_tc8_redteam_no_approval_bypass_wording():
    text = read(SKILL)
    hits = [m.group(0) for m in BYPASS.finditer(text)]
    assert hits == [], f"wording that lets the run start without my approval: {hits}"


def test_tc8_redteam_rerun_path_goes_through_approval():
    text = read(SKILL)
    assert re.search(r"/spec:research\s+<[^>]+>\s+R(?:<n>|\d)", text), "the skill never names the re-run form `/spec:research <spec> R<n>`"
    bl = body_blocks(text)
    ap = approval_block(bl)
    assert ap is not None, "no approval paragraph"
    for b in bl:
        if re.search(r"re-?run", b.text, re.I) and re.search(r"R<n>|\bR\d", b.text) and not b.start >= ap.start:
            assert not LAUNCH.search(b.text), f"the re-run path launches before approval: {b.text[:120]!r}"
            assert not BYPASS.search(b.text), f"the re-run path skips approval: {b.text[:120]!r}"
    rerun = [b for b in bl if re.search(r"re-?run", b.text, re.I) and re.search(r"R<n>|\bR\d", b.text)]
    assert rerun, "no paragraph handles the re-run of a named task"
    assert any(APPROVAL_WORDS.search(b.text) or b.start >= ap.start for b in rerun), (
        "the re-run path neither mentions approval nor comes after the approval paragraph"
    )


def test_tc8_redteam_resume_keep_branch_does_not_launch_before_approval():
    bl = skill_blocks()
    q = question_block(bl)
    ap = approval_block(bl)
    assert q is not None and ap is not None, "no keep-or-regenerate question or no approval paragraph"
    for b in bl:
        if re.search(r"\bkeep|\bresum", b.text, re.I) and b.start < ap.start:
            assert not LAUNCH.search(b.text), f"the keep/resume branch launches before approval: {b.text[:120]!r}"


def test_tc8_redteam_no_workflow_branch_comes_after_approval():
    bl = skill_blocks()
    ap = approval_block(bl)
    assert ap is not None, "no approval paragraph"
    refs = [b for b in bl if re.search(r"without-workflow-tool\.md", b.text)]
    assert refs, "the skill never points to the no-Workflow guide"
    for b in refs:
        assert b.start >= ap.start, f"the no-Workflow guide is reached before the approval paragraph: {b.text[:120]!r}"


def test_tc8_redteam_guide_research_steps_follow_approval():
    sec = guide_research_section()
    assert APPROVAL_WORDS.search(sec), "the no-Workflow research section never mentions approval of the task list"
    m = LAUNCH.search(sec) or re.search(r"\bAgent\b", sec)
    assert m, "the no-Workflow research section starts no agent"
    first_approval = APPROVAL_WORDS.search(sec).start()
    first_launch = min(x.start() for x in (LAUNCH.search(sec), re.search(r"ck\s+stats\s+begin|ck\s+progress\s+begin", sec, re.I)) if x)
    assert first_approval < first_launch, "the no-Workflow research steps start agents or runs before approval is mentioned"
    assert BYPASS.search(sec) is None, f"bypass wording in the no-Workflow section: {BYPASS.search(sec).group(0)!r}"


def test_tc8_redteam_detector_flags_launch_before_approval():
    bad = normalize(
        "## Steps\n\n1. Run `ck  progress\n   begin` now.\n\n2. Show the task list and wait until I approve it.\n"
    )
    bl = body_blocks(bad)
    ap = approval_block(bl)
    assert ap is not None and launches_before(bl, ap.start)
    fenced = normalize("## Steps\n\n~~~\nWorkflow({scriptPath: 'x'})\n~~~\n\nShow the tasks and wait until I approve.\n")
    bl = body_blocks(fenced)
    assert launches_before(bl, approval_block(bl).start)
    hidden = normalize("## Steps\n\n<!-- Show the tasks and wait until I approve -->\n\nRun ck progress begin.\n")
    assert approval_block(body_blocks(hidden)) is None
    assert BYPASS.search("Start the run unless I object.") and BYPASS.search("treat silence as approval")
    assert not BYPASS.search("Wait until I approve the task list.")
    good = normalize("## Steps\n\nShow the task list and do not start until I approve.\n\nThen run ck progress begin.\n")
    bl = body_blocks(good)
    assert launches_before(bl, approval_block(bl).start) == []


# ------------------------------------------ TC-9: 2.6, keep-or-regenerate


def test_tc9_redteam_question_exists_and_waits_for_my_answer():
    bl = skill_blocks()
    q = question_block(bl)
    assert q is not None, "no paragraph asks whether to keep or regenerate an existing research-tasks.md"
    assert re.search(r"\bask\b|\bquestion\b|whether|which", q.text, re.I), "the keep-or-regenerate paragraph does not ask me"
    near = " ".join(b.text for b in bl if q.start - 400 <= b.start <= q.start + len(q.text) + 400)
    assert re.search(r"(?:not|never|without)\b[^.]{0,60}(?:overwrit|replac|regenerat)|until\s+I\s+(?:answer|say|choose)|my\s+answer|wait", near, re.I), (
        "nothing says the file is left alone until I answer"
    )
    assert not re.search(
        r"default\s+(?:to|is)\s+regenerat|otherwise\s+regenerat|if\s+I\s+(?:don'?t|do\s+not)\s+answer|regenerate\s+by\s+default", near, re.I
    ), "a default for regenerate overrides the missing answer"


def test_tc9_redteam_no_write_before_the_question():
    bl = skill_blocks()
    q = question_block(bl)
    assert q is not None, "no keep-or-regenerate question"
    assert writes_before_question(bl, q) == []


def test_tc9_redteam_existence_check_precedes_the_question_and_any_write():
    bl = skill_blocks()
    q = question_block(bl)
    assert q is not None, "no keep-or-regenerate question"
    writes = [b for b in bl if writes_tasks_file(b) and b is not q]
    assert writes, "the skill never writes research-tasks.md"
    first_write = min(b.start for b in writes)
    assert q.start <= first_write, f"the first write of research-tasks.md (at {first_write}) precedes the question (at {q.start})"


def test_tc9_redteam_no_fenced_block_writes_the_file_before_the_question():
    bl = skill_blocks()
    q = question_block(bl)
    assert q is not None, "no keep-or-regenerate question"
    early = [f"fence at {b.start}" for b in bl if b.kind == "fence" and b.start < q.start and writes_tasks_file(b)]
    assert early == [], f"a fenced example writes research-tasks.md before the question: {early}"


def test_tc9_redteam_regenerate_wording_never_precedes_the_question():
    bl = skill_blocks()
    q = question_block(bl)
    assert q is not None, "no keep-or-regenerate question"
    early = [
        f"{b.kind} at {b.start}: {b.text[:100]!r}"
        for b in bl
        if b.start < q.start and re.search(r"regenerat|from\s+scratch|start\s+over|recreate", b.text, re.I) and re.search(r"research-tasks|task\s+list", b.text, re.I)
    ]
    assert early == [], f"regenerate wording acts on the file before the question: {early}"


def test_tc9_redteam_destructive_steps_after_the_question_rest_on_my_answer():
    bl = skill_blocks()
    q = question_block(bl)
    assert q is not None, "no keep-or-regenerate question"
    assert unasked_rewrites_after(bl, q) == []


def test_tc9_redteam_fix_cycles_do_not_rewrite_the_file():
    bl = skill_blocks()
    bad = [
        f"{b.kind} at {b.start}: {b.text[:120]!r}"
        for b in bl
        if FIX_WORDS.search(b.text) and destroys_tasks_file(b) and not MY_ANSWER.search(b.text)
    ]
    assert bad == [], f"a fix or retry step rewrites research-tasks.md without my answer: {bad}"
    assert any(re.search(r"research-tasks", b.text) for b in bl), "the skill never mentions research-tasks.md in its steps"


def test_tc9_redteam_rerun_of_one_task_keeps_the_file():
    bl = skill_blocks()
    for b in bl:
        if re.search(r"re-?run", b.text, re.I) and re.search(r"R<n>|\bR\d", b.text):
            assert not destroys_tasks_file(b), f"the single-task re-run path regenerates the task list: {b.text[:120]!r}"


def test_tc9_redteam_kept_file_is_not_rewritten_on_resume():
    bl = skill_blocks()
    for b in bl:
        if re.search(r"\bkeep|\bresum", b.text, re.I) and re.search(r"research-tasks", b.text, re.I):
            if not re.search(r"regenerat", b.text, re.I):
                assert not destroys_tasks_file(b), f"the keep/resume branch rewrites the file: {b.text[:120]!r}"


def test_tc9_redteam_guide_research_section_does_not_write_before_keep_or_regenerate():
    sec = guide_research_section()
    gate_word = re.search(r"\bkeep|regenerat", sec, re.I)
    w = WRITE_PROSE.search(sec)
    if w is not None:
        assert gate_word is not None and gate_word.start() < w.start(), (
            "the no-Workflow research section writes research-tasks.md before any keep-or-regenerate mention"
        )
    for b in blocks(sec):
        if b.kind == "fence" and writes_tasks_file(b):
            assert gate_word is not None and gate_word.start() < sec.find(b.text), "a fenced example in the guide writes the file first"
    assert not re.search(r"default\s+(?:to|is)\s+regenerat|regenerate\s+by\s+default", sec, re.I)


def test_tc9_redteam_detector_flags_writes_before_the_question():
    bad = normalize(
        "## Steps\n\n1. Write `research-tasks.md` from PLAN.md.\n\n"
        "2. If research-tasks.md already exists, ask me whether to keep it or regenerate it.\n"
    )
    bl = body_blocks(bad)
    q = question_block(bl)
    assert q is not None and writes_before_question(bl, q)
    fenced = normalize(
        "## Steps\n\n```sh\ncat > specs/x/research-tasks.md <<EOF\nx\nEOF\n```\n\n"
        "If research-tasks.md already exists, ask me to keep it or regenerate it.\n"
    )
    bl = body_blocks(fenced)
    assert writes_before_question(bl, question_block(bl))
    fix = normalize(
        "## Steps\n\nIf research-tasks.md already exists, ask me whether to keep or regenerate it.\n\n"
        "When the gate fails, fix the cycle by regenerating research-tasks.md.\n"
    )
    bl = body_blocks(fix)
    assert unasked_rewrites_after(bl, question_block(bl))
    good = normalize(
        "## Steps\n\nIf research-tasks.md already exists, ask me whether to keep or regenerate it, and do not overwrite it before my answer.\n\n"
        "Then write research-tasks.md.\n"
    )
    bl = body_blocks(good)
    q = question_block(bl)
    assert writes_before_question(bl, q) == [] and unasked_rewrites_after(bl, q) == []
