// Seeded generators for the research workflow's property and scenario tests. Deterministic: mulberry32 seeded 42 by default,
// never Math.random. Task ids are R1..R15.
export const SEED = 42

export function mulberry32(seed = SEED) {
  let a = seed >>> 0
  return function () {
    a = (a + 0x6D2B79F5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

export const int = (rng, lo, hi) => lo + Math.floor(rng() * (hi - lo + 1))
export const pick = (rng, xs) => xs[Math.floor(rng() * xs.length)]
export const ids = n => Array.from({ length: n }, (_, i) => `R${i + 1}`)
export function shuffle(rng, xs) {
  const a = [...xs]
  for (let i = a.length - 1; i > 0; i--) { const j = int(rng, 0, i); [a[i], a[j]] = [a[j], a[i]] }
  return a
}
export function subset(rng, xs, p = 0.5) { return xs.filter(() => rng() < p) }

// A random acyclic graph of 1-15 tasks: `order` is the file order, `deps` maps each id to earlier-numbered ids only.
export function randomDag(rng, { min = 1, max = 15 } = {}) {
  const n = int(rng, min, max)
  const order = ids(n)
  const deps = {}
  order.forEach((id, i) => { deps[id] = order.slice(0, i).filter(() => rng() < 0.3) })
  return { order, deps }
}

// Same graph with the file order shuffled: still acyclic, but the file order no longer follows the numbers.
export function shuffledDag(rng, opts) {
  const g = randomDag(rng, opts)
  return { order: shuffle(rng, g.order), deps: g.deps }
}

export const CYCLE_KINDS = ['self', 'two', 'long']
// Inject a cycle into a graph (growing it to the size the kind needs). Returns {order, deps, kind, members}.
export function cyclicGraph(rng, kind = pick(rng, CYCLE_KINDS), { max = 15 } = {}) {
  const need = kind === 'self' ? 1 : kind === 'two' ? 2 : 3
  const g = randomDag(rng, { min: need, max: Math.max(need, max) })
  const n = g.order.length
  let members
  if (kind === 'self') { const m = pick(rng, g.order); members = [m]; g.deps[m] = [...g.deps[m], m] }
  else if (kind === 'two') {
    const [a, b] = shuffle(rng, g.order).slice(0, 2)
    members = [a, b]; g.deps[a] = [...g.deps[a], b]; g.deps[b] = [...g.deps[b], a]
  } else {
    const len = int(rng, 3, Math.max(3, n))
    members = shuffle(rng, g.order).slice(0, len)
    members.forEach((m, i) => { const next = members[(i + 1) % len]; g.deps[m] = [...g.deps[m], next] })
  }
  return { ...g, kind, members }
}

// Ids a dependency list can name that are not tasks of an n-task graph.
export const unknownIds = n => ['R0', `R${n + 1}`, 'r1', 'R01', 'Task 1', '1']
export function graphWithUnknown(rng, opts) {
  const g = randomDag(rng, opts)
  const bad = pick(rng, unknownIds(g.order.length))
  const at = pick(rng, g.order)
  g.deps[at] = [...g.deps[at], bad]
  return { ...g, unknown: bad, at }
}

// An answered subset closed under dependencies (an answered task has its dependencies answered) and a failed subset
// disjoint from it.
export function outcomes(rng, { order, deps }) {
  const answered = new Set()
  for (const id of order) if (rng() < 0.4 && (deps[id] || []).every(d => answered.has(d) || !(d in deps))) answered.add(id)
  const failed = order.filter(id => !answered.has(id) && rng() < 0.3)
  return { answered: order.filter(id => answered.has(id)), failed }
}

export const slotCount = rng => int(rng, 1, 8)

// Spend readings around a cap: below, just below, at, just above, above.
export function spendSequence(rng, capUsd, n = int(rng, 1, 12)) {
  const marks = [0, capUsd * 0.5, capUsd - 0.01, capUsd, capUsd + 0.01, capUsd * 2]
  return Array.from({ length: n }, () => pick(rng, marks))
}

// The ways the cost call can fail or answer something unusable: [name, {exitCode, json}].
export const COST_FAILURES = [
  ['nonzero exit', { exitCode: 1, json: { priced_usd: 1 } }],
  ['null json', { exitCode: 0, json: null }],
  ['empty json', { exitCode: 0, json: {} }],
  ['priced_usd null', { exitCode: 0, json: { priced_usd: null } }],
  ['priced_usd string', { exitCode: 0, json: { priced_usd: '1.5' } }],
  ['priced_usd NaN', { exitCode: 0, json: { priced_usd: NaN } }],
  ['priced_usd Infinity', { exitCode: 0, json: { priced_usd: Infinity } }],
  ['priced_usd negative', { exitCode: 0, json: { priced_usd: -0.5 } }],
  ['only usd', { exitCode: 0, json: { usd: 1.5 } }],
  ['error object', { exitCode: 2, json: { error: 'no transcripts' } }],
]
export const costFailure = rng => pick(rng, COST_FAILURES)
