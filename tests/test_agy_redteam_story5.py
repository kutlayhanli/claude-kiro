"""Red team of Story 5 of spec antigravity-compatibility (Task 65): model separation between harnesses.

Written from requirements.md only:
- 5.7 WHEN the Antigravity mapping is set or changed, THE SYSTEM SHALL not change the models used by the Claude
  Code and OpenCode harnesses.

The Claude Code models are read the way a user reads them: `ck agents --json`, `ck run <spec> --dry-run --json` and the
vendored agent files `ck agents sync` writes. The OpenCode models are the `opencode` section of the two config files,
which no Antigravity command may touch. Every test takes a reading, sets or changes the Antigravity mapping in an
adversarial way, runs Antigravity steps (an unattended Antigravity dry run, `ck agents sync`, `ck update --dry-run`)
and takes the reading again. Nothing is mocked: the real `ck` runs against the stand-in `agy` of `agy_helpers`.

Tests are named `test_tc30_redteam_<slug>`.
"""

import json
from pathlib import Path
from typing import Any, Dict, Optional

import pytest

import agy_helpers as H

OPENCODE = {"roles": {"reviewer": "opencode-go/deepseek-v4.1-flash#medium", "implementer": "opencode-go/x#high"}}
CLAUDE_AGENTS = {"implementer": {"model": "haiku", "effort": "low"},
                 "reviewer": {"model": "sonnet", "effort": "medium"}}


# --------------------------------------------------------------------------- world


class World:
    def __init__(self, tmp_path: Path):
        self.env = H.agy_env(tmp_path)
        self.ms = H.mini_spec(tmp_path, 2)
        self.root = self.ms.root
        self.global_file = Path(self.env.env["CK_CONFIG_HOME"]) / "config.json"
        self.project_file = self.root / "specs" / "ck.json"
        self.write(self.global_file, {"agents": CLAUDE_AGENTS, "opencode": OPENCODE})
        self.write(self.project_file, {"agents": {"fixer": {"model": "opus", "effort": "high"}},
                                       "opencode": {"roles": {"fixer": "opencode-go/y#low"}}})

    # -- config files
    def write(self, path: Path, data: Dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2) + "\n")

    def read(self, path: Path) -> Dict[str, Any]:
        return json.loads(path.read_text())

    def set_agy(self, where: str, section: Any) -> None:
        """Replace the `antigravity` section (any JSON value) in the global file, the project file or both."""
        for path in {"global": [self.global_file], "project": [self.project_file],
                     "both": [self.global_file, self.project_file]}[where]:
            data = self.read(path)
            if section is None:
                data.pop("antigravity", None)
            else:
                data["antigravity"] = section
            self.write(path, data)

    # -- readings
    def ck(self, *args: str):
        return self.env.ck(*args, cwd=self.root)

    def reading(self) -> Dict[str, Any]:
        agents = self.ck("agents", "--json")
        assert agents.returncode == 0, agents.stdout + agents.stderr
        sync = self.ck("agents", "sync")
        assert sync.returncode == 0, sync.stdout + sync.stderr
        dry = self.ck("run", "mini", "--dry-run", "--json")
        assert dry.returncode == 0, dry.stdout + dry.stderr
        vendored = {p.name: p.read_text() for p in sorted((self.root / ".claude" / "agents").glob("ck-*.md"))}
        assert vendored, "ck agents sync wrote no ck-*.md files"
        opencode = {str(p): self.read(p).get("opencode") for p in (self.global_file, self.project_file)}
        run = json.loads(dry.stdout)
        run.pop("log", None)    # the log name carries the time of the call
        return {"agents": json.loads(agents.stdout), "run": run, "vendored": vendored,
                "opencode": opencode}

    # -- Antigravity steps
    def agy_run(self, expect_ok: bool = True):
        out = self.ck("run", "mini", *H.CMD_RUN_HARNESS, "--dry-run", "--json")
        if expect_ok:
            assert out.returncode == 0, "Antigravity dry run failed:\n%s%s" % (out.stdout, out.stderr)
        return out

    def agy_steps(self) -> None:
        """Everything a user might run between two readings."""
        installed = self.ck(*H.CMD_INSTALL)
        assert installed.returncode == 0, installed.stdout + installed.stderr
        self.agy_run()
        self.ck("update", "--dry-run")
        self.ck("agents", "sync")


def same(before: Dict[str, Any], after: Dict[str, Any]) -> None:
    for key in ("agents", "run", "vendored", "opencode"):
        assert after[key] == before[key], "%s changed when only the Antigravity mapping changed" % key


def check_lenient(world: World, section: Any, refused: bool = False) -> None:
    """Set the section; the Antigravity run may be refused cleanly, the other readings must not move."""
    installed = world.ck(*H.CMD_INSTALL)
    assert installed.returncode == 0, installed.stdout + installed.stderr
    before = world.reading()
    world.set_agy("global", section)
    out = world.agy_run(expect_ok=False)
    assert "Traceback" not in out.stdout + out.stderr
    if refused:
        assert out.returncode != 0, "this Antigravity mapping must be refused (5.4)"
    world.ck("agents", "sync")
    same(before, world.reading())


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def check(world: World, section: Any, where: str = "global") -> None:
    before = world.reading()
    world.set_agy(where, section)
    world.agy_steps()
    same(before, world.reading())


# --------------------------------------------------------------------------- tests


def test_tc30_redteam_role_names_shared_by_both_configurations(world):
    roles = ("implementer", "reviewer", "fixer", "test_writer", "arbiter", "planning", "resolver")
    check(world, {"roles": {r: {"model": "Gemini Neon", "effort": "high"} for r in roles}})


def test_tc30_redteam_global_and_project_at_once(world):
    check(world, {"roles": {"reviewer": {"model": "Gemini Carbon", "effort": "high"}}}, where="both")


def test_tc30_redteam_change_twice_then_remove(world):
    before = world.reading()
    world.set_agy("global", {"roles": {"reviewer": {"model": "Gemini Neon", "effort": "xhigh"}}})
    world.agy_steps()
    same(before, world.reading())
    world.set_agy("both", {"roles": {"reviewer": {"model": "Gemini Helium", "effort": "low"}}})
    world.agy_steps()
    same(before, world.reading())
    world.set_agy("both", None)
    world.agy_steps()
    same(before, world.reading())


def test_tc30_redteam_aliases_named_opus_and_sonnet(world):
    check(world, {"aliases": {"opus": "Gemini Carbon", "sonnet": "Gemini Neon", "haiku": "Gemini Hydrogen",
                              "fable": "Gemini Helium"}})


def test_tc30_redteam_alias_named_like_a_full_claude_id(world):
    check_lenient(world, {"aliases": {"claude-opus-4-5": "Gemini Carbon", "claude-sonnet-4-5": "Gemini Helium"}})


def test_tc30_redteam_unknown_key_in_the_section(world):
    check_lenient(world, {"roles": {"reviewer": {"model": "Gemini Neon", "effort": "high", "extra": 1}},
                  "surprise": {"agents": {"implementer": {"model": "opus"}}}, "models": ["opus"]})


@pytest.mark.parametrize("section", ["oops", 7, [], ["opus"], {"roles": "opus"}, {"roles": []},
                                     {"aliases": "opus"}, {"roles": {"reviewer": None}}, {}])
def test_tc30_redteam_unusable_antigravity_section(world, section):
    installed = world.ck(*H.CMD_INSTALL)
    assert installed.returncode == 0, installed.stdout + installed.stderr
    before = world.reading()
    world.set_agy("global", section)
    out = world.agy_run(expect_ok=False)
    assert "Traceback" not in out.stdout + out.stderr, "a malformed section must be refused cleanly"
    world.ck("agents", "sync")
    after = world.reading()
    same(before, after)


def test_tc30_redteam_antigravity_section_as_null(world):
    installed = world.ck(*H.CMD_INSTALL)
    assert installed.returncode == 0, installed.stdout + installed.stderr
    before = world.reading()
    data = world.read(world.global_file)
    data["antigravity"] = None
    world.write(world.global_file, data)
    out = world.agy_run(expect_ok=False)
    assert "Traceback" not in out.stdout + out.stderr, "a null section must be refused or ignored cleanly"
    same(before, world.reading())


def test_tc30_redteam_claude_values_inside_the_antigravity_section(world):
    """Writing Claude model names into the Antigravity section must not make them Claude Code's models."""
    check_lenient(world, {"roles": {"implementer": {"model": "opus", "effort": "max"},
                                    "reviewer": {"model": "claude-opus-4-5", "effort": "high"}}},
                  refused=True)


def test_tc30_redteam_rejected_mapping_still_leaves_models_alone(world):
    """A refused mapping (a GPT model) is also 'set': it must not leak into the other harnesses."""
    before = world.reading()
    world.set_agy("both", {"roles": {"reviewer": {"model": "gpt-5", "effort": "high"}}})
    refused = world.agy_run(expect_ok=False)
    assert refused.returncode != 0, "a GPT model in the Antigravity mapping must be refused"
    same(before, world.reading())


def test_tc30_redteam_override_flags_do_not_carry_over(world):
    """`ck agents --override` of a Claude role between two readings is not an Antigravity change either."""
    before = world.reading()
    world.set_agy("global", {"roles": {"implementer": {"model": "Gemini Helium", "effort": "high"}}})
    world.agy_steps()
    same(before, world.reading())


def test_tc30_redteam_agy_write_does_not_rewrite_the_opencode_section(world):
    """The raw bytes of the `opencode` section survive, including unusual key order and unicode."""
    data = world.read(world.global_file)
    data["opencode"] = {"roles": {"reviewer": "opencode-go/d\u00e9j\u00e0#medium", "implementer": "z/q#low"},
                        "aliases": {"opus": "opencode-go/a#high"}}
    world.write(world.global_file, data)
    check(world, {"roles": {"reviewer": {"model": "Gemini Neon", "effort": "high"}}})
    assert world.read(world.global_file)["opencode"] == data["opencode"]
