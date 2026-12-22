// TC-120: the implement workflow against the REAL `ck plan --json` output for an unknown Track (research-track 10.3, V1).
// Builds the TC-77 fixture (Task 2 `**Track:** research`) in a temp git repo, runs the real CLI
// (`python -m claude_kiro.cli`) through execFile, records exit code, stdout and stderr, and feeds that exact capture
// to plugin/workflows/spec-implement.js's plan step twice: through the direct-ck path (a `ck` runner that returns what
// the OpenCode runner builds: {code, stdout, stderr, json}) and through the thin-runner path ({exitCode, json}).
// The phrase is read from tests/js/track_error_phrase.json, which tests/test_research_tracks.py (TC-77) also reads.
// Run: node tests/js/spec_implement_track_capture.test.mjs
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { execFile } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { runWorkflow } from './load_workflow.mjs'

const here = path.dirname(fileURLToPath(import.meta.url))
const REPO = path.join(here, '../..')
const SCRIPT = path.join(REPO, 'plugin/workflows/spec-implement.js')
const PHRASE = JSON.parse(fs.readFileSync(path.join(here, 'track_error_phrase.json'), 'utf8')).phrase
const PYTHON = fs.existsSync(path.join(REPO, '.venv/bin/python')) ? path.join(REPO, '.venv/bin/python') : 'python3'
const ENV = { ...process.env, PYTHONPATH: [path.join(REPO, 'src'), process.env.PYTHONPATH].filter(Boolean).join(path.delimiter) }

async function test(name, fn) {
  try { await fn(); console.log('ok  ', name) } catch (e) { console.log('FAIL', name); console.log(e); process.exitCode = 1 }
}

const exec = (bin, args, { cwd, env } = {}) => new Promise(resolve => {
  execFile(bin, args, { cwd, env: env || ENV, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 }, (err, stdout, stderr) => {
    resolve({ code: err ? (typeof err.code === 'number' ? err.code : 1) : 0, stdout: stdout || '', stderr: stderr || '' })
  })
})
// The OpenCode runner's parseCkJson: the whole stdout, else its last top-level object.
function parseCkJson(stdout) {
  const text = String(stdout ?? '').trim()
  if (!text) return null
  try { return JSON.parse(text) } catch {
    const start = text.indexOf('{'), end = text.lastIndexOf('}')
    if (start === -1 || end <= start) return null
    try { return JSON.parse(text.slice(start, end + 1)) } catch { return null }
  }
}

const task = (n, title, track, deps) => [`### Task ${n}: ${title}`, '**Status:** Not Started', `**Track:** ${track}`, `**Dependencies:** ${deps}`, '**Verify:** `true`', ''].join('\n')
async function makeProject() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'track-capture-'))
  const spec = path.join(root, 'specs', 'calc')
  fs.mkdirSync(spec, { recursive: true })
  fs.writeFileSync(path.join(spec, 'tasks.md'), '# Implementation Tasks: calc\n\n' + [task(1, 'first', 'impl', 'None'), task(2, 'second', 'research', 'Task 1')].join('\n'))
  for (const a of [['init', '-q', '-b', 'main'], ['config', 'user.email', 't@example.com'], ['config', 'user.name', 'Test'], ['add', '-A'], ['commit', '-q', '-m', 'calc spec']]) {
    const r = await exec('git', ['-C', root, ...a])
    assert.equal(r.code, 0, `git ${a.join(' ')}: ${r.stderr}`)
  }
  return root
}
// The argv the workflow's plan step passes to ck (-C is rewritten onto the temp project).
const realCk = (root, capture) => async (argv, opts = {}) => {
  const args = [...argv]
  const i = args.indexOf('-C')
  if (i >= 0) args[i + 1] = root
  const r = await exec(PYTHON, ['-m', 'claude_kiro.cli', ...args], { cwd: root })
  capture.push({ argv: args, ...r })
  return { code: r.code, stdout: r.stdout, stderr: r.stderr.slice(-4000), json: parseCkJson(r.stdout) }
}

const baseArgs = root => ({ spec: 'calc', root, into: 'integrate/calc', targetDir: root, deps: { 1: [], 2: ['1'] }, remaining: ['1', '2'] })
const text = r => JSON.stringify(r)
function assertStopped(result, events) {
  const started = events.filter(e => /^(task|land|final gate|full gate|re-check|review|resolve|relink|park|arbiter|testfix)/.test(e) && !e.endsWith(' end'))
  assert.deepEqual(started, [], `no task agent started: ${JSON.stringify(events)}`)
  assert.deepEqual(result.merged ?? [], [])
  assert.ok(!result.degraded, 'no fallback schedule')
  assert.deepEqual(result.planFallbacks ?? [], [])
  assert.match(text(result), new RegExp(PHRASE), 'the result reports the track error')
}

const root = await makeProject()
const real = await exec(PYTHON, ['-m', 'claude_kiro.cli', '-C', root, 'plan', 'calc', '--json', '--compact'], { cwd: root })

await test('tc120_the_real_ck_plan_capture_holds_the_phrase_and_a_trackError_key', async () => {
  assert.equal(real.code, 2, `${real.stdout}${real.stderr}`)
  assert.ok((real.stdout + real.stderr).includes(PHRASE), `capture lacks "${PHRASE}": ${real.stdout}${real.stderr}`)
  const json = parseCkJson(real.stdout)
  assert.ok(json && 'trackError' in json, `stdout has no trackError key: ${real.stdout}`)
  assert.ok(String(json.error).includes(PHRASE))
  assert.equal(json.waves, undefined, 'no plan')
})

await test('tc120_direct_ck_path_stops_on_the_real_capture', async () => {
  const events = [], capture = []
  const agent = async (prompt, opts) => { events.push(opts.label); throw new Error(`no agent may run: ${opts.label}`) }
  const { result } = await runWorkflow(SCRIPT, { agent, ck: realCk(root, capture), args: baseArgs(root) })
  const plans = capture.filter(c => c.argv.includes('plan'))
  assert.ok(plans.length >= 1, 'the plan step ran the real ck')
  assert.equal(plans.length, 1, 'the track error is final: no retry')
  assertStopped(result, events)
})

await test('tc120_thin_runner_path_stops_on_the_real_capture', async () => {
  const events = [], answers = []
  const agent = async (prompt, opts) => {
    events.push(opts.label)
    if (!/^plan \d/.test(opts.label)) throw new Error(`no agent may run: ${opts.label}`)
    // The thin agent copies the printed JSON; with no JSON printed there is nothing to copy.
    const a = { exitCode: real.code, json: parseCkJson(real.stdout) ?? undefined }
    answers.push(a)
    return a
  }
  const { result } = await runWorkflow(SCRIPT, { agent, args: baseArgs(root) })
  assert.equal(answers.length, 1, `the track error is final: no retry (${events})`)
  assertStopped(result, events)
})
