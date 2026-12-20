// Prompts, agent roles and synthesis inputs of plugin/workflows/spec-research.js (Task 43 of research-track):
// TC-23, TC-25, TC-27, TC-28, TC-33, TC-34, TC-54 (workflow part), TC-65, TC-66 and property P-25.
// Everything is captured from the real workflow script run against the label-answering stub; no workflow code is mocked.
// Run: node tests/js/spec_research_prompts.test.mjs
import assert from 'node:assert/strict'
import fs from 'node:fs'
import { runWorkflow } from './load_workflow.mjs'
import { researchStub } from './fake_research.mjs'
import { loadResearchDecisions, SCRIPT } from './load_research_decisions.mjs'
import { mulberry32, int, ids, shuffle } from './research_gen.mjs'

export const PROPERTIES = { 'P-25': 'tc25_p25_verify_prompt_lists_all_claims_and_a_missing_verdict_fails_the_task' }

async function test(name, fn) {
  try { await fn(); console.log('ok  ', name) } catch (e) { console.log('FAIL', name); console.log(e); process.exitCode = 1 }
}

const SPEC = '/proj/specs/demo'
const ticket = (n, role) => `/proj/.ck/research/demo/run-1/tickets/R${n}.${role}.md`
const mkArgs = (n, extra = {}) => ({
  feature: 'demo', projectRoot: '/proj', specDir: SPEC, planPath: `${SPEC}/PLAN.md`, date: '2026-12-20',
  progressRun: 'run-1', etaLine: '',
  tickets: Object.fromEntries(Array.from({ length: n }, (_, i) => [`R${i + 1}`, { researcher: ticket(i + 1, 'researcher'), verifier: ticket(i + 1, 'verifier') }])),
  rerun: [],
  agents: { researcher: { model: 'sonnet', effort: 'medium' }, verifier: { model: 'sonnet', effort: 'high' }, orchestrator: { model: 'sonnet', effort: 'medium' } },
  researcherAgent: 'spec:researcher', verifierAgent: 'spec:verifier', runnerAgent: null, agentSlots: 4,
  ...extra,
})
const run = (stub, args) => {
  if (!fs.existsSync(SCRIPT)) throw new Error(`plugin/workflows/spec-research.js does not exist yet: ${SCRIPT}`)
  return runWorkflow(SCRIPT, { agent: stub.agent, args })
}
const claims = n => Array.from({ length: n }, (_, i) => ({ id: `C${i + 1}` }))
const supported = n => Array.from({ length: n }, (_, i) => ({ claim: `C${i + 1}`, verdict: 'supported', note: 'checked' }))
const hasId = (prompt, id) => new RegExp(`(^|[^A-Za-z0-9])${id}([^A-Za-z0-9]|$)`).test(prompt)
const gateFail = (task, check) => ({ exitCode: 1, json: { ok: false, checks: [{ name: `${task} ${check}`, ok: false, detail: `${check} failed`, warning: false }] } })

await test('tc23 no prompt, opts or thin ck argv of a full run mentions worktree, git checkout -b, git merge or land', async () => {
  const s = researchStub({ plan: { deps: { R1: [], R2: ['R1'], R3: [] } } })
  const { result } = await run(s, mkArgs(3))
  assert.ok(s.calls.length > 0)
  assert.ok(s.labels.includes('synthesis'), 'the run reached synthesis')
  assert.ok(result && Array.isArray(result.answered) && result.answered.length >= 1, 'tasks were answered')
  for (const c of s.calls) {
    const text = `${c.prompt}\n${JSON.stringify(c.opts)}`
    assert.doesNotMatch(text, /worktree/i, c.label)
    assert.doesNotMatch(text, /git checkout -b/i, c.label)
    assert.doesNotMatch(text, /git merge/i, c.label)
    assert.doesNotMatch(text, /\bland(s|ed|ing)?\b/i, c.label)
  }
})

await test('tc25 research R1 returns 7 claims: the verify R1 prompt lists all 7 claim ids', async () => {
  const s = researchStub({
    plan: { deps: { R1: [] } },
    'research R1': { task: 'R1', path: `${SPEC}/research/R1.md`, claims: claims(7), capReached: false },
    'verify R1': { task: 'R1', verdicts: supported(7) },
  })
  await run(s, mkArgs(1))
  assert.equal(s.labels.filter(l => l === 'verify R1').length, 1)
  for (let i = 1; i <= 7; i++) assert.ok(hasId(s.prompts['verify R1'], `C${i}`), `claim C${i} listed`)
})

await test('tc27 the verify R1 prompt re-fetches only the cited URL: no search, no substitute source', async () => {
  const s = researchStub({ plan: { deps: { R1: [] } } })
  await run(s, mkArgs(1))
  const p = s.prompts['verify R1']
  assert.match(p, /re-?fetch/i)
  assert.match(p, /only[^.\n]*cited|cited[^.\n]*only/i)
  assert.match(p, /\b(no|never|not|without)\b[^.\n]*search/i)
  assert.match(p, /substitut/i)
  assert.match(p, /\b(no|never|not|without)\b[^.\n]*substitut|substitut[^.\n]*\b(no|never|not)\b/i)
})

await test('tc28 the verify prompt makes a failed re-fetch unreachable and names the three verdicts', async () => {
  const s = researchStub({ plan: { deps: { R1: [] } } })
  await run(s, mkArgs(1))
  const p = s.prompts['verify R1']
  assert.match(p, /unreachable/)
  assert.match(p, /supported/)
  assert.match(p, /refuted/)
  assert.match(p, /fail(s|ed|ure)?[^.\n]*unreachable|unreachable[^.\n]*fail/i)
})

await test('tc28 an out-of-set or missing verdict is never confirmed, and the gate call still decides', async () => {
  const bad = { task: 'R1', verdicts: [{ claim: 'C1', verdict: 'supported', note: '' }, { claim: 'C2', verdict: 'probably', note: '' }] }
  // gate ok: the gate decides, so the task is answered, but its odd claims are unverified (2 of 3 here), never confirmed
  const okGate = researchStub({ plan: { deps: { R1: [] } }, 'research R1': { task: 'R1', path: `${SPEC}/research/R1.md`, claims: claims(3), capReached: false }, 'verify R1': bad, 'gate R1': { exitCode: 0, json: { ok: true, checks: [], summary: { claims: 3, supported: 1, unverified: 2 } } } })
  const a = await run(okGate, mkArgs(1))
  assert.ok(okGate.labels.includes('gate R1'), 'the gate call is made despite the bad verdicts')
  assert.deepEqual(a.result.answered, ['R1'])
  assert.deepEqual(a.result.unverifiedHeavy, ['R1'])
  // gate failing: the task is failed
  const noGate = researchStub({ plan: { deps: { R1: [] } }, 'research R1': { task: 'R1', path: `${SPEC}/research/R1.md`, claims: claims(3), capReached: false }, 'verify R1': bad, 'gate R1': gateFail('R1', 'verdicts-support') })
  const b = await run(noGate, mkArgs(1))
  assert.ok(noGate.labels.includes('gate R1'))
  assert.deepEqual(b.result.answered, [])
  assert.deepEqual(b.result.failed.map(f => f.task), ['R1'])
})

await test('tc33 agents roles: research calls use researcher opts, verify calls verifier opts, agentType from the args', async () => {
  const s = researchStub({ plan: { deps: { R1: [], R2: ['R1'] } } })
  const args = mkArgs(2, {
    agents: { researcher: { model: 'opus', effort: 'low' }, verifier: { model: 'haiku', effort: 'max' }, orchestrator: { model: 'sonnet', effort: 'medium' } },
    researcherAgent: 'x:res', verifierAgent: 'x:ver',
  })
  await run(s, args)
  const research = s.calls.filter(c => /^research R\d+$/.test(c.label))
  const verify = s.calls.filter(c => /^verify R\d+$/.test(c.label))
  assert.equal(research.length, 2); assert.equal(verify.length, 2)
  for (const c of research) { assert.equal(c.model, 'opus', c.label); assert.equal(c.effort, 'low', c.label); assert.equal(c.agentType, 'x:res', c.label) }
  for (const c of verify) { assert.equal(c.model, 'haiku', c.label); assert.equal(c.effort, 'max', c.label); assert.equal(c.agentType, 'x:ver', c.label) }
})

await test('tc34 the research R1 prompt reads its ticket first and names research/R1.md as its only write target', async () => {
  const s = researchStub({ plan: { deps: { R1: [] } } })
  await run(s, mkArgs(1))
  const p = s.prompts['research R1']
  assert.ok(p.includes(ticket(1, 'researcher')), 'ticket path')
  assert.match(p, /Read/)
  assert.ok(p.indexOf(ticket(1, 'researcher')) < (p.search(/research\/R1\.md/)), 'ticket named before the write target')
  assert.match(p, /research\/R1\.md/)
  const targets = new Set(p.match(/research\/R\d+\.md/g))
  assert.deepEqual([...targets], ['research/R1.md'])
  assert.match(p, /(write|edit)[^.\n]*only[^.\n]*research\/R1\.md|only[^.\n]*(write|edit)[^.\n]*research\/R1\.md|research\/R1\.md[^.\n]*only/i)
})

await test('tc54 a hook ledger write failure reported by the researcher or verifier surfaces in ledgerErrors', async () => {
  const s = researchStub({
    plan: { deps: { R1: [], R2: [] } },
    'research R1': { task: 'R1', path: `${SPEC}/research/R1.md`, claims: claims(2), capReached: false, ledgerErrors: ['research ledger write failed: EACCES'] },
    'verify R2': { task: 'R2', verdicts: supported(2), ledgerErrors: ['research ledger write failed: ENOSPC'] },
  })
  const { result } = await run(s, mkArgs(2))
  assert.ok(Array.isArray(result.ledgerErrors))
  assert.ok(result.ledgerErrors.some(e => /R1/.test(e) && /EACCES/.test(e)), JSON.stringify(result.ledgerErrors))
  assert.ok(result.ledgerErrors.some(e => /R2/.test(e) && /ENOSPC/.test(e)), JSON.stringify(result.ledgerErrors))
  const clean = await run(researchStub({ plan: { deps: { R1: [] } } }), mkArgs(1))
  assert.deepEqual(clean.result.ledgerErrors, [])
})

const synthesisScenario = async () => {
  const s = researchStub({
    plan: { deps: { R1: [], R2: [], R3: ['R2'] }, titles: { R1: 'Which database fits', R2: 'How is pricing set', R3: 'What does pricing cost at scale' } },
    'gate R2': gateFail('R2', 'sources-fetched'),
  })
  const { result } = await run(s, mkArgs(3))
  return { s, result, prompt: s.prompts['synthesis'] }
}

await test('tc65 the synthesis prompt names RESEARCH.md and its sections, passes only R1, and lists R2 and R3 as still-unknown', async () => {
  const { s, result, prompt } = await synthesisScenario()
  assert.deepEqual(result.answered, ['R1'])
  assert.deepEqual(result.failed.map(f => f.task), ['R2'])
  assert.deepEqual(result.notStarted.map(f => f.task), ['R3'])
  assert.ok(prompt, 'a synthesis call was made')
  assert.match(prompt, /RESEARCH\.md/)
  assert.match(prompt, /findings by theme/i)
  assert.match(prompt, /sources/i)
  assert.match(prompt, /still[- ]unknown/i)
  assert.match(prompt, /decision map/i)
  assert.match(prompt, /research\/R1\.md/)
  assert.doesNotMatch(prompt, /research\/R2\.md/)
  assert.doesNotMatch(prompt, /research\/R3\.md/)
  assert.ok(hasId(prompt, 'R2') && /How is pricing set/.test(prompt), 'R2 question listed')
  assert.ok(hasId(prompt, 'R3') && /What does pricing cost at scale/.test(prompt), 'R3 question listed')
  assert.match(prompt, /R2 sources-fetched/, 'R2 reason')
  assert.match(prompt, /depends on failed R2/, 'R3 reason')
  assert.ok(s.labels.indexOf('gate synthesis') > s.labels.indexOf('synthesis'))
})

await test('tc66 the synthesis prompt keeps unverified marks, never upgrades, cites, and states the gated line format', async () => {
  const { prompt } = await synthesisScenario()
  assert.match(prompt, /unverified/)
  assert.match(prompt, /still[- ]unknown/i)
  assert.match(prompt, /unverified[^.\n]*still[- ]unknown|still[- ]unknown[^.\n]*unverified/i)
  assert.match(prompt, /never (upgrade|promote)|do not (upgrade|promote)|not (upgrade|promote)/i)
  assert.match(prompt, /cit(e|ed|ing)/i)
  assert.match(prompt, /finding/i)
  assert.match(prompt, /one[- ]line|single line|one line/i)
  assert.match(prompt, /bullet/i)
  assert.match(prompt, /prose/i)
})

await test('tc25_p25_verify_prompt_lists_all_claims_and_a_missing_verdict_fails_the_task', async () => {
  const rng = mulberry32(42)
  const decisions = loadResearchDecisions()
  const sizes = shuffle(rng, ids(30).map((_, i) => i + 1))
  for (const n of sizes) {
    const drop = int(rng, 1, n)
    const verdicts = supported(n).filter((_, i) => i + 1 !== drop)
    const s = researchStub({
      plan: { deps: { R1: [] } },
      'research R1': { task: 'R1', path: `${SPEC}/research/R1.md`, claims: claims(n), capReached: false },
      'verify R1': { task: 'R1', verdicts },
      'gate R1': gateFail('R1', 'claims-have-verdict'),
    })
    const { result } = await run(s, mkArgs(1))
    const p = s.prompts['verify R1']
    for (let i = 1; i <= n; i++) assert.ok(hasId(p, `C${i}`), `n=${n}: C${i} listed`)
    assert.deepEqual(result.answered, [], `n=${n}`)
    assert.deepEqual(result.failed.map(f => f.task), ['R1'], `n=${n}`)
    const out = decisions.taskOutcome({
      researcher: { task: 'R1', path: `${SPEC}/research/R1.md`, claims: claims(n), capReached: false },
      verifier: { task: 'R1', verdicts },
      gate: gateFail('R1', 'claims-have-verdict'),
    })
    assert.equal(out.status, 'failed', `n=${n}`)
  }
})
