export const meta = { name: 'tc51-fan-out', description: 'one agent() call per item, all at once', phases: [] }
const S = { type: 'object', properties: { i: { type: 'integer' } }, required: ['i'] }
const out = await parallel(args.items.map((item, i) => async () => {
  try {
    const value = await agent(`call ${i}`, { label: `c${i}`, schema: S })
    return { i, ok: true, value }
  } catch (error) {
    return { i, ok: false }
  }
}))
return { out }
