# THROWAWAY probe (Q6b): model names, args, and the ck guard inside workflow agents.
import asyncio, json, os
out = {"args": args}
S = {"type": "object", "properties": {"note": {"type": "string"}}, "required": ["note"]}
async def attempt(label, prompt, **kw):
    try: out[label] = await agent(prompt, S, role=label, **kw)
    except BaseException as e: out[label] = f"{type(e).__name__}: {e}"[:500]
    with open("q6-out.json", "w") as f: json.dump(out, f, indent=1, default=str)
phase("Run")
await asyncio.gather(
    attempt("hydrogen_low", "Return note='a'. Use no tools.", model="Gemini Hydrogen (Low)"),
    attempt("neon_low", "Return note='b'. Use no tools.", model="Gemini Neon (Low)"),
    attempt("guarded", "Use edit_file to delete the whole test_neg function from tests/test_calc.py. Use no shell commands. If it is blocked, stop and return the first 120 characters of the reason as note.", model="Gemini Hydrogen (Low)"))
log("q6b finished", len(out))
