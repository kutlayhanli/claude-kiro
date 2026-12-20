# THROWAWAY probe (Q6): an Antigravity dynamic workflow. Writes what it learns to q6-out.json.
import asyncio, inspect, json, os, subprocess, sys, time
out = {"python": sys.version.split()[0], "cwd": os.getcwd(), "args": repr(args), "t0": time.time()}
def save():
    with open("q6-out.json", "w") as f: json.dump(out, f, indent=1, default=str)
def sh(*a):
    try:
        r = subprocess.run(a, capture_output=True, text=True, timeout=60); return [r.returncode, (r.stdout + r.stderr)[:300]]
    except Exception as e: return repr(e)
phase("Facts")
for n in ("agent", "parallel", "pipeline", "phase", "log"):
    try: out["sig_" + n] = str(inspect.signature(globals()[n]))
    except Exception as e: out["sig_" + n] = repr(e)
out["doc_agent"] = (getattr(agent, "__doc__", "") or "")[:1500]
out["ck"] = sh("ck", "--version"); out["git_write"] = sh("git", "commit", "--allow-empty", "-qm", "from workflow")
out["git_head"] = sh("git", "log", "--oneline", "-1"); save()
S = {"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]}
async def attempt(label, **kw):
    t = time.time()
    try: out[label] = ["ok", await agent("Return n=7. Use no tools.", S, role=label, **kw), round(time.time() - t, 1)]
    except BaseException as e: out[label] = ["error", f"{type(e).__name__}: {e}"[:900], round(time.time() - t, 1)]
    save()
phase("Agents")
await asyncio.gather(attempt("tier_flash", model="flash"), attempt("slug_hydrogen_low", model="gemini-4-hydrogen-low"),
                     attempt("effort_kw", effort="low"), attempt("custom_type", type_name="ck-implementer"))
phase("Wait")
await asyncio.sleep(int(os.environ.get("Q6_SLEEP", "90")))
out["finished_after"] = round(time.time() - out["t0"], 1); save(); log("q6 finished")
