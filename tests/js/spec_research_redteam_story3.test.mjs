// Red-team of Story 3's failed-dependency rule (requirement 3.3): a task that depends on a failed task SHALL NOT start.
// Written from requirements.md only; every case drives the real plugin/workflows/spec-research.js through runWorkflow with
// stubbed agents on a virtual clock. Run: node tests/js/spec_research_redteam_story3.test.mjs
import assert from 'node:assert/strict'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { runWorkflow } from './load_workflow.mjs'
import { researchStub } from './fake_research.mjs'
import { VirtualClock } from './virtual_clock.mjs'

const here = path.dirname(fileURLToPath(import.meta.url))
const SCRIPT = path.join(here, '../../plugin/workflows/spec-research.js')

async function test(name, fn) {
  try { await fn(); console.log('ok  ', name) } catch (e) { console.log('FAIL', name); console.log(e); process.exitCode = 1 }
}

const ids = n => Array.from({ length: n }, (_, i) => `R${i + 1}`)
function makeArgs(n, extra = {}) {
  return {
    feature: 'demo', projectRoot: '/repo', specDir: '/repo/specs/demo', planPath: '/repo/specs/demo/PLAN.md', date: '2026-12-20',
    progressRun: 'run-1', etaLine: '', rerun: [], agentSlots: 4,
    tickets: Object.fromEntries(ids(n).map(id => [id, { researcher: `/repo/.ck/research/demo/run-1/tickets/${id}.researcher.md`, verifier: `/repo/.ck/research/demo/run-1/tickets/${id}.verifier.md` }])),
    agents: { researcher: { model: 'sonnet', effort: 'medium' }, verifier: { model: 'sonnet', effort: 'medium' }, orchestrator: { model: 'sonnet', effort: 'low' } },
    researcherAgent: 'spec:researcher', verifierAgent: 'spec:verifier', runnerAgent: null,
    ...extra,
  }
}

// Run the workflow with a stub; `fail` is a list of tasks whose `gate R<n>` answers exit 1 with ok:false.
async function run({ n, plan, args = {}, fail = [], ...stubOptions }) {
  const clock = new VirtualClock()
  const answers = { ...(stubOptions.answers || {}) }
  for (const t of fail) answers[`gate ${t}`] = { exitCode: 1, json: { ok: false, checks: [{ name: 'sources-fetched', ok: false }] } }
  const stub = researchStub({ spend: 1, ...stubOptions, plan, answers, clock })
  const { result, trace } = await runWorkflow(SCRIPT, { agent: stub.agent, args: makeArgs(n, args), clock })
  return { result, trace, stub, labels: stub.labels }
}

const count = (labels, label) => labels.filter(l => l === label).length
const ranResearch = (labels, t) => count(labels, `research ${t}`) > 0
// Result shape (design): answered is a list of task strings; failed and notStarted are [{task, reason}].
const answeredOf = list => [...(list || [])].sort()
const tasksOf = list => (list || []).map(x => x.task).sort()
const reasonOf = (list, t) => (list || []).find(x => x.task === t)?.reason
// 3.3 as an invariant: no `research <t>` begins after `gate <failed>` ended.
function assertNoStartAfterFailure(trace, failedTask, dependent) {
  const gateEnd = trace.filter(e => e.label === `gate ${failedTask}` && e.ev === 'end').map(e => e.t)
  assert.ok(gateEnd.length, `gate ${failedTask} ran`) // only for gate-failure cases; researcher-error cases do not use this helper
  const starts = trace.filter(e => e.label === `research ${dependent}` && e.ev === 'start').map(e => e.t)
  for (const s of starts) assert.ok(s < Math.min(...gateEnd), `research ${dependent} started after ${failedTask} failed`)
}

// ---------- TC-16 red-team: failure through the gate ----------

await test('tc16_redteam dependent listed twice in deps is still not started after its dependency fails', async () => {
  const { result, labels } = await run({ n: 3, plan: { deps: { R1: [], R2: ['R1', 'R1'], R3: [] } }, fail: ['R1'] })
  assert.equal(ranResearch(labels, 'R2'), false)
  assert.deepEqual(tasksOf(result.failed), ['R1'])
  assert.deepEqual(answeredOf(result.answered), ['R3'])
  assert.deepEqual(tasksOf(result.notStarted), ['R2'])
})

await test('tc16_redteam a dependency written with a reason text never lets the dependent start', async () => {
  const dep = 'R1 (needs the pricing numbers first)'
  const { result, labels } = await run({ n: 3, plan: { order: ['R1', 'R2', 'R3'], deps: { R1: [], R2: [dep], R3: [] }, unknownDeps: { R2: [dep] } }, fail: ['R1'] })
  assert.equal(result.outcome, 'refused')
  assert.equal(labels.filter(l => l.startsWith('research ')).length, 0)
  assert.ok(!answeredOf(result.answered).includes('R2'))
})

await test('tc16_redteam three levels of transitive dependents never start; the independent task is answered', async () => {
  const { result, labels } = await run({ n: 5, plan: { deps: { R1: [], R2: ['R1'], R3: ['R2'], R4: ['R3'], R5: [] } }, fail: ['R1'] })
  for (const t of ['R2', 'R3', 'R4']) assert.equal(ranResearch(labels, t), false, t)
  assert.equal(count(labels, 'verify R2') + count(labels, 'gate R2') + count(labels, 'gate R3') + count(labels, 'gate R4'), 0)
  assert.deepEqual(tasksOf(result.failed), ['R1'])
  assert.deepEqual(answeredOf(result.answered), ['R5'])
  assert.deepEqual(tasksOf(result.notStarted), ['R2', 'R3', 'R4'])
  assert.match(reasonOf(result.notStarted, 'R2'), /depends on failed R1/)
  assert.match(reasonOf(result.notStarted, 'R3'), /depends on failed R/)
  assert.match(reasonOf(result.notStarted, 'R4'), /depends on failed R/)
})

await test('tc16_redteam failure in the middle of a chain stops only what is below it', async () => {
  const { result, labels } = await run({ n: 4, plan: { deps: { R1: [], R2: ['R1'], R3: ['R2'], R4: ['R1'] } }, fail: ['R2'] })
  assert.ok(ranResearch(labels, 'R4'), 'R4 depends only on answered R1')
  assert.equal(ranResearch(labels, 'R3'), false)
  assert.deepEqual(answeredOf(result.answered), ['R1', 'R4'])
  assert.deepEqual(tasksOf(result.failed), ['R2'])
  assert.deepEqual(tasksOf(result.notStarted), ['R3'])
})

await test('tc16_redteam a dependent also named in rerun does not start once its dependency fails', async () => {
  const { result, labels } = await run({ n: 3, plan: { deps: { R1: [], R2: ['R1'], R3: [] } }, args: { rerun: ['R1', 'R2'] }, fail: ['R1'] })
  assert.equal(ranResearch(labels, 'R2'), false)
  assert.equal(ranResearch(labels, 'R3'), false, 'R3 is not named in this re-run')
  assert.deepEqual(tasksOf(result.failed), ['R1'])
  assert.ok(tasksOf(result.notStarted).includes('R2'))
})

await test('tc16_redteam a re-run of an answered task that fails again does not start a dependent after the failure', async () => {
  const clock = new VirtualClock()
  const stub = researchStub({ spend: 1, clock, delays: { 'research R1': 100 }, plan: { deps: { R1: [], R2: ['R1'] }, answered: ['R1'] }, answers: { 'gate R1': { exitCode: 1, json: { ok: false, checks: [] } } } })
  const { result, trace } = await runWorkflow(SCRIPT, { agent: stub.agent, args: makeArgs(2, { rerun: ['R1', 'R2'] }), clock })
  assert.deepEqual(tasksOf(result.failed), ['R1'])
  assert.ok(!answeredOf(result.answered).includes('R1'), 'a stale finding does not make a failed re-run answered')
  assertNoStartAfterFailure(trace, 'R1', 'R2')
})

await test('tc16_redteam completion race: dependent of a failing task and of a task finishing at the same instant does not start', async () => {
  const { result, labels } = await run({
    n: 4, plan: { deps: { R1: [], R2: [], R3: ['R1', 'R2'], R4: ['R2'] } }, fail: ['R1'],
    delays: { 'research R1': 50, 'research R2': 50 },
  })
  assert.equal(ranResearch(labels, 'R3'), false, 'R3 needs failed R1')
  assert.ok(ranResearch(labels, 'R4'), 'R4 needs only answered R2')
  assert.deepEqual(tasksOf(result.failed), ['R1'])
  assert.deepEqual(answeredOf(result.answered), ['R2', 'R4'])
  assert.deepEqual(tasksOf(result.notStarted), ['R3'])
})

await test('tc16_redteam completion race: slow failing task, fast sibling answered first, dependent of both stays unstarted', async () => {
  const { result, trace, labels } = await run({
    n: 3, plan: { deps: { R1: [], R2: [], R3: ['R1', 'R2'] } }, fail: ['R1'],
    delays: { 'research R1': 500, 'research R2': 10 },
  })
  assert.equal(ranResearch(labels, 'R3'), false)
  assert.deepEqual(answeredOf(result.answered), ['R2'])
  assert.deepEqual(tasksOf(result.failed), ['R1'])
  assertNoStartAfterFailure(trace, 'R1', 'R3')
})

for (const [name, gate] of [
  ['exit 0 but ok false', { exitCode: 0, json: { ok: false, checks: [] } }],
  ['ok true but exit 1', { exitCode: 1, json: { ok: true, checks: [] } }],
  ['exit 0 with ok as the string "true"', { exitCode: 0, json: { ok: 'true', checks: [] } }],
  ['exit 0 with ok as the number 1', { exitCode: 0, json: { ok: 1, checks: [] } }],
  ['exit 0 with no json', { exitCode: 0 }],
  ['exit 0 with a null ok', { exitCode: 0, json: { ok: null, checks: [] } }],
  ['no answer at all', null],
  ['exit as the string "0" with ok true', { exitCode: '0', json: { ok: true, checks: [] } }],
]) {
  await test(`tc16_redteam gate R1 answering ${name} fails R1 and keeps its dependent unstarted`, async () => {
    const { result, labels } = await run({ n: 3, plan: { deps: { R1: [], R2: ['R1'], R3: [] } }, answers: { 'gate R1': gate } })
    assert.equal(ranResearch(labels, 'R2'), false)
    assert.deepEqual(tasksOf(result.failed), ['R1'])
    assert.ok(!answeredOf(result.answered).includes('R1'))
    assert.deepEqual(answeredOf(result.answered), ['R3'])
  })
}

await test('tc16_redteam verify R1 throwing fails R1, even though its gate would pass, and its dependent never starts', async () => {
  const { result, labels } = await run({ n: 3, plan: { deps: { R1: [], R2: ['R1'], R3: [] } }, answers: { 'verify R1': () => { throw new Error('verifier crashed') } } })
  assert.equal(ranResearch(labels, 'R2'), false)
  assert.deepEqual(tasksOf(result.failed), ['R1'])
  assert.deepEqual(answeredOf(result.answered), ['R3'])
})

await test('tc16_redteam verify R1 answering nothing fails R1 and its dependent never starts', async () => {
  const { result, labels } = await run({ n: 2, plan: { deps: { R1: [], R2: ['R1'] } }, answers: { 'verify R1': null } })
  assert.equal(ranResearch(labels, 'R2'), false)
  assert.deepEqual(tasksOf(result.failed), ['R1'])
})

await test('tc16_redteam research R1 naming another task and path does not answer that task or free its dependents', async () => {
  const { result, labels } = await run({
    n: 3, plan: { deps: { R1: [], R2: ['R1'], R3: ['R2'] } }, fail: ['R1'],
    answers: { 'research R1': { task: 'R2', path: 'specs/demo/research/R2.md', claims: [{ id: 'C1' }], capReached: false } },
  })
  assert.ok(!answeredOf(result.answered).includes('R2'))
  assert.equal(ranResearch(labels, 'R2'), false)
  assert.equal(ranResearch(labels, 'R3'), false)
  assert.deepEqual(tasksOf(result.failed), ['R1'])
})

await test('tc16_redteam research R1 returning a path outside its finding file and a failing gate still blocks dependents', async () => {
  const { result, labels } = await run({
    n: 2, plan: { deps: { R1: [], R2: ['R1'] } }, fail: ['R1'],
    answers: { 'research R1': { task: 'R1', path: '../../etc/R1.md', claims: [], capReached: false } },
  })
  assert.equal(ranResearch(labels, 'R2'), false)
  assert.deepEqual(tasksOf(result.failed), ['R1'])
})

await test('tc16_redteam failure while the spend cap also stops launches: dependents and independents both end unstarted, nothing launches', async () => {
  const { result, labels } = await run({
    n: 3, plan: { deps: { R1: [], R2: ['R1'], R3: [] }, spendCapUsd: 25 }, fail: ['R1'], args: { agentSlots: 1 },
    spend: [1, 30],
  })
  assert.equal(ranResearch(labels, 'R2'), false)
  assert.equal(ranResearch(labels, 'R3'), false)
  assert.equal(result.outcome, 'stopped-spend-cap')
  assert.deepEqual(tasksOf(result.failed), ['R1'])
  assert.deepEqual(tasksOf(result.notStarted), ['R2', 'R3'])
})

await test('tc16_redteam a dependent of a task refused for unknown spend is not started either', async () => {
  const { result, labels } = await run({ n: 3, plan: { deps: { R1: [], R2: ['R1'], R3: ['R2'] } }, answers: { 'spend R1': { exitCode: 1, json: null } } })
  for (const t of ['R1', 'R2', 'R3']) assert.equal(ranResearch(labels, t), false, t)
  assert.deepEqual(tasksOf(result.notStarted), ['R1', 'R2', 'R3'])
})

// ---------- TC-17 red-team: failure through the researcher ----------

for (const [name, answer] of [
  ['throws an Error', () => { throw new Error('agent crashed') }],
  ['throws a bare string', () => { throw 'boom' }],
  ['throws undefined', () => { throw undefined }],
  ['answers nothing', null],
  ['answers an empty object', {}],
]) {
  await test(`tc17_redteam research R1 ${name}: R1 failed, dependents unstarted, independent task continues`, async () => {
    const { result, labels } = await run({ n: 4, plan: { deps: { R1: [], R2: ['R1'], R3: ['R2'], R4: [] } }, answers: { 'research R1': answer } })
    assert.deepEqual(tasksOf(result.failed), ['R1'])
    assert.equal(ranResearch(labels, 'R2'), false)
    assert.equal(ranResearch(labels, 'R3'), false)
    assert.deepEqual(answeredOf(result.answered), ['R4'])
    assert.deepEqual(tasksOf(result.notStarted), ['R2', 'R3'])
  })
}

await test('tc17_redteam a cap-exhausted researcher with no claims and a failing finding-present gate: failed with that reason, dependents unstarted', async () => {
  const { result, labels } = await run({
    n: 4, plan: { deps: { R1: [], R2: ['R1'], R3: ['R2'], R4: [] } },
    answers: {
      'research R1': { task: 'R1', path: 'specs/demo/research/R1.md', claims: [], capReached: true },
      'gate R1': { exitCode: 1, json: { ok: false, checks: [{ name: 'finding-present', ok: false }] } },
    },
  })
  assert.ok(labels.includes('verify R1') && labels.includes('gate R1'))
  assert.deepEqual(tasksOf(result.failed), ['R1'])
  assert.match(reasonOf(result.failed, 'R1'), /finding-present/)
  assert.equal(ranResearch(labels, 'R2'), false)
  assert.equal(ranResearch(labels, 'R3'), false)
  assert.deepEqual(answeredOf(result.answered), ['R4'])
  assert.deepEqual(tasksOf(result.notStarted), ['R2', 'R3'])
})

await test('tc17_redteam a cap-exhausted researcher with claims and a passing gate: answered, dependent starts', async () => {
  const { result, labels } = await run({
    n: 4, plan: { deps: { R1: [], R2: ['R1'], R3: ['R2'], R4: [] } },
    answers: { 'research R1': { task: 'R1', path: 'specs/demo/research/R1.md', claims: [{ id: 'C1' }], capReached: true } },
  })
  assert.ok(labels.includes('verify R1') && labels.includes('gate R1'))
  assert.deepEqual(tasksOf(result.failed), [])
  assert.deepEqual(answeredOf(result.answered), ['R1', 'R2', 'R3', 'R4'])
  assert.equal(ranResearch(labels, 'R2'), true)
})

await test('tc17_redteam researcher throwing late, after a fast sibling answered, still blocks the dependent of both', async () => {
  const { result, labels } = await run({
    n: 3, plan: { deps: { R1: [], R2: [], R3: ['R1', 'R2'] } },
    answers: { 'research R1': () => { throw new Error('late crash') } }, delays: { 'research R1': 300, 'research R2': 5 },
  })
  assert.equal(ranResearch(labels, 'R3'), false)
  assert.deepEqual(tasksOf(result.failed), ['R1'])
  assert.deepEqual(answeredOf(result.answered), ['R2'])
})

await test('tc17_redteam a failed task listed twice in a dependent\'s deps and in rerun keeps the dependent unstarted', async () => {
  const { result, labels } = await run({
    n: 2, plan: { deps: { R1: [], R2: ['R1', 'R1'] } }, args: { rerun: ['R1', 'R2', 'R2'] },
    answers: { 'research R1': () => { throw new Error('crash') } },
  })
  assert.equal(ranResearch(labels, 'R2'), false)
  assert.deepEqual(tasksOf(result.failed), ['R1'])
})

await test('tc17_redteam a diamond with one failing branch starts neither the join nor anything below it', async () => {
  const { result, labels } = await run({
    n: 5, plan: { deps: { R1: [], R2: ['R1'], R3: ['R1'], R4: ['R2', 'R3'], R5: ['R4'] } },
    answers: { 'research R3': () => { throw new Error('crash') } },
  })
  assert.ok(ranResearch(labels, 'R2'))
  for (const t of ['R4', 'R5']) assert.equal(ranResearch(labels, t), false, t)
  assert.deepEqual(tasksOf(result.failed), ['R3'])
  assert.deepEqual(answeredOf(result.answered), ['R1', 'R2'])
  assert.deepEqual(tasksOf(result.notStarted), ['R4', 'R5'])
})
