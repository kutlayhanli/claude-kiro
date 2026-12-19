// THROWAWAY. Runs a claude-kiro workflow script unchanged with `agy -p` behind agent().
// usage: [AGY=agy] [AGY_MODEL=slug] node q3-bridge.mjs <workflow.js> <args.json>
import { fork, execFile } from 'node:child_process'
import { fileURLToPath } from 'node:url'
const AGY = process.env.AGY || 'agy', t0 = Date.now(), at = () => ((Date.now() - t0) / 1000).toFixed(1) + 's'
const runner = fileURLToPath(new URL('../../../opencode/src/runner.mjs', import.meta.url))
const runAgent = (prompt, o) => new Promise((ok, no) => {
  const argv = ['-p', prompt, '--output-format', 'json']
  if (o.schema) argv.push('--json-schema', JSON.stringify(o.schema))
  if (process.env.AGY_MODEL) argv.push('--model', process.env.AGY_MODEL)
  if (o.agentType) argv.push('--agent', o.agentType.replace('spec:', 'ck-'))
  execFile(AGY, argv, { maxBuffer: 1 << 26 }, (e, out, err) => {
    let j; try { j = JSON.parse(out) } catch { return no(new Error(`no JSON: ${e?.message} ${err}`.slice(0, 400))) }
    if (j.status !== 'SUCCESS') return no(new Error(`${j.status}: ${j.error}`))
    if (o.schema && j.structured_output === undefined) return no(new Error('SUCCESS without structured_output'))
    console.error(at(), 'done', o.label, `${j.duration_seconds}s`, JSON.stringify(j.usage)); ok(o.schema ? j.structured_output : j.response)
  }).stdin.end()
})
const c = fork(runner, process.argv.slice(2))
c.on('message', async m => {
  if (m.t === 'agent') { console.error(at(), 'start', m.opts.label)
    try { c.send({ t: 'result', id: m.id, value: await runAgent(m.prompt, m.opts) }) } catch (e) { c.send({ t: 'result', id: m.id, error: e.message }) } }
  else if (m.t === 'phase') console.error(at(), 'phase', m.name)
  else if (m.t === 'done') console.log(JSON.stringify(m.result))
  else if (m.t === 'error') console.error('ERROR', m.message)
})
