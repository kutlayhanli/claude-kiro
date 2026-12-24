"""TC-31, P-8 and P-9: the model mapping of the Antigravity harness.

P-8: a configured value that is not an offered Gemini model with a valid effort is refused with role and value; a valid
pair is accepted. P-9: changing one role changes that role's resolved model only, and no model of the Claude Code or
OpenCode harness.

The seams are `load_mapping` and `check_mapping` of `claude_kiro.antigravity.models`, called with real config files in a
throwaway directory (global config through `CK_CONFIG_HOME`, project config in `specs/ck.json`). The offered list is the
one the stand-in `agy models` prints, which lists Claude and GPT models next to the Gemini ones, as a real account does.
Project modules are imported inside the test bodies, so this file collects before the code exists.
"""

import contextlib
import hashlib
import json
import os
import tempfile
from pathlib import Path
from unittest import mock

from hypothesis import given, settings, strategies as st

import agy_helpers as H

PROPERTIES = {
    "P-8": ["test_tc31_p8_invalid_value_is_refused_with_role_and_value",
            "test_tc31_p8_invalid_effort_is_refused_with_role_and_value",
            "test_tc31_p8_pair_the_account_does_not_offer_is_refused", "test_tc31_p8_valid_pair_is_accepted",
            "test_tc31_p8_default_mapping_is_accepted"],
    "P-9": ["test_tc31_p9_changing_one_role_changes_only_that_role",
            "test_tc31_p9_order_of_changes_to_different_roles_does_not_matter",
            "test_tc31_p9_claude_code_and_opencode_models_do_not_change"],
}

SETTINGS = dict(derandomize=True, max_examples=200, database=None, deadline=None)

ROLES = ("implementer", "test_writer", "reviewer", "fixer", "reviewer_risky", "auditor", "planning", "arbiter",
         "arbiter_risky", "resolver", "orchestrator", "runner")
EFFORT_LABEL = {"low": "Low", "medium": "Medium", "high": "High", "xhigh": "XHigh"}
LABEL_EFFORT = {v: k for k, v in EFFORT_LABEL.items()}


def _offered_rows():
    return H.offered_rows()


def _gemini_pairs():
    """(family, effort) pairs that the account offers for Gemini models."""
    pairs = []
    for slug, label in _offered_rows():
        if label.startswith("Gemini ") and label.endswith(")"):
            family, _, effort = label[:-1].rpartition(" (")
            pairs.append((family, LABEL_EFFORT[effort]))
    return pairs


def _foreign_names():
    """Claude and GPT names that `agy models` lists on the same account: display name, family, slug."""
    names = []
    for slug, label in _offered_rows():
        if label.startswith("Gemini "):
            continue
        family = label.rpartition(" (")[0] or label
        names.extend([label, family, slug])
    return names


GEMINI_PAIRS = _gemini_pairs()
FAMILIES = sorted({f for f, _ in GEMINI_PAIRS})
OFFERED_EFFORTS = ("low", "medium", "high", "xhigh")
VALID_PAIR = st.sampled_from(GEMINI_PAIRS)
ROLE = st.sampled_from(ROLES)

BAD_MODELS = st.one_of(
    st.sampled_from(_foreign_names()),
    st.sampled_from(["Gemini Hydrogen (Ultra)", "gemini", "Gemini", "", " ", "sonnet", "opus", "haiku", "fable",
                     "Gemini Opus", "Gemini Sonnet", "gemini-pro", "claude-sonnet-4-5", "gpt-5", "GPT-5",
                     "Gemini Neon (High)x", "Gemini  Neon"]),
    st.builds(lambda f, pad: pad[0] + f + pad[1], st.sampled_from(FAMILIES),
              st.sampled_from([(" ", ""), ("", " "), (" ", " "), ("\t", ""), ("", "\n")])),
    st.builds(lambda f, junk: f + junk, st.sampled_from(FAMILIES), st.sampled_from([" Pro", "2", "-", " (High)"])),
)
BAD_EFFORTS = st.sampled_from(["", " ", "ultra", "Ultra", "max", "extreme", "none", "inherit", "high ", " low",
                               "1", "xhigh2", "mid"])


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


@contextlib.contextmanager
def workspace():
    """A throwaway project directory and global config directory, wired through the environment."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        project, global_dir = root / "project", root / "global"
        project.mkdir()
        global_dir.mkdir()
        env = {"CK_CONFIG_HOME": str(global_dir), "XDG_CONFIG_HOME": str(root / "xdg"), "HOME": str(root / "home")}
        with mock.patch.dict(os.environ, env):
            yield project, global_dir / "config.json", project / "specs" / "ck.json"


def _offered():
    from claude_kiro.antigravity.agy import OfferedModel
    out = []
    for slug, label in _offered_rows():
        family, _, effort = label.rpartition(" (")
        out.append(OfferedModel(slug=slug, family=family, effort=LABEL_EFFORT.get(effort[:-1], effort[:-1].lower()),
                                label=label))
    return tuple(out)


def _models():
    from claude_kiro.antigravity import models
    return models


def _role_config(role, family, effort):
    return {"antigravity": {"roles": {role: {"model": family, "effort": effort}}}}


def _snapshot(mapping):
    """Everything a mapping decides, as plain data (the `source` of each role is kept: it names the file)."""
    return {"roles": {r: (m.model, m.effort, m.source) for r, m in mapping.roles.items()},
            "aliases": dict(mapping.aliases), "max_agents": mapping.max_agents}


def _resolved(mapping):
    return {r: (m.model, m.effort) for r, m in mapping.roles.items()}


def _refusals(role, model, effort, where):
    """Load a mapping that sets `role` and check it against the account's offered list."""
    models = _models()
    with workspace() as (project, global_cfg, project_cfg):
        _write(global_cfg if where == "global" else project_cfg, _role_config(role, model, effort))
        mapping = models.load_mapping(project, ())
        return models.check_mapping(mapping, _offered())


# --------------------------------------------------------------------------- P-8


@settings(**SETTINGS)
@given(role=ROLE, model=BAD_MODELS, effort=st.sampled_from(OFFERED_EFFORTS), where=st.sampled_from(["global", "project"]))
def test_tc31_p8_invalid_value_is_refused_with_role_and_value(role, model, effort, where):
    problems = _refusals(role, model, effort, where)
    assert problems, "model %r with effort %r for %s was accepted" % (model, effort, role)
    named = [p for p in problems if p.role == role and (not model.strip() or model.strip().lower() in p.value.lower())]
    assert named, "no problem names role %s and value %r: %r" % (role, model, problems)
    assert {p.role for p in problems} == {role}, "a problem names a role that was not changed: %r" % (problems,)


@settings(**SETTINGS)
@given(role=ROLE, family=st.sampled_from(FAMILIES), effort=BAD_EFFORTS, where=st.sampled_from(["global", "project"]))
def test_tc31_p8_invalid_effort_is_refused_with_role_and_value(role, family, effort, where):
    problems = _refusals(role, family, effort, where)
    assert problems, "effort %r on %s for %s was accepted" % (effort, family, role)
    assert any(p.role == role and (not effort.strip() or effort.strip().lower() in p.value.lower()) for p in problems), \
        "no problem names role %s and value %r: %r" % (role, effort, problems)
    assert {p.role for p in problems} == {role}


@settings(**SETTINGS)
@given(role=ROLE, family=st.sampled_from(FAMILIES), effort=st.sampled_from(("low", "medium", "high", "xhigh", "max")),
       where=st.sampled_from(["global", "project"]))
def test_tc31_p8_pair_the_account_does_not_offer_is_refused(role, family, effort, where):
    problems = _refusals(role, family, effort, where)
    if (family, effort) in GEMINI_PAIRS:
        assert problems == ()
    else:
        assert any(p.role == role for p in problems), "%s (%s) is not offered but was accepted" % (family, effort)
        assert {p.role for p in problems} == {role}


@settings(**SETTINGS)
@given(role=ROLE, pair=VALID_PAIR, where=st.sampled_from(["global", "project"]))
def test_tc31_p8_valid_pair_is_accepted(role, pair, where):
    family, effort = pair
    assert _refusals(role, family, effort, where) == ()


def test_tc31_p8_default_mapping_is_accepted():
    models = _models()
    with workspace() as (project, _g, _p):
        mapping = models.load_mapping(project, ())
        assert models.check_mapping(mapping, _offered()) == ()


# --------------------------------------------------------------------------- P-9


def _base_and_changed(role, pair, where):
    models = _models()
    with workspace() as (project, global_cfg, project_cfg):
        base = models.load_mapping(project, ())
        family, effort = pair
        _write(global_cfg if where == "global" else project_cfg, _role_config(role, family, effort))
        return base, models.load_mapping(project, ())


@settings(**SETTINGS)
@given(role=ROLE, pair=VALID_PAIR, where=st.sampled_from(["global", "project"]))
def test_tc31_p9_changing_one_role_changes_only_that_role(role, pair, where):
    base, changed = _base_and_changed(role, pair, where)
    assert _resolved(changed)[role] == pair
    assert changed.roles.keys() == base.roles.keys()
    for other in base.roles:
        if other != role:
            assert changed.roles[other] == base.roles[other], "%s changed when only %s was set" % (other, role)
    assert changed.aliases == base.aliases
    assert changed.max_agents == base.max_agents


@settings(**SETTINGS)
@given(changes=st.dictionaries(ROLE, VALID_PAIR, min_size=2, max_size=5), order=st.randoms(use_true_random=False),
       where=st.sampled_from(["global", "project"]))
def test_tc31_p9_order_of_changes_to_different_roles_does_not_matter(changes, order, where):
    models = _models()
    items = sorted(changes.items())
    shuffled = list(items)
    order.shuffle(shuffled)
    finals = []
    # One workspace for both orderings (ruling 18): `source` names the config file, so two workspaces would compare
    # two different paths. The target file is removed before each ordering, so each starts from the defaults.
    with workspace() as (project, global_cfg, project_cfg):
        target = global_cfg if where == "global" else project_cfg
        for sequence in (items, shuffled):
            if target.exists():
                target.unlink()
            base = models.load_mapping(project, ())
            applied = {}
            for role, (family, effort) in sequence:
                applied[role] = {"model": family, "effort": effort}
                _write(target, {"antigravity": {"roles": dict(applied)}})
                step = models.load_mapping(project, ())
                for other in base.roles:
                    if other not in applied:
                        assert step.roles[other] == base.roles[other]
            finals.append(_snapshot(step))
    assert finals[0] == finals[1]
    assert {r: v for r, v in finals[0]["roles"].items() if r in changes} == {
        r: (f, e, finals[0]["roles"][r][2]) for r, (f, e) in changes.items()}


def _harness_models(project):
    """The models the Claude Code harness resolves, and the bytes of the vendored files OpenCode and Claude Code read."""
    from claude_kiro import agents
    resolved = json.dumps(agents.resolve(project, None), sort_keys=True, default=str)
    digest = hashlib.sha256(resolved.encode())
    for pattern in ("plugin/agents/*.md", "opencode/src/*", ".claude/agents/ck-*.md"):
        for path in sorted(H.REPO.glob(pattern)):
            if path.is_file():
                digest.update(path.name.encode())
                digest.update(path.read_bytes())
    return digest.hexdigest()


@settings(**SETTINGS)
@given(role=ROLE, pair=VALID_PAIR, where=st.sampled_from(["global", "project"]))
def test_tc31_p9_claude_code_and_opencode_models_do_not_change(role, pair, where):
    models = _models()
    with workspace() as (project, global_cfg, project_cfg):
        before = _harness_models(project)
        family, effort = pair
        target = global_cfg if where == "global" else project_cfg
        _write(target, _role_config(role, family, effort))
        models.load_mapping(project, ())
        assert _harness_models(project) == before
