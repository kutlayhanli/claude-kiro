# THROWAWAY probe (Q7): a Python workflow that hosts an unmodified claude-kiro JS workflow.
# args: runner, script, argsFile. Talks to opencode/src/runner.mjs over Node's IPC channel (JSON lines on a socket).
import asyncio, json, os, socket
FAMILY = {"haiku": "Gemini Hydrogen", "sonnet": "Gemini Hydrogen", "opus": "Gemini Carbon"}
def model_of(o): return f"{FAMILY.get(o.get('model'), 'Gemini Hydrogen')} ({(o.get('effort') or 'medium').capitalize()})"
mine, theirs = socket.socketpair()
proc = await asyncio.create_subprocess_exec("node", args["runner"], args["script"], args["argsFile"], pass_fds=[theirs.fileno()],
    env={**os.environ, "NODE_CHANNEL_FD": str(theirs.fileno()), "NODE_CHANNEL_SERIALIZATION_MODE": "json"})
theirs.close()
reader, writer = await asyncio.open_connection(sock=mine, limit=1 << 26)
result, jobs = None, set()
async def serve(m):
    o = m["opts"]
    try: r = {"t": "result", "id": m["id"], "value": await agent(m["prompt"], o.get("schema") or {"type": "string"}, role=o.get("label"), model=model_of(o))}
    except Exception as e: r = {"t": "result", "id": m["id"], "error": f"{type(e).__name__}: {e}"}
    writer.write((json.dumps(r) + "\n").encode()); await writer.drain()
while line := await reader.readline():
    m = json.loads(line)
    if m["t"] == "agent": j = asyncio.create_task(serve(m)); jobs.add(j)
    elif m["t"] == "phase": phase(m["name"])
    elif m["t"] == "log": log(m["text"])
    elif m["t"] in ("done", "error"): result = m; break
with open("q7-out.json", "w") as f: json.dump(result, f)
log("host finished:", json.dumps(result)[:500])
