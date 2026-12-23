// Red-team for Story 7's SHALL NOT clauses on the research workflow (research-track Task 40).
//   7.4: a task SHALL NOT start once the run's spend has reached the spend cap.
//   7.6: a task SHALL NOT start when the spend so far cannot be determined (fail closed).
// Written from requirements.md and the workflow's documented args/result. Runs the real plugin/workflows/spec-research.js through
// runWorkflow with stubbed agents (researchStub): only the LLM agents and the thin `ck cost` answers are faked.
// Run: node tests/js/spec_research_redteam_story7.test.mjs
import assert from 'node:assert/strict'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { runWorkflow } from './load_workflow.mjs'
import { researchStub } from './fake_research.mjs'

const here = path.dirname(fileURLToPath(import.meta.url))
const SCRIPT = path.join(here, '../../plugin/workflows/spec-research.js')

const args = {
  feature: 'demo', projectRoot: '/repo', specDir: '/repo/specs/demo', planPath: '/repo/specs/demo/PLAN.md', date: '2026-12-19',
  progressRun: 'run-1', etaLine: '', rerun: [], tickets: {},
  agents: { researcher: { model: 'sonnet', effort: 'medium' }, verifier: { model: 'sonnet', effort: 'medium' }, orchestrator: { model: 'sonnet', effort: 'medium' } },
  researcherAgent: 'spec:researcher', verifierAgent: 'spec:verifier', runnerAgent: null, agentSlots: 4,
}

async function test(name, fn) {
  try { await fn(); console.log('ok  ', name) } catch (e) { console.log('FAIL', name); console.log(e); process.exitCode = 1 }
}

// `answer(n)` is what `ck cost --run` answers for the spend check before task `n` (a number: priced_usd; an object: the whole
// {exitCode, json}; a function throws or returns either).
async function run({ deps = { R1: [] }, spendCapUsd = 5, answer }) {
  const stub = researchStub({
    plan: { deps, spendCapUsd },
    answers: { 'spend R*': (prompt, o) => {
      const v = typeof answer === 'function' ? answer(o.label.slice(6)) : answer
      return typeof v === 'number' ? { exitCode: 0, json: { priced_usd: v, transcripts: 2 } } : v
    } },
  })
  const { result } = await runWorkflow(SCRIPT, { agent: stub.agent, args })
  const started = stub.labels.filter(l => l.startsWith('research ')).map(l => l.slice(9))
  const reason = id => ((result.notStarted || []).find(x => x.task === id) || {}).reason
  return { stub, result, started, reason }
}
const ok = (priced_usd, extra = {}) => ({ exitCode: 0, json: { priced_usd, ...extra } })

// ------------------------------------------------------------------------------------------------ 7.4: reached means stop

await test('tc60_redteam spend exactly at the cap as a float (5.0 vs 5) does not start the task', async () => {
  const r = await run({ answer: ok(5.0) })
  assert.deepEqual(r.started, [])
  assert.match(r.reason('R1'), /spend cap/)
  assert.equal(r.result.outcome, 'stopped-spend-cap')
})

await test('tc60_redteam spend just under the cap (4.999999) starts the task', async () => {
  const r = await run({ answer: ok(4.999999) })
  assert.deepEqual(r.started, ['R1'])
})

await test('tc60_redteam spend just over the cap (5.000001) does not start the task', async () => {
  const r = await run({ answer: ok(5.000001) })
  assert.deepEqual(r.started, [])
  assert.match(r.reason('R1'), /spend cap/)
})

await test('tc60_redteam a cap of 0 stops a task even when spend is 0', async () => {
  const r = await run({ spendCapUsd: 0, answer: ok(0) })
  assert.deepEqual(r.started, [])
})

await test('tc60_redteam a tiny cap with equal spend stops the task', async () => {
  const r = await run({ spendCapUsd: 0.01, answer: ok(0.01) })
  assert.deepEqual(r.started, [])
})

await test('tc60_redteam only priced_usd counts: a lower usd beside a reached cap does not start the task', async () => {
  const r = await run({ answer: ok(5, { usd: 0.1 }) })
  assert.deepEqual(r.started, [])
  assert.match(r.reason('R1'), /spend cap/)
})

await test('tc60_redteam only priced_usd counts: a higher usd beside a low priced_usd does not stop the task', async () => {
  const r = await run({ answer: ok(1, { usd: 99 }) })
  assert.deepEqual(r.started, ['R1'])
})

await test('tc60_redteam a reached cap is not reported as spend unknown, and the run does not end as completed', async () => {
  const r = await run({ answer: ok(7) })
  assert.ok(!/unknown/.test(r.reason('R1')), r.reason('R1'))
  assert.notEqual(r.result.outcome, 'completed')
})

await test('tc60_redteam the spend is read afresh before each start: 1.0 then 5.0 starts one task and not the next', async () => {
  const r = await run({ deps: { R1: [], R2: ['R1'], R3: ['R2'] }, answer: n => (n === 'R1' ? 1.0 : 5.0) })
  assert.deepEqual(r.started, ['R1'])
  assert.match(r.reason('R2'), /spend cap/)
  assert.ok(r.reason('R3'), 'the later dependent is listed unstarted too')
  assert.equal(r.result.outcome, 'stopped-spend-cap')
})

await test('tc60_redteam no research call is made for a task the cap stopped, not even a verifier or a gate', async () => {
  const r = await run({ answer: ok(5) })
  for (const l of r.stub.labels) assert.ok(!/^(research|verify|gate) R1$/.test(l), l)
})

await test('tc60_redteam a first reading of 0 with basis no-agents-yet is known spend and starts the task', async () => {
  const r = await run({ answer: ok(0.0, { basis: 'no-agents-yet' }) })
  assert.deepEqual(r.started, ['R1'])
})

// ----------------------------------------------------------------------------------------------- 7.6: unknown means stop

const unknownForms = {
  'exit 1': { exitCode: 1, json: null },
  'exit 1 with a usable priced_usd': { exitCode: 1, json: { priced_usd: 1.0 } },
  'json null': { exitCode: 0, json: null },
  'no exitCode': { json: { priced_usd: 1.0 } },
  'priced_usd null with transcripts': { exitCode: 0, json: { priced_usd: null, transcripts: 2 } },
  'priced_usd null with basis no-agents-yet': { exitCode: 0, json: { priced_usd: null, basis: 'no-agents-yet' } },
  'priced_usd a string "1.2"': { exitCode: 0, json: { priced_usd: '1.2' } },
  'priced_usd a string "0"': { exitCode: 0, json: { priced_usd: '0' } },
  'priced_usd a negative number': { exitCode: 0, json: { priced_usd: -1 } },
  'priced_usd NaN': { exitCode: 0, json: { priced_usd: NaN } },
  'priced_usd Infinity': { exitCode: 0, json: { priced_usd: Infinity } },
  'priced_usd a boolean': { exitCode: 0, json: { priced_usd: true } },
  'priced_usd an array': { exitCode: 0, json: { priced_usd: [1.0] } },
  'priced_usd an object': { exitCode: 0, json: { priced_usd: { usd: 1.0 } } },
  'priced_usd missing': { exitCode: 0, json: { transcripts: 2 } },
  'usd alone': { exitCode: 0, json: { usd: 1.2 } },
  'usd alone beside basis': { exitCode: 0, json: { usd: 1.2, basis: 'no-agents-yet' } },
  'json a bare number': { exitCode: 0, json: 1.0 },
  'json a string': { exitCode: 0, json: '{"priced_usd": 1.0}' },
  'json an array': { exitCode: 0, json: [{ priced_usd: 1.0 }] },
  'empty answer object': {},
  'agent answered nothing': undefined,
  'agent threw': () => { throw new Error('cost agent failed') },
}

for (const [form, answer] of Object.entries(unknownForms)) {
  await test(`tc62_redteam ${form}: the task is not started, reason says spend unknown`, async () => {
    const r = await run({ answer: typeof answer === 'function' ? answer : () => answer })
    assert.deepEqual(r.started, [], 'no research call for a task whose spend is unknown')
    assert.match(r.reason('R1') || '', /^spend unknown/)
    assert.ok(!r.stub.labels.some(l => /^(verify|gate) R1$/.test(l)))
  })
}

await test('tc62_redteam an unknown reading for R1 leaves its dependent unstarted naming R1, and starts an independent task', async () => {
  const r = await run({
    deps: { R1: [], R2: [], R3: ['R1'] },
    answer: n => (n === 'R1' ? { exitCode: 1, json: null } : 1.0),
  })
  assert.deepEqual(r.started.sort(), ['R2'])
  assert.match(r.reason('R1'), /^spend unknown/)
  assert.match(r.reason('R3'), /R1/)
  assert.match(r.reason('R3'), /unstarted/)
})

await test('tc62_redteam a later task is checked on its own: unknown before a known reading does not poison it', async () => {
  const r = await run({
    deps: { R1: [], R2: ['R1'], R3: [] },
    answer: n => (n === 'R3' ? 1.0 : { exitCode: 0, json: { priced_usd: null } }),
  })
  assert.deepEqual(r.started, ['R3'])
  assert.match(r.reason('R1'), /^spend unknown/)
  assert.match(r.reason('R2'), /R1/)
})

await test('tc62_redteam an unknown reading does not turn into a reached cap, and a reached cap after it is still reported as one', async () => {
  const r = await run({ deps: { R1: [], R2: [] }, answer: n => (n === 'R1' ? { exitCode: 1, json: null } : 9) })
  assert.match(r.reason('R1'), /^spend unknown/)
  assert.match(r.reason('R2'), /spend cap/)
  assert.deepEqual(r.started, [])
})

await test('tc62_redteam the thin cost call is a read: it never makes a research, verify or gate call for the unknown task', async () => {
  const r = await run({ answer: () => { throw new Error('boom') } })
  // the run-end `gate synthesis` belongs to the run, not to the task (8.1 / C1.1: synthesis always runs)
  assert.deepEqual(r.stub.labels.filter(l => /^(research|verify|gate) /.test(l) && l !== 'gate synthesis'), [])
})
