export const meta = { name: 'tc55-waits', description: 'waits for one agent() call, which the test never answers', phases: [] }
const answer = await agent('wait here', { label: 'waiter', schema: { type: 'object', properties: { ok: { type: 'boolean' } }, required: ['ok'] } })
return { answer }
