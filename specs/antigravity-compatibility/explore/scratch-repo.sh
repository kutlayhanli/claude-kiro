#!/bin/sh
# Make a throwaway repo with one committed test; print its path.
set -e
r=$(mktemp -d "${TMPDIR:-/tmp}/agy-probe.XXXXXX"); cd "$r"
git init -q -b main; git config user.name probe; git config user.email probe@example.invalid
mkdir -p tests specs; printf '{"base": "main"}\n' > specs/ck.json
printf 'def add(a, b):\n    return a + b\n' > calc.py
printf 'from calc import add\n\ndef test_add():\n    assert add(1, 2) == 3\n\ndef test_neg():\n    assert add(-1, -2) == -3\n' > tests/test_calc.py
git add -A; git commit -qm init; echo "$r"
