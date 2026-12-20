// Seeded properties P-2, P-3, P-7, P-8, P-9 of research-track over the decisions block of spec-research.js (readyResearch,
// readSpend, mayLaunch, taskOutcome), loaded through load_research_decisions.mjs. Deterministic: mulberry32 seed 42, 200 cases
// plus each row's enumerated edges, no Math.random. Run: node tests/js/spec_research_props.test.mjs
import assert from 'node:assert/strict'
import { loadResearchDecisions } from './load_research_decisions.mjs'
import { mulberry32, SEED, int, pick, ids, shuffle, subset, randomDag, shuffledDag, outcomes, slotCount } from './research_gen.mjs'

export const PROPERTIES = {
  'P-2': 'tc14_p2 first launches are the first min(k, |ready|) of readyResearch',
  'P-3': 'tc16_p3 a failed task blocks its descendants and nothing else',
  'P-7': 'tc10_p7 rerun runs exactly the named tasks, otherwise all minus answered',
  'P-8': 'tc60_p8 mayLaunch launches iff usd < cap and the cap stop is monotone',
  'P-9': 'tc62_p9 every unknown spend answer is refused with reason spend unknown',
}

const CASES = 200
async function test(name, fn) {
  try { await fn(); console.log('ok  ', name) } catch (e) { console.log('FAIL', name); console.log(e); process.exitCode = 1 }
}
const num = id => Number(id.slice(1))

// Independent oracle: ready = unanswered tasks whose deps are all answered, ordered by longest remaining chain desc, then numeric id.
function oracleReady({ order, deps }, answered) {
  const A = new Set(answered)
  const dependents = {}
  for (const id of order) dependents[id] = []
  for (const id of order) for (const d of deps[id]) dependents[d].push(id)
  const memo = {}
  const chain = id => memo[id] ??= 1 + Math.max(0, ...dependents[id].filter(x => !A.has(x)).map(chain))
  return order.filter(id => !A.has(id) && deps[id].every(d => A.has(d)))
    .sort((a, b) => (chain(b) - chain(a)) || (num(a) - num(b)))
}
const ancestors = (deps, id, seen = new Set()) => {
  for (const d of deps[id]) if (!seen.has(d)) { seen.add(d); ancestors(deps, d, seen) }
  return seen
}

await test('tc14_p2 first launches are the first min(k, |ready|) of readyResearch', () => {
  const { readyResearch } = loadResearchDecisions()
  const rng = mulberry32(SEED)
  for (let i = 0; i < CASES; i++) {
    const g = i % 2 ? shuffledDag(rng) : randomDag(rng)
    const { answered } = outcomes(rng, g)
    const k = i < 8 ? i + 1 : slotCount(rng)
    const ready = readyResearch({ order: g.order, deps: g.deps, answered, exclude: [], failed: [] })
    const want = oracleReady(g, answered)
    assert.deepEqual(ready, want, `case ${i}: ready order ${JSON.stringify(g)} answered ${answered}`)
    const launched = ready.slice(0, Math.min(k, ready.length))
    assert.equal(launched.length, Math.min(k, want.length))
    assert.deepEqual(launched, want.slice(0, k))
  }
})

await test('tc16_p3 a failed task blocks its descendants and nothing else', () => {
  const { readyResearch } = loadResearchDecisions()
  const rng = mulberry32(SEED)
  for (let i = 0; i < CASES; i++) {
    const g = i % 3 === 0 ? shuffledDag(rng) : randomDag(rng)
    const { answered } = outcomes(rng, g)
    const A = new Set(answered)
    const F = new Set(subset(rng, g.order.filter(id => !A.has(id)), 0.3))
    const slots = i < 4 ? i + 1 : int(rng, 1, 4)
    const done = new Set(answered), failed = new Set(), started = new Set(), running = []
    for (let guard = 0; guard < 1000; guard++) {
      const ready = readyResearch({ order: g.order, deps: g.deps, answered: [...done], exclude: [...running, ...failed, ...started], failed: [...failed] })
      for (const t of ready) {
        for (const f of failed) assert.ok(!ancestors(g.deps, t).has(f), `case ${i}: ${t} ready under failed ${f}`)
      }
      while (running.length < slots && ready.length) { const t = ready.shift(); running.push(t); started.add(t) }
      if (!running.length) break
      const [t] = running.splice(int(rng, 0, running.length - 1), 1)
      if (F.has(t)) failed.add(t); else done.add(t)
    }
    const expected = g.order.filter(id => !A.has(id) && ![...ancestors(g.deps, id)].some(a => F.has(a)))
    assert.deepEqual([...started].sort(), [...expected].sort(), `case ${i}: started set`)
    for (const t of started) assert.ok(![...ancestors(g.deps, t)].some(a => F.has(a)))
  }
})

await test('tc10_p7 rerun runs exactly the named tasks, otherwise all minus answered', () => {
  const { readyResearch } = loadResearchDecisions()
  const rng = mulberry32(SEED)
  for (let i = 0; i < CASES; i++) {
    const g = randomDag(rng)
    const { answered } = outcomes(rng, g)
    const A = new Set(answered)
    const known = new Set(g.order)
    const extra = i % 4 === 0 ? ['R0', `R${g.order.length + 1}`, 'r1', 'R01', 'Task 1', '1'] : []
    const X = i % 5 === 0 ? [] : [...subset(rng, g.order, 0.4), ...subset(rng, extra, 0.5)]
    const Xk = X.filter(x => known.has(x))
    // Fold: every started task answers at once (the spec's "minus failed or unanswered dependency" is the only filter).
    const rerun = Xk.length > 0
    const runSet = new Set(rerun ? Xk : g.order.filter(id => !A.has(id)))
    const done = new Set(rerun ? answered.filter(a => !runSet.has(a)) : answered)
    const exclude = rerun ? g.order.filter(id => !runSet.has(id)) : []
    const madeReady = new Set()
    for (let guard = 0; guard < 100; guard++) {
      const ready = readyResearch({ order: g.order, deps: g.deps, answered: [...done], exclude: [...exclude, ...madeReady], failed: [] })
      if (!ready.length) break
      for (const t of ready) { assert.ok(known.has(t), `unknown id ${t} ready`); madeReady.add(t); done.add(t) }
    }
    const want = new Set()
    for (const id of g.order) {
      if (!runSet.has(id)) continue
      const base = rerun ? answered.filter(a => !runSet.has(a)) : answered
      if (g.deps[id].every(d => base.includes(d) || want.has(d))) want.add(id)
    }
    assert.deepEqual([...madeReady].sort(), [...want].sort(), `case ${i}: rerun ${JSON.stringify(X)} answered ${answered}`)
    if (!rerun) for (const t of madeReady) assert.ok(!A.has(t))
  }
})

await test('tc60_p8 mayLaunch launches iff usd < cap and the cap stop is monotone', () => {
  const { mayLaunch } = loadResearchDecisions()
  const rng = mulberry32(SEED)
  const caps = [0.5, 1, 2.5, 5, 10, 25, 50]
  const mark = c => [0, c - 0.01, c, c + 0.01, c * 2, 1e9]
  for (const c of caps) for (const usd of mark(c)) {
    assert.equal(mayLaunch({ spend: { ok: true, usd }, capUsd: c }).launch, usd < c, `usd ${usd} cap ${c}`)
  }
  for (let i = 0; i < CASES; i++) {
    const c = pick(rng, caps)
    const n = int(rng, 1, 12)
    const seq = Array.from({ length: n }, () => pick(rng, mark(c)))
    let stopped = false
    for (const usd of seq) {
      const d = mayLaunch({ spend: { ok: true, usd }, capUsd: c })
      assert.equal(typeof d.launch, 'boolean')
      assert.equal(d.launch, usd < c)
      const launched = !stopped && d.launch
      if (!d.launch) stopped = true
      if (stopped && usd >= c) assert.equal(launched, false)
    }
    // Folded run: after the first check at or over the cap no later task is launched.
    let stoppedAt = -1
    seq.forEach((usd, j) => {
      const launched = stoppedAt < 0 && mayLaunch({ spend: { ok: true, usd }, capUsd: c }).launch
      if (stoppedAt < 0 && usd >= c) stoppedAt = j
      if (stoppedAt >= 0 && j > stoppedAt) assert.equal(launched, false)
    })
  }
})

await test('tc62_p9 every unknown spend answer is refused with reason spend unknown', () => {
  const { readSpend, mayLaunch } = loadResearchDecisions()
  const rng = mulberry32(SEED)
  const jsons = [null, {}, { priced_usd: null }, { priced_usd: null, transcripts: 2 }, { priced_usd: '1.2' }, { priced_usd: '$1.20' },
    { priced_usd: NaN }, { priced_usd: -1 }, { priced_usd: Infinity }, { priced_usd: -Infinity }, { priced_usd: true }, { usd: 1.2 }]
  const answers = []
  for (const exitCode of [1, 2, -1]) for (const json of [...jsons, { priced_usd: 0.5 }]) answers.push({ exitCode, json })
  for (const json of jsons) answers.push({ exitCode: 0, json })
  answers.push({ exitCode: -1, json: undefined, error: 'boom' }, { exitCode: undefined, json: undefined }, { exitCode: 0 })
  const check = answer => {
    for (const capUsd of [0.5, 5, 50, 1e9]) {
      const d = mayLaunch({ spend: readSpend(answer), capUsd })
      assert.equal(d.launch, false, `launched on ${JSON.stringify(answer)}`)
      assert.match(d.reason, /spend unknown/)
    }
  }
  answers.forEach(check)
  for (let i = 0; i < CASES; i++) check(pick(rng, answers))
  // Control: the one accepted form still launches under the cap.
  assert.equal(mayLaunch({ spend: readSpend({ exitCode: 0, json: { priced_usd: 0.5 } }), capUsd: 5 }).launch, true)
})
