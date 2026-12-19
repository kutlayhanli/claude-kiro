export const meta = { name: 'toy', description: 'bridge probe', phases: [{ title: 'Fan' }, { title: 'Join' }] }
const S = { type: 'object', properties: { n: { type: 'integer' }, square: { type: 'integer' } }, required: ['n', 'square'] }
phase('Fan')
const r = await parallel([2, 3, 4, 5].map(n => () => agent(`Return n=${n} and square=${n} squared. Use no tools.`, { label: `sq ${n}`, schema: S, model: 'haiku', effort: 'low' })))
phase('Join')
const t = await agent(`Add these numbers: ${r.map(x => x.square).join(', ')}. Reply with the number only. Use no tools.`, { label: 'sum' })
return { r, t: String(t).trim() }
