// The research workflow against the real ck (research-track Task 44): TC-11, TC-23 (E2E part), TC-24, TC-67, TC-68,
// TC-85, TC-90 and TC-103. Real `ck` CLI (execFile, argv logged), real hook processes, real files on a temp git project
// made by `tests/research_helpers.py project`; only the LLM agents are scripted. A scripted researcher/verifier Reads
// its ticket and fetches through the real hook (`research_helpers.py hook`), and writes findings and verdicts through
// `research_helpers.py finding`; the scripted synthesis agent writes RESEARCH.md with `research_helpers.py research-doc`.
// Spend comes from the real `ck cost` over transcripts written into a fake Claude home (CLAUDE_CONFIG_DIR) before each
// agent's first fetch. No network. Run: node tests/js/spec_research_real_ck.test.mjs
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { execFile } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { runWorkflow } from './load_workflow.mjs'
import { shellWords } from './fake_project.mjs'

const here = path.dirname(fileURLToPath(import.meta.url))
const REPO = path.join(here, '../..')
const SCRIPT = path.join(REPO, 'plugin/workflows/spec-research.js')
const HELPERS = path.join(REPO, 'tests/research_helpers.py')
const PYTHON = fs.existsSync(path.join(REPO, '.venv/bin/python')) ? path.join(REPO, '.venv/bin/python') : 'python3'
const CK = [PYTHON, '-m', 'claude_kiro.cli']
const BASE_ENV = { ...process.env, PYTHONPATH: [path.join(REPO, 'src'), process.env.PYTHONPATH].filter(Boolean).join(path.delimiter) }
const SESSION = 'session-0001' // the session id research_helpers.py puts in every hook payload
const WF = 'wf-research'
const SPEC = 'demo'

async function test(name, fn) {
  try { await fn(); console.log('ok  ', name) } catch (e) { console.log('FAIL', name); console.log(e); process.exitCode = 1 }
}

const exec = (bin, args, { cwd, env } = {}) => new Promise(resolve => {
  execFile(bin, args, { cwd, env: env || BASE_ENV, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 }, (err, stdout, stderr) => {
    resolve({ code: err ? (typeof err.code === 'number' ? err.code : -1) : 0, stdout: stdout || '', stderr: stderr || '' })
  })
})
const parse = t => { try { const v = JSON.parse(t); return v && typeof v === 'object' ? v : null } catch { return null } }
const git = (cwd, ...args) => exec('git', ['-C', cwd, ...args]).then(r => r.stdout)
// research_helpers.py script mode: one JSON object on stdout.
async function py(command, args) {
  const r = await exec(PYTHON, [HELPERS, command, '--json-args', JSON.stringify(args)])
  const out = parse(r.stdout)
  if (r.code !== 0 || !out) throw new Error(`research_helpers.py ${command} exited ${r.code}: ${r.stdout}${r.stderr}`)
  return out
}

// --- the project, the run and the scripted agents ---------------------------------------------------------------------
async function newProject(tasks, { spendCap = 5 } = {}) {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'spec-research-real-'))
  const p = await py('project', { tmp, spec: SPEC, tasks, spend_cap: spendCap, research_questions: tasks.map(t => `Q${t.id.slice(1)}`), plan_decisions: ['D1', 'D2', 'D3'] })
  return { ...p, tmp, tasks, spendCap, home: p.env.CLAUDE_CONFIG_DIR, ckEnv: { ...BASE_ENV, ...p.env } }
}
const runCk = (h, argv) => exec(CK[0], [...CK.slice(1), ...argv], { cwd: h.root, env: h.ckEnv })

// `ck progress begin demo --kind research --json`: the run key, the progress file, the tickets and the ledger.
async function beginRun(h) {
  const r = await runCk(h, ['progress', 'begin', SPEC, '--kind', 'research', '--json'])
  const data = parse(r.stdout)
  if (r.code !== 0 || !data) throw new Error(`ck progress begin exited ${r.code}: ${r.stdout}${r.stderr}`)
  const research = data.research || {}
  if (research.error || !research.ledger) throw new Error(`research run not active: ${JSON.stringify(research)}`)
  return { run: data.run || path.basename(research.ledger, '.jsonl'), file: data.file, tickets: research.tickets || {}, ledger: research.ledger }
}
const endRun = (h, outcome = 'completed') => runCk(h, ['progress', 'end', SPEC, '--outcome', outcome, '--json'])

const THIN = /^(plan research|spend R\d+|gate R\d+|gate synthesis|progress .+)$/
// The one `ck ...` line of a thin prompt, as an argv (line-anchored, like the implement workflow's thin steps).
function thinArgv(prompt) {
  for (const m of String(prompt).matchAll(/^[ \t$>*-]*ck[ \t]+(.*)$/gm)) {
    const words = shellWords(m[1])
    if (words && words.length) return words
  }
  return null
}
const url = (task, i) => `https://example.test/${task.toLowerCase()}/s${i}`
const SMALL = [1000, 500, 2000, 100]

// scriptedAgents(h, begin, { behaviors, pass }) -> { agent, log, prompts, labels, state }
//   behaviors[task]: { urls (fetches the researcher tries, default 1), noBind, refute, corruptLedger, usage }
function scriptedAgents(h, begin, { behaviors = {}, pass = 1 } = {}) {
  const log = [] // thin ck calls: { label, argv, code, json }
  const prompts = []
  const labels = []
  const state = { claims: {}, planAtSpend: {} }
  const beh = t => ({ urls: 1, ...(behaviors[t] || {}) })
  const transcript = (agentId, usage) => py('transcript', { home: h.home, session: SESSION, agent_id: agentId, wf: WF, usage })
  const fetch = async (task, role, agentId, u, bound) => {
    const a = { root: h.root, spec: SPEC, event: 'PreToolUse', tool: 'WebFetch', url: u, role, agent_id: agentId, response: true }
    if (bound) a.task = task
    return py('hook', a)
  }
  const agent = async (prompt, opts = {}) => {
    const label = opts.label || ''
    labels.push(label)
    prompts.push({ label, prompt })
    if (THIN.test(label)) {
      const argv = thinArgv(prompt)
      if (!argv) throw new Error(`no ck command line in the ${label} prompt`)
      if (label === 'spend R2') state.planAtSpend = parse((await runCk(h, ['plan', '--research', SPEC])).stdout) || {}
      const r = await runCk(h, argv)
      const json = parse(r.stdout)
      log.push({ label, argv, code: r.code, json })
      return { exitCode: r.code, json: json || { ok: r.code === 0 } }
    }
    let m
    if ((m = /^research (R\d+)$/.exec(label))) {
      const t = m[1], b = beh(t), aid = `researcher-${t}`
      await transcript(aid, b.usage || SMALL) // before the first fetch: spend counts only agents with a transcript
      const fetched = []
      let capHit = false
      for (let i = 1; i <= b.urls; i++) {
        const res = await fetch(t, 'researcher', aid, url(t, i), !b.noBind)
        if (res.blocked) { capHit = true; break }
        fetched.push(i)
      }
      const claims = fetched.map(i => ({ id: `C${i}`, text: `claim ${i} of ${t} (pass ${pass})`, sources: [`S${i}`] }))
      if (capHit) claims.push({ id: `C${b.urls + 1}`, text: `claim not checked for ${t} (pass ${pass})`, sources: [], unverified: true })
      const sources = fetched.map(i => ({ id: `S${i}`, url: url(t, i), quote: `quote ${i} of ${t}`, fetch: 'fetched' }))
      state.claims[t] = { claims, sources, fetched }
      const out = await py('finding', { root: h.root, spec: SPEC, task: t, claims, sources, verdicts: null })
      return { task: t, path: out.path, claims: claims.map(c => ({ id: c.id })), capReached: capHit }
    }
    if ((m = /^verify (R\d+)$/.exec(label))) {
      const t = m[1], b = beh(t), aid = `verifier-${t}`
      const s = state.claims[t]
      await transcript(aid, SMALL)
      for (const i of s.fetched) await fetch(t, 'verifier', aid, url(t, i), !b.noBind) // noBind: the verifier too fetches without its ticket
      const verdicts = s.fetched.map(i => ({ claim: `C${i}`, source: `S${i}`, url: url(t, i), verdict: b.refute ? 'refuted' : 'supported', note: 'quote checked' }))
      await py('finding', { root: h.root, spec: SPEC, task: t, claims: s.claims, sources: s.sources, verdicts })
      if (b.corruptLedger) await py('corrupt', { path: begin.ledger, how: 'wrong-type' })
      return { task: t, verdicts: verdicts.map(v => ({ claim: v.claim, verdict: v.verdict, note: v.note })) }
    }
    if (label === 'synthesis') {
      const plan = parse((await runCk(h, ['plan', '--research', SPEC])).stdout) || {}
      const findings = {}
      for (const t of plan.answered || []) if (state.claims[t] || h.known?.[t]) findings[t] = (state.claims[t] || h.known[t]).claims
      const unknown = h.tasks.filter(x => !(plan.answered || []).includes(x.id)).map(x => `${x.id}: ${x.question} (not answered: not started or not verified)`)
      const out = await py('research-doc', { root: h.root, spec: SPEC, findings, run: `run-${pass}`, unknown })
      return { path: out.path, summary: 'synthesised' }
    }
    throw new Error('unexpected research label: ' + label)
  }
  return { agent, log, prompts, labels, state }
}

const workflowArgs = (h, begin, extra = {}) => ({
  feature: SPEC, projectRoot: h.root, specDir: path.join(h.root, 'specs', SPEC), planPath: path.join(h.root, 'specs', SPEC, 'PLAN.md'),
  date: '2026-12-19', progressRun: begin.run, tickets: begin.tickets, rerun: [],
  agents: { researcher: { model: 'sonnet', effort: 'medium' }, verifier: { model: 'sonnet', effort: 'high' }, orchestrator: { model: 'sonnet', effort: 'low' } },
  researcherAgent: 'spec:researcher', verifierAgent: 'spec:verifier', runnerAgent: 'spec:runner', agentSlots: 4, ...extra,
})

// One workflow run on `h`: begin the run, run the workflow with the scripted agents, then end the run.
async function scenario(h, { behaviors, rerun = [], pass = 1 } = {}) {
  const begin = await beginRun(h)
  const s = scriptedAgents(h, begin, { behaviors, pass })
  const { result } = await runWorkflow(SCRIPT, { agent: s.agent, args: workflowArgs(h, begin, { rerun }) })
  const eta = parse((await runCk(h, ['eta', SPEC, '--kind', 'research', '--json'])).stdout)
  await endRun(h, result && result.outcome === 'stopped-spend-cap' ? 'stopped-spend-cap' : 'completed')
  return { h, begin, result, eta, ...s }
}
const eagerly = fn => { const p = fn(); p.catch(() => {}); return p }

const R1 = { id: 'R1', question: 'What does vendor A support?', informs: ['D1'] }
const R2 = { id: 'R2', question: 'What does vendor B support?', informs: ['D2'], deps: ['R1'] }
const read = (h, rel) => fs.readFileSync(path.join(h.root, 'specs', SPEC, rel))
const PARSE_FINDING = 'import json,sys,dataclasses\nfrom claude_kiro.research_gate import parse_finding\nprint(json.dumps(dataclasses.asdict(parse_finding(open(sys.argv[1]).read()))))'
async function parseFinding(h, task) {
  const r = await exec(PYTHON, ['-c', PARSE_FINDING, path.join(h.root, 'specs', SPEC, 'research', `${task}.md`)], { cwd: h.root, env: h.ckEnv })
  const out = parse(r.stdout)
  if (r.code !== 0 || !out) throw new Error(`parse_finding failed for ${task}: ${r.stdout}${r.stderr}`)
  return out
}
const ledgerEvents = h => {
  const dir = path.join(h.root, 'specs', SPEC, 'research', 'ledger')
  if (!fs.existsSync(dir)) return []
  return fs.readdirSync(dir).filter(f => f.endsWith('.jsonl')).flatMap(f => fs.readFileSync(path.join(dir, f), 'utf8').split('\n').map(l => parse(l)).filter(Boolean))
}
const is2xx = c => Number.isInteger(c) && c >= 200 && c < 300

// NFR-1 / TC-85: every task the real `ck plan --research` calls answered has, for each claim not marked unverified, a
// supported verdict and an attributed 2xx ledger result for one of the claim's sources. Returns the answered list.
async function assertNoUnprovenAnswer(h) {
  const plan = parse((await runCk(h, ['plan', '--research', SPEC])).stdout)
  assert.ok(plan && Array.isArray(plan.answered), 'ck plan --research printed its JSON')
  const events = ledgerEvents(h)
  for (const task of plan.answered) {
    const f = await parseFinding(h, task)
    for (const c of f.claims.filter(c => !c.unverified)) {
      const v = f.verdicts.find(x => x.claim === c.id)
      assert.ok(v && v.verdict === 'supported', `${task}.${c.id} is answered without a supported verdict`)
      const urls = c.sources.map(id => (f.sources.find(s => s.id === id) || {}).url).filter(Boolean)
      assert.ok(urls.some(u => events.some(e => e.event === 'result' && e.task === task && e.ok === true && is2xx(e.code) && e.url === u)),
        `${task}.${c.id} is answered without an attributed 2xx ledger result`)
    }
  }
  return plan.answered
}

// --- the scenarios (all start at once; each has its own temp project) -----------------------------------------------------
const scen = {}
scen.full = eagerly(async () => {
  const h = await newProject([R1, R2])
  const before = { worktrees: await git(h.root, 'worktree', 'list'), branches: await git(h.root, 'branch') }
  const first = await scenario(h, { pass: 1 })
  h.known = first.state.claims
  const after = { worktrees: await git(h.root, 'worktree', 'list'), branches: await git(h.root, 'branch') }
  const r1 = read(h, 'research/R1.md')
  const r2 = read(h, 'research/R2.md')
  const doc1 = read(h, 'RESEARCH.md')
  // the post-end check of TC-90: with the run ended, a fetch is no longer recorded
  const lines = ledgerEvents(h).length
  const hook = await py('hook', { root: h.root, spec: SPEC, event: 'PreToolUse', tool: 'WebFetch', url: 'https://example.test/after-end', agent_id: 'late-agent' })
  const linesAfterEnd = ledgerEvents(h).length
  // TC-11: R2 alone again, on a new run
  const second = await scenario(h, { pass: 2, rerun: ['R2'], behaviors: {} })
  return { first, second, before, after, r1, r2, doc1, lines, linesAfterEnd, hook, r1Again: read(h, 'research/R1.md'), r2Again: read(h, 'research/R2.md'), doc2: read(h, 'RESEARCH.md') }
})
scen.spendCap = eagerly(async () => {
  const h = await newProject([R1, R2], { spendCap: 5 })
  return scenario(h, { behaviors: { R1: { usage: [0, 1000000, 0, 0] } } }) // 1M sonnet output tokens: about $10 > $5
})
scen.cap = eagerly(async () => scenario(await newProject([{ ...R1, cap: 1 }]), { behaviors: { R1: { urls: 2 } } }))
scen.refuted = eagerly(async () => scenario(await newProject([R1]), { behaviors: { R1: { refute: true } } }))
scen.unattributed = eagerly(async () => scenario(await newProject([R1]), { behaviors: { R1: { noBind: true } } }))
scen.malformed = eagerly(async () => scenario(await newProject([R1]), { behaviors: { R1: { corruptLedger: true } } }))

// --- the tests ----------------------------------------------------------------------------------------------------------
await test('TC-90: Critical Path A end to end on the real ck, hook and files', async () => {
  const { first, linesAfterEnd, lines, hook } = await scen.full
  const { result, log, planAtSpend, state } = { ...first, planAtSpend: first.state.planAtSpend }
  assert.equal(result.outcome, 'completed', JSON.stringify(result))
  assert.deepEqual(result.answered.slice().sort(), ['R1', 'R2'])
  const firstCall = log.find(c => !/^progress /.test(c.label))
  assert.equal(firstCall.label, 'plan research', 'the run starts with the plan call')
  assert.deepEqual(firstCall.argv.filter(a => a === 'plan' || a === '--research'), ['plan', '--research'])
  assert.deepEqual(planAtSpend.answered, ['R1'], 'before R2 starts the plan shows R1 answered')
  assert.deepEqual(planAtSpend.ready, ['R2'], '... and R2 ready')
  const spends = log.filter(c => c.label === 'spend R2')
  assert.ok(spends.length >= 1, 'a spend R2 call ran')
  for (const c of spends) { assert.equal(c.code, 0, JSON.stringify(c.argv)); assert.equal(typeof c.json.priced_usd, 'number') }
  assert.ok(fs.existsSync(path.join(first.h.root, 'specs', SPEC, 'RESEARCH.md')))
  assert.equal(hook.blocked, false)
  assert.equal(linesAfterEnd, lines, 'after ck progress end the hook no longer records')
  assert.ok(state.claims.R1 && state.claims.R2)
})

await test('TC-67: RESEARCH.md exists after the run and the real synthesis gate passed', async () => {
  const { first } = await scen.full
  assert.ok(fs.existsSync(path.join(first.h.root, 'specs', SPEC, 'RESEARCH.md')), 'RESEARCH.md written')
  assert.equal(first.result.synthesis.written, true)
  assert.equal(first.result.synthesis.gateOk, true, JSON.stringify(first.result.synthesis))
  assert.ok(first.log.some(c => c.label === 'gate synthesis' && c.code === 0), 'the real gate answered exit 0')
})

await test('TC-24: R1.md parses with parse_finding: informs D1, one source per claim with URL, quote and fetch', async () => {
  const { first } = await scen.full
  const f = await parseFinding(first.h, 'R1')
  assert.equal(f.task, 'R1')
  assert.deepEqual(f.informs, ['D1'])
  assert.ok(f.claims.length >= 1)
  assert.equal(f.sources.length, f.claims.length)
  assert.ok(fs.readFileSync(path.join(first.h.root, 'specs', SPEC, 'research', 'R1.md'), 'utf8').includes(f.claims[0].text), 'the finding text states the claim')
  const events = ledgerEvents(first.h)
  for (const c of f.claims) {
    const s = f.sources.find(x => c.sources.includes(x.id))
    assert.ok(s && s.url && s.quote && s.fetch === 'fetched', JSON.stringify(c))
    assert.ok(events.some(e => e.event === 'result' && e.task === 'R1' && e.ok === true && e.url === s.url), `ledger result for ${s.url}`)
  }
})

await test('TC-23 (E2E): no worktree or branch created; no prompt or thin argv mentions one', async () => {
  const { first, before, after } = await scen.full
  assert.equal(after.worktrees, before.worktrees)
  assert.equal(after.branches, before.branches)
  const forbidden = /worktree|git checkout -b|git merge|\bland\b/i
  for (const p of first.prompts) assert.ok(!forbidden.test(p.prompt), `${p.label} prompt mentions ${forbidden}`)
  for (const c of first.log) assert.ok(!forbidden.test(c.argv.join(' ')), `${c.label}: ${c.argv.join(' ')}`)
})

await test('TC-68: progress file has phase-start, task-start and task-end per task, and run end; ck eta shows the tasks', async () => {
  const { first } = await scen.full
  const events = fs.readFileSync(first.begin.file, 'utf8').split('\n').map(l => parse(l)).filter(Boolean)
  const kinds = events.map(e => e.kind)
  assert.ok(kinds.includes('phase-start'), kinds.join(','))
  for (const t of ['R1', 'R2']) {
    assert.ok(events.some(e => e.kind === 'task-start' && e.task === t), `task-start ${t}`)
    assert.ok(events.some(e => e.kind === 'task-end' && e.task === t), `task-end ${t}`)
  }
  assert.equal(kinds[kinds.length - 1], 'end', 'the run ends the file')
  const eta = first.eta
  assert.ok(eta, 'ck eta --kind research printed JSON')
  assert.equal(eta.runKind, 'research', JSON.stringify(eta))
  assert.equal(eta.run, first.begin.run, JSON.stringify(eta))
})

await test('TC-11: re-running R2 alone keeps R1.md, replaces R2.md, re-gates R2 and rewrites RESEARCH.md', async () => {
  const { second, r1, r2, r1Again, r2Again, doc1, doc2 } = await scen.full
  assert.ok(r1.equals(r1Again), 'R1.md bytes unchanged')
  assert.ok(!r2.equals(r2Again), 'R2.md replaced')
  assert.ok(!doc1.equals(doc2), 'RESEARCH.md rewritten')
  assert.ok(!second.labels.includes('research R1') && second.labels.includes('research R2'), second.labels.join(', '))
  const gates = second.log.filter(c => c.label === 'gate R2').map(c => c.argv)
  assert.ok(gates.length >= 1 && gates.every(a => a.includes('gate') && a.includes('--research') && a.includes('R2') && !a.includes('R1')), JSON.stringify(gates))
})

await test('TC-103: R1 usage puts the real priced_usd over the cap: R2 not started, outcome stopped-spend-cap, synthesis runs', async () => {
  const s = await scen.spendCap
  const spends = s.log.filter(c => c.label === 'spend R2')
  assert.ok(spends.length >= 1, 'spend R2 ran')
  for (const c of spends) { assert.equal(c.code, 0); assert.equal(typeof c.json.priced_usd, 'number') }
  assert.ok(spends.some(c => c.json.priced_usd > 5), JSON.stringify(spends.map(c => c.json.priced_usd)))
  assert.ok(!s.labels.includes('research R2'), 'R2 never started')
  assert.equal(s.result.outcome, 'stopped-spend-cap')
  const ns = s.result.notStarted.find(n => n.task === 'R2')
  assert.ok(ns && /spend cap reached/.test(ns.reason), JSON.stringify(s.result.notStarted))
  assert.ok(s.labels.includes('synthesis'), 'synthesis still runs')
  assert.equal(s.result.synthesis.gateOk, true, 'the spend-capped run still ends with a valid RESEARCH.md: ' + JSON.stringify(s.result.synthesis))
  // under the cap R2 starts: the full run's `spend R2` priced under $5
  const full = (await scen.full).first
  assert.ok(full.log.filter(c => c.label === 'spend R2').every(c => c.json.priced_usd < 5))
  assert.ok(full.labels.includes('research R2'))
})

await test('TC-85 (NFR-1): in no path does an answered task hold a claim without a 2xx attributed ledger result and a supported verdict', async () => {
  const paths = { 'cap hit': scen.cap, 'spend cap': scen.spendCap, 'verifier refuted': scen.refuted, 'unattributed fetch': scen.unattributed, 'malformed ledger': scen.malformed }
  for (const [name, p] of Object.entries(paths)) {
    const s = await p
    const answered = await assertNoUnprovenAnswer(s.h)
    if (name === 'cap hit') {
      assert.ok(ledgerEvents(s.h).some(e => e.event === 'blocked'), 'cap hit: the ledger holds a blocked event')
      assert.ok(!answered.includes('R1'), 'cap hit: R1 (cap used up, verifier denied) must not be answered')
    }
    if (name === 'spend cap') assert.ok(answered.includes('R1') && (s.result.answered || []).includes('R1'), 'spend cap: R1 is answered')
    if (['cap hit', 'verifier refuted', 'unattributed fetch', 'malformed ledger'].includes(name)) {
      assert.ok(!answered.includes('R1'), `${name}: R1 must not be answered`)
      assert.ok(!(s.result.answered || []).includes('R1'), `${name}: the workflow must not report R1 answered`)
    }
  }
})
