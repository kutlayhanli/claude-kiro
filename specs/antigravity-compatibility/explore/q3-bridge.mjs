// THROWAWAY. Runs a claude-kiro workflow script unchanged with `agy -p` behind agent().
// usage: [AGY=agy] [AGY_MODEL=slug | AGY_MAP=1] [AGY_CWD=dir] [AGY_MODE=auto] [AGY_LOG=file] node q3-bridge.mjs <workflow.js> <args.json>
import { fork, execFile } from 'node:child_process'
import { appendFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
const AGY = process.env.AGY || 'agy', t0 = Date.now(), at = () => ((Date.now() - t0) / 1000).toFixed(1) + 's'
const runner = fileURLToPath(new URL('../../../opencode/src/runner.mjs', import.meta.url))
const FAMILY = { haiku: 'gemini-4-hydrogen', sonnet: 'gemini-4-hydrogen', opus: 'gemini-helium' }   // probe mapping only
const slug = o => `${FAMILY[o.model] || 'gemini-4-hydrogen'}-${o.effort === 'max' ? 'xhigh' : o.effort || 'medium'}`
const note = x => process.env.AGY_LOG && appendFileSync(process.env.AGY_LOG, JSON.stringify(x) + '\n')
const runAgent = (prompt, o) => new Promise((ok, no) => {
  const argv = ['-p', prompt, '--output-format', 'json']
  if (o.schema) argv.push('--json-schema', JSON.stringify(o.schema))
  if (process.env.AGY_MODEL) argv.push('--model', process.env.AGY_MODEL)
  if (process.env.AGY_MAP) argv.push('--model', slug(o))
  if (process.env.AGY_MODE) argv.push('--mode', process.env.AGY_MODE)
  if (o.agentType && !process.env.AGY_MAP) argv.push('--agent', o.agentType.replace('spec:', 'ck-'))
  execFile(AGY, argv, { maxBuffer: 1 << 26, cwd: process.env.AGY_CWD, env: { ...process.env, CK_RUN_HEADLESS: '1' } }, (e, out, err) => {
    let j; try { j = JSON.parse(out) } catch { note({ label: o.label, bad: out.slice(0, 500), err: err.slice(-800) }); return no(new Error(`no JSON: ${e?.message} ${err}`.slice(0, 400))) }
    note({ t: at(), label: o.label, role: o.role, want: [o.model, o.effort], slug: slug(o), prompt: prompt.slice(0, 3000), ...j, json_schema: undefined, stderr: err.slice(-800) })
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
  else if (m.t === 'log') console.error(at(), 'log', m.text.slice(0, 300))
  else if (m.t === 'done') console.log(JSON.stringify(m.result))
  else if (m.t === 'error') console.error('ERROR', m.message)
})
