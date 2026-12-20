// The stub agent for plugin/workflows/spec-research.js: answers by label (design.md "Agent labels"), records every call, and
// optionally delays answers on a VirtualClock so tests control completion order.
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
export const COST_FIXTURE = path.join(here, '../fixtures/cost/ck-cost-run.json')
export const loadCostFixture = () => JSON.parse(fs.readFileSync(COST_FIXTURE, 'utf8'))

export const PROGRESS_EVENTS = ['task-start', 'task-end', 'phase-start', 'step-end']
export const taskNums = Array.from({ length: 15 }, (_, i) => i + 1)
// The full label corpus the stub answers (TC-93 feeds it to the analytics label grammar).
export const RESEARCH_LABELS = [
  'plan research',
  ...taskNums.flatMap(n => [`spend R${n}`, `research R${n}`, `verify R${n}`, `gate R${n}`]),
  'synthesis', 'gate synthesis',
  ...PROGRESS_EVENTS.map(e => `progress ${e}`),
]

const num = id => Number(String(id).replace(/\D/g, '')) || 0

// A ck-research-plan/1 object from a graph spec: {order, deps, answered, titles, informs, caps, ...}. `ready` and `chain`
// follow ck plan --research: remaining tasks whose dependencies are all answered, and the longest chain downstream.
export function researchPlan({ spec = 'demo', order, deps = {}, answered = [], titles, informs, caps, capsDefaulted = [], spendCapUsd = 25, runCallCap = 160, cycles = [], unknownDeps = {}, problems = [] } = {}) {
  order = order || Object.keys(deps).sort((a, b) => num(a) - num(b))
  const done = new Set(answered)
  const remaining = order.filter(id => !done.has(id))
  const ready = remaining.filter(id => (deps[id] || []).every(d => done.has(d)))
  const len = (id, seen = new Set()) => seen.has(id) ? 0 : 1 + Math.max(0, ...remaining.filter(o => (deps[o] || []).includes(id)).map(o => len(o, new Set([...seen, id]))))
  const chain = Object.fromEntries(remaining.map(id => [id, len(id)]))
  return {
    schema: 'ck-research-plan/1', spec, order,
    titles: titles || Object.fromEntries(order.map(id => [id, `Question ${id}`])),
    deps: Object.fromEntries(order.map(id => [id, [...(deps[id] || [])]])),
    informs: informs || Object.fromEntries(order.map(id => [id, [`D${num(id)}`]])),
    caps: caps || Object.fromEntries(order.map(id => [id, 80])),
    capsDefaulted, spendCapUsd, runCallCap,
    answered: order.filter(id => done.has(id)), remaining, ready, chain, cycles, unknownDeps, problems,
  }
}

const globToRe = g => new RegExp('^' + g.split('*').map(s => s.replace(/[.+?^${}()|[\]\\]/g, '\\$&')).join('.*') + '$')

// researchStub(options) -> {agent, calls, prompts, opts, labels}
//   plan:      graph spec for `plan research` ({deps, answered, ...}, see researchPlan), or a ready-made plan object
//   spend:     priced_usd answered by `spend R<n>`: a number, an array (one per call, the last repeats), or a function(n) -> number
//   answers:   object label-or-glob -> answer, or an array of [label|glob|RegExp, answer] pairs; answer may be a function(prompt, opts, record) (may throw / return a promise)
//   delays:    label or pattern -> virtual ms to sleep before answering (needs `clock`)
//   clock:     a VirtualClock (sleep/now); without it delays are ignored and times are 0
//   Any other key is treated as an exact-label answer, like the stubs of the other workflows.
export function researchStub(options = {}) {
  const { plan, spend, answers = {}, delays = {}, clock, ...labelAnswers } = options
  const table = [...Object.entries(labelAnswers), ...(Array.isArray(answers) ? answers : Object.entries(answers))]
  const lookup = (entries, label) => {
    for (const [k, v] of entries) {
      if (k instanceof RegExp ? k.test(label) : (k === label || (k.includes('*') && globToRe(k).test(label)))) return { v }
    }
    return undefined
  }
  const delayTable = Object.entries(delays)
  const calls = [], labels = [], prompts = {}, opts = {}
  let spendCalls = 0
  const now = () => (clock ? clock.now() : 0)
  const spendUsd = n => {
    const i = spendCalls++
    if (typeof spend === 'function') return spend(n, i)
    if (Array.isArray(spend)) return spend[Math.min(i, spend.length - 1)]
    return spend
  }
  const ok = json => ({ exitCode: 0, json })
  const defaultAnswer = (label, prompt) => {
    if (label === 'plan research') return ok(plan && plan.schema ? plan : researchPlan(plan || { order: ['R1'], deps: { R1: [] } }))
    let m
    if ((m = /^spend (R\d+)$/.exec(label))) {
      const json = loadCostFixture()
      const usd = spendUsd(m[1])
      if (usd !== undefined) json.priced_usd = usd
      return ok(json)
    }
    if ((m = /^research (R\d+)$/.exec(label))) return { task: m[1], path: `specs/demo/research/${m[1]}.md`, claims: [{ id: 'C1' }, { id: 'C2' }], capReached: false }
    if ((m = /^verify (R\d+)$/.exec(label))) return { task: m[1], verdicts: [{ claim: 'C1', verdict: 'supported', note: 'checked' }, { claim: 'C2', verdict: 'supported', note: 'checked' }] }
    if (/^gate (R\d+|synthesis)$/.test(label)) return ok({ ok: true, checks: [] })
    if (label === 'synthesis') return { path: 'specs/demo/research/synthesis.md', summary: 'synthesised' }
    if (/^progress /.test(label)) return ok({ ok: true })
    throw new Error('unexpected research label: ' + label)
  }
  const agent = async (prompt, o = {}) => {
    const label = o.label
    const rec = { label, prompt, opts: o, model: o.model, effort: o.effort, agentType: o.agentType, start: now(), end: undefined }
    calls.push(rec); labels.push(label); prompts[label] = prompt; opts[label] = o
    const d = lookup(delayTable, label)
    if (d && clock) await clock.sleep(d.v)
    try {
      const hit = lookup(table, label)
      if (hit) return typeof hit.v === 'function' ? await hit.v(prompt, o, rec) : hit.v
      return defaultAnswer(label, prompt)
    } finally { rec.end = now() }
  }
  return { agent, calls, prompts, opts, labels }
}
