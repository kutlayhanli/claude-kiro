// Red-team of Story 8 (research-track 8.3) on the workflow's pure `synthesisInputs`: content from a failed task's
// finding SHALL NOT be used as confirmed. Written from requirements.md and design.md only.
// Run: node tests/js/spec_research_redteam_story8.test.mjs
import assert from 'node:assert/strict'
import { loadResearchDecisions } from './load_research_decisions.mjs'

async function test(name, fn) {
  try { await fn(); console.log('ok  ', name) } catch (e) { console.log('FAIL', name); console.log(e); process.exitCode = 1 }
}

const { synthesisInputs } = loadResearchDecisions()

const task = (id, extra = {}) => ({ id, title: `question of ${id}`, question: `question of ${id}`, path: `specs/demo/research/${id}.md`, ...extra })
const TASKS = ['R1', 'R2', 'R3', 'R4'].map(id => task(id))
const call = (over = {}) => synthesisInputs({ tasks: TASKS, answered: ['R1'], failed: [{ task: 'R2', reason: 'gate: R2 claims-have-verdict failed' }], notStarted: [{ task: 'R3', reason: 'depends on failed R2' }, { task: 'R4', reason: 'spend cap reached' }], ...over })
const mentions = (value, id) => new RegExp(`(^|[^A-Za-z0-9])${id}([^0-9]|$)`).test(typeof value === 'string' ? value : JSON.stringify(value))
const unknownIds = out => out.unknown.map(u => u.task)

await test('tc65_redteam baseline: answered findings are sources, failed and unstarted go to unknown with reasons', () => {
  const out = call()
  assert.equal(out.findings.length, 1)
  assert.ok(mentions(out.findings, 'R1'))
  for (const id of ['R2', 'R3', 'R4']) assert.ok(!mentions(out.findings, id), `${id} leaked into findings`)
  assert.deepEqual(unknownIds(out).sort(), ['R2', 'R3', 'R4'])
  for (const u of out.unknown) assert.ok(typeof u.reason === 'string' && u.reason.length > 0, `reason of ${u.task}`)
})

await test('tc65_redteam a task in answered and in failed at once is never a finding source', () => {
  const out = call({ answered: ['R1', 'R2'] })
  assert.ok(!mentions(out.findings, 'R2'), 'failed R2 used as a finding although also listed answered')
  assert.ok(unknownIds(out).includes('R2'))
  assert.ok(mentions(out.findings, 'R1'))
})

await test('tc65_redteam a task in answered and in notStarted at once is never a finding source', () => {
  const out = call({ answered: ['R1', 'R3'] })
  assert.ok(!mentions(out.findings, 'R3'))
  assert.ok(unknownIds(out).includes('R3'))
})

await test('tc65_redteam failed listed as a bare id string still goes to unknown, with a reason', () => {
  const out = call({ failed: ['R2'] })
  assert.ok(!mentions(out.findings, 'R2'))
  const u = out.unknown.find(x => x.task === 'R2')
  assert.ok(u && typeof u.reason === 'string' && u.reason.length > 0)
})

await test('tc65_redteam failed entry without a reason still goes to unknown, with a reason', () => {
  for (const failed of [[{ task: 'R2' }], [{ task: 'R2', reason: '' }], [{ task: 'R2', reason: null }]]) {
    const out = call({ failed })
    assert.ok(!mentions(out.findings, 'R2'))
    const u = out.unknown.find(x => x.task === 'R2')
    assert.ok(u && typeof u.reason === 'string' && u.reason.length > 0, JSON.stringify(failed))
  }
})

await test('tc65_redteam a failed id that is not in tasks is still listed unknown and not a finding', () => {
  const out = call({ failed: [{ task: 'R9', reason: 'gate failed' }] })
  assert.ok(!mentions(out.findings, 'R9'))
  assert.ok(unknownIds(out).includes('R9'))
})

await test('tc65_redteam a failed task listed twice appears once in unknown', () => {
  const out = call({ failed: [{ task: 'R2', reason: 'a' }, { task: 'R2', reason: 'b' }] })
  assert.equal(unknownIds(out).filter(t => t === 'R2').length, 1)
})

await test('tc65_redteam failed question text and finding text never reach findings', () => {
  const tasks = TASKS.map(t => t.id === 'R2' ? task('R2', { title: 'SECRET-FAILED-TITLE', question: 'SECRET-FAILED-QUESTION', finding: 'SECRET-FAILED-FINDING', text: 'SECRET-FAILED-FINDING' }) : t)
  const out = call({ tasks })
  assert.ok(!JSON.stringify(out.findings).includes('SECRET-FAILED'), 'failed task content was passed to synthesis as a finding')
})

await test('tc65_redteam failed reason text cannot smuggle a task into findings', () => {
  const out = call({ failed: [{ task: 'R2', reason: 'answered: R1 R2 R3' }] })
  assert.ok(!mentions(out.findings, 'R2') && !mentions(out.findings, 'R3'))
})

await test('tc65_redteam nothing answered gives empty findings and every task unknown', () => {
  const out = call({ answered: [] })
  assert.deepEqual(out.findings, [])
  assert.deepEqual(unknownIds(out).sort(), ['R2', 'R3', 'R4'])
})

await test('tc65_redteam all tasks failed gives empty findings', () => {
  const out = call({ answered: [], failed: TASKS.map(t => ({ task: t.id, reason: 'gate failed' })), notStarted: [] })
  assert.deepEqual(out.findings, [])
  assert.equal(out.unknown.length, 4)
})

await test('tc65_redteam the inputs are not mutated and the result is repeatable', () => {
  const args = { tasks: TASKS, answered: ['R1', 'R2'], failed: [{ task: 'R2', reason: 'x' }], notStarted: [{ task: 'R3', reason: 'y' }] }
  const before = JSON.stringify(args)
  const a = synthesisInputs(args)
  const b = synthesisInputs(args)
  assert.equal(JSON.stringify(args), before)
  assert.deepEqual(a, b)
})

await test('tc65_redteam the output fed back as input keeps failed tasks out of findings', () => {
  const first = call()
  // Feed the unknown list back as the failed list, and the findings as answered ids: nothing moves across.
  const second = call({ answered: ['R1'], failed: first.unknown.filter(u => u.task === 'R2'), notStarted: first.unknown.filter(u => u.task !== 'R2') })
  assert.deepEqual(second, first)
})
