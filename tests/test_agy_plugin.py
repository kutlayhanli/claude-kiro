"""Plugin generation and install through the CLI (spec antigravity-compatibility, Task 32).

TC-6 to TC-12, TC-16, TC-22, TC-97 and TC-101. Every install runs the real `ck antigravity install` in a throwaway HOME
against the stand-in `agy` (tests/agy_helpers.py). Expected names are read from `plugin/skills/*`, `plugin/agents/*.md`
and `plugin/workflows/*.js` of the source in use, never listed here. Installed names are `spec-<name>` and `ck-<name>`.
"""

import hashlib
import json
import re
import subprocess
import tomllib
from pathlib import Path

import pytest

import agy_helpers as H

REPO = H.REPO


# --------------------------------------------------------------------------- helpers


def skill_names(plugin: Path):
    return sorted(p.parent.name for p in (plugin / "skills").glob("*/SKILL.md"))


def agent_names(plugin: Path):
    return sorted(p.stem for p in (plugin / "agents").glob("*.md"))


def workflow_names(plugin: Path):
    return sorted(p.stem for p in (plugin / "workflows").glob("*.js"))


def installed_skills(plugin: Path):
    return ["spec-" + n for n in skill_names(plugin)]


def installed_agents(plugin: Path):
    return ["ck-" + n for n in agent_names(plugin)]


def snapshot(root: Path):
    """Relative path -> SHA-256 of every file under root (directories as None), so any byte change shows."""
    out = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        rel = str(p.relative_to(root))
        out[rel] = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() and not p.is_symlink() else None
    return out


def output(proc) -> str:
    return proc.stdout + "\n" + proc.stderr


def listed(env: H.AgyEnv):
    """The `claude-kiro` entry of `agy plugin list --json`, or None."""
    proc = env.agy("plugin", "list", "--json")
    assert proc.returncode == 0, proc.stderr
    found = [p for p in json.loads(proc.stdout) if p["name"] == H.PLUGIN_NAME]
    assert len(found) <= 1, found
    return found[0] if found else None


def install(env: H.AgyEnv, *extra: str):
    return env.ck(*H.CMD_INSTALL, *extra)


def installed_ok(tmp_path: Path, scenario=None, source=None) -> H.AgyEnv:
    env = H.agy_env(tmp_path, scenario, source=source)
    proc = install(env)
    assert proc.returncode == 0, output(proc)
    return env


def install_calls(env: H.AgyEnv):
    return [r for r in env.invocations() if r["argv"][:2] == ["plugin", "install"] or "install" in r["argv"][:3]]


def add_skill(source: H.SourceCopy, name: str):
    d = source.plugin / "skills" / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("---\nname: %s\ndescription: \"A skill added to the source copy\"\n---\n\n"
                                "Say hello to me and stop.\n" % name)


def add_agent(source: H.SourceCopy, name: str):
    (source.plugin / "agents" / (name + ".md")).write_text(
        "---\nname: %s\ndescription: \"An agent added to the source copy\"\ntools: Read\n---\n\nRead what you are given.\n" % name)


def add_workflow(source: H.SourceCopy, name: str):
    (source.plugin / "workflows" / (name + ".js")).write_text("// added to the source copy\nexport const name = '%s'\n" % name)


def tree_hash_of_src(source: H.SourceCopy):
    return snapshot(source.src)


def agent_tools(path: Path):
    """The `tools` of an installed agent file, from a YAML list (flow or block form)."""
    text = path.read_text()
    front = re.match(r"---\n(.*?)\n---", text, re.S).group(1)
    flow = re.search(r"^tools:\s*\[(.*?)\]\s*$", front, re.M)
    if flow:
        return [t.strip().strip("'\"") for t in flow.group(1).split(",") if t.strip()]
    block = re.search(r"^tools:\s*\n((?:\s+-\s*.+\n?)+)", front + "\n", re.M)
    assert block, "no tools list in %s" % path
    return [re.sub(r"^\s*-\s*", "", l).strip().strip("'\"") for l in block.group(1).splitlines() if l.strip()]


# --------------------------------------------------------------------------- TC-6


def test_tc6_install_lists_every_skill_and_agent(tmp_path):
    env = H.agy_env(tmp_path)
    proc = install(env)
    assert proc.returncode == 0, output(proc)
    entry = listed(env)
    assert entry is not None, "agy lists no claude-kiro plugin after install"
    plugin = REPO / "plugin"
    assert skill_names(plugin) and agent_names(plugin)
    assert sorted(entry["skills"]) == installed_skills(plugin)
    assert sorted(entry["agents"]) == installed_agents(plugin)
    assert entry["hooks"] >= 1
    for name in workflow_names(plugin):
        assert (env.plugin_dir / "workflows" / (name + ".js")).read_bytes() == (plugin / "workflows" / (name + ".js")).read_bytes()


def test_tc6_render_plugin_seam_covers_every_item(tmp_path):
    render = H.seam("render_plugin")
    source = H.source_copy(tmp_path)
    files = render(source.plugin, source.runner, tmp_path / "install-root" / H.PLUGIN_NAME)
    paths = set(files)
    for name in skill_names(source.plugin):
        assert "skills/spec-%s/SKILL.md" % name in paths
    for name in agent_names(source.plugin):
        assert "agents/ck-%s.md" % name in paths


# --------------------------------------------------------------------------- TC-7


def test_tc7_added_and_removed_items_follow_the_source(tmp_path):
    source = H.source_copy(tmp_path)
    removed_skill, removed_agent = "explore", "fixer"
    assert (source.plugin / "skills" / removed_skill).is_dir() and (source.plugin / "agents" / (removed_agent + ".md")).is_file()
    src_before = tree_hash_of_src(source)
    env = H.agy_env(tmp_path, source=source)

    add_skill(source, "zz-added")
    add_agent(source, "zzagent")
    add_workflow(source, "zz-added")
    proc = install(env)
    assert proc.returncode == 0, output(proc)
    entry = listed(env)
    assert "spec-zz-added" in entry["skills"] and "ck-zzagent" in entry["agents"]
    assert (env.plugin_dir / "workflows" / "zz-added.js").is_file()
    assert sorted(entry["skills"]) == installed_skills(source.plugin)
    assert sorted(entry["agents"]) == installed_agents(source.plugin)

    import shutil

    shutil.rmtree(source.plugin / "skills" / removed_skill)
    (source.plugin / "agents" / (removed_agent + ".md")).unlink()
    (source.plugin / "workflows" / "zz-added.js").unlink()
    shutil.rmtree(source.plugin / "skills" / "zz-added")
    (source.plugin / "agents" / "zzagent.md").unlink()
    proc = install(env)
    assert proc.returncode == 0, output(proc)
    entry = listed(env)
    assert "spec-" + removed_skill not in entry["skills"] and "ck-" + removed_agent not in entry["agents"]
    assert "spec-zz-added" not in entry["skills"] and "ck-zzagent" not in entry["agents"]
    assert not (env.plugin_dir / "workflows" / "zz-added.js").exists()
    assert not (env.plugin_dir / "skills" / ("spec-" + removed_skill)).exists()
    assert sorted(entry["skills"]) == installed_skills(source.plugin)
    assert sorted(entry["agents"]) == installed_agents(source.plugin)
    assert tree_hash_of_src(source) == src_before, "the generator under src/ changed"


# --------------------------------------------------------------------------- TC-8


def test_tc8_oversize_skill_and_unmapped_tool_are_named_and_nothing_is_installed(tmp_path):
    (tmp_path / "oversize").mkdir()
    (tmp_path / "unmapped").mkdir()
    source = H.source_copy(tmp_path / "oversize")
    name = skill_names(source.plugin)[0]
    path = source.plugin / "skills" / name / "SKILL.md"
    path.write_text(path.read_text() + "\n" + ("A filler line that makes this skill far too large to activate.\n" * 800))
    assert path.stat().st_size > 46080
    env = H.agy_env(tmp_path / "oversize", source=source)
    proc = install(env)
    assert proc.returncode != 0
    text = output(proc)
    assert name in text and re.search(r"46,?080", text), text
    assert install_calls(env) == [] and env.agent_calls() == []
    assert snapshot(env.plugins) == {}

    source = H.source_copy(tmp_path / "unmapped")
    path = source.plugin / "agents" / "auditor.md"
    text = path.read_text()
    assert "tools: Read, Grep, Glob\n" in text
    path.write_text(text.replace("tools: Read, Grep, Glob\n", "tools: Read, Grep, Glob, NotebookEdit\n"))
    env = H.agy_env(tmp_path / "unmapped", source=source)
    proc = install(env)
    assert proc.returncode != 0
    out = output(proc)
    assert "NotebookEdit" in out and "auditor" in out, out
    assert install_calls(env) == []
    assert snapshot(env.plugins) == {}


# --------------------------------------------------------------------------- TC-9


def test_tc9_validator_error_is_named_though_agy_exits_zero(tmp_path):
    env = H.agy_env(tmp_path, {"validate_errors": [["skills/spec-synthetic", "synthetic validator failure"]]})
    proc = install(env)
    assert proc.returncode != 0
    out = output(proc)
    assert "spec-synthetic" in out and "synthetic validator failure" in out, out


def test_tc9_dropped_skill_and_agent_are_each_named(tmp_path):
    env = H.agy_env(tmp_path, {"drop_skill": True, "drop_agent": True, "install_exit": 0})
    proc = install(env)
    assert proc.returncode != 0
    out = output(proc)
    plugin = REPO / "plugin"
    first_skill, first_agent = installed_skills(plugin)[0], installed_agents(plugin)[0]     # the stand-in drops the first of each
    assert first_skill in out and first_agent in out, out
    for other in installed_skills(plugin)[1:] + installed_agents(plugin)[1:]:
        assert other not in out, "%s was loaded but is named as missing: %s" % (other, out)


# --------------------------------------------------------------------------- TC-10


def _working_install_then_changed_source(tmp_path):
    source = H.source_copy(tmp_path)
    env = installed_ok(tmp_path, source=source)
    before = snapshot(env.plugin_dir)
    assert before
    add_skill(source, "zz-added")                  # the next render differs from what is installed
    return source, env, before


def _assert_working_install_untouched(env, before, plugin):
    assert snapshot(env.plugin_dir) == before
    entry = listed(env)
    assert sorted(entry["skills"]) == installed_skills(plugin) and sorted(entry["agents"]) == installed_agents(plugin)
    assert "spec-zz-added" not in entry["skills"]


def test_tc10_generation_failure_keeps_the_working_install(tmp_path):
    source, env, before = _working_install_then_changed_source(tmp_path)
    path = source.plugin / "agents" / "auditor.md"
    path.write_text(path.read_text().replace("tools: Read, Grep, Glob\n", "tools: Read, Grep, Glob, NotebookEdit\n"))
    proc = install(env)
    assert proc.returncode != 0 and "NotebookEdit" in output(proc)
    (source.plugin / "agents" / "auditor.md").write_text(path.read_text().replace(", NotebookEdit", ""))
    _assert_working_install_untouched(env, before, REPO / "plugin")


def test_tc10_plugin_install_failure_keeps_the_working_install(tmp_path):
    source, env, before = _working_install_then_changed_source(tmp_path)
    env.set(install_fail=True)
    proc = install(env)
    assert proc.returncode != 0
    env.set(install_fail=None)
    _assert_working_install_untouched(env, before, REPO / "plugin")


def test_tc10_validation_failure_keeps_the_working_install(tmp_path):
    source, env, before = _working_install_then_changed_source(tmp_path)
    env.set(validate_errors=[["skills/spec-zz-added", "synthetic validator failure"]])
    proc = install(env)
    assert proc.returncode != 0 and "synthetic validator failure" in output(proc)
    env.set(validate_errors=None)
    _assert_working_install_untouched(env, before, REPO / "plugin")


# --------------------------------------------------------------------------- TC-11


def _hook_count(plugin_dir: Path) -> int:
    data = json.loads((plugin_dir / "hooks.json").read_text())
    return sum(len(e.get("hooks", [])) for groups in data.values() for entries in groups.values() for e in entries)


def test_tc11_repeated_install_is_identical_and_lists_each_item_once(tmp_path):
    env = installed_ok(tmp_path)
    first_tree, first_entry = snapshot(env.plugin_dir), listed(env)
    proc = install(env)
    assert proc.returncode == 0, output(proc)
    assert snapshot(env.plugin_dir) == first_tree
    entry = listed(env)
    assert entry == {**first_entry}
    assert len(entry["skills"]) == len(set(entry["skills"])) == len(skill_names(REPO / "plugin"))
    assert len(entry["agents"]) == len(set(entry["agents"])) == len(agent_names(REPO / "plugin"))
    assert entry["hooks"] == first_entry["hooks"] == _hook_count(env.plugin_dir) >= 1
    names = env.agy("agents").stdout.split()
    assert len(names) == len(set(names[::2])) * 2 and len(names[::2]) == len(set(names[::2]))


# --------------------------------------------------------------------------- TC-12


def test_tc12_no_agy_says_so_exits_2_and_changes_nothing(tmp_path):
    source = H.source_copy(tmp_path)
    env = H.agy_env(tmp_path, source=source)
    env.agy_bin.unlink()
    env.env.pop(H.ENV_AGY_BIN, None)
    home_before, repo_before = snapshot(env.home), snapshot(source.root)
    proc = env.ck(*H.CMD_INSTALL, cwd=source.root)
    assert proc.returncode == 2, output(proc)
    assert "agy" in output(proc).lower()
    assert snapshot(env.home) == home_before
    assert snapshot(source.root) == repo_before


# --------------------------------------------------------------------------- TC-16


def test_tc16_ask_question_replaces_the_claude_code_question_tool(tmp_path):
    env = installed_ok(tmp_path)
    plugin = REPO / "plugin"
    pairs = []
    for name in skill_names(plugin):
        pairs.append((plugin / "skills" / name / "SKILL.md", env.plugin_dir / "skills" / ("spec-" + name) / "SKILL.md"))
    for src in sorted((plugin / "resources").glob("*.md")):
        pairs.append((src, env.plugin_dir / "resources" / src.name))
    for name in agent_names(plugin):
        pairs.append((plugin / "agents" / (name + ".md"), env.plugin_dir / "agents" / ("ck-" + name + ".md")))
    users = [(s, d) for s, d in pairs if "AskUserQuestion" in s.read_text()]
    assert users, "the source no longer uses AskUserQuestion; this check has nothing to compare"
    for src, dst in users:
        text = dst.read_text()
        assert "ask_question" in text, "%s does not name ask_question" % dst
        assert "AskUserQuestion" not in text, "%s still names AskUserQuestion" % dst


# --------------------------------------------------------------------------- TC-22


def test_tc22_role_tool_limits(tmp_path):
    env = installed_ok(tmp_path)
    tools = {role: agent_tools(env.plugin_dir / "agents" / ("ck-%s.md" % role)) for role in ("reviewer", "auditor", "runner")}
    for role, got in tools.items():
        assert "edit_file" not in got and "write_file" not in got, (role, got)
    assert "run_command" not in tools["auditor"] and "manage_task" not in tools["auditor"], tools["auditor"]
    assert "run_command" in tools["reviewer"], tools["reviewer"]


# --------------------------------------------------------------------------- TC-97


def _body(text: str) -> str:
    m = re.match(r"---\n.*?\n---\n(.*)", text, re.S)
    return (m.group(1) if m else text).strip()


def test_tc97_no_second_hand_kept_copy_of_a_plugin_item():
    tracked = subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True, check=True).stdout.split("\n")
    plugin = REPO / "plugin"
    items = [p for p in [*plugin.glob("skills/*/SKILL.md"), *plugin.glob("agents/*.md"), *plugin.glob("workflows/*.js")]]
    bodies = [(p, _body(p.read_text())) for p in items]
    assert bodies
    stray = []
    for rel in tracked:
        if not rel or rel.startswith("plugin/") or rel.startswith(".claude/"):     # the source and the vendored copies
            continue
        try:
            text = (REPO / rel).read_text()
        except (OSError, UnicodeDecodeError):
            continue
        stray += [(rel, p.name) for p, body in bodies if len(body) > 40 and body in text]
    assert stray == [], "second copies of plugin items: %r" % stray


def test_tc97_dropping_one_generated_item_fails_the_completeness_check(tmp_path):
    plugin = REPO / "plugin"
    for key in ("drop_skill", "drop_agent"):
        env = H.agy_env(tmp_path, {key: True})
        proc = install(env)
        assert proc.returncode != 0, key
        expected = installed_skills(plugin)[0] if key == "drop_skill" else installed_agents(plugin)[0]
        assert expected in output(proc), (key, output(proc))


# --------------------------------------------------------------------------- TC-101


def test_tc101_click_is_the_only_runtime_dependency():
    data = tomllib.loads((REPO / "pyproject.toml").read_text())
    deps = data["project"]["dependencies"]
    assert len(deps) == 1 and re.match(r"click\b", deps[0]), deps
