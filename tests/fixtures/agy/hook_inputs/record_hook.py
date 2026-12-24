#!/usr/bin/env python3
"""Recording hook for capture.sh: writes each hook payload it receives, unchanged, to <out-dir>/raw-<n>.json.

Usage in a hook command: python3 record_hook.py <out-dir>. It prints nothing and exits 0, so it never changes a decision.
"""
import os
import sys
import time


def main() -> int:
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    raw = sys.stdin.read()
    with open(os.path.join(out, "raw-%d-%d.json" % (time.time_ns(), os.getpid())), "w") as fh:
        fh.write(raw)
    return 0


if __name__ == "__main__":
    sys.exit(main())
