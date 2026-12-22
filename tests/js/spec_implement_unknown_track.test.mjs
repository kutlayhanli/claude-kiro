// TC-79: the implement workflow fails closed on an unknown Track (research-track 10.3).
// Loads only plugin/workflows/spec-implement.js, through runWorkflow and the fake project, with deps args so the
// fallback schedule is available (that is what a failed plan must NOT fall back to).
// Run: node tests/js/spec_implement_unknown_track.test.mjs
import assert from 'node:assert/strict'
import fs from 'node:fs'
import { fileURLToPath } from 'node:url'
import path from 'node:path'
import { runWorkflow } from './load_workflow.mjs'
import { project } from './fake_project.mjs'

const here = path.dirname(fileURLToPath(import.meta.url))
const SCRIPT = path.join(here, '../../plugin/workflows/spec-implement.js')
const baseArgs = { spec: 'demo', root: '/repo', into: 'integrate/demo', targetDir: '/repo/.ck/worktrees/demo-integration' }
// The phrase is pinned in tests/js/track_error_phrase.json (design.md 10.3), shared with TC-120 and Python TC-77.
const PHRASE = JSON.parse(fs.readFileSync(path.join(here, 'track_error_phrase.json'), 'utf8')).phrase
const TRACK_ERROR = `Task 2 ${PHRASE} 'research' (known: test, impl)`

async function test(name, fn) {
  try { await fn(); console.log('ok  ', name) } catch (e) { console.log('FAIL', name); console.log(e); process.exitCode = 1 }
}

// The fake project's agent, except that plan calls from plan `from` on (retries included) answer what `ck plan` prints
// for an unknown track: exit 2, no plan, the error. `failure` picks another kind of plan failure instead.
function withTrackError(p, { from, failure = null }) {
  const answered = []
  const agent = async (prompt, opts) => {
    const m = /^plan (\d+)/.exec(opts.label || '')
    if (m && Number(m[1]) >= from) {
      p.state.events.push(opts.label)
      answered.push({ label: opts.label, at: p.state.events.length })
      const error = failure ?? TRACK_ERROR
      return { exitCode: failure ? 1 : 2, json: { error }, error }
    }
    return p.agent(prompt, opts)
  }
  return { agent, answered }
}
const started = events => events.filter(e => /^(task|land|final gate|full gate|re-check|review|resolve|relink|park|arbiter|testfix)/.test(e) && !e.endsWith(' end'))
const text = r => JSON.stringify(r)

await test('start plan answers the unknown-track error: no task agent, no status change, no fallback schedule', async () => {
  const p = project({ deps: { 1: [], 2: ['1'] } })
  const { agent, answered } = withTrackError(p, { from: 1 })
  const { result } = await runWorkflow(SCRIPT, { agent, args: { ...baseArgs, deps: { 1: [], 2: ['1'] }, remaining: ['1', '2'] } })
  assert.deepEqual(started(p.state.events), [], 'nothing started')
  assert.ok(!p.state.events.some(e => e.startsWith('task')), 'no task agent and no `task` status call')
  assert.equal(answered.length, 1, `the track error is final, so no retry: ${JSON.stringify(answered)}`)
  assert.deepEqual(result.merged ?? [], [])
  assert.ok(!result.degraded, 'no fallback schedule')
  assert.deepEqual(result.planFallbacks ?? [], [])
  assert.match(text(result), new RegExp(PHRASE), 'the result reports the track error')
  assert.match(text(result), /Task 2/)
})

await test('a refill plan answers the error: nothing further starts, running tasks are not landed, no fallback', async () => {
  // 1 and 2 start; 2 is fast and lands, its landing plan (plan 2) answers the error while 1 still runs; 3 needs 1.
  const p = project({ deps: { 1: [], 2: [], 3: ['1'] }, durations: { 1: 150, 2: 5, 3: 5 } })
  const { agent, answered } = withTrackError(p, { from: 2 })
  const { result } = await runWorkflow(SCRIPT, { agent, args: { ...baseArgs, deps: { 1: [], 2: [], 3: ['1'] }, remaining: ['1', '2', '3'] } })
  assert.ok(answered.length >= 1, 'the refill plan was asked')
  assert.equal(answered.length, 1, 'no retry of the track error')
  const after = p.state.events.slice(answered[0].at)
  assert.deepEqual(started(after), [], `nothing started after the error: ${JSON.stringify(after)}`)
  assert.ok(!p.state.events.includes('task 3'), 'the dependent never starts')
  assert.ok(!p.state.events.includes('final gate'), 'no final gate')
  assert.ok(!p.state.landings.some(l => l.includes('1')), 'the running task is not landed')
  assert.ok(!(result.merged ?? []).includes('1'))
  const r = text(result)
  assert.match(r, new RegExp(PHRASE), 'the result reports the track error')
  assert.match(r, /not landed/i)
  assert.match(r, /feat\/demo-task-1\b/, 'the running task is reported with its branch')
  assert.ok(!result.degraded, 'no fallback schedule')
  assert.deepEqual(result.planFallbacks ?? [], [])
})

await test('a refill that fails for another reason still uses the fallback', async () => {
  const p = project({ deps: { 1: [], 2: ['1'] }, durations: { 1: 5, 2: 5 } })
  const { agent } = withTrackError(p, { from: 2, failure: 'boom' })
  const { result } = await runWorkflow(SCRIPT, { agent, args: { ...baseArgs, deps: { 1: [], 2: ['1'] }, remaining: ['1', '2'] } })
  assert.ok(result.degraded, 'the workflow went on with the fallback schedule')
  assert.ok((result.planFallbacks ?? []).length >= 1)
  assert.doesNotMatch(text(result), new RegExp(PHRASE))
})
