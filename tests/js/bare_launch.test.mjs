// A bare launch of plugin/workflows/spec-implement.js is refused (the workflow started directly, e.g. as the
// `spec:spec-implement` skill with only spec and root, which merged into 'main' with no review in task 104's rerun).
// Args are passed exactly as given (launchAsIs), so the loader's handBuilt default does not apply.
// Run: node tests/js/bare_launch.test.mjs
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import path from 'node:path'
import { runWorkflow } from './load_workflow.mjs'
import { project } from './fake_project.mjs'

const here = path.dirname(fileURLToPath(import.meta.url))
const SCRIPT = path.join(here, '../../plugin/workflows/spec-implement.js')

async function test(name, fn) {
  try { await fn(); console.log('ok  ', name) } catch (e) { console.log('FAIL', name); console.log(e); process.exitCode = 1 }
}

const deps = { 1: [] }
const full = {
  spec: 'demo', root: '/repo', into: 'integrate/demo', targetDir: '/repo/.ck/worktrees/demo-integration',
  deps: { 1: [] }, remaining: ['1'], agents: {},
}
const without = (...keys) => Object.fromEntries(Object.entries(full).filter(([k]) => !keys.includes(k)))

async function launch(args) {
  const p = project({ deps })
  const calls = []
  const agent = (prompt, opts) => { calls.push(opts && opts.label); return p.agent(prompt, opts) }
  try {
    const r = await runWorkflow(SCRIPT, { agent, args, launchAsIs: true })
    return { error: null, result: r.result, calls }
  } catch (e) {
    return { error: e, result: null, calls }
  }
}

await test('only spec and root (the skill called directly): refused before any agent, naming /spec:implement and every missing arg', async () => {
  const { error, calls } = await launch({ spec: 'demo', root: '/repo' })
  assert.ok(error, 'the launch was refused')
  assert.match(error.message, /launch it through \/spec:implement demo/)
  assert.match(error.message, /ck run demo/)
  assert.match(error.message, /Missing args: into, targetDir, agents, deps/)
  assert.deepEqual(calls, [], 'no agent ran')
})

for (const key of ['into', 'targetDir', 'agents', 'deps']) {
  await test(`full args without ${key}: refused, naming only ${key}`, async () => {
    const { error, calls } = await launch(without(key))
    assert.ok(error, 'the launch was refused')
    assert.match(error.message, new RegExp(`Missing args: ${key};`))
    assert.deepEqual(calls, [], 'no agent ran')
  })
}

await test('an empty into string counts as missing', async () => {
  const { error } = await launch({ ...full, into: '' })
  assert.ok(error)
  assert.match(error.message, /Missing args: into;/)
})

await test('handBuilt must be the boolean true: the string "true" is still refused', async () => {
  const { error } = await launch({ spec: 'demo', root: '/repo', handBuilt: 'true' })
  assert.ok(error)
  assert.match(error.message, /launch it through \/spec:implement/)
})

await test('the args /spec:implement builds run, and the task merges into the integration branch', async () => {
  const { error, result } = await launch(full)
  assert.equal(error, null, error && error.message)
  assert.deepEqual(result.merged.map(String), ['1'])
})

await test('handBuilt: true accepts a bare launch (the documented defaults)', async () => {
  const { error, result } = await launch({ spec: 'demo', root: '/repo', handBuilt: true })
  assert.equal(error, null, error && error.message)
  assert.ok(result, 'the run returned a result')
})
