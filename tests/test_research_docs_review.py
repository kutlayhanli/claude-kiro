"""Contract tests over the shipped research and plan skill text (research-track Task 64, review findings R7, D5, T5).

TC-111 (2.1, 2.2, 1.8, 7.2), TC-115 (6.1, 7.1), TC-119 (8.6, 1.5).

These read the real shipped skill files, never the vendored `.claude/commands/spec/*.md` copies. They prove the
shipped text says these things, not that a session obeys it. Where a criterion is about order, the assertion
compares positions in the text.
"""

import re
from pathlib import Path
from typing import Optional

REPO = Path(__file__).resolve().parent.parent
RESEARCH_SKILL = REPO / "plugin" / "skills" / "research" / "SKILL.md"
PLAN_SKILL = REPO / "plugin" / "skills" / "plan" / "SKILL.md"


def read(path: Path) -> str:
    assert path.is_file(), f"shipped file missing: {path}"
    return path.read_text(encoding="utf-8")


def step_body(text: str, number: int) -> str:
    """The text of `## Step <number>: ...` up to the next `## ` heading."""
    m = re.search(rf"^## Step {number}\b[^\n]*\n(.*?)(?=^## |\Z)", text, flags=re.S | re.M)
    assert m, f"cannot locate step {number} in the shipped skill"
    return m.group(1)


def paragraph_with(text: str, *patterns: str) -> Optional[str]:
    for p in re.split(r"\n\s*\n", text):
        if all(re.search(pat, p, re.I | re.S) for pat in patterns):
            return p
    return None


def test_tc111_step3_approval_list_names_run_call_cap_and_marks_default():
    step3 = step_body(read(RESEARCH_SKILL), 3)
    # The approval list is the paragraph that shows me the task list (not the file-format paragraph above it).
    shown = paragraph_with(step3, r"\bShow me the task list\b")
    assert shown, "step 3 must show me the task list for approval"
    spend = re.search(r"run spend cap", shown, re.I)
    calls = re.search(r"run call cap", shown, re.I)
    assert spend, "the approval list must name the run spend cap"
    assert calls, "the approval list must name the run call cap beside the run spend cap"
    caps = re.search(r"\bcap\b", shown[: calls.start()], re.I)
    assert caps, "the approval list must name the task caps (depth and cap) before the run call cap"
    assert re.search(r"(defaulted|default)", shown[calls.end():], re.I) or re.search(
        r"run call cap[^.]*default", shown, re.I
    ), "the approval list must say a defaulted run call cap is marked as defaulted"
    assert re.search(r"marking[^.]*default", shown, re.I), "defaults must be marked in the approval list"


def test_tc115_progress_end_only_after_workflow_returns():
    text = read(RESEARCH_SKILL)
    step5 = step_body(text, 5)
    step6 = step_body(text, 6)
    cmd = step6.find("ck progress end")
    assert cmd >= 0, "step 6 must run `ck progress end`"
    before = step6[:cmd]
    returns = re.search(r"Workflow returns", before, re.I)
    assert returns, "step 6 must state, before the `ck progress end` command, that it waits for the Workflow's result"
    assert re.search(r"\bonly after\b", before[: returns.end()], re.I), "step 6 must say `only after` the Workflow returns"
    assert re.search(r"launch (?:failed|did not happen)|refused", before, re.I), (
        "step 6 must also allow ending when the launch failed or was refused"
    )
    # Step 5 must not end at "it is running" with step 6 following unconditionally: it waits for the result.
    running = re.search(r"it is running", step5, re.I)
    assert running, "cannot locate where step 5 tells me the run is running"
    after = step5[running.end():]
    assert re.search(r"\bwait", after, re.I) and re.search(r"result", after, re.I), (
        "step 5 must say the skill waits for the Workflow's result after telling me it is running"
    )


def test_tc119_plan_resume_reads_research_and_never_cites_rejected():
    text = read(PLAN_SKILL)
    resume = paragraph_with(text, r"already exists", r"resume")
    assert resume, "cannot locate the plan skill's resume step"
    read_at = re.search(r"specs/\[feature-name\]/RESEARCH\.md", resume)
    assert read_at, "the resume step must read RESEARCH.md"
    never = re.search(r"never cite\b[^.]*RESEARCH\.rejected\.md", resume, re.I)
    assert never, "the resume step must say never to cite RESEARCH.rejected.md"
    assert read_at.start() < never.start(), "reading RESEARCH.md must be stated before the rejected-file rule"
