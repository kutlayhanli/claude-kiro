// Review findings R1, D2, R4, R5 of research-track (Task 62): TC-107, TC-109 and the workflow half of TC-110 (review decision C1.1).
// The verify and synthesis prompts are captured from the real workflow script run against the label-answering stub, and
// the verifier agent file is read from plugin/agents/verifier.md; no prompt text is copied here.
// Run: node tests/js/spec_research_review.test.mjs
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { runWorkflow } from './load_workflow.mjs'
import { researchStub } from './fake_research.mjs'
import { SCRIPT } from './load_research_decisions.mjs'

async function test(name, fn) {
  try { await fn(); console.log('ok  ', name) } catch (e) { console.log('FAIL', name); console.log(e); process.exitCode = 1 }
}

const here = path.dirname(fileURLToPath(import.meta.url))
const VERIFIER_MD = path.join(here, '../../plugin/agents/verifier.md')
const SPEC = '/proj/specs/demo'
const mkArgs = (n, extra = {}) => ({
  feature: 'demo', projectRoot: '/proj', specDir: SPEC, planPath: `${SPEC}/PLAN.md`, date: '2026-12-20',
  progressRun: 'run-1', etaLine: '',
  tickets: Object.fromEntries(Array.from({ length: n }, (_, i) => [`R${i + 1}`, { researcher: `/proj/.ck/research/demo/run-1/tickets/R${i + 1}.researcher.md`, verifier: `/proj/.ck/research/demo/run-1/tickets/R${i + 1}.verifier.md` }])),
  rerun: [],
  agents: { researcher: { model: 'sonnet', effort: 'medium' }, verifier: { model: 'sonnet', effort: 'high' }, orchestrator: { model: 'sonnet', effort: 'medium' } },
  researcherAgent: 'spec:researcher', verifierAgent: 'spec:verifier', runnerAgent: null, agentSlots: 4,
  ...extra,
})
const run = (stub, args) => {
  if (!fs.existsSync(SCRIPT)) throw new Error(`plugin/workflows/spec-research.js does not exist yet: ${SCRIPT}`)
  return runWorkflow(SCRIPT, { agent: stub.agent, args })
}
const gateFail = (task, check) => ({ exitCode: 1, json: { ok: false, checks: [{ name: `${task} ${check}`, ok: false, detail: `${check} failed`, warning: false }] } })

// Marks and "nothing else" restrictions of a text: the mark instruction must come first and any restriction after it.
function checkMarkBeforeRestriction(text, where) {
  const mark = /"unverified"\s*:\s*true/.exec(text)
  assert.ok(mark, `${where}: tells the verifier to set "unverified": true`)
  const window = text.slice(Math.max(0, mark.index - 200), mark.index + 200)
  assert.match(window, /refuted/i, `${where}: names refuted next to the mark`)
  assert.match(window, /unreachable/i, `${where}: names unreachable next to the mark`)
  for (const m of text.matchAll(/(edit|change|touch|write)[^.\n]*nothing else|nothing else/gi)) {
    assert.ok(m.index > mark.index, `${where}: "${m[0]}" comes before the unverified mark instruction`)
  }
  assert.doesNotMatch(text, /(leave|keep)[^.\n]*(refuted|unreachable)[^.\n]*(unmarked|without (the )?(mark|unverified))/i, `${where}: never tells it to leave such a claim unmarked`)
  assert.doesNotMatch(text, /do not (set|mark)[^.\n]*unverified/i, `${where}: never forbids the mark`)
}

await test('tc107_ the verify prompt and the verifier agent both mark refuted and unreachable claims unverified', async () => {
  const s = researchStub({ plan: { deps: { R1: [] } } })
  await run(s, mkArgs(1))
  const prompt = s.prompts['verify R1']
  assert.ok(prompt, 'a verify R1 call was made')
  checkMarkBeforeRestriction(prompt, 'verify R1 prompt')
  // any "edit nothing else" is in the sentence that excepts the mark, or follows the mark instruction
  const agentMd = fs.readFileSync(VERIFIER_MD, 'utf8')
  checkMarkBeforeRestriction(agentMd, 'verifier.md')
})

await test('tc109_ the synthesis prompt asks for the Decision map as a citation-only table and (unverified) next to citations', async () => {
  const s = researchStub({ plan: { deps: { R1: [] } } })
  await run(s, mkArgs(1))
  const p = s.prompts['synthesis']
  assert.ok(p, 'a synthesis call was made')
  const i = p.search(/## Decision map/)
  assert.ok(i >= 0, '## Decision map section')
  const j = p.indexOf('## Findings by theme', i)
  assert.ok(j > i, 'Findings by theme follows the Decision map')
  const map = p.slice(i, j)
  assert.match(map, /table/i, 'Decision map is a table')
  assert.match(map, /\|\s*Decision\s*\|\s*Findings\s*\|/, 'table header')
  assert.match(map, /\|\s*D<n>\s*\|\s*\[R<n>\.C<m>\]/, 'row of decision id to [R<n>.C<m>] citations')
  assert.match(map, /no prose|citations only|only (the )?citations/i, 'no prose in the map')
  assert.match(map, /\(unverified\)/, '(unverified) in the Decision map')
  assert.match(map, /next to|beside|directly after|right after|immediately (after|next)/i, '(unverified) directly next to the citation')
  const theme = p.slice(j, p.indexOf('## Sources', j))
  assert.match(theme, /\(unverified\)/, '(unverified) in Findings by theme')
  assert.match(theme, /next to|beside|directly after|right after|immediately (after|next)/i, 'next to the citation in the bullets')
})

// R1 answered before, re-run, its gate fails; R2 depends on R1 and never starts; nothing is answered.
const noAnswered = (extra = {}) => researchStub({
  plan: { deps: { R1: [], R2: ['R1'] }, answered: ['R1'], titles: { R1: 'Which database fits', R2: 'How is pricing set' }, informs: { R1: ['D1'], R2: ['D2'] } },
  'gate R1': gateFail('R1', 'sources-fetched'),
  ...extra,
})

await test('tc110_ nothing answered: one synthesis call with the still-unknown list, then one gate synthesis with --synthesis --reject', async () => {
  for (const variant of ['with an earlier RESEARCH.md', 'without one']) {
    const s = noAnswered()
    const { result } = await run(s, mkArgs(2, { rerun: ['R1'] }))
    assert.deepEqual(result.answered, [], variant)
    assert.deepEqual(result.failed.map(f => f.task), ['R1'], variant)
    assert.deepEqual(result.notStarted.map(f => f.task), ['R2'], variant)
    assert.equal(s.labels.filter(l => l === 'synthesis').length, 1, `${variant}: one synthesis call`)
    assert.equal(s.labels.filter(l => l === 'gate synthesis').length, 1, `${variant}: one gate synthesis call`)
    assert.ok(s.labels.indexOf('gate synthesis') > s.labels.indexOf('synthesis'), `${variant}: gate after synthesis`)
    const p = s.prompts['synthesis']
    assert.match(p, /RESEARCH\.md/, variant)
    assert.doesNotMatch(p, /research\/R\d+\.md/, `${variant}: no finding file listed`)
    assert.ok(/(^|[^A-Za-z0-9])R1([^A-Za-z0-9]|$)/.test(p) && /Which database fits/.test(p), `${variant}: R1 listed`)
    assert.ok(/(^|[^A-Za-z0-9])R2([^A-Za-z0-9]|$)/.test(p) && /How is pricing set/.test(p), `${variant}: R2 listed`)
    assert.match(p, /R1 sources-fetched/, `${variant}: R1 reason`)
    assert.match(p, /depends on failed R1|not named in this re-run/, `${variant}: R2 reason`)
    assert.match(p, /still[- ]unknown/i, variant)
    assert.match(p, /\|\s*D<n>\s*\|\s*-\s*\|/, `${variant}: a | D<n> | - | row per plan decision`)
    const g = s.prompts['gate synthesis']
    assert.match(g, /--synthesis/, variant)
    assert.match(g, /--reject/, variant)
    assert.equal(result.synthesis.written, true, variant)
    assert.equal(result.synthesis.gateOk, true, variant)
  }
})

await test('tc110_ the synthesis agent throws: gate synthesis still runs with --reject and a failing answer gives written false and rejectedTo', async () => {
  const s = noAnswered({
    synthesis: () => { throw new Error('agent crashed') },
    'gate synthesis': { exitCode: 1, json: { ok: false, failures: [], checks: [{ name: 'synthesis-cites', ok: false }], summary: { rejectedTo: 'RESEARCH.rejected.md' } } },
  })
  const { result } = await run(s, mkArgs(2, { rerun: ['R1'] }))
  assert.equal(s.labels.filter(l => l === 'gate synthesis').length, 1, 'gate synthesis ran')
  assert.match(s.prompts['gate synthesis'], /--reject/)
  assert.equal(result.synthesis.written, false)
  assert.equal(result.synthesis.gateOk, false)
  assert.equal(result.synthesis.rejectedTo, 'RESEARCH.rejected.md')
})
