export const meta = {
  name: 'spec-research',
  description: 'Run a research spec: one researcher per research task in dependency order, a verifier re-checking every claim, the evidence gate, then synthesis into RESEARCH.md',
  whenToUse: 'Invoked by /spec:research',
  phases: [
    { title: 'Plan', detail: 'ck plan --research: tasks, dependencies, caps' },
    { title: 'Research', detail: 'researcher, verifier and evidence gate per task, as dependencies are answered' },
    { title: 'Synthesis', detail: 'RESEARCH.md from answered findings, checked by ck gate --research --synthesis' },
  ],
}

// --- decisions (pure; loaded by tests) ---
// Every rule that allows, refuses or holds a research task. No script globals, no agent/log/args,
// no clock and no I/O: tests/js/load_research_decisions.mjs cuts this block out and evaluates it on its own.

const decisionIds = v => [...(v || [])].map(x => String(x && typeof x === 'object' ? x.task : x))
const hasKey = (o, k) => !!o && Object.prototype.hasOwnProperty.call(o, k)

// Port of cli/worktree.py::_chain_lengths: for each open task, the number of open tasks on its longest
// chain of dependents, itself included. Tasks are visited in `order`, never in JS object-key order.
function chainLengths(order, deps, done) {
  deps = deps || {}
  const doneSet = new Set(decisionIds(done))
  const keys = []
  const seen = new Set()
  for (const n of [...decisionIds(order), ...Object.keys(deps)]) {
    if (hasKey(deps, n) && !seen.has(n)) { seen.add(n); keys.push(n) }
  }
  const dependents = new Map(keys.map(n => [n, []]))
  for (const n of keys) {
    for (const d of decisionIds(deps[n])) {
      if (dependents.has(d) && !doneSet.has(n)) dependents.get(d).push(n)
    }
  }
  const lengths = new Map()
  const length = (n, stack) => {
    if (!lengths.has(n)) {
      const below = dependents.get(n).filter(m => !stack.has(m)).map(m => length(m, new Set([...stack, m])))
      lengths.set(n, 1 + Math.max(0, ...below))
    }
    return lengths.get(n)
  }
  const out = {}
  for (const n of keys) if (!doneSet.has(n)) out[n] = length(n, new Set([n]))
  return out
}

// Which tasks may start, in ck plan's order: longest open chain first, then numeric id, stable over `order`.
// A dependency is met only if it is a key of `deps` AND Done.
function readyTasks({ order, deps, done, exclude, blocked } = {}) {
  deps = deps || {}
  const doneSet = new Set(decisionIds(done))
  const skip = new Set([...decisionIds(exclude), ...decisionIds(blocked)])
  const met = d => hasKey(deps, d) && doneSet.has(d)
  const seen = new Set()
  const ready = []
  for (const n of decisionIds(order)) {
    if (seen.has(n)) continue
    seen.add(n)
    if (!hasKey(deps, n) || doneSet.has(n) || skip.has(n)) continue
    if (decisionIds(deps[n]).every(met)) ready.push(n)
  }
  const chain = chainLengths(order, deps, [...doneSet])
  const num = n => { const m = /^R?([0-9]+)$/.exec(n); return m ? Number(m[1]) : 0 }
  const rank = new Map(ready.map((n, i) => [n, i]))
  return ready.slice().sort((a, b) =>
    ((chain[b] ?? 1) - (chain[a] ?? 1)) || (num(a) - num(b)) || (rank.get(a) - rank.get(b)))
}

// The tasks that may start: unanswered, dependencies answered, and no failed task anywhere in the dependency chain.
function readyResearch({ order, deps, answered, exclude, failed } = {}) {
  deps = deps || {}
  const failedSet = new Set(decisionIds(failed))
  const blocked = new Set(failedSet)
  // Fixed point: a task whose dependency is blocked is blocked.
  let changed = true
  while (changed) {
    changed = false
    for (const n of Object.keys(deps)) {
      if (blocked.has(n)) continue
      if (decisionIds(deps[n]).some(d => blocked.has(d))) { blocked.add(n); changed = true }
    }
  }
  return readyTasks({ order, deps, done: answered, exclude, blocked: [...blocked] })
}

// Cycles among the tasks (strongly connected sets, or self loops), and dependency ids that name no task.
function researchCycles(deps) {
  deps = deps || {}
  const keys = Object.keys(deps)
  const reach = new Map()
  for (const k of keys) {
    const seen = new Set()
    const stack = [...decisionIds(deps[k])]
    while (stack.length) {
      const x = stack.pop()
      if (seen.has(x)) continue
      seen.add(x)
      if (hasKey(deps, x)) stack.push(...decisionIds(deps[x]))
    }
    reach.set(k, seen)
  }
  const cycles = []
  const placed = new Set()
  for (const k of keys) {
    if (placed.has(k) || !reach.get(k).has(k)) continue
    const group = keys.filter(m => reach.get(k).has(m) && reach.get(m).has(k))
    for (const m of group) placed.add(m)
    cycles.push(group)
  }
  const unknown = {}
  for (const k of keys) {
    const missing = []
    for (const d of decisionIds(deps[k])) if (!hasKey(deps, d) && !missing.includes(d)) missing.push(d)
    if (missing.length) unknown[k] = missing
  }
  return { cycles, unknown }
}

// Spend is known only for exit 0 and a finite, non-negative number in json.priced_usd.
function readSpend({ exitCode, json } = {}) {
  if (exitCode !== 0) return { ok: false, error: `ck cost exited ${exitCode === undefined ? 'with no code' : exitCode}` }
  if (!json || typeof json !== 'object') return { ok: false, error: 'ck cost printed no JSON' }
  const v = json.priced_usd
  if (typeof v !== 'number' || !Number.isFinite(v) || v < 0) return { ok: false, error: 'priced_usd is missing or not a non-negative number' }
  return { ok: true, usd: v }
}

function mayLaunch({ spend, capUsd } = {}) {
  if (!spend || spend.ok !== true || typeof spend.usd !== 'number' || !Number.isFinite(spend.usd)) {
    return { launch: false, reason: `spend unknown: ${spend && spend.error ? spend.error : 'no reading'}` }
  }
  if (typeof capUsd !== 'number' || !Number.isFinite(capUsd)) return { launch: false, reason: 'spend unknown: no cap' }
  if (spend.usd < capUsd) return { launch: true, reason: 'under the spend cap' }
  return { launch: false, reason: 'spend cap reached' }
}

// Answered only when the evidence gate itself returned exit 0 with ok: true; the verifier alone never decides.
function taskOutcome({ researcher, verifier, gate } = {}) {
  const fail = reason => ({ status: 'failed', reason })
  if (!researcher || typeof researcher !== 'object' || researcher.error) return fail(`agent-error: researcher ${researcher && researcher.error ? researcher.error : 'returned nothing'}`)
  if (researcher.capReached) return fail('cap: researcher reached its cap')
  if (!verifier || typeof verifier !== 'object' || verifier.error) return fail(`agent-error: verifier ${verifier && verifier.error ? verifier.error : 'returned nothing'}`)
  const t = researcher.task
  if (!gate || typeof gate !== 'object' || gate.exitCode !== 0 || !gate.json || gate.json.ok !== true) {
    const checks = gate && gate.json && Array.isArray(gate.json.checks) ? gate.json.checks : []
    const names = checks.filter(c => c && c.ok === false).map(c => String(c.name))
    if (names.length) return fail(`gate: ${names.join(', ')} failed`)
    const why = gate && gate.json && gate.json.error ? gate.json.error : `exit ${gate && gate.exitCode !== undefined ? gate.exitCode : 'unknown'}`
    return fail(`gate: ${t || 'task'} evidence gate did not pass (${why})`)
  }
  if (Array.isArray(gate.json.tasks) && t !== undefined && !gate.json.tasks.map(String).includes(String(t))) return fail(`gate: result is for ${gate.json.tasks.join(', ')}, not ${t}`)
  return { status: 'answered', reason: 'gate passed' }
}

// Only answered tasks are synthesis sources; failed and unstarted ones are still unknown.
function synthesisInputs({ tasks, answered, failed, notStarted } = {}) {
  const unknown = []
  const unknownSet = new Set()
  const add = (list, fallback) => {
    for (const e of Array.isArray(list) ? list : []) {
      const task = String(e && typeof e === 'object' ? e.task : e)
      if (unknownSet.has(task)) continue
      unknownSet.add(task)
      const r = e && typeof e === 'object' && typeof e.reason === 'string' && e.reason ? e.reason : fallback
      unknown.push({ task, reason: r })
    }
  }
  add(failed, 'failed')
  add(notStarted, 'not started')
  const byId = new Map((Array.isArray(tasks) ? tasks : []).map(t => [String(t && typeof t === 'object' ? t.id : t), t]))
  const findings = []
  for (const id of decisionIds(answered)) {
    if (unknownSet.has(id) || findings.includes(id)) continue
    const t = byId.get(id)
    findings.push(t && typeof t === 'object' && t.path ? String(t.path) : id)
  }
  return { findings, unknown }
}

// The end report. claimCounts: { R1: { total, unverified } }.
function runSummary({ tasks, answered, failed, notStarted, claimCounts, stoppedAtCap, ledgerErrors } = {}) {
  const counts = claimCounts && typeof claimCounts === 'object' ? claimCounts : {}
  const ans = decisionIds(answered)
  const unverifiedHeavy = ans.filter(id => {
    const c = counts[id]
    return !!c && c.total > 0 && c.unverified * 2 >= c.total
  })
  return {
    answered: ans,
    failed: (failed || []).map(e => ({ task: String(e && typeof e === 'object' ? e.task : e), reason: e && e.reason ? e.reason : 'failed' })),
    notStarted: (notStarted || []).map(e => ({ task: String(e && typeof e === 'object' ? e.task : e), reason: e && e.reason ? e.reason : 'not started' })),
    unverifiedHeavy,
    stoppedAtCap: !!stoppedAtCap,
    ledgerErrors: [...(ledgerErrors || [])],
  }
}
// --- end decisions ---
