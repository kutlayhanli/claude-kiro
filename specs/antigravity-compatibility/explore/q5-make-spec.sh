#!/bin/bash
# Q5: make a throwaway repo with a 2-task spec (tests, then code). Prints its path.
set -e
here=$(cd "$(dirname "$0")" && pwd); r=$(mktemp -d "${TMPDIR:-/tmp}/agy-spec.XXXXXX"); cd "$r"
git init -q -b main; git config user.name probe; git config user.email probe@example.invalid
s=specs/slugify; mkdir -p $s tests .agents; touch tests/__init__.py
echo '{"verify": ["python3 -m unittest -q"], "base": "main"}' > specs/ck.json
printf '.ck/\n__pycache__/\n' > .gitignore; echo '# slugify demo: Python stdlib only, tests use unittest' > AGENTS.md
jq -n --arg c "python3 '$here/agy-hook.py' pre-tool-guard" '{"ck-guard":{PreToolUse:[{matcher:"edit_file|write_file|run_command",hooks:[{type:"command",command:$c,timeout:30}]}]}}' > .agents/hooks.json
cat > $s/requirements.md <<'R'
# Requirements: Slugify
**Status:** APPROVED
## Requirement 1: Slugs
**User Story:** As a developer, I want URL slugs from titles.
1.1 WHEN `slugify(text)` gets text THE SYSTEM SHALL lowercase it and replace each run of characters other than a-z and 0-9 with one hyphen.
1.2 THE SYSTEM SHALL NOT return a leading or trailing hyphen.
1.3 WHEN the text has no a-z or 0-9 characters THE SYSTEM SHALL return an empty string.
R
cat > $s/design.md <<'R'
# Design: Slugify
One module, `slugify.py`, with one public function `slugify(text: str) -> str`. Standard library only (`re`). It raises no errors of its own.
R
cat > $s/test-plan.md <<'R'
# Test Plan: Slugify
Tests use `unittest` and call the public function. Import `slugify` inside each test body.
| ID | Requirement | Case |
|---|---|---|
| TC-1 | 1.1 | "Hello, World" -> "hello-world" |
| TC-2 | 1.2 | "  Hi!  " -> "hi" |
| TC-3 | 1.3 | "!!!" -> "" |
R
cat > $s/tasks.md <<'R'
# Implementation Tasks: Slugify

**Status:** APPROVED
**Spec:** [requirements.md](requirements.md) · [design.md](design.md) · [test-plan.md](test-plan.md)

## Task Breakdown

### Task 1: Write the slugify tests
**Status:** Not Started
**Track:** test
**Requirements:** 1.1, 1.2, 1.3
**Description:** Implement TC-1, TC-2 and TC-3 with unittest.
**Files:**
- `tests/test_slugify.py` - TC-1 to TC-3
**Verify:** `python3 -m unittest -q tests.test_slugify`
**Verifies:** Task 2

**Acceptance:**
- [ ] TC-1, TC-2 and TC-3 exist and fail only because `slugify` is missing

**Dependencies:** None
**Complexity:** Low
**Risk:** normal

---

### Task 2: Implement slugify
**Status:** Not Started
**Track:** impl
**Requirements:** 1.1, 1.2, 1.3
**Description:** Add `slugify(text)` per design.md.
**Files:**
- `slugify.py` - the function
**Verify:** `python3 -m unittest -q tests.test_slugify`
**Verified by:** Task 1

**Acceptance:**
- [ ] All tests in `tests/test_slugify.py` pass

**Dependencies:** Task 1 (its tests verify this task)
**Complexity:** Low
**Risk:** normal
R
git add -A; git commit -qm "slugify spec"; echo "$r"
