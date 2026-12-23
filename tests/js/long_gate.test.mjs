// Full gates that outlast one Bash call (fix/final-gate-runner). Runs the real plugin/workflows/spec-implement.js
// under the fake runtime on a virtual clock. Gate calls go to a simulated lean runner that keeps Claude Code's limits:
//   - its turn budget is the maxTurns of the real plugin/agents/runner.md (each tool call is a turn, and so is the
//     final StructuredOutput call); out of turns, the call fails as Claude Code reports it;
//   - one foreground Bash command waits at most min(the timeout it asks for, the session's Bash ceiling); past it,
//     the command is moved to the background and the runner must spend turns checking on it;
//   - the runner follows the prompt: it asks for a foreground timeout only when the prompt names one (a number of
//     milliseconds after "timeout"), otherwise it starts the gate in the background and checks every 10 minutes.
// The real failure (research-track, 2026-12-23): a 30-55 minute gate, a 10-minute Bash ceiling and 5 turns gave
// "subagent completed without calling StructuredOutput" for every periodic and final gate.
// Run: node tests/js/long_gate.test.mjs
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { runWorkflow } from './load_workflow.mjs'
import { project } from './fake_project.mjs'
import { VirtualClock } from './virtual_clock.mjs'

const here = path.dirname(fileURLToPath(import.meta.url))
const SCRIPT = path.join(here, '../../plugin/workflows/spec-implement.js')
const RUNNER_MD = fs.readFileSync(path.join(here, '../../plugin/agents/runner.md'), 'utf8')
const MAX_TURNS = Number(/^maxTurns:\s*(\d+)\s*$/m.exec(RUNNER_MD)[1])
const TARGET = '/repo/.ck/worktrees/demo-integration'
const RUNNER = 'spec:runner'
const MIN = 60000
const BASH_DEFAULT = 10 * MIN
const VERIFY_TIMEOUT = 60 * MIN  // specs/ck.json verify_timeout 3600 on this repo
const GATE_LABEL = /^(full gate @|re-check |final gate$|gate$)/
const NO_OUTPUT = 'agent({schema}): subagent completed without calling StructuredOutput (after in-conversation nudge)'

async function test(name, fn) {
  try { await fn(); console.log('ok  ', name) } catch (e) { console.log('FAIL', name); console.log(e); process.exitCode = 1 }
}

const linear = n => Object.fromEntries(Array.from({ length: n }, (_, i) => [String(i + 1), i ? [String(i)] : []]))
const args = (deps, extra = {}) => ({ spec: 'demo', root: '/repo', into: 'integrate/demo', targetDir: TARGET, deps, remaining: Object.keys(deps), runnerAgent: RUNNER, ...extra })
const compact = (ok, over = {}) => ({
  schema: 'ck-gate-compact/1', spec: 'demo', tasks: [], ok, attribute: true, failedChecks: [], regressions: [], unattributed: [], flaky: [], excusedByTask: {},
  summary: { regressions: 0, excused: 0, flaky: 0, unattributed: 0 }, warnings: [], report: '/repo/.git/ck/demo/gate-reports/r.json', durationS: 1, ...over,
})
// What ck gate prints when a verify command hits verify_timeout: an unattributed timeout entry, ok false (red).
const TIMED_OUT = {
  node: null, tcId: null, tasks: [], attributedBy: 'command', file: null, kind: 'timeout', message: `timed out after ${VERIFY_TIMEOUT / 1000}s`,
  truncated: false, command: 'uv run pytest -q -n auto', status: 'unattributed', excusedBy: [], rerun: null, class: null, check: null, missingCommand: null,
}

// The prompt's foreground timeout, if it names one (ms).
const askedTimeout = prompt => { const m = /timeout (?:set to |of )?(\d{6,})/.exec(prompt); return m ? Number(m[1]) : null }

// A simulated lean runner for gate calls. `gate(label)` gives {ms, json} for the gate it runs.
function leanRunner({ clock, ceiling, gate, seen }) {
  return async (prompt, opts) => {
    let turns = 0
    const turn = async ms => { turns++; if (turns >= MAX_TURNS) throw new Error(NO_OUTPUT); await clock.sleep(ms) }
    const { ms, json } = gate(opts.label)
    const asked = askedTimeout(prompt)
    seen.push({ label: opts.label, asked, agentType: opts.agentType })
    let left = ms
    if (asked) {
      const fg = Math.min(asked, ceiling)
      await turn(Math.min(fg, left))
      left -= Math.min(fg, left)
      while (left > 0) { const w = Math.min(fg, left); await turn(w); left -= w }  // moved to the background: checks
    } else {
      await turn(0)  // started with run_in_background
      while (left > 0) { const w = Math.min(BASH_DEFAULT, left); await turn(w); left -= w }
    }
    turns++  // the StructuredOutput call
    if (turns > MAX_TURNS) throw new Error(NO_OUTPUT)
    return { exitCode: json.ok ? 0 : 1, json }
  }
}

async function run({ deps, extra, ceiling, gate }) {
  const clock = new VirtualClock()
  const p = project({ deps, sleep: clock.sleep })
  const seen = []
  const runner = leanRunner({ clock, ceiling, gate, seen })
  const agent = (prompt, opts) => (opts.agentType && GATE_LABEL.test(opts.label) ? runner(prompt, opts) : p.agent(prompt, opts))
  const out = await runWorkflow(SCRIPT, { agent, args: args(deps, extra), clock })
  return { ...out, seen, p }
}
const gateErrors = result => result.gates.filter(g => g.state === 'error')
// A session whose Bash ceiling ck raised (ck run, or BASH_MAX_TIMEOUT_MS), passed on as runtime.bashTimeoutMs.
const RAISED = 5 * VERIFY_TIMEOUT + BASH_DEFAULT

await test('harness: the simulated runner reproduces the research-track failure for the prompt master shipped (5 turns, 10-minute checks, 55-minute gate)', async () => {
  const clock = new VirtualClock()
  const r = leanRunner({ clock, ceiling: BASH_DEFAULT, gate: () => ({ ms: 55 * MIN, json: compact(true) }), seen: [] })
  await assert.rejects(clock.drive(r('Start it with the run_in_background option of the Bash tool ... "until grep -q ^EXIT= <log>; do sleep 20; done" with a long timeout', { label: 'final gate' })), new RegExp('StructuredOutput'))
  assert.equal(MAX_TURNS <= 5, true, 'requirement 19.2: the lean runner keeps a turn limit of at most 5')
})

await test('a final gate that runs 55 minutes (longer than one 10-minute Bash call) returns its JSON and the run ends complete', async () => {
  const deps = linear(2)
  const { result, seen, logs } = await run({ deps, extra: { gateWaitMs: RAISED }, ceiling: RAISED, gate: () => ({ ms: 55 * MIN, json: compact(true) }) })
  assert.deepEqual(gateErrors(result), [], JSON.stringify(result.gates))
  assert.equal(result.finalGate.green, true, JSON.stringify(result.finalGate))
  assert.equal(result.outcome, 'complete', JSON.stringify({ outcome: result.outcome, reason: result.reason }))
  assert.ok(!result.halted, result.reason)
  const final = seen.find(s => s.label === 'final gate')
  assert.ok(final, 'the final gate ran on the lean runner')
  assert.equal(final.agentType, RUNNER)
  assert.equal(final.asked, RAISED, 'the gate prompt asks for the session ceiling as its foreground timeout')
  assert.ok(!logs.some(l => /could not run/.test(l)), logs.filter(l => /gate/.test(l)).join('\n'))
  assert.ok(!logs.some(l => /^Warning: thin gates wait/.test(l)), 'no ceiling warning with gateWaitMs')
})

await test('periodic full gates of 55 minutes each return their JSON too (fullGateEvery 2, 4 tasks)', async () => {
  const deps = linear(4)
  const { result, seen } = await run({ deps, extra: { gateWaitMs: RAISED, fullGateEvery: 2 }, ceiling: RAISED, gate: () => ({ ms: 55 * MIN, json: compact(true) }) })
  const periodic = seen.filter(s => /^full gate @/.test(s.label))
  assert.ok(periodic.length >= 2, `periodic gates ran: ${seen.map(s => s.label).join(', ')}`)
  assert.deepEqual(gateErrors(result), [], JSON.stringify(result.gates))
  assert.ok(result.fullGates.every(g => g.state === 'green'), JSON.stringify(result.fullGates))
  assert.equal(result.outcome, 'complete')
})

await test('a gate whose suite exceeds verify_timeout is red (ck reports the timeout), never "could not run"', async () => {
  const deps = linear(2)
  // ck kills the suite at verify_timeout; with install and collect the gate itself ends a little later, red.
  const slow = { ms: VERIFY_TIMEOUT + 7 * MIN, json: compact(false, { unattributed: [TIMED_OUT], summary: { regressions: 0, excused: 0, flaky: 0, unattributed: 1 } }) }
  const { result, logs } = await run({ deps, extra: { gateWaitMs: RAISED, fullGateEvery: 2 }, ceiling: RAISED, gate: () => slow })
  assert.ok(result.gates.length >= 1)
  assert.deepEqual(gateErrors(result), [], JSON.stringify(result.gates))
  assert.ok(result.gates.every(g => g.state === 'red' && g.green === false), JSON.stringify(result.gates.map(g => [g.kind, g.state])))
  assert.notEqual(result.outcome, 'complete')
  assert.ok(!logs.some(l => /could not run/.test(l)), logs.filter(l => /gate/.test(l)).join('\n'))
})

await test('without gateWaitMs the gate keeps the background recipe (no foreground timeout) and the run warns that long gates cannot finish', async () => {
  const deps = linear(1)
  const { result, seen, logs } = await run({ deps, ceiling: BASH_DEFAULT, gate: () => ({ ms: 2 * MIN, json: compact(true) }) })
  assert.equal(result.outcome, 'complete', 'a short gate still fits')
  assert.ok(seen.length && seen.every(s => s.asked === null), JSON.stringify(seen))
  assert.ok(logs.some(l => /^Warning: thin gates wait at most 10 minutes/.test(l)), logs.slice(0, 5).join('\n'))
  assert.ok(logs.some(l => /BASH_MAX_TIMEOUT_MS/.test(l) && /gateWaitMs/.test(l)), 'the warning says how to fix it')
})

await test('a gateWaitMs that is not a number above the default is ignored (the default stands)', async () => {
  for (const bad of ['3600000', 0, -5, 1.5e6 + 0.5, 300000, null]) {
    const deps = linear(1)
    const { seen } = await run({ deps, extra: { gateWaitMs: bad }, ceiling: BASH_DEFAULT, gate: () => ({ ms: MIN, json: compact(true) }) })
    assert.ok(seen.length && seen.every(s => s.asked === null), `${JSON.stringify(bad)}: ${JSON.stringify(seen)}`)
  }
})

await test('the gate prompt keeps the ck command alone on its line and forbids background starts', async () => {
  const deps = linear(1)
  const prompts = []
  const clock = new VirtualClock()
  const p = project({ deps, sleep: clock.sleep })
  const agent = (prompt, opts) => { if (opts.label === 'final gate') prompts.push(prompt); return p.agent(prompt, opts) }
  await runWorkflow(SCRIPT, { agent, args: args(deps, { gateWaitMs: RAISED }), clock })
  assert.equal(prompts.length, 1)
  assert.match(prompts[0], new RegExp(`^ck -C ${TARGET.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')} gate demo --attribute --install --json --compact$`, 'm'))
  assert.match(prompts[0], new RegExp(`timeout set to ${RAISED}`))
  assert.match(prompts[0], /not with run_in_background/)
})
