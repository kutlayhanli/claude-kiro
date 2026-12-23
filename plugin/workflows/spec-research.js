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

// ---------------------------------------------------------------------------
// Workflow body: args, thin ck steps, the research wake loop, synthesis
// ---------------------------------------------------------------------------

// args: see specs/research-track/design.md "Workflow plugin/workflows/spec-research.js".
const A = args || {}
const ROOT = A.projectRoot
const DIR = A.specDir
if (!A.feature || !ROOT || !DIR || !A.progressRun) {
  throw new Error('spec-research needs args.feature, args.projectRoot, args.specDir and args.progressRun')
}
const RUN = A.progressRun
const RUNNER_AGENT = typeof A.runnerAgent === 'string' && A.runnerAgent ? A.runnerAgent : null
const RESEARCHER_AGENT = typeof A.researcherAgent === 'string' && A.researcherAgent ? A.researcherAgent : 'spec:researcher'
const VERIFIER_AGENT = typeof A.verifierAgent === 'string' && A.verifierAgent ? A.verifierAgent : 'spec:verifier'
const ROLES = A.agents && typeof A.agents === 'object' ? A.agents : {}
const SLOTS = Number.isInteger(A.agentSlots) && A.agentSlots > 0 ? A.agentSlots : null
const TICKETS = A.tickets && typeof A.tickets === 'object' ? A.tickets : {}
const RERUN = [...new Set((Array.isArray(A.rerun) ? A.rerun : []).map(String))]

log(A.etaLine || 'ETA unavailable')

const CK_CALL = {
  type: 'object',
  properties: {
    exitCode: { type: 'integer', description: 'the exit code of the ck command' },
    json: { type: ['object', 'null'], description: 'the JSON the command printed, copied exactly; null if it printed none' },
    error: { type: 'string', description: 'only if the command could not run or printed no JSON: what happened' },
  },
  required: ['exitCode', 'json'],
}
const RESEARCH_RESULT = {
  type: 'object',
  properties: {
    task: { type: 'string' },
    path: { type: ['string', 'null'], description: 'the finding file you wrote' },
    claims: { type: 'array', items: { type: 'object', properties: { id: { type: 'string' } }, required: ['id'] } },
    capReached: { type: 'boolean', description: 'true when the hook denied a search or fetch because the call cap was used up' },
    ledgerErrors: { type: 'array', items: { type: 'string' }, description: 'hook ledger write failures you were told about, as printed' },
  },
  required: ['task', 'claims', 'capReached'],
}
const VERIFY_RESULT = {
  type: 'object',
  properties: {
    task: { type: 'string' },
    verdicts: {
      type: 'array',
      items: {
        type: 'object',
        properties: { claim: { type: 'string' }, verdict: { type: 'string', enum: ['supported', 'refuted', 'unreachable'] }, note: { type: 'string' } },
        required: ['claim', 'verdict'],
      },
    },
    ledgerErrors: { type: 'array', items: { type: 'string' }, description: 'hook ledger write failures you were told about, as printed' },
  },
  required: ['task', 'verdicts'],
}
const SYNTH_RESULT = {
  type: 'object',
  properties: { path: { type: 'string' }, summary: { type: 'string', description: '2-4 sentences: what RESEARCH.md says and what is still unknown' } },
  required: ['path', 'summary'],
}

const errText = e => String(e && e.message !== undefined ? e.message : e)
const shellWord = s => (/^[\w@%+=:,./-]+$/.test(s) ? s : `'${String(s).replace(/'/g, `'\\''`)}'`)

// One thin `ck` step through the runner agent: a mechanical call, no judgement. Returns {code, json, error}; never throws.
async function thinCk(label, phaseTitle, argv, what) {
  const cmd = `ck ${argv.map(shellWord).join(' ')}`
  const prompt = `${what}. Do exactly this, nothing else. Edit no file.
Run this command on its own line, with no other command:
${cmd}
A non-zero exit is an answer, not a failure: still return its exit code and JSON.
Return exitCode (the command's exit code) and json (its JSON output, copied exactly as printed; json must be an object, or null if it printed none). Put a message in error only if the command could not run or printed no JSON; no notes or remarks anywhere.`
  const opts = { label, phase: phaseTitle, schema: CK_CALL, effort: 'low', ...(RUNNER_AGENT ? { agentType: RUNNER_AGENT } : {}) }
  let a = null
  try {
    a = await agent(prompt, opts)
  } catch (e) {
    return { code: -1, json: null, error: errText(e) }
  }
  if (!a || typeof a !== 'object' || !Number.isInteger(a.exitCode)) return { code: -1, json: null, error: 'answer does not match CK_CALL' }
  return { code: a.exitCode, json: a.json && typeof a.json === 'object' ? a.json : null, error: a.error || '' }
}

// Progress events never decide anything: a failed one is logged and the run goes on.
async function progress(kind, phaseTitle, extra) {
  const argv = ['-C', ROOT, 'progress', 'event', A.feature, kind, ...(extra || []), '--run', RUN, '--json']
  const r = await thinCk(`progress ${kind}`, phaseTitle, argv, `Record the ${kind} progress event of this research run`)
  if (r.json && typeof r.json.eta === 'string' && r.json.eta) log(r.json.eta)
  return r
}

const roleOpts = (role, extra) => {
  const r = ROLES[role] && typeof ROLES[role] === 'object' ? ROLES[role] : {}
  return { ...(r.model ? { model: r.model } : {}), ...(r.effort ? { effort: r.effort } : {}), ...extra }
}
const safeAgent = async (prompt, opts) => {
  try { return await agent(prompt, opts) } catch (e) { return { error: errText(e) } }
}

const findingPath = id => `${DIR}/research/${id}.md`
const ticketOf = (id, role) => (TICKETS[id] && typeof TICKETS[id][role] === 'string' ? TICKETS[id][role] : null)

// --- Plan ---
phase('Plan')
await progress('phase-start', 'Plan', ['--phase', 'Plan'])
const planCall = await thinCk('plan research', 'Plan', ['-C', ROOT, 'plan', '--research', A.feature], 'Print the research task plan')
const plan = planCall.json
const refusals = []
if (!plan || typeof plan !== 'object' || !plan.deps || typeof plan.deps !== 'object') {
  refusals.push(`ck plan --research gave no plan${planCall.error ? `: ${planCall.error}` : ` (exit ${planCall.code})`}`)
} else {
  const own = researchCycles(plan.deps)
  const cycles = [...(Array.isArray(plan.cycles) ? plan.cycles : []), ...own.cycles]
  const unknown = { ...own.unknown, ...(plan.unknownDeps && typeof plan.unknownDeps === 'object' ? plan.unknownDeps : {}) }
  const problems = Array.isArray(plan.problems) ? plan.problems : []
  if (cycles.length) refusals.push(`dependency cycle: ${cycles.map(c => [].concat(c).join(' -> ')).join('; ')}`)
  for (const [t, ds] of Object.entries(unknown)) if (ds && ds.length) refusals.push(`${t} depends on unknown ${[].concat(ds).join(', ')}`)
  for (const p of problems) refusals.push(`problem: ${typeof p === 'string' ? p : JSON.stringify(p)}`)
  if (!refusals.length && planCall.code !== 0) refusals.push(`ck plan --research exited ${planCall.code}`)
}
if (refusals.length) {
  log(`Refused: ${refusals.join('; ')}`)
  return {
    outcome: 'refused', reason: refusals.join('; '), ...runSummary({ answered: [], failed: [], notStarted: [], claimCounts: {}, stoppedAtCap: false, ledgerErrors: [] }),
    synthesis: { written: false, gateOk: false, failures: [], rejectedTo: null },
  }
}

const ORDER = (Array.isArray(plan.order) && plan.order.length ? plan.order : Object.keys(plan.deps)).map(String)
const DEPS = Object.fromEntries(Object.keys(plan.deps).map(k => [k, decisionIds(plan.deps[k])]))
const CAP_USD = plan.spendCapUsd
const TITLES = plan.titles && typeof plan.titles === 'object' ? plan.titles : {}
const INFORMS = plan.informs && typeof plan.informs === 'object' ? plan.informs : {}
const inScope = id => !RERUN.length || RERUN.includes(id)

const answered = new Set(decisionIds(plan.answered).filter(id => !RERUN.includes(id)))
const failed = new Map()        // id -> reason
const refused = new Map()       // id -> reason (spend cap reached, spend unknown)
const running = new Map()       // id -> promise that never rejects
const claimCounts = {}
const ledgerErrors = []
let capStopped = false

const noteLedger = (id, who, list) => {
  for (const m of Array.isArray(list) ? list : []) {
    const text = `${id}: ${String(m)}`
    if (!ledgerErrors.includes(text)) ledgerErrors.push(text)
  }
}

const researchPrompt = id => `You are the researcher for research task ${id} of the spec "${A.feature}".
First step: Read ${ticketOf(id, 'researcher') || `the ticket of ${id}`}. It holds your question, scope, call cap and rules, and it is the only brief you get.
Write only ${DIR}/research/${id}.md (that is research/${id}.md in the spec directory): the finding file in the ck-research format with its Finding, Claims, Sources and Verification sections. Edit no other file.
Every factual sentence cites claim ids; every claim cites sources you fetched, each with its URL and a verbatim quote. Mark a claim you could not check "unverified": never present it as established.
Leave a verifier reserve: stop searching and fetching while at least one call per source you intend to cite, and never less than a third of the cap, remains (the ticket gives the reserve number). The verifier needs those calls to re-fetch your sources.\nIf a call is still denied because the cap is used up, set capReached to true, mark what is left unverified and return the finding.
If a hook reports that a ledger write failed, copy its message into ledgerErrors.
Return task ("${id}"), path (the finding file), claims (the id of every claim in the file), capReached and ledgerErrors.`

const verifyPrompt = (id, claims) => `You are the verifier for research task ${id} of the spec "${A.feature}".
First step: Read ${ticketOf(id, 'verifier') || `the ticket of ${id}`}, then Read the finding file ${findingPath(id)}.
Check every claim listed here, none skipped: ${claims.length ? claims.join(', ') : '(the researcher listed none: report that in your verdicts)'}.
For each claim, re-fetch only the cited URL of its sources and compare the quote with the page. Never run a search, and never substitute another source for a cited one.
Verdicts: "supported" when the fetched page holds the quote and backs the claim; "refuted" when the page contradicts it or lacks the quote; "unreachable" when the re-fetch fails or the hook denies it. A re-fetch that fails always gets the verdict unreachable, never supported.
Write your verdicts into the Verification section of ${findingPath(id)} (one entry per claim: claim, source, url, verdict, note). Then set "unverified": true in the Claims block of that file on every claim you judged refuted or unreachable, and change nothing else: no other claim field, no source, no other file.
If a hook reports that a ledger write failed, copy its message into ledgerErrors.
Return task ("${id}"), verdicts (claim, verdict, note for every claim listed above) and ledgerErrors.`

async function runTask(id) {
  let outcome = { status: 'failed', reason: 'agent-error: task did not run' }
  try {
    const model = (ROLES.researcher || {}).model
    await progress('task-start', 'Research', ['--task', id, '--attempt', '1', ...(model ? ['--model', model] : [])])
    let r = await safeAgent(researchPrompt(id), { label: `research ${id}`, phase: 'Research', schema: RESEARCH_RESULT, agentType: RESEARCHER_AGENT, ...roleOpts('researcher', {}) })
    if (r && typeof r === 'object' && !r.error && String(r.task) !== id) r = { error: `answered for ${r.task}, not ${id}` }
    if (r && Array.isArray(r.ledgerErrors)) noteLedger(id, 'researcher', r.ledgerErrors)
    const researchOk = r && typeof r === 'object' && !r.error
    let v = null
    let gate = null
    if (researchOk) {
      const claims = (Array.isArray(r.claims) ? r.claims : []).map(c => String(c && typeof c === 'object' ? c.id : c))
      v = await safeAgent(verifyPrompt(id, claims), { label: `verify ${id}`, phase: 'Research', schema: VERIFY_RESULT, agentType: VERIFIER_AGENT, ...roleOpts('verifier', {}) })
      if (v && typeof v === 'object' && !v.error && String(v.task) !== id) v = { error: `answered for ${v.task}, not ${id}` }
      if (v && Array.isArray(v.ledgerErrors)) noteLedger(id, 'verifier', v.ledgerErrors)
      if (v && typeof v === 'object' && !v.error) {
        const g = await thinCk(`gate ${id}`, 'Research', ['-C', ROOT, 'gate', '--research', A.feature, id, '--json'], `Run the evidence gate of research task ${id}`)
        gate = { exitCode: g.code, json: g.json }
        const s = g.json && g.json.summary
        const own = claims.length
        const unv = (Array.isArray(r.claims) ? r.claims : []).filter(c => c && c.unverified === true).length
        claimCounts[id] = s && Number.isFinite(s.claims) && Number.isFinite(s.unverified) ? { total: s.claims, unverified: s.unverified } : { total: own, unverified: unv }
      }
    }
    outcome = taskOutcome({ researcher: r, verifier: v, gate })
  } catch (e) {
    outcome = { status: 'failed', reason: `agent-error: ${errText(e)}` }
  }
  if (outcome.status === 'answered') answered.add(id)
  else { answered.delete(id); failed.set(id, outcome.reason) }
  running.delete(id)
  await progress('task-end', 'Research', ['--task', id, '--outcome', outcome.status === 'answered' ? 'answered' : 'failed', ...(outcome.status === 'answered' ? [] : ['--reason', outcome.reason])])
  return outcome
}

const pickReady = () => readyResearch({
  order: ORDER, deps: DEPS, answered: [...answered],
  exclude: [...running.keys(), ...refused.keys(), ...ORDER.filter(id => !inScope(id))],
  failed: [...failed.keys()],
})

async function fill() {
  while (!capStopped && (SLOTS === null || running.size < SLOTS)) {
    const ready = pickReady()
    if (!ready.length) return
    const id = ready[0]
    const c = await thinCk(`spend ${id}`, 'Research', ['-C', ROOT, 'cost', '--run', RUN, '--json'], `Read the spend of this research run before starting ${id}`)
    const spend = readSpend({ exitCode: c.code, json: c.json })
    const may = mayLaunch({ spend, capUsd: CAP_USD })
    if (!may.launch) {
      refused.set(id, may.reason)
      if (spend.ok) capStopped = true
      continue
    }
    running.set(id, runTask(id))
  }
}

phase('Research')
await progress('phase-start', 'Research', ['--phase', 'Research'])
for (;;) {
  await fill()
  if (!running.size) break
  await Promise.race([...running.values()])
}

// Whatever never started: say why, in plan order, following dependencies until nothing changes.
const notStartedMap = new Map(refused)
for (const id of ORDER) if (!answered.has(id) && !failed.has(id) && !notStartedMap.has(id) && !inScope(id)) notStartedMap.set(id, 'not named in this re-run')
for (const id of RERUN) if (!ORDER.includes(id) && !notStartedMap.has(id)) notStartedMap.set(id, 'not in research-tasks.md')
for (let changed = true; changed;) {
  changed = false
  for (const id of ORDER) {
    if (answered.has(id) || failed.has(id) || notStartedMap.has(id)) continue
    let reason = null
    for (const d of DEPS[id] || []) {
      if (answered.has(d)) continue
      if (failed.has(d)) { reason = `depends on failed ${d}`; break }
      const r = notStartedMap.get(d)
      if (r !== undefined) { reason = /^depends on failed /.test(r) ? r : `depends on unstarted ${d}`; break }
    }
    if (reason === null && DEPS[id] && DEPS[id].every(d => answered.has(d))) reason = capStopped ? 'spend cap reached' : 'not started'
    if (reason !== null) { notStartedMap.set(id, reason); changed = true }
  }
}
const notStarted = [...notStartedMap.entries()].map(([task, reason]) => ({ task, reason }))
const failedList = ORDER.filter(id => failed.has(id)).map(id => ({ task: id, reason: failed.get(id) }))
const answeredList = ORDER.filter(id => answered.has(id))

await Promise.all(ORDER.filter(id => notStartedMap.has(id) && inScope(id)).map(id => progress('task-end', 'Research', ['--task', id, '--outcome', 'skipped', '--reason', notStartedMap.get(id)])))

// --- Synthesis ---
phase('Synthesis')
await progress('phase-start', 'Synthesis', ['--phase', 'Synthesis'])
const inputs = synthesisInputs({ tasks: ORDER.map(id => ({ id, path: findingPath(id) })), answered: answeredList, failed: failedList, notStarted })
const describe = id => `${id}${TITLES[id] ? ` "${TITLES[id]}"` : ''}${INFORMS[id] && INFORMS[id].length ? ` (informs ${[].concat(INFORMS[id]).join(', ')})` : ''}`
const synthesisPrompt = `Write ${DIR}/RESEARCH.md for the spec "${A.feature}": the synthesis of the research that was answered. Edit no other file.
Read only these finding files, one per answered task, and nothing else of the research:
${inputs.findings.length ? answeredList.map(id => `- ${findingPath(id)}: ${describe(id)}`).join('\n') : '- (none: no task was answered. Read no finding file. Write a "| D<n> | - |" row in the Decision map for each plan decision named below after "informs", no claim and no bullet under Findings by theme, nothing under Sources, and every question below under Still unknown. This file replaces any earlier RESEARCH.md.)'}
Use exactly these four sections, with these headings and in this order:
## Decision map
A table with the header row "| Decision | Findings |", then one row per plan decision: "| D<n> | [R<n>.C<m>], [R<n>.C<m>] |" citing the claims that bear on it, or "| D<n> | - |" when no answered finding informs it. The decision ids are those named after "informs" in the task lists of this prompt. A citation of an unverified claim carries "(unverified)" directly next to it, for example [R1.C2] (unverified). No prose in this section.
## Findings by theme
Group the findings under ### theme headings. Under these headings write only one-line bullets, each starting with "- " and each citing the claims it rests on as [R<n>.C<m>] (for example [R1.C2]) on that same line. No prose paragraphs, no wrapped lines, no bullet without a citation. A citation of an unverified claim carries "(unverified)" directly next to it. Cite only claims of the answered tasks above.
## Sources
The sources behind the cited claims, with their URLs, taken from the finding files.
## Still unknown
Every question that has no answer, so the reader knows what to not rely on, and every claim marked unverified:
${inputs.unknown.length ? inputs.unknown.map(u => `- ${describe(u.task)}: ${u.reason}`).join('\n') : '- (no task is unknown)'}
Also list here each unverified claim of an answered task as R<n>.C<m>.
Rules: keep every "unverified" mark. Each unverified claim's citation carries "(unverified)" directly next to it, in the Decision map and in Findings by theme (for example [R1.C2] (unverified)). Never upgrade an unverified or still-unknown item to an established finding, and never cite a claim of a task that is not answered outside the Still unknown section.
Return path and a summary of 2-4 sentences.`
let synthesis
const synth = await safeAgent(synthesisPrompt, { label: 'synthesis', phase: 'Synthesis', schema: SYNTH_RESULT, ...roleOpts('orchestrator', {}) })
const written = !!synth && typeof synth === 'object' && !synth.error
const sg = await thinCk('gate synthesis', 'Synthesis', ['-C', ROOT, 'gate', '--research', A.feature, '--synthesis', '--reject', '--json'], 'Run the synthesis gate of this research run')
const gateOk = sg.code === 0 && !!sg.json && sg.json.ok === true
const failNames = sg.json && Array.isArray(sg.json.checks) ? sg.json.checks.filter(c => c && c.ok === false).map(c => String(c.name)) : []
const rejectedTo = sg.json && sg.json.summary && typeof sg.json.summary.rejectedTo === 'string' && sg.json.summary.rejectedTo ? sg.json.summary.rejectedTo : null
synthesis = {
  written, gateOk,
  failures: gateOk ? [] : failNames.length ? failNames : [`gate synthesis did not pass${sg.error ? `: ${sg.error}` : ''}`],
  rejectedTo: gateOk ? null : rejectedTo,
}
await progress('step-end', 'Synthesis', ['--phase', 'Synthesis'])

const summary = runSummary({ tasks: ORDER, answered: answeredList, failed: failedList, notStarted, claimCounts, stoppedAtCap: capStopped, ledgerErrors })
log(`answered ${summary.answered.length}, failed ${summary.failed.length}, not started ${summary.notStarted.length}`)
return { outcome: capStopped ? 'stopped-spend-cap' : 'completed', ...summary, synthesis }
