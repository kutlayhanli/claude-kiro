"""Unit tests of claude_kiro.antigravity.rewrite on the current plugin text and on changed copies."""

import json
import re
from pathlib import Path

import pytest

from claude_kiro.antigravity import rewrite

PLUGIN = Path(__file__).resolve().parent.parent / "plugin"
ROOT = "/home/u/.gemini/config/plugins/claude-kiro"
LAUNCH = re.compile(r"<!-- ck-launch: ([a-z-]+) -->\n```sh\n(.*?)\n```", re.S)


def _sources() -> dict:
    # the items the Antigravity plugin leaves out on purpose (generate.OMITTED_*) are not rewritten
    from claude_kiro.antigravity.generate import OMITTED_AGENTS, OMITTED_SKILLS
    src = {}
    for p in sorted(PLUGIN.glob("skills/*/SKILL.md")):
        if p.parent.name not in OMITTED_SKILLS:
            src[f"skills/{p.parent.name}"] = p.read_text()
    for p in sorted(PLUGIN.glob("agents/*.md")):
        if p.stem not in OMITTED_AGENTS:
            src[f"agents/{p.stem}"] = p.read_text()
    for p in sorted(PLUGIN.glob("resources/*.md")):
        src[f"resources/{p.stem}"] = p.read_text()
    return src


@pytest.fixture(scope="module")
def rewritten():
    out, problems = rewrite.rewrite_tree(_sources(), ROOT)
    assert problems == ()
    return out


def _blocks(text: str) -> dict:
    return {m.group(1): m.group(2) for m in LAUNCH.finditer(text)}


def test_every_item_is_rewritten_without_leftovers(rewritten):
    assert set(rewritten) == set(_sources())
    for item, text in rewritten.items():
        assert rewrite.leftovers(text) == (), item


def test_adaptation_matching_zero_times_is_reported_with_its_item():
    src = _sources()
    src["skills/implement"] = src["skills/implement"].replace("`exitIsolation: true`", "`other`")
    _, problems = rewrite.rewrite_tree(src, ROOT)
    assert any(p.item == "skills/implement" and "0 times" in p.reason for p in problems)


def test_adaptation_matching_twice_is_reported_with_its_item():
    src = _sources()
    src["skills/create"] = src["skills/create"] + "\n" + src["skills/create"]
    _, problems = rewrite.rewrite_tree(src, ROOT)
    assert any(p.item == "skills/create" and "2 times" in p.reason for p in problems)


def test_all_problems_are_listed_not_only_the_first():
    src = _sources()
    src["skills/create"] = src["skills/create"] + "\n" + src["skills/create"]
    src["skills/review"] = src["skills/review"].replace("**Without the Workflow tool**", "x")
    _, problems = rewrite.rewrite_tree(src, ROOT)
    assert {p.item for p in problems} >= {"skills/create", "skills/review"}


def test_questions_use_ask_question_and_keep_options(rewritten):
    for name in ("create", "plan", "review", "explore", "spawn-worktree"):
        assert "ask_question" in rewritten[f"skills/{name}"]
    sw = rewritten["skills/spawn-worktree"]
    for option in ("Keep going", "Just these tasks", "Hold merges", "(recommended for a spec)"):
        assert option in sw
    assert "(Recommended)" in rewritten["resources/asking-me"]
    assert "Switch (recommended)" in rewritten["skills/plan"]


def test_implement_separates_one_task_from_a_whole_spec(rewritten):
    blocks = _blocks(rewritten["skills/implement"])
    assert "prepare role-call" in blocks["single-task"]
    assert "prepare spec-implement" in blocks["whole-spec"]
    assert "prepare spec-implement" not in blocks["single-task"]


def test_spawn_worktree_has_one_task_batch_block_and_keeps_approval(rewritten):
    sw = rewritten["skills/spawn-worktree"]
    assert list(_blocks(sw)) == ["task-batch"]
    assert "prepare role-call" in _blocks(sw)["task-batch"]
    assert "ask_question to get approval" in sw
    assert "ck worktree merge <spec> <N>" in sw


def test_every_launch_is_a_marked_block_with_parsing_json(rewritten):
    expected = {"implement": {"whole-spec", "single-task"}, "spawn-worktree": {"task-batch"},
                "create": {"create", "apply-cuts"}, "review": {"review"}}
    for skill, names in expected.items():
        text = rewritten[f"skills/{skill}"]
        assert text.count("ck-launch:") == len(names)
        blocks = _blocks(text)
        assert set(blocks) == names
        for name, block in blocks.items():
            m = re.match(r"ck antigravity prepare (\S+) --args - <<'EOF'\n(.*)\nEOF$", block, re.S)
            assert m, name
            filled = re.sub(r'"<[^">]+>"', "null", m.group(2))
            assert isinstance(json.loads(filled), dict), name


def test_plain_words_are_unchanged():
    text = "The agent can read the workflow and the agents. spec: unrelated, a specs/ path, a prose spec."
    new, _ = rewrite.rewrite_text("agents/x", text, ROOT)
    assert new == text


def test_vocabulary_names():
    new, _ = rewrite.rewrite_text(
        "resources/x", "Use AskUserQuestion, /spec:plan, spec:reviewer, ${CLAUDE_PLUGIN_ROOT}/a.md and $ARGUMENTS", ROOT)
    assert new == f"Use ask_question, /spec-plan, ck-reviewer, {ROOT}/a.md and <arguments>"


def test_arguments_rule_is_at_top_of_skills_that_use_them(rewritten):
    for name in ("implement", "create", "review", "plan", "explore", "spawn-worktree"):
        text = rewritten[f"skills/{name}"]
        assert text.index(rewrite.ARGUMENT_RULE) < text.index("<arguments>", text.index(rewrite.ARGUMENT_RULE) + 5)
        assert "$ARGUMENTS" not in text
    assert rewrite.ARGUMENT_RULE not in rewritten["agents/reviewer"]


def test_leftovers_finds_each_token_form():
    for token in ("${CLAUDE_PLUGIN_ROOT}", "$CLAUDE_PLUGIN_ROOT", "<plugin-root>", "$ARGUMENTS", "AskUserQuestion",
                  "SendMessage", "TaskCreate", "TaskUpdate", "TodoWrite", "Workflow tool", "/spec:plan",
                  "spec:reviewer", "ExitWorktree", "/model"):
        for form in ("%s", "`%s`", "**%s**", "x(%s)"):
            assert rewrite.leftovers(form % token), (form, token)
