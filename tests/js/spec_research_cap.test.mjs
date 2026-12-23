// A capped researcher is still verified and gated, and the researcher is told to leave a verifier reserve
// (research-track TC-122, TC-123 workflow half; requirements 3.3, 7.7, 5.14, 2.7; review decisions D6, D4).
// Drives the real plugin/workflows/spec-research.js through runWorkflow with the research stub.
// Run: node tests/js/spec_research_cap.test.mjs
import assert from 'node:assert/strict'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { runWorkflow } from './load_workflow.mjs'
import { researchStub } from './fake_research.mjs'
import { loadResearchDecisions } from './load_research_decisions.mjs'

const here = path.dirname(fileURLToPath(import.meta.url))
const SCRIPT = path.join(here, '../../plugin/workflows/spec-research.js')

async function test(name, fn) {
  try { await fn(); console.log('ok  ', name) } catch (e) { console.log('FAIL', name); console.log(e); process.exitCode = 1 }
}

const model = { model: 'sonnet', effort: 'medium' }
const args = () => ({
  feature: 'demo', projectRoot: '/p', specDir: '/p/specs/demo', planPath: '/p/specs/demo/PLAN.md', date: '2026-12-22',
  progressRun: 'demo--20261222T000000Z-abc123', etaLine: '', rerun: [],
  tickets: Object.fromEntries(Array.from({ length: 3 }, (_, i) => [`R${i + 1}`, { researcher: `/p/.ck/research/demo/run/tickets/R${i + 1}.researcher.md`, verifier: `/p/.ck/research/demo/run/tickets/R${i + 1}.verifier.md` }])),
  agents: { researcher: model, verifier: model, orchestrator: model },
  researcherAgent: 'spec:researcher', verifierAgent: 'spec:verifier', runnerAgent: null, agentSlots: null,
})
const plan = { deps: { R1: [], R2: ['R1'], R3: [] } }
const go = opts => {
  const s = researchStub({ plan, ...opts })
  return runWorkflow(SCRIPT, { agent: s.agent, args: args() }).then(r => ({ ...r, s }))
}
const capped = { task: 'R1', path: 'specs/demo/research/R1.md', claims: [{ id: 'C1' }, { id: 'C2', unverified: true }], capReached: true }
const gateFailing = checks => ({ 'gate R1': { exitCode: 1, json: { ok: false, checks } } })
const reasonOf = (list, task) => (list.find(x => x.task === task) || {}).reason

await test('tc122_ a capped researcher whose gate passes is answered and its dependent starts', async () => {
  const { result, s } = await go({ 'research R1': capped })
  assert.ok(s.labels.includes('verify R1'), 'verify R1 ran')
  assert.ok(s.labels.includes('gate R1'), 'gate R1 ran')
  assert.ok(result.answered.includes('R1'))
  assert.ok(s.labels.includes('research R2'), 'R2 started')
  assert.ok(result.answered.includes('R3'))
  assert.ok(!result.failed.some(f => /cap/i.test(f.reason)), JSON.stringify(result.failed))
  assert.ok(!result.notStarted.some(x => /cap/i.test(x.reason)), JSON.stringify(result.notStarted))
})

await test('tc122_ a capped researcher whose gate fails is failed with a gate reason and its dependent is not started', async () => {
  const { result, s } = await go({ 'research R1': capped, ...gateFailing([{ name: 'sources-fetched', ok: false }]) })
  assert.ok(s.labels.includes('verify R1') && s.labels.includes('gate R1'))
  assert.ok(result.failed.some(f => f.task === 'R1'))
  assert.match(reasonOf(result.failed, 'R1'), /^gate:/)
  assert.ok(!s.labels.includes('research R2'))
  assert.ok(result.notStarted.some(x => x.task === 'R2' && /R1/.test(x.reason)))
  assert.ok(result.answered.includes('R3'))
})

await test('tc122_ a capped researcher that wrote no finding fails on the finding-present gate, not on the cap', async () => {
  const { result, s } = await go({
    'research R1': { task: 'R1', path: null, claims: [], capReached: true },
    ...gateFailing([{ name: 'finding-present', ok: false }]),
  })
  assert.ok(s.labels.includes('gate R1'))
  assert.ok(result.failed.some(f => f.task === 'R1'))
  assert.match(reasonOf(result.failed, 'R1'), /finding-present/)
  assert.doesNotMatch(reasonOf(result.failed, 'R1'), /cap/i)
})

await test('tc122_ taskOutcome gives a capped researcher the outcome of the same input without capReached', () => {
  const { taskOutcome } = loadResearchDecisions()
  const okRes = { task: 'R1', path: 'specs/demo/research/R1.md', claims: [{ id: 'C1' }], capReached: false }
  const ver = { task: 'R1', verdicts: [{ claim: 'C1', verdict: 'supported', note: 'ok' }] }
  const gates = [
    { exitCode: 0, json: { ok: true, checks: [] } },
    { exitCode: 1, json: { ok: false, checks: [{ name: 'finding-present', ok: false }] } },
    { exitCode: 1, json: { ok: false } }, { exitCode: 0, json: null }, null,
  ]
  for (const gate of gates) {
    const base = taskOutcome({ researcher: okRes, verifier: ver, gate })
    const cap = taskOutcome({ researcher: { ...okRes, capReached: true }, verifier: ver, gate })
    assert.deepEqual(cap, base, JSON.stringify(gate))
  }
  assert.equal(taskOutcome({ researcher: { ...okRes, capReached: true }, verifier: ver, gate: gates[0] }).status, 'answered')
  // An agent error still fails a capped task, and a missing verifier answer still fails it.
  assert.equal(taskOutcome({ researcher: { ...okRes, capReached: true, error: 'x' }, verifier: ver, gate: gates[0] }).status, 'failed')
  assert.equal(taskOutcome({ researcher: { ...okRes, capReached: true }, verifier: null, gate: gates[0] }).status, 'failed')
})

await test('tc123_ the research prompt tells the researcher to leave a verifier reserve and does not say the hook blocks below the cap', async () => {
  const { s } = await go({})
  const p = s.prompts['research R1']
  assert.ok(p, 'research R1 prompt recorded')
  assert.match(p, /verifier reserve/i)
  assert.match(p, /at least one call per source/i)
  assert.match(p, /third of the cap/i)
  assert.doesNotMatch(p, /hook[^.\n]*(block|den(y|ies|ied))[^.\n]*below/i)
  assert.doesNotMatch(p, /below the (task )?cap[^.\n]*(block|den(y|ies|ied))/i)
})
