export const meta = { name: 'tc55-throws', description: 'throws after one log line', phases: [] }
log('about to fail')
throw new Error('workflow exploded on purpose: tc55-boom')
