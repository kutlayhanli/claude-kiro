// Control-flow tests for plugin/workflows/spec-research.js with stub agents and thin ck answers: scheduling, failure
// propagation, the gate requirement, the spend cap, refusal and the synthesis gate (TC-10, 13-18, 47, 60-62, 87, 95).
// Run: node tests/js/spec_research.test.mjs
import assert from 'node:assert/strict'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { runWorkflow, throwingGlobals } from './load_workflow.mjs'
import { researchStub, researchPlan } from './fake_research.mjs'
import { VirtualClock } from './virtual_clock.mjs'

const here = path.dirname(fileURLToPath(import.meta.url))
const SCRIPT = path.join(here, '../../plugin/workflows/spec-research.js')

async function test(name, fn) {
  try { await fn(); console.log('ok  ', name) } catch (e) { console.log('FAIL', name); console.log(e); process.exitCode = 1 }
}

const model = { model: 'sonnet', effort: 'medium' }
const baseArgs = (extra = {}) => ({
  feature: 'demo', projectRoot: '/p', specDir: '/p/specs/demo', planPath: '/p/specs/demo/PLAN.md', date: '2026-12-20',
  progressRun: 'demo--20261220T000000Z-abc123', etaLine: '', rerun: [],
  tickets: Object.fromEntries(Array.from({ length: 15 }, (_, i) => [`R${i + 1}`, { researcher: `/p/.ck/research/demo/demo--20261220T000000Z-abc123/tickets/R${i + 1}.researcher.md`, verifier: `/p/.ck/research/demo/demo--20261220T000000Z-abc123/tickets/R${i + 1}.verifier.md` }])),
  agents: { researcher: model, verifier: model, orchestrator: model },
  researcherAgent: 'spec:researcher', verifierAgent: 'spec:verifier', runnerAgent: null, agentSlots: null,
  ...extra,
})
const go = (stubOpts, argsExtra = {}, run = {}) => {
  const s = researchStub(stubOpts)
  return runWorkflow(SCRIPT, { agent: s.agent, args: baseArgs(argsExtra), ...run }).then(r => ({ ...r, s }))
}
const taskCalls = s => s.labels.filter(l => /^(research|verify|gate) R\d+$/.test(l))
const idx = (s, label) => s.labels.indexOf(label)
const at = (trace, label, ev) => { const e = trace.find(x => x.label === label && x.ev === ev); assert.ok(e, `${ev} ${label} in trace`); return e.t }
const gateFail = (n, extra = {}) => ({ [`gate R${n}`]: { exitCode: 1, json: { ok: false, checks: [{ name: `R${n} sources-fetched`, ok: false }], ...extra } } })
const reasonOf = (list, task) => (list.find(x => x.task === task) || {}).reason

await test('tc10_ answered tasks are skipped; rerun runs only the named task, then synthesis', async () => {
  const plan = { deps: { R1: [], R2: ['R1'], R3: [] }, answered: ['R1'] }
  const a = await go({ plan })
  assert.ok(!a.s.labels.includes('research R1'))
  assert.ok(a.s.labels.includes('research R2') && a.s.labels.includes('research R3'))
  const b = await go({ plan }, { rerun: ['R1'] })
  assert.deepEqual(taskCalls(b.s), ['research R1', 'verify R1', 'gate R1'])
  assert.ok(idx(b.s, 'synthesis') > idx(b.s, 'gate R1'), 'synthesis runs after the re-run task')
  assert.ok(!b.s.labels.some(l => /^(research|verify|gate|spend) R[23]$/.test(l)))
})

await test('tc13_ answered, failed, notStarted and unverifiedHeavy in the result', async () => {
  const plan = { deps: { R1: [], R2: ['R1'], R3: ['R2'], R4: [] }, answered: ['R1'] }
  const { result } = await go({
    plan,
    ...gateFail(2),
    'research R4': { task: 'R4', path: 'specs/demo/research/R4.md', claims: [{ id: 'C1' }, { id: 'C2' }, { id: 'C3' }, { id: 'C4', unverified: true }], capReached: false },
    'verify R4': { task: 'R4', verdicts: [{ claim: 'C1', verdict: 'supported', note: 'ok' }] },
    'gate R4': { exitCode: 0, json: { ok: true, checks: [], summary: { claims: 4, supported: 1, unverified: 3 } } },
  })
  assert.deepEqual(result.answered, ['R1', 'R4'])
  assert.equal(result.failed.length, 1)
  assert.equal(result.failed[0].task, 'R2'); assert.match(result.failed[0].reason, /^gate/)
  assert.equal(result.notStarted.length, 1)
  assert.equal(result.notStarted[0].task, 'R3'); assert.match(result.notStarted[0].reason, /R2/)
  assert.ok(result.unverifiedHeavy.includes('R4'))
})

await test('tc14_ four independent tasks start together with slots 4; slots 2 starts the longest chain first', async () => {
  const clock = new VirtualClock()
  const four = await go({ plan: { deps: { R1: [], R2: [], R3: [], R4: [] } }, clock, delays: { 'research R*': 10 } }, { agentSlots: 4 }, { clock, slots: 4 })
  const starts = ['R1', 'R2', 'R3', 'R4'].map(n => at(four.trace, `research ${n}`, 'start'))
  const firstEnd = Math.min(...['R1', 'R2', 'R3', 'R4'].map(n => at(four.trace, `research ${n}`, 'end')))
  assert.ok(starts.every(t => t < firstEnd), `starts ${starts} before first end ${firstEnd}`)
  const clock2 = new VirtualClock()
  const two = await go({ plan: { deps: { R1: [], R2: [], R3: ['R1'], R4: [] } }, clock: clock2, delays: { 'research R*': 10 } }, { agentSlots: 2 }, { clock: clock2, slots: 2 })
  const started = two.trace.filter(e => e.ev === 'start' && /^research /.test(e.label)).map(e => e.label)
  assert.deepEqual(started.slice(0, 2), ['research R1', 'research R2'])
  const clock3 = new VirtualClock()
  const three = await go({ plan: { deps: { R1: [], R2: [], R3: [], R4: ['R3'] } }, clock: clock3, delays: { 'research R*': 10 } }, { agentSlots: 2 }, { clock: clock3, slots: 2 })
  const started3 = three.trace.filter(e => e.ev === 'start' && /^research /.test(e.label)).map(e => e.label)
  assert.deepEqual(started3.slice(0, 2), ['research R3', 'research R1'])
})

await test('tc15_ a dependent starts as soon as its dependency is answered, while a slow task still runs', async () => {
  const clock = new VirtualClock()
  const { trace } = await go({ plan: { deps: { R1: [], R2: [], R3: ['R1'] } }, clock, delays: { 'research R1': 10, 'research R2': 1000 } }, {}, { clock })
  assert.ok(at(trace, 'research R3', 'start') < at(trace, 'research R2', 'end'))
})

await test('tc16_ a failed gate fails the task even when the verifier supports every claim; dependents never start', async () => {
  const { result, s } = await go({ plan: { deps: { R1: [], R2: ['R1'], R3: [] } }, ...gateFail(1) })
  assert.ok(result.failed.some(f => f.task === 'R1'))
  assert.ok(!result.answered.includes('R1'))
  assert.ok(!s.labels.includes('research R2'))
  assert.ok(result.notStarted.some(x => x.task === 'R2'))
  assert.ok(result.answered.includes('R3'))
})

await test('tc17_ a thrown researcher fails the task, a capped one is still verified and gated, others continue', async () => {
  const plan = { deps: { R1: [], R2: ['R1'], R3: [] } }
  const thrown = await go({ plan, 'research R1': () => { throw new Error('agent crashed') } })
  assert.ok(thrown.result.failed.some(f => f.task === 'R1'))
  assert.ok(!thrown.s.labels.includes('research R2'))
  assert.ok(thrown.result.notStarted.some(x => x.task === 'R2' && /R1/.test(x.reason)))
  assert.ok(thrown.result.answered.includes('R3'))
  const cappedAnswer = { task: 'R1', path: 'specs/demo/research/R1.md', claims: [{ id: 'C1' }], capReached: true }
  // The gate is the only judge: a failing gate fails the capped task with a gate reason, after verify and gate ran.
  const capFail = await go({ plan, 'research R1': cappedAnswer, ...gateFail(1) })
  assert.ok(capFail.s.labels.includes('verify R1') && capFail.s.labels.includes('gate R1'))
  assert.ok(capFail.result.failed.some(f => f.task === 'R1' && /^gate/.test(f.reason)))
  assert.ok(!capFail.s.labels.includes('research R2'))
  assert.ok(capFail.result.notStarted.some(x => x.task === 'R2' && /R1/.test(x.reason)))
  assert.ok(capFail.result.answered.includes('R3'))
  // A passing gate answers it and its dependent starts.
  const capPass = await go({ plan, 'research R1': cappedAnswer })
  assert.ok(capPass.s.labels.includes('verify R1') && capPass.s.labels.includes('gate R1'))
  assert.ok(capPass.result.answered.includes('R1'))
  assert.ok(capPass.s.labels.includes('research R2'))
})

await test('tc18_ a cycle or an unknown dependency is refused before any researcher starts', async () => {
  const cyc = researchPlan({ deps: { R1: ['R2'], R2: ['R1'], R3: ['R1'] }, cycles: [['R1', 'R2']], problems: [] })
  cyc.ready = []
  const a = await go({ plan: cyc, 'plan research': { exitCode: 1, json: cyc } })
  const unk = researchPlan({ deps: { R1: [], R3: ['R9'] }, unknownDeps: { R3: ['R9'] }, problems: [] })
  unk.ready = []
  const b = await go({ plan: unk, 'plan research': { exitCode: 1, json: unk } })
  for (const { result, s } of [a, b]) {
    assert.ok(!s.labels.some(l => /^(research|verify) /.test(l)))
    assert.equal(result.outcome, 'refused')
  }
  const text = r => JSON.stringify(r.result)
  assert.ok(/R1/.test(text(a)) && /R2/.test(text(a)))
  assert.ok(/R3/.test(text(b)) && /R9/.test(text(b)))
})

await test('tc47_ every answered task has an earlier gate call that answered exit 0 with ok true', async () => {
  const check = ({ result, s }) => {
    for (const n of result.answered) {
      const label = `gate ${n}`
      const call = s.calls.find(c => c.label === label)
      assert.ok(call, `${label} was called`)
      assert.ok(idx(s, label) < idx(s, 'synthesis'), `${label} before synthesis`)
      assert.match(call.prompt, /--research/); assert.match(call.prompt, new RegExp(`\\b${n}\\b`))
    }
  }
  const plain = await go({ plan: { deps: { R1: [], R2: ['R1'], R3: [] } } })
  assert.deepEqual([...plain.result.answered].sort(), ['R1', 'R2', 'R3']); check(plain)
  const failedGate = await go({ plan: { deps: { R1: [], R2: ['R1'], R3: [] } }, ...gateFail(1) })
  assert.ok(!failedGate.result.answered.includes('R1')); check(failedGate)
  // a gate answer with exit 0 but ok false, or exit 1 with ok true, never answers a task
  const odd = await go({ plan: { deps: { R1: [], R2: [] } }, 'gate R1': { exitCode: 0, json: { ok: false, checks: [] } }, 'gate R2': { exitCode: 1, json: { ok: true, checks: [] } } })
  assert.deepEqual(odd.result.answered, [])
  // the gate call is a thin ck call: it comes after the verifier and before the task is counted
  for (const n of ['R1', 'R2']) { assert.ok(idx(plain.s, `verify ${n}`) < idx(plain.s, `gate ${n}`)); assert.ok(idx(plain.s, `research ${n}`) < idx(plain.s, `verify ${n}`)) }
})

await test('tc60_ at the spend cap the second task gets no researcher and is listed with the reason', async () => {
  const { result, s } = await go({ plan: { deps: { R1: [], R2: [] }, spendCapUsd: 5 }, spend: [1.0, 5.0] })
  assert.ok(s.labels.includes('research R1'))
  assert.ok(!s.labels.includes('research R2'))
  assert.match(reasonOf(result.notStarted, 'R2') || '', /spend cap reached/)
})

await test('tc61_ running tasks finish, synthesis runs, and the run stops at the cap', async () => {
  const clock = new VirtualClock()
  const { result, s } = await go({
    plan: { deps: { R1: [], R2: [], R3: ['R1'] }, spendCapUsd: 5 },
    spend: n => (n === 'R3' ? 5.0 : 1.0), clock, delays: { 'research R1': 10, 'research R2': 100 },
  }, {}, { clock })
  assert.equal(result.outcome, 'stopped-spend-cap')
  assert.deepEqual([...result.answered].sort(), ['R1', 'R2'])
  for (const n of ['R1', 'R2']) { assert.ok(s.labels.includes(`verify ${n}`)); assert.ok(s.labels.includes(`gate ${n}`)) }
  assert.ok(!s.labels.includes('research R3'))
  assert.ok(s.labels.includes('synthesis'))
  assert.ok(idx(s, 'synthesis') > idx(s, 'gate R2'))
  assert.match(reasonOf(result.notStarted, 'R3') || '', /spend cap reached/)
})

await test('tc62_ an unreadable spend answer holds the task back, its dependent too, and a later task still starts', async () => {
  const forms = [
    ['exit 1', () => ({ exitCode: 1, json: { priced_usd: 1.0 } })],
    ['json null', () => ({ exitCode: 0, json: null })],
    ['priced_usd null', () => ({ exitCode: 0, json: { priced_usd: null, transcripts: 2 } })],
    ['priced_usd string', () => ({ exitCode: 0, json: { priced_usd: '1.2' } })],
    ['missing priced_usd', () => ({ exitCode: 0, json: { transcripts: 2 } })],
    ['usd only', () => ({ exitCode: 0, json: { usd: 1.2 } })],
    ['thrown', () => { throw new Error('ck cost unavailable') }],
  ]
  for (const [name, answer] of forms) {
    const { result, s } = await go({
      plan: { deps: { R1: [], R2: ['R1'], R3: [] }, spendCapUsd: 25 },
      'spend R1': answer, 'spend R3': { exitCode: 0, json: { priced_usd: 1.0 } },
    })
    assert.ok(!s.labels.includes('research R1'), name)
    assert.match(reasonOf(result.notStarted, 'R1') || '', /^spend unknown/, name)
    assert.match(reasonOf(result.notStarted, 'R2') || '', /R1/, name)
    assert.ok(!s.labels.includes('research R2'), name)
    assert.ok(s.labels.includes('research R3'), name)
    assert.ok(result.answered.includes('R3'), name)
  }
})

await test('tc87_ the full workflow completes with Date and Math.random throwing', async () => {
  const { result } = await go({ plan: { deps: { R1: [], R2: ['R1'], R3: [] } } }, {}, throwingGlobals())
  assert.deepEqual([...result.answered].sort(), ['R1', 'R2', 'R3'])
  assert.equal(result.outcome, 'completed')
})

await test('tc95_ the synthesis gate result is reported, passes --reject, and leaves answered tasks answered', async () => {
  const plan = { deps: { R1: [], R2: [] } }
  const bad = await go({ plan, 'gate synthesis': { exitCode: 1, json: { ok: false, failures: [], checks: [{ name: 'synthesis-no-upgrade', ok: true }, { name: 'synthesis-cites', ok: false }], summary: { rejectedTo: 'RESEARCH.rejected.md' } } } })
  assert.deepEqual(bad.result.synthesis, { written: true, gateOk: false, failures: ['synthesis-cites'], rejectedTo: 'RESEARCH.rejected.md' })
  assert.deepEqual([...bad.result.answered].sort(), ['R1', 'R2'])
  assert.match(bad.s.prompts['gate synthesis'], /--reject/)
  const good = await go({ plan, 'gate synthesis': { exitCode: 0, json: { ok: true, checks: [], failures: [] } } })
  assert.equal(good.result.synthesis.gateOk, true)
  assert.equal(good.result.synthesis.rejectedTo, null)
  assert.match(good.s.prompts['gate synthesis'], /--reject/)
})
