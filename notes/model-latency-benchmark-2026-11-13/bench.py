import json, subprocess, sys, os, statistics, time
from concurrent.futures import ThreadPoolExecutor

MODELS = ["claude-fable-5-1", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]
N = int(sys.argv[1]) if len(sys.argv) > 1 else 6
WORK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "work")
PROMPT = "Use the Read tool to read answer.txt and tell me the secret word. Reply with just the word."

def run(model):
    cmd = ["claude", "-p", PROMPT, "--model", model, "--tools", "Read", "--allowedTools", "Read",
           "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands",
           "--system-prompt", "You are a helpful assistant. Use tools when asked.",
           "--output-format", "json", "--no-session-persistence"]
    t0 = time.monotonic()
    try:
        p = subprocess.run(cmd, cwd=WORK, capture_output=True, text=True, timeout=300)
        wall = time.monotonic() - t0
        ev = json.loads(p.stdout)
        r = [e for e in ev if e.get("type") == "result"][-1]
        tools = sum(1 for e in ev if e.get("type") == "assistant"
                    for c in e["message"]["content"] if c.get("type") == "tool_use")
        u = r["usage"]
        return dict(model=model, ok="pelican" in r.get("result", "").lower(), wall=wall,
                    dur=r["duration_ms"] / 1000, api=r["duration_api_ms"] / 1000, turns=r["num_turns"],
                    tool_calls=tools, out_tok=u["output_tokens"],
                    in_tok=u["input_tokens"] + u["cache_creation_input_tokens"] + u["cache_read_input_tokens"],
                    cost=r["total_cost_usd"], answer=r.get("result", "")[:40])
    except Exception as e:
        return dict(model=model, ok=False, error=repr(e)[:200], wall=time.monotonic() - t0)

jobs = [m for _ in range(N) for m in MODELS]  # interleaved so no model gets a privileged time slot
with ThreadPoolExecutor(8) as ex:
    results = list(ex.map(run, jobs))

with open(os.path.join(os.path.dirname(WORK), "results.jsonl"), "w") as f:
    for r in results:
        f.write(json.dumps(r) + "\n")

def s(xs):
    return f"{statistics.median(xs):5.2f} (min {min(xs):5.2f}, max {max(xs):5.2f})"
print(f"{'model':20} ok    api_s median            wall_s median           out_tok  in_tok   $/call")
for m in MODELS:
    rs = [r for r in results if r["model"] == m and "api" in r]
    errs = [r for r in results if r["model"] == m and "api" not in r]
    if not rs:
        print(m, "all failed", errs[:1]); continue
    print(f"{m:20} {sum(r['ok'] for r in rs)}/{N}  {s([r['api'] for r in rs])}  {s([r['wall'] for r in rs])}  "
          f"{statistics.median([r['out_tok'] for r in rs]):6.0f}  {statistics.median([r['in_tok'] for r in rs]):6.0f}  "
          f"{statistics.mean([r['cost'] for r in rs]):.4f}  turns={statistics.median([r['turns'] for r in rs])} "
          f"tools={statistics.median([r['tool_calls'] for r in rs])}")
    for e in errs:
        print("   error:", e.get("error"))
