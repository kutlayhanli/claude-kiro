#!/usr/bin/env python3
# THROWAWAY (Q6): approve run_workflow only when its script is exactly wf.py; log every call.
import hashlib, json, sys
from pathlib import Path
p = json.load(sys.stdin); c = p.get("toolCall") or {}; a = c.get("args") or {}
want = hashlib.sha256((Path(__file__).parent / "q6-wf.py").read_bytes()).hexdigest()   # pinned to the original
sp = a.get("ScriptPath")
hit = (c.get("name") == "run_workflow" and bool(sp) and Path(sp).resolve() == Path(p["cwd"], "wf.py").resolve()
       and hashlib.sha256(Path(sp).read_bytes()).hexdigest() == want)
with open(Path(p["cwd"], ".hook.log"), "a") as f: f.write(json.dumps({"tool": c.get("name"), "hit": hit, "keys": {k: str(v)[:120] for k, v in a.items()}}) + "\n")
print(json.dumps({"decision": "auto_approve", "reason": "known script"} if hit else {}))
