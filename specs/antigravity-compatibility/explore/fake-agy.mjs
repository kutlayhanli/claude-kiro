#!/usr/bin/env node
// Stand-in that prints agy's DOCUMENTED json envelope. Proves our half only, nothing about agy.
const a = process.argv.slice(2), p = a[a.indexOf('-p') + 1], s = a.includes('--json-schema'), n = p.match(/\d+/g).map(Number)
const v = s ? { n: n[0], square: n[0] ** 2 } : String(n.reduce((x, y) => x + y, 0))
setTimeout(() => console.log(JSON.stringify({ conversation_id: 'x', status: 'SUCCESS', response: s ? JSON.stringify(v) : v + '\n', duration_seconds: 1, num_turns: 1, ...(s ? { structured_output: v } : {}), usage: { total_tokens: 1 } })), 1000)
