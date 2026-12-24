export const meta = { name: 'tc55-slow-ck', description: 'runs one ck step that does not return', phases: [] }
log('starting the slow ck step')
const done = await ck(['slow-step'])
return { done }
