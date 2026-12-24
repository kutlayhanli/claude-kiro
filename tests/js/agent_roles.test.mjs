// Role tags on workflow agent calls (spec antigravity-compatibility, Task 18): 4.1, 5.1, 5.2, 5.6, 8.1, NFR-1.
// Runs the real scripts under the fake runtime. Run: node tests/js/agent_roles.test.mjs
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import path from 'node:path'
import { runWorkflow } from './load_workflow.mjs'
import { project } from './fake_project.mjs'
import { stub } from './fake_create.mjs'

const here = path.dirname(fileURLToPath(import.meta.url))
const IMPLEMENT = path.join(here, '../../plugin/workflows/spec-implement.js')
const CREATE = path.join(here, '../../plugin/workflows/spec-create.js')
const baseArgs = { spec: 'demo', root: '/repo', into: 'integrate/demo', targetDir: '/repo/.ck/worktrees/demo-integration' }
const ROLES = {
  implementer: { model: 'haiku', effort: 'medium', escalate: ['sonnet', 'opus'] },
  test_writer: { model: 'opus', effort: 'high' },
  reviewer: { model: 'sonnet', effort: 'medium', risky_model: 'opus', risky_effort: 'high', enabled: true, rounds: 1 },
  fixer: { model: 'sonnet', effort: 'medium' },
  orchestrator: { model: 'sonnet', effort: 'low' },
  resolver: { model: 'opus', effort: 'high' },
}

async function test(name, fn) {
  try { await fn(); console.log('ok  ', name) } catch (e) { console.log('FAIL', name); console.log(e); process.exitCode = 1 }
}

async function implement(extra) {
  const p = project({ deps: { 1: [], 2: [] }, failUntil: { 1: 2 }, risk: { 2: 'safety' } })
  await runWorkflow(IMPLEMENT, { agent: p.agent, args: { ...baseArgs, risk: { 2: 'safety' }, agents: ROLES, ...extra } })
  return p.state.opts
}

await test('agentRoles: base, risky review and escalated calls carry agentRole; escalated calls have no role', async () => {
  const opts = await implement({ agentRoles: true })
  assert.equal(opts['task 1'].agentRole, 'implementer')
  const escalated = Object.entries(opts).filter(([l]) => /^task 1 retry \d+ \((sonnet|opus)\)$/.test(l))
  assert.ok(escalated.length >= 1, 'an escalated retry ran')
  for (const [l, o] of escalated) { assert.equal(o.agentRole, 'implementer', l); assert.ok(!('role' in o), l) }
  const reviews = Object.entries(opts).filter(([l]) => l.startsWith('review'))
  assert.ok(reviews.some(([, o]) => o.agentRole === 'reviewer'))
  assert.ok(reviews.some(([, o]) => o.agentRole === 'reviewer_risky'))
})

await test('without agentRoles no call has an agentRole key and the calls equal the tagged run minus it', async () => {
  const plain = await implement({})
  const tagged = await implement({ agentRoles: true })
  for (const o of Object.values(plain)) assert.ok(!('agentRole' in o))
  const strip = o => { const { agentRole, ...rest } = o; return rest }
  assert.deepEqual(Object.fromEntries(Object.entries(tagged).map(([l, o]) => [l, strip(o)])), plain)
})

await test('agentRoles must be true or false', async () => {
  const p = project({ deps: { 1: [] } })
  await assert.rejects(runWorkflow(IMPLEMENT, { agent: p.agent, args: { ...baseArgs, agentRoles: 'yes' } }), /agentRoles/)
})

const createArgs = extra => ({ mode: 'create', feature: 'f', projectRoot: '/p', specDir: '/p/specs/f', date: '2026-10-04', arbiterAgent: 'spec:arbiter', runnerAgent: 'spec:runner', agents: { arbiter: { model: 'sonnet', effort: 'medium', risky_model: 'opus', risky_effort: 'high' } }, ...extra })

async function create(extra, overrides = {}) {
  const seen = []
  const s = stub(overrides)
  const agent = (prompt, opts) => { seen.push(opts); return s.agent(prompt, opts) }
  await runWorkflow(CREATE, { agent, args: createArgs(extra) })
  return seen
}

await test('spec-create with agentRoles: arbiter calls carry arbiter or arbiter_risky, ck steps carry runner', async () => {
  const seen = await create({ agentRoles: true })
  const arb = seen.filter(o => /^arbiter (refuted|cuts|drift)( risky)?$/.test(o.label))
  assert.ok(arb.length >= 1)
  for (const o of arb) assert.equal(o.role, / risky$/.test(o.label) ? 'arbiter_risky' : 'arbiter', o.label)
  const thin = seen.filter(o => o.schema && o.schema.properties && o.schema.properties.exitCode)
  assert.ok(thin.length >= 1)
  for (const o of thin) assert.equal(o.role, 'runner', o.label)
})

await test('spec-create without agentRoles: no call has a role key', async () => {
  const seen = await create({})
  assert.ok(seen.length > 0)
  for (const o of seen) assert.ok(!('role' in o), o.label)
})

await test('spec-create: agentRoles must be true or false', async () => {
  await assert.rejects(create({ agentRoles: 1 }), /agentRoles/)
})
