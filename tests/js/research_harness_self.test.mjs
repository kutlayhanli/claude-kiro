// Self-checks of the research harness (Task 2 of research-track). Must not load spec-research.js, so it passes before the
// workflow exists. Run: node tests/js/research_harness_self.test.mjs
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { researchStub, researchPlan, RESEARCH_LABELS, COST_FIXTURE, loadCostFixture } from './fake_research.mjs'
import { mulberry32, randomDag, cyclicGraph, graphWithUnknown, outcomes, slotCount, spendSequence, COST_FAILURES, unknownIds, CYCLE_KINDS } from './research_gen.mjs'
import { loadResearchDecisions } from './load_research_decisions.mjs'
import { VirtualClock } from './virtual_clock.mjs'

const here = path.dirname(fileURLToPath(import.meta.url))
async function test(name, fn) {
  try { await fn(); console.log('ok  ', name) } catch (e) { console.log('FAIL', name); console.log(e); process.exitCode = 1 }
}
const isAcyclic = ({ order, deps }) => {
  const state = {}
  const visit = id => {
    if (state[id] === 2) return true
    if (state[id] === 1) return false
    state[id] = 1
    const ok = (deps[id] || []).every(visit)
    state[id] = 2
    return ok
  }
  return order.every(visit)
}

await test('stub answers every label of the corpus with its shape and records opts', async () => {
  const s = researchStub({ plan: { deps: { R1: [], R2: ['R1'] }, answered: ['R1'] } })
  const o = { model: 'sonnet', effort: 'medium', agentType: 'spec:researcher' }
  for (const label of RESEARCH_LABELS) {
    const a = await s.agent('p ' + label, { label, ...o })
    if (label === 'plan research') {
      assert.equal(a.exitCode, 0); assert.equal(a.json.schema, 'ck-research-plan/1')
      assert.deepEqual(a.json.answered, ['R1']); assert.deepEqual(a.json.ready, ['R2']); assert.deepEqual(a.json.order, ['R1', 'R2'])
    } else if (label.startsWith('spend ')) {
      assert.equal(a.exitCode, 0); assert.equal(typeof a.json.priced_usd, 'number'); assert.ok(!('usd' in a.json))
    } else if (label.startsWith('research ')) {
      assert.equal(a.task, label.slice(9)); assert.ok(a.path && Array.isArray(a.claims) && a.capReached === false)
    } else if (label.startsWith('verify ')) {
      assert.equal(a.task, label.slice(7)); assert.ok(a.verdicts.every(v => v.claim && v.verdict && 'note' in v))
    } else if (label.startsWith('gate ')) {
      assert.equal(a.exitCode, 0); assert.equal(a.json.ok, true); assert.deepEqual(a.json.checks, [])
    } else if (label.startsWith('progress ')) {
      assert.equal(a.exitCode, 0)
    } else assert.ok(a && a.path, label)
  }
  assert.equal(s.calls.length, RESEARCH_LABELS.length)
  assert.deepEqual(s.labels, RESEARCH_LABELS)
  const c = s.calls.find(x => x.label === 'verify R3')
  assert.equal(c.model, 'sonnet'); assert.equal(c.effort, 'medium'); assert.equal(c.agentType, 'spec:researcher'); assert.equal(c.prompt, 'p verify R3')
  assert.equal(s.prompts['gate R1'], 'p gate R1'); assert.equal(s.opts['gate R1'].model, 'sonnet')
  await assert.rejects(s.agent('x', { label: 'nonsense' }), /unexpected research label/)
})

await test('default spend answer is the captured ck cost object; spend overrides change priced_usd only', async () => {
  const fx = loadCostFixture()
  assert.ok(fs.existsSync(COST_FIXTURE)); assert.equal(typeof fx.priced_usd, 'number'); assert.ok(!('usd' in fx))
  const plain = await researchStub().agent('', { label: 'spend R1' })
  assert.deepEqual(plain, { exitCode: 0, json: fx })
  const s = researchStub({ spend: [1, 2.5] })
  assert.equal((await s.agent('', { label: 'spend R1' })).json.priced_usd, 1)
  const second = (await s.agent('', { label: 'spend R2' })).json
  assert.equal(second.priced_usd, 2.5); assert.deepEqual({ ...second, priced_usd: fx.priced_usd }, fx)
  assert.equal((await s.agent('', { label: 'spend R3' })).json.priced_usd, 2.5)
})

await test('overrides by exact label, glob, regexp and function', async () => {
  const s = researchStub({
    'verify R1': { task: 'R1', verdicts: [] },
    answers: { 'research R*': (prompt, o) => ({ task: o.label.slice(9), path: 'p', claims: [], capReached: true }), 'synthesis': { path: 's' } },
  })
  assert.deepEqual(await s.agent('', { label: 'verify R1' }), { task: 'R1', verdicts: [] })
  assert.equal((await s.agent('', { label: 'research R7' })).capReached, true)
  assert.equal((await s.agent('', { label: 'synthesis' })).path, 's')
  const pairs = researchStub({ answers: [[/^gate R\d+$/, { exitCode: 0, json: { ok: false, checks: ['x'] } }]] })
  assert.equal((await pairs.agent('', { label: 'gate R4' })).json.ok, false)
  const thrown = researchStub({ 'gate R1': () => { throw new Error('boom') } })
  await assert.rejects(thrown.agent('', { label: 'gate R1' }), /boom/)
  assert.equal(thrown.calls[0].end, 0)
})

await test('delays run on the virtual clock and set the completion order', async () => {
  const clock = new VirtualClock()
  const s = researchStub({ clock, delays: { 'research R1': 50, 'research R2': 10, 'research R*': 5 } })
  const order = []
  const run = label => s.agent('', { label }).then(() => order.push(label))
  await clock.drive(Promise.all([run('research R1'), run('research R2'), run('research R3')]))
  assert.deepEqual(order, ['research R3', 'research R2', 'research R1'])
  const by = Object.fromEntries(s.calls.map(c => [c.label, c]))
  assert.deepEqual([by['research R1'].start, by['research R1'].end], [0, 50])
  assert.deepEqual([by['research R2'].start, by['research R2'].end], [0, 10])
  assert.deepEqual([by['research R3'].start, by['research R3'].end], [0, 5])
})

await test('researchPlan: ready, remaining and chain follow the answered set', () => {
  const p = researchPlan({ deps: { R1: [], R2: ['R1'], R3: ['R2'], R4: [] }, answered: ['R1'] })
  assert.deepEqual(p.remaining, ['R2', 'R3', 'R4']); assert.deepEqual(p.ready, ['R2', 'R4'])
  assert.deepEqual(p.chain, { R2: 2, R3: 1, R4: 1 }); assert.equal(p.schema, 'ck-research-plan/1')
})

await test('generators are deterministic for seed 42 and differ across seeds', () => {
  const run = seed => { const r = mulberry32(seed); return [randomDag(r), cyclicGraph(r), graphWithUnknown(r), slotCount(r), spendSequence(r, 25)] }
  assert.deepEqual(run(42), run(42))
  assert.notDeepEqual(run(42), run(7))
  assert.equal(mulberry32(42)(), mulberry32(42)())
  const v = mulberry32(42)(); assert.ok(v >= 0 && v < 1)
})

await test('generators: acyclic DAGs of 1-15 tasks, injected cycles, unknown ids, subsets, slots', () => {
  const r = mulberry32(42)
  const sizes = new Set()
  for (let i = 0; i < 200; i++) {
    const g = randomDag(r)
    assert.ok(g.order.length >= 1 && g.order.length <= 15); sizes.add(g.order.length)
    assert.ok(g.order.every((id, k) => id === `R${k + 1}`)); assert.ok(isAcyclic(g))
    for (const d of Object.values(g.deps).flat()) assert.ok(g.order.includes(d))
    const o = outcomes(r, g)
    assert.ok(o.answered.every(a => g.deps[a].every(d => o.answered.includes(d))))
    assert.ok(o.failed.every(f => !o.answered.includes(f)))
    const s = slotCount(r); assert.ok(s >= 1 && s <= 8)
  }
  assert.ok(sizes.has(1) && sizes.has(15))
  const kinds = new Set()
  for (let i = 0; i < 150; i++) {
    const c = cyclicGraph(r); kinds.add(c.kind)
    assert.equal(isAcyclic(c), false)
    if (c.kind === 'self') assert.equal(c.members.length, 1)
    if (c.kind === 'two') assert.equal(c.members.length, 2)
    if (c.kind === 'long') assert.ok(c.members.length >= 3)
  }
  assert.deepEqual([...kinds].sort(), [...CYCLE_KINDS].sort())
  const seen = new Set()
  for (let i = 0; i < 200; i++) { const g = graphWithUnknown(r); assert.ok(g.deps[g.at].includes(g.unknown)); assert.ok(!g.order.includes(g.unknown)); seen.add(g.unknown.replace(/\d+$/, '#')) }
  assert.deepEqual(unknownIds(5), ['R0', 'R6', 'r1', 'R01', 'Task 1', '1'])
  assert.ok(COST_FAILURES.length >= 8 && COST_FAILURES.every(([n, a]) => n && 'exitCode' in a))
})

await test('no Math.random and no npm dependency in the harness', () => {
  for (const f of ['fake_research.mjs', 'research_gen.mjs', 'load_research_decisions.mjs']) {
    const src = fs.readFileSync(path.join(here, f), 'utf8')
    assert.ok(!/Math\.random/.test(src.replace(/\/\/.*$/gm, '')), f)
    const imports = [...src.matchAll(/from\s+'([^']+)'/g)].map(m => m[1])
    assert.ok(imports.every(i => i.startsWith('node:') || i.startsWith('./')), f + ' imports ' + imports)
  }
})

await test('loader throws a clear marker/function error while spec-research.js is absent or incomplete', () => {
  assert.throws(() => loadResearchDecisions(path.join(here, 'no-such-workflow.js')), /decision marker missing/)
  const tmp = path.join(fs.mkdtempSync(path.join(process.env.TMPDIR || '/tmp', 'rh-')), 'w.js')
  fs.writeFileSync(tmp, 'const a = 1\n')
  assert.throws(() => loadResearchDecisions(tmp), /decision marker missing/)
  fs.writeFileSync(tmp, '// --- decisions (pure; loaded by tests) ---\nfunction readyTasks() {}\n// --- end decisions ---\n')
  assert.throws(() => loadResearchDecisions(tmp), /decision function missing in the decisions block: chainLengths/)
})
