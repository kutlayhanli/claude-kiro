export const meta = { name: 'tc50-phases', description: 'two phases, three agents and two log lines, one after the other', phases: [] }
const S = { type: 'object', properties: { ok: { type: 'boolean' } }, required: ['ok'] }
phase('Plan the work')
log('planning started')
const a = await agent('first prompt: read the plan', { label: 'alpha', role: 'implementer', schema: S })
const b = await agent('second prompt: check the plan', { label: 'beta', role: 'reviewer', schema: S })
phase('Build the work')
const c = await agent('third prompt: build it', { label: 'gamma', role: 'fixer', schema: S })
log('building finished')
return { a, b, c }
