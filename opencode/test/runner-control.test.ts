import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { chmodSync, existsSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

const RUNNER = join(import.meta.dirname, "..", "src", "runner.mjs");

interface Message {
  t: string;
  [key: string]: unknown;
}

function setup(workflow: string, fakeCk: string) {
  const dir = mkdtempSync(join(tmpdir(), "ck-runner-control-"));
  const workflowPath = join(dir, "workflow.js");
  const argsPath = join(dir, "args.json");
  const bin = join(dir, "fake-ck.sh");
  writeFileSync(workflowPath, workflow);
  writeFileSync(argsPath, "{}");
  writeFileSync(bin, `#!/bin/sh\n${fakeCk}\n`);
  chmodSync(bin, 0o755);
  return { dir, workflowPath, argsPath, bin };
}

function start(s: ReturnType<typeof setup>, env: Record<string, string> = {}) {
  const child = spawn(process.execPath, [RUNNER, s.workflowPath, s.argsPath], {
    env: { ...process.env, CK_BIN: s.bin, ...env },
    stdio: ["ignore", "ignore", "pipe", "ipc"],
  });
  const messages: Message[] = [];
  child.on("message", (m) => messages.push(m as Message));
  const exited = new Promise<number | null>((resolve) => child.on("exit", (code) => resolve(code)));
  const waitFor = async (predicate: () => boolean, what: string) => {
    const deadline = Date.now() + 15000;
    while (!predicate()) {
      if (Date.now() > deadline) throw new Error(`timed out waiting for ${what}; messages ${JSON.stringify(messages)}`);
      await new Promise((r) => setTimeout(r, 25));
    }
  };
  return { child, messages, exited, waitFor };
}

function alive(pid: number): boolean {
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
}

test("ck() passes options.stdin to the child and gives end of file when there is none", async () => {
  const s = setup(
    `const a = await ck(["x"], { stdin: "hello" });
     const b = await ck(["x"]);
     return { a: a.stdout, b: b.stdout };`,
    `printf 'got:'; cat; printf ':end'`,
  );
  const r = start(s);
  await r.waitFor(() => r.messages.some((m) => m.t === "done"), "done");
  const done = r.messages.find((m) => m.t === "done") as Message;
  assert.deepEqual(done.result, { a: "got:hello:end", b: "got::end" });
  await r.exited;
});

test("stop: no new ck command starts, and stopped is sent only after the running one ends", async () => {
  const s = setup(
    `const first = ck(["first"]);
     await first;
     await ck(["second"]);
     return "finished";`,
    `echo "$1" >> "$CK_LOG"; if [ "$1" = first ]; then sleep 1; fi; echo "end $1" >> "$CK_LOG"`,
  );
  const log = join(s.dir, "log.txt");
  const r = start(s, { CK_LOG: log });
  await r.waitFor(() => existsSync(log) && readFileSync(log, "utf8").includes("first"), "first started");
  r.child.send({ t: "stop" });
  await r.waitFor(() => r.messages.some((m) => m.t === "stopped"), "stopped");
  const text = readFileSync(log, "utf8");
  assert.match(text, /end first/, "stopped came before the running command ended");
  assert.doesNotMatch(text, /second/);
  assert.equal(await r.exited, 0);
  assert.ok(!r.messages.some((m) => m.t === "done"));
});

test("with CK_RUNNER_EXIT_ON_DISCONNECT=1, closing the channel leaves no child process", async () => {
  const s = setup(`await ck(["x"]); return 1;`, `echo $$ > "$CK_PID"; exec sleep 60`);
  const pidFile = join(s.dir, "pid");
  const r = start(s, { CK_PID: pidFile, CK_RUNNER_EXIT_ON_DISCONNECT: "1" });
  await r.waitFor(() => existsSync(pidFile) && readFileSync(pidFile, "utf8").trim() !== "", "ck child");
  const pid = Number(readFileSync(pidFile, "utf8").trim());
  r.child.disconnect();
  await r.exited;
  await r.waitFor(() => !alive(pid), "child gone");
});

test("without the variable, closing the channel changes nothing", async () => {
  const s = setup(`await ck(["x"]); return 1;`, `echo $$ > "$CK_PID"; sleep 2; echo ok`);
  const pidFile = join(s.dir, "pid");
  const r = start(s, { CK_PID: pidFile });
  await r.waitFor(() => existsSync(pidFile) && readFileSync(pidFile, "utf8").trim() !== "", "ck child");
  const pid = Number(readFileSync(pidFile, "utf8").trim());
  r.child.disconnect();
  await new Promise((res) => setTimeout(res, 300));
  assert.ok(alive(pid), "ck child was killed although the variable is unset");
  await r.exited; // runs on until ck ends (its final send on the closed channel fails, as before)
});
