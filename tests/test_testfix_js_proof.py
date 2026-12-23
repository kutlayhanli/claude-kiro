"""`ck testfix prove` on JavaScript test nodes, and a plain reason for an `unclear` Python proof.

The spec-implement workflow names a JS test as `<file>.test.mjs::<prefix>`: the file plus the start of a test name
the node script prints as `ok   <name>` / `FAIL <name>` (tests/js/*.test.mjs). The proof runs the node script in the
proof checkout and reads those lines: a prefix that matches no test is `missing`, a matched test that passes is
proved, one that fails is not. Real git repositories, real `node`, the real `ck testfix prove` CLI (as
tests/test_testfix_cli.py). Nothing here mocks project code.
"""

import os
import shutil

import pytest

from test_testfix_cli import HEADER, NODE, TEST_FILE, TEST_NAME, make_scenario, outcome_for, passing_test
from unattended_helpers import ck_json

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

JS_FILE = "tests/js/calc.test.mjs"

HARNESS = """\
async function test(name, fn) {
  try { await fn(); console.log('ok  ', name) } catch (e) { console.log('FAIL', name); console.log(e); process.exitCode = 1 }
}
"""


def js_tests(**cases: str) -> str:
    """A node test script; each case is `name -> JS expression that must be true`."""
    body = "".join(
        f"await test({name!r}, async () => {{ if (!({expr})) throw new Error({('expected ' + expr)!r}) }})\n"
        for name, expr in cases.items()
    )
    return HARNESS + body


def prove(root, *nodes, held=None):
    where = ["--held", held] if held else ["--blocked", "4"]
    args = [a for n in nodes for a in ("--test", n)]
    code, obj, err = ck_json(root, "testfix", "prove", "demo", "testfix1", *where, *args, "--json")
    assert obj is not None, f"no JSON (exit {code}): {err}"
    assert obj["scope"]["in_scope"] is True, obj["scope"]
    return obj


def test_js_fix_that_makes_the_failing_test_pass_is_proved(tmp_path):
    # tc2_ still fails in the file (the script exits 1); only the tests the node names count.
    base = js_tests(**{"tc1_ adds two numbers": "1 + 1 === 3", "tc2_ unrelated": "false"})
    fix = js_tests(**{"tc1_ adds two numbers": "1 + 1 === 2", "tc2_ unrelated": "false"})
    root = make_scenario(tmp_path, base={JS_FILE: base}, fix={JS_FILE: fix})
    node = f"{JS_FILE}::tc1_"
    obj = prove(root, node)
    assert obj["proof"]["proved"] is True, obj["proof"]
    assert outcome_for(obj, node)["passed"] is True
    assert node in obj["changedTests"]


def test_js_full_test_name_is_matched_too(tmp_path):
    base = js_tests(**{"start plan answers the error": "false"})
    fix = js_tests(**{"start plan answers the error": "true"})
    root = make_scenario(tmp_path, base={JS_FILE: base}, fix={JS_FILE: fix})
    for node in (f"{JS_FILE}::start", f"{JS_FILE}::start plan answers the error"):
        obj = prove(root, node)
        assert obj["proof"]["proved"] is True, (node, obj["proof"])


def test_js_prefix_that_matches_no_test_is_missing(tmp_path):
    root = make_scenario(tmp_path, base={JS_FILE: js_tests(tc1_a="false")}, fix={JS_FILE: js_tests(tc1_a="true")})
    node = f"{JS_FILE}::tc9_"
    obj = prove(root, node)
    assert obj["proof"]["proved"] is False, obj["proof"]
    out = outcome_for(obj, node)
    assert out["passed"] is False and out["cls"] == "missing", out
    assert "no test" in obj["proof"]["reason"] and "tc9_" in obj["proof"]["reason"], obj["proof"]


def test_js_test_still_failing_is_not_proved(tmp_path):
    base = js_tests(**{"tc1_ one": "1 === 3", "tc1_ two": "true"})
    fix = js_tests(**{"tc1_ one": "1 === 4", "tc1_ two": "true"})  # one of the matched tests still fails
    root = make_scenario(tmp_path, base={JS_FILE: base}, fix={JS_FILE: fix})
    node = f"{JS_FILE}::tc1_"
    obj = prove(root, node)
    assert obj["proof"]["proved"] is False, obj["proof"]
    out = outcome_for(obj, node)
    assert out["passed"] is False and out["cls"] == "failed", out
    reason = obj["proof"]["reason"]
    assert "tc1_ one" in reason and "expected 1 === 4" in reason, reason  # the test and what it printed
    assert "tc1_ two" not in reason and "Task 4" in reason, reason  # only the failing test; where it ran


def test_mixed_python_and_js_proof(tmp_path):
    base = {TEST_FILE: HEADER + f"def {TEST_NAME}():\n    assert False\n", JS_FILE: js_tests(tc1_a="false")}
    fix = {TEST_FILE: passing_test(), JS_FILE: js_tests(tc1_a="true")}
    root = make_scenario(tmp_path, base=base, fix=fix)
    js_node = f"{JS_FILE}::tc1_"
    obj = prove(root, NODE, js_node)
    assert obj["proof"]["proved"] is True, obj["proof"]
    assert [o["node"] for o in obj["proof"]["outcomes"]] == [NODE, js_node]
    assert all(o["passed"] for o in obj["proof"]["outcomes"]), obj["proof"]


def test_mixed_proof_with_a_failing_js_node_is_not_proved(tmp_path):
    base = {TEST_FILE: HEADER + f"def {TEST_NAME}():\n    assert False\n", JS_FILE: js_tests(tc1_a="false")}
    fix = {TEST_FILE: passing_test(), JS_FILE: js_tests(tc1_a="false")}
    root = make_scenario(tmp_path, base=base, fix=fix)
    js_node = f"{JS_FILE}::tc1_"
    obj = prove(root, NODE, js_node)
    assert obj["proof"]["proved"] is False, obj["proof"]
    assert outcome_for(obj)["passed"] is True
    assert outcome_for(obj, js_node)["cls"] == "failed"


def test_js_script_that_cannot_run_is_not_proved_with_a_clear_reason(tmp_path):
    broken = HARNESS + "await test('tc1_ a', async () => { ) }\n"  # a syntax error: no test ever runs
    root = make_scenario(tmp_path, base={JS_FILE: js_tests(tc1_a="false")}, fix={JS_FILE: broken})
    node = f"{JS_FILE}::tc1_"
    obj = prove(root, node)
    assert obj["proof"]["proved"] is False, obj["proof"]
    out = outcome_for(obj, node)
    assert out["passed"] is False and out["cls"] == "error", out
    reason = obj["proof"]["reason"]
    assert "node" in reason and "SyntaxError" in reason, reason


def test_js_proof_without_node_on_path_fails_closed(tmp_path):
    root = make_scenario(tmp_path, base={JS_FILE: js_tests(tc1_a="false")}, fix={JS_FILE: js_tests(tc1_a="true")})
    # ck itself is started by path; only `node` disappears from PATH (git stays reachable).
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "git").symlink_to(shutil.which("git"))
    env = {**os.environ, "PATH": str(bin_dir)}
    node = f"{JS_FILE}::tc1_"
    code, obj, err = ck_json(root, "testfix", "prove", "demo", "testfix1", "--blocked", "4", "--test", node,
                             "--json", env=env)
    assert obj is not None, f"no JSON (exit {code}): {err}"
    assert obj["proof"]["proved"] is False, obj["proof"]
    assert "node" in obj["proof"]["reason"] and "not found" in obj["proof"]["reason"], obj["proof"]


# --------------------------------------------------------------------------- unclear (Python)


def test_unclear_proof_says_why_in_plain_words(tmp_path):
    # Against integration (--held), the fixed test fails an assert that reaches project code. ck cannot tell a test
    # that is still wrong from one checking behaviour the held task has not built: the class stays `unclear` (never
    # proved), and the reason says so, with the assertion it saw.
    wrong = HEADER + f"from calc import add\n\n\ndef {TEST_NAME}():\n    assert add(2, 2) == 5, 'add(2, 2) should be 5'\n"
    root = make_scenario(tmp_path, base={TEST_FILE: passing_test()}, fix={TEST_FILE: wrong}, with_task4=False)
    obj = prove(root, NODE, held="2")
    assert obj["proof"]["proved"] is False, obj["proof"]
    out = outcome_for(obj)
    assert out["passed"] is False and out["cls"] == "unclear", out
    reason = obj["proof"]["reason"]
    assert "integration" in reason and "Task 2" in reason, reason
    assert "not built" in reason and "still wrong" in reason, reason
    assert "add(2, 2) should be 5" in reason, reason


def test_correct_passing_python_test_is_never_unclear(tmp_path):
    root = make_scenario(tmp_path, base={TEST_FILE: HEADER + f"def {TEST_NAME}():\n    assert False\n"},
                         fix={TEST_FILE: passing_test()}, with_task4=False)
    obj = prove(root, NODE, held="2")
    assert obj["proof"]["proved"] is True, obj["proof"]
    out = outcome_for(obj)
    assert out["passed"] is True and out["cls"] is None, out
