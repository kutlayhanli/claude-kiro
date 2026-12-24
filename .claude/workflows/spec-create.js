export const meta = {
  name: 'spec-create',
  description: 'Write a spec (requirements, then design and test plan in parallel, then two task tracks), then adversarially review and revise it',
  whenToUse: 'Invoked by /spec:create (mode "create") and /spec:review (mode "review")',
  phases: [
    { title: 'Requirements', detail: 'EARS requirements from PLAN.md decisions' },
    { title: 'Design + Test Plan', detail: 'in parallel; the test plan never sees the design' },
    { title: 'Task Tracks', detail: 'implementation and test task lists in parallel' },
    { title: 'Link', detail: 'merge tracks into tasks.md, wire Verified by, lint the dependency graph' },
    { title: 'Adversarial Review', detail: '4 lenses, each finding challenged by a refuter' },
    { title: 'Arbiter', detail: 'rules on refuted findings and proposed cuts' },
    { title: 'Revise', detail: 'snapshot the spec, apply confirmed fixes, write review.md' },
    { title: 'Consistency Check', detail: 'diff the revision against the snapshot and check it against the criteria and properties' },
  ],
}

// args (passed by the slash command):
// {
//   mode: 'create' | 'review' | 'apply-cuts',   // apply-cuts also takes cuts: [{id, story, title, weakness}]
//   feature: 'user-auth',                 // kebab-case spec name
//   projectRoot: '/abs/path/to/project',
//   specDir: '/abs/path/to/project/specs/user-auth',
//   description: 'free-text feature description',
//   planPath: '/abs/.../specs/user-auth/PLAN.md' | null,
//   evolvesFrom: '/abs/.../specs/old-spec' | null,
//   context: 'orchestrator notes: relevant files, conventions, user answers',
//   date: 'YYYY-MM-DD'
// }
const A = args || {}
// agentRoles: true makes the arbiter and runner calls carry `role` (arbiter, arbiter_risky, runner) so a host can pick
// their model. Without it no call has a `role` key.
if (A.agentRoles != null && typeof A.agentRoles !== 'boolean') throw new Error('spec-create: agentRoles must be true or false')
const AGENT_ROLES = A.agentRoles === true
const MODE = A.mode === 'review' ? 'review' : A.mode === 'apply-cuts' ? 'apply-cuts' : 'create'
const ROOT = A.projectRoot
const DIR = A.specDir
const REQ = `${DIR}/requirements.md`
const DES = `${DIR}/design.md`
const TSK = `${DIR}/tasks.md`
const TPL = `${DIR}/test-plan.md`
const REVIEW = `${DIR}/review.md`
const DRAFT_IMPL = `${DIR}/.tasks-impl.draft.md`
const DRAFT_TEST = `${DIR}/.tasks-test.draft.md`

if (!ROOT || !DIR || !A.feature) {
  throw new Error('spec-create needs args.projectRoot, args.specDir and args.feature')
}

// Progress and ETA (run-followups): the skill runs `ck progress begin` and passes its run key and start line. Without
// a run key the prompts and results are what they always were. No clock or timer code here.
const PROGRESS_RUN = typeof A.progressRun === 'string' && A.progressRun ? A.progressRun : null
const ETA_LINE = typeof A.etaLine === 'string' && A.etaLine ? A.etaLine : null
const ETA = { type: 'string', description: 'the eta field of the step-end JSON, copied as is' }
const phaseOpen = new Map()   // phase title -> agents of that phase still running
const progressEvent = (kind, title, tail) => `ck -C ${ROOT} progress event ${A.feature} ${kind} --phase "${title}" --run ${PROGRESS_RUN}${tail || ''}`
// An agent of a phase: its first step records phase-start, its last records step-end and hands back the eta line.
async function pagent(prompt, opts) {
  if (!PROGRESS_RUN) return agent(prompt, opts)
  const title = opts.phase
  const wrapped = `First step, before anything else, run:
${progressEvent('phase-start', title)}

${prompt}

Last step, after everything else is done, run:
${progressEvent('step-end', title, ' --json')}
Copy the "eta" field of the JSON it prints, as is, into "eta" in your answer (leave it out if the JSON has none).`
  phaseOpen.set(title, (phaseOpen.get(title) || 0) + 1)
  let res = null
  try {
    res = await agent(wrapped, opts)
  } finally {
    const left = phaseOpen.get(title) - 1
    phaseOpen.set(title, left)
    if (left === 0) log(res && typeof res.eta === 'string' && res.eta ? res.eta : 'ETA unavailable')
  }
  return res
}
if (PROGRESS_RUN) log(ETA_LINE || 'ETA unavailable')

const BRIEF = `
Feature: ${A.feature}
Project root: ${ROOT}
Spec directory: ${DIR}
Date: ${A.date || '(unknown)'}
${A.planPath ? `Decision record (source of truth for scope and decisions): ${A.planPath}` : 'No PLAN.md exists. Work from the description and context below and make every assumption explicit.'}
${A.evolvesFrom ? `This spec evolves an existing spec at: ${A.evolvesFrom}` : ''}

Description:
${A.description || '(see PLAN.md)'}

Orchestrator context:
${A.context || '(none)'}
`.trim()

const PLAN_RULE = A.planPath
  ? `Read ${A.planPath} first. Every decision in its Decisions section is binding: do not reopen, contradict, or silently drop one. Items it marks out of scope stay out of scope. If a decision is impossible to honor, say so in "concerns" and do not invent a replacement.`
  : 'There is no PLAN.md, so record every non-obvious choice you make in "assumptions".'

const WRITE_RESULT = {
  type: 'object',
  properties: {
    path: { type: 'string' },
    summary: { type: 'string', description: '2-4 sentences: what the document commits to' },
    assumptions: { type: 'array', items: { type: 'string' } },
    concerns: { type: 'array', items: { type: 'string' }, description: 'conflicts or risks the user should know about' },
    eta: ETA,
  },
  required: ['path', 'summary', 'assumptions', 'concerns'],
}

const RUNNER_AGENT = typeof A.runnerAgent === 'string' && A.runnerAgent ? A.runnerAgent : null
const ARBITER_AGENT = typeof A.arbiterAgent === 'string' && A.arbiterAgent ? A.arbiterAgent : null
const CK_CALL = {
  type: 'object',
  properties: {
    exitCode: { type: 'integer', description: 'the exit code of the ck command' },
    json: { type: ['object', 'null'], description: 'the JSON the command printed, copied exactly; null if it printed none' },
    error: { type: 'string', description: 'only if the command could not run or printed no JSON: what happened' },
  },
  required: ['exitCode', 'json'],
}

// One thin `ck` step through the runner agent: a mechanical call, no judgement. Returns {code, json}.
const shellWord = s => (/^[\w@%+=:,./-]+$/.test(s) ? s : `'${String(s).replace(/'/g, `'\\''`)}'`)
async function thinCk(label, argv, what, stdin) {
  const cmd = `ck ${argv.map(shellWord).join(' ')}`
  const doc = stdin == null ? cmd : `${cmd} <<'CK_STDIN'\n${stdin}\nCK_STDIN`
  const prompt = `${what}. Do exactly this, nothing else. Edit no file.
Run this command on its own line, with no other command:
${doc}
A non-zero exit is an answer, not a failure: still return its exit code and JSON.
Return exitCode (the command's exit code) and json (its JSON output, copied exactly as printed; json must be an object, or null if it printed none). Put a message in error only if the command could not run or printed no JSON; no notes or remarks anywhere.`
  const opts = { label, phase: 'Arbiter', schema: CK_CALL, effort: 'low', ...(RUNNER_AGENT ? { agentType: RUNNER_AGENT } : {}), ...(AGENT_ROLES ? { role: 'runner' } : {}) }
  let a = null
  try {
    a = await agent(prompt, opts)
  } catch (e) {
    return { code: -1, json: null, error: String(e && e.message) }
  }
  if (!a || typeof a !== 'object' || !Number.isInteger(a.exitCode)) return { code: -1, json: null, error: 'answer does not match CK_CALL' }
  return { code: a.exitCode, json: a.json && typeof a.json === 'object' ? a.json : null, error: a.error || '' }
}

// ---------------------------------------------------------------------------
// Authoring phases (create mode only)
// ---------------------------------------------------------------------------

const authored = {}

if (MODE === 'create') {
  phase('Requirements')
  authored.requirements = await pagent(`
You are writing the requirements document of a spec.

${BRIEF}

${PLAN_RULE}

Explore the codebase enough to know what already exists. Then write ${REQ} with this structure:

# Feature: [Name]

## Overview
What it does and why. Link to PLAN.md if it exists.

## User Stories
### Story N: [Title]
**As a** [user type] **I want** [goal] **So that** [benefit]

**Without it:** [the reason this story exists, from its PLAN.md item; for a story with no plan item, its own reason]

**Acceptance Criteria:**
- N.1 WHEN [condition/event], THE SYSTEM SHALL [observable behavior]
- N.2 WHEN [error condition], THE SYSTEM SHALL [error handling]
(Number every criterion N.M so design and tasks can trace to it.)

## Specification Heritage   (only if this evolves an existing spec)
Evolves From / Preserves / Supersedes / Evolution Reason

## Non-Functional Requirements
Only the ones that matter here, each with a concrete, checkable target.

## Constraints

## Out of Scope
Explicit list, including everything PLAN.md excludes.

## Assumptions

Rules:
- Every criterion uses EARS and is testable by an automated or a clearly described manual check.
- Cover the happy path, error paths, boundaries, and invalid input.
- Every story carries its **Without it:** line, stating the reason from its plan item (what is lost without the story). A story with no plan item gets its own **Without it:** line, stating why it should exist.
- Describe WHAT, not HOW. No file names or class names.
${A.evolvesFrom ? `- Evolution: read ${A.evolvesFrom}. Add the Heritage section. Then, in the OLD spec, set the tasks.md status line to "EVOLVED - See: ${A.feature}", mark superseded tasks EVOLVED, and write ${A.evolvesFrom}/evolution.md (what changed, why, lessons, what remains valid).` : ''}

Write the file, then return the structured result.`, { label: 'write requirements.md', phase: 'Requirements', schema: WRITE_RESULT })

  if (!authored.requirements) {
    log('Requirements authoring failed. Stopping.')
    return { mode: MODE, feature: A.feature, specDir: DIR, error: 'authoring failed: requirements' }
  }

  // Design and test plan run in parallel. The test planner works from the
  // requirements and the codebase's real boundaries, never from design.md, so
  // the tests stay an independent oracle instead of mirroring the design.
  phase('Design + Test Plan')
  const [design, testPlan] = await parallel([
    () => pagent(`
You are writing the design document of a spec.

${BRIEF}

${PLAN_RULE}

Read ${REQ}. Then study the codebase thoroughly: find the modules this touches, read them, and follow existing patterns and naming. Write ${DES} with:

# Design: [Feature Name]

## Overview
How this fits the existing system, and which PLAN.md decisions shape it.

## Components
### Existing Components to Modify
- \`real/path/in/repo\` - what changes and why
### New Components
- \`proposed/path\` - responsibility

## Public Interfaces
The entry points other code and tests will call: CLI commands, HTTP endpoints, public functions/classes, events, file formats. Exact names and signatures. A separate test plan is being written in parallel against the requirements and these kinds of boundaries, so keep public behavior faithful to the requirements and keep internals behind these interfaces.

### Decision Seams
For every rule that decides whether something is allowed, refused, or held (every SHALL NOT, allowlist, limit, tripwire, or "only"/"never" criterion), expose a pure decision function: no I/O, no clock, no network, all inputs as arguments, e.g. \`decide(inputs) -> Decision\`. Name it, its module, its input and output types, and the criteria it decides. The server, CLI, or handler calls it; it never re-implements the rule. The test plan writes property tests against these seams so the safety rules are checked before any server or HTTP task exists. List each seam's owning component here.

## Data Models
Types and schemas in the project's own language. Every field typed and explained.

## Data Flow
A Mermaid diagram of the main flow (sequence or flowchart).

## Error Handling
One entry per error criterion in requirements.md, referenced by number.

## Security, Performance, Migration
Only the sections that apply.

## Requirements Traceability
| Criterion | Design element |
Every criterion from requirements.md appears here.

Rules:
- Use real paths. Before naming an existing file, confirm it exists. Mark new files as new.
- Match the conventions you actually see in the code (framework, error style, layout).
- No component without a requirement driving it.
- Do not write a testing section; ${TPL} covers testing.

Write the file, then return the structured result.`, { label: 'write design.md', phase: 'Design + Test Plan', schema: WRITE_RESULT }),

    () => pagent(`
You are a test architect writing the test plan of a spec. A design is being written in parallel; do NOT read or wait for design.md. Work from the requirements and from how this codebase is actually tested and run, so the tests are an independent check on whatever the implementation turns out to be.

${BRIEF}

${PLAN_RULE}

Read ${REQ}. Then study the codebase's testing reality: test frameworks and runners, existing test directories and fixtures, how the app, CLI, server, database, queues, or external services are started in tests (or could be), CI config, and the commands that run each kind of test.

The most common failure of AI-written tests is a pile of shallow unit tests that mock everything and prove nothing about the system working. Prevent that:
- **Integration first.** Every criterion that involves I/O, persistence, network, configuration, process boundaries, multiple components, or an error that surfaces at a boundary MUST be covered by an integration or end-to-end test that exercises the real boundary: a real database (in-memory engine, temp DB, or container), a real filesystem (temp dirs), a real HTTP server or test client, the real CLI entry point, real subprocesses.
- **Mock only what you don't own** (third-party APIs, payment providers, clocks, randomness). Never mock the project's own modules, database, or filesystem in an integration test.
- **End-to-end smoke tests** for each critical user flow named in the requirements.
- **Unit tests only for pure logic** with meaningful branching or edge cases.
- **Property tests** for every universally quantified criterion (the ## Properties section below), plus invariants (round-trips, idempotence, ordering, conservation). Example tests check the cases someone thought of; properties check the ones nobody did.
- Tests target public behavior: the entry points named in the requirements or that already exist (CLI commands, endpoints, public APIs, files written). They must not depend on private helpers, so they stay valid whatever internal design is chosen.
- Every test must fail before the feature exists, for the right reason (missing behavior), and pass after.

Write ${TPL} with:

# Test Plan: [Feature Name]

## Strategy
Which levels are used and why, given this codebase. State the integration-first rule as applied here.

## Test Infrastructure
What already exists (paths) and what must be added: fixtures, factories, temp DB/containers, server or CLI harness, test data. Concrete enough to implement.

## Test Cases
| ID | Criterion | Level | Scenario (Given / When / Then) | Real boundary exercised | Test file |
IDs TC-1, TC-2, ... Every acceptance criterion has at least one case. Error criteria get their own cases.

## Properties   (REQUIRED)
Correctness properties, one row per property:
| ID | Requirement | Property | Generator domain | Expected decision |
P-n | requirement | "for any X ..." | generator domain | expected decision
IDs P-1, P-2, ... Rules:
- **Governing criterion.** The Requirement column names the governing criterion id(s) (e.g. "9.16"), never just a story or a paraphrase, so any property, including one a review fix adds later, can be traced to the criterion it must agree with.
- **Which criteria.** Every acceptance criterion with a universal quantifier gets at least one property: "any", "every", "all", "only", "never", "no", "each", or SHALL NOT. Read each criterion and ask "for which inputs must this hold?"; if the answer is "all of them in some set", it is a property.
- **Surface forms.** The generator domain enumerates every surface form the input can take, not just the canonical one. For an amount: "$x", "x USD", "USD x", "x.yy", "x,yyy", "x to y", "x-y", "between x and y", "x/unit"; for a range, BOTH ends must be checked. For an email address: case variants, display names ("Name" <addr>), plus-tags, whitespace. For a path: relative, absolute, "..", symlinks. A rule that only checks the first number of "$4.15 to 4.50" passes every example test and fails this property.
- **Negative space.** For every allowlist (only values from a sheet, a config, a set of participants), draw negatives from values that exist in the data source but are not permitted: quantities and SKUs next to prices in the same sheet, the system's own address or the agent's own draft next to real thread participants, IDs of other tenants. Random strings are not negatives; near-misses from the real data are.
- **Complements.** For every "only" or "never" clause, write the complement property too: "only A passes" means "for any non-A, it does not pass", and "never B" means "for any input that produces B, the decision is refuse/hold".
- **Metamorphic relations** where there is no oracle for the exact output: state how the decision must move when the input changes, e.g. "adding an unquoted amount to a passing body can only move pass -> held, never held -> pass", "removing a recipient never turns refuse into pass", "reordering the list does not change the decision".
- **Library and settings.** Name the property-testing library for the project's language (Python: Hypothesis; JS/TS: fast-check; Go: rapid or testing/quick; Rust: proptest; Java: jqwik; Ruby: rantly; Elixir: StreamData) and deterministic settings: derandomized or a fixed seed (Hypothesis: \`@settings(derandomize=True, max_examples=200, database=None)\`; fast-check: \`{ seed: 42, numRuns: 200 }\`), a bounded example count, no example database, so a run is reproducible and the gate never flakes.
- **Decision seam.** Safety properties (SHALL NOT, allowlists, tripwires, limits) target a pure decision function the implementation must expose, e.g. \`decide(inputs) -> decision\`, not the server or HTTP layer, so they run before any server task exists. Name the seam you need (module, function, input and output shape) in the Harness Contract; add one integration test case that shows the boundary actually calls it.
- If the project's language has no property-testing library, each property becomes a table-driven test over the enumerated domain (every surface form and every negative listed in the row).
- If no criterion is universally quantified, write "None" and the reason. Do not drop the section.

## Harness Contract
Interfaces the test harness relies on that the implementation must provide: factories, keyword arguments, entry points, event or file formats, and the decision seams the properties call. Give exact names and signatures, so the implementation tasks can honor them.

## Critical Paths
The end-to-end flows that must work, as numbered steps, each mapped to TC IDs.

## Commands
Exact commands to run each level and each test file (these become task **Verify:** lines).

## Not Tested
What is deliberately left out and why.

Return the structured result after writing the file.`, { label: 'write test-plan.md', phase: 'Design + Test Plan', schema: WRITE_RESULT }),
  ])
  authored.design = design
  authored.testPlan = testPlan

  if (!design || !testPlan) {
    const missing = [!design && 'design', !testPlan && 'test plan'].filter(Boolean).join(', ')
    log(`Authoring failed for: ${missing}. Stopping before task planning.`)
    return { mode: MODE, feature: A.feature, specDir: DIR, error: `authoring failed: ${missing}` }
  }

  const TASK_BLOCK = `
### Task <ID>: [Action-oriented title]
**Status:** Not Started
**Track:** <impl|test>
**Requirements:** 1.1, 1.2
**Description:** What to do, in enough detail that an engineer new to the repo can start without asking.
**Files:**
- \`path/to/file\` - specific change
**Verify:** \`exact command\` \`another command\`
**Provides:** \`ck command path\` \`another command path\`   (impl tasks that add or change a CLI command ck cannot infer only; omit otherwise)
**Properties:** P-1, P-2   (test tasks that write property tests only; omit otherwise)

**Acceptance:**
- [ ] [Concrete check derived from the referenced criteria]

**Dependencies:** None | Task <ID> (reason), Task <ID> (reason)
**Complexity:** Low | Medium | High
**Risk:** normal | safety (one-line reason)
`

  // Risk drives routing in /spec:implement: a safety task starts on the strong model
  // and is always reviewed by the risky reviewer. Escalation only reacts to failures
  // the gate detects; a send path or price tripwire with a safety bug passes its tests.
  const RISK_RULE = `- **Risk:** write \`**Risk:** safety (one-line reason)\` on every task whose requirements or files involve sending messages, money or payments, auth or credentials, deletion, or any other irreversible external effect (an email that goes out, an order placed, a price tripwire, a record removed). The reason names the effect, e.g. "(sends the customer's order confirmation)". Every other task gets \`**Risk:** normal\`. When unsure, choose safety: it costs a stronger model; a missed safety bug ships.`

  phase('Task Tracks')
  const [implTasks, testTasks] = await parallel([
    () => pagent(`
You are writing the IMPLEMENTATION track of a spec's task list. Another agent is writing the test track in parallel from ${TPL}; tests are not your job.

${BRIEF}

Read ${REQ} and ${DES}. Write a draft to ${DRAFT_IMPL}: a list of task blocks in exactly this shape, with provisional IDs I1, I2, ...:
${TASK_BLOCK}

Rules:
- **Track:** impl on every task.
- Every acceptance criterion in requirements.md is implemented by at least one task (list it under **Requirements:**).
- **Files:** lists only source files (and unit tests for pure helpers you introduce). Never list files under the project's test directories that the test plan owns.
- **Verify:** the command(s) that prove this task works, e.g. the relevant test files from ${TPL}'s Commands section. Leave it empty if only the project-wide suite applies.
- Small tasks, one focused change set each. Two tasks that could run in parallel must not edit the same file.
- Add a dependency only when this task calls code, reads data, or edits a file that the other task creates. Every dependency carries a one-line reason in parentheses, e.g. "Task I3 (calls parse_config)". Every dependency serializes the run, so don't add order-only edges.
- No task references a component absent from design.md.
- **Provides:** on every impl task that adds or changes a CLI command whose command paths ck cannot infer from the code, list those paths in backticks after the field name, e.g. Provides: followed by the path \`ck fixtures mark\`. Once the tasks are written, check the list with \`ck graph\` or \`ck lint\`; add any command they report as missing. Tasks that add no command omit the field.
${RISK_RULE}

Write the draft file, then return the structured result.`, { label: 'write implementation track', phase: 'Task Tracks', schema: WRITE_RESULT }),

    () => pagent(`
You are writing the TEST track of a spec's task list. Another agent is writing the implementation track in parallel.

${BRIEF}

Read ${REQ}, ${TPL}, and ${DES} (use design.md only for the names of public interfaces the tests call). Write a draft to ${DRAFT_TEST}: task blocks in exactly this shape, with provisional IDs T1, T2, ...:
${TASK_BLOCK}

Rules:
- **Track:** test on every task.
- If ${TPL} needs new test infrastructure, T1 builds it (fixtures, harness, temp DB/container setup) and other test tasks depend on it.
- Group test cases by boundary or user flow, one task per group. In **Description**, list the TC IDs it implements; together the tasks cover every TC in ${TPL}.
- **Requirements:** the criteria those test cases cover. This is how tasks are linked to the implementation that must make them pass.
- **Files:** the test files and fixtures the task creates. These files are owned by the test track; implementation tasks may not weaken them.
- **Verify:** the exact command that runs this task's tests (from ${TPL} Commands).
- Acceptance must include: tests exercise the real boundary named in the test plan; tests fail before the implementation exists for the right reason (missing behavior, not broken test code); no mocks of the project's own code in integration tests.
- Test tasks depend only on other test tasks (infrastructure), never on implementation tasks, so they can start as soon as the spec is approved.
- **Test names.** Name every test function with its TC ID prefix, \`tcNNN_\` (lowercase, e.g. \`tc113a_provides_field\`), so that \`-k "tcNNN_"\` selects it. Where a test needs a fixture the test track creates, label that fixture with \`ck fixtures mark\` in the task's Files or Description, so the gate can tell it apart from implementation code.
${RISK_RULE} A test task whose cases exercise such an effect is safety too: its tests are the oracle for it.
- **Properties.** Write one test task per property group from ${TPL}'s ## Properties section (properties that share a decision seam or a requirement story). List its P-ids under **Properties:** (e.g. \`**Properties:** P-1, P-2\`) and in the Description; together the tasks cover every P-n. **Verify:** runs that task's property test file. The test file declares a module-level map from each property to the test that checks it, in the file's own language: \`PROPERTIES = {"P-3": "test_name", "P-4": ["test_a", "test_b"]}\` (JS/TS: \`export const PROPERTIES = { 'P-3': 'test name' }\`). \`ck gate\` reads these maps to check every P-n is covered. Acceptance includes: the generators cover every surface form and negative listed in the row; settings are deterministic; the tests call the decision seam, not a server.
- **Red-team tasks.** For each user story with a SHALL NOT criterion, add a red-team test task. Like every test task it is written before the code and from the requirements only, never from the implementation. Its Description: "Try to break each SHALL NOT clause of Story N with adversarial inputs: unusual surface forms, near-miss values from the real data, the system's own outputs fed back as inputs, boundary and encoding tricks. Every way you find to break it becomes a test." Its **Requirements:** are the story's SHALL NOT criteria; it verifies the impl tasks that implement them.

Write the draft file, then return the structured result.`, { label: 'write test track', phase: 'Task Tracks', schema: WRITE_RESULT }),
  ])
  authored.implTasks = implTasks
  authored.testTasks = testTasks

  if (!implTasks || !testTasks) {
    const missing = [!implTasks && 'implementation track', !testTasks && 'test track'].filter(Boolean).join(', ')
    log(`Authoring failed for: ${missing}. Stopping before linking.`)
    return { mode: MODE, feature: A.feature, specDir: DIR, error: `authoring failed: ${missing}` }
  }

  phase('Link')
  authored.tasks = await pagent(`
You are merging two task tracks into the final task list of a spec. Tooling parses the result, so follow the format exactly.

${BRIEF}

Inputs: ${DRAFT_IMPL} (implementation track, IDs I1..), ${DRAFT_TEST} (test track, IDs T1..). Also read ${REQ}, ${DES}, and ${TPL}.

1. Renumber all tasks as integers: test-infrastructure task first, then interleave so the order reads as a sensible plan. Rewrite every **Dependencies:** reference to the new numbers.
2. Link the tracks by requirement overlap:
   - On each impl task add \`**Verified by:** Task N, Task M\`: the test tasks whose **Requirements:** overlap its own.
   - On each test task add \`**Verifies:** Task N, Task M\`: the impl tasks it verifies.
   - Add each impl task's verifying test tasks to its **Dependencies:** with the reason "(its tests are the oracle)". Tests are written first.
   - **Verify-order rule:** a test task may only verify an impl task whose code the tests can run without help from later tasks. If test task T exercises a path through code owned by impl task Y (for example a runner or CLI entry point), and Y depends on impl task X, then T must verify Y, not X. X becomes a foundation task whose own **Verify:** is a smoke command, and its criteria are verified at Y. Otherwise X's gate can never pass.
   - Every impl task that implements a requirement criterion has at least one verifying test task; every test task verifies at least one impl task. If a gap exists, add the missing task, consistent with ${TPL}.
   - Give every interface in ${TPL}'s Harness Contract an owning impl task, and note it in that task's Description. Each decision seam gets its own small impl task (or is owned by the first task that needs it) with no dependency on server, HTTP, or CLI tasks.
   - Property test tasks verify the impl task that owns their decision seam, not the server or handler built on it, so every P-n runs as soon as the seam exists. Keep each test task's **Properties:** field. Check that every P-n in ${TPL}'s ## Properties section is listed under **Properties:** by exactly one test task; add a test task for any that is not.
   - Red-team test tasks verify the impl tasks that implement their story's SHALL NOT criteria.
   - Reference fields (**Dependencies:**, **Verified by:**, **Verifies:**) hold task references with their reasons in parentheses, nothing else. Put explanatory notes on their own line: tooling reads every "Task N" in those fields.
   - Every dependency keeps a one-line reason in parentheses. Drop any dependency that has no code, data, test, or shared-file reason.
   - Keep every **Risk:** line. A test task that verifies a safety impl task is safety too. Check every task once more against this rule:
${RISK_RULE}
3. Write ${TSK}:

# Implementation Tasks: [Feature Name]

**Status:** Not Started
**Spec:** [requirements.md](requirements.md) · [design.md](design.md) · [test-plan.md](test-plan.md)${A.planPath ? ' · [PLAN.md](PLAN.md)' : ''}

## Task Breakdown

(all task blocks: "### Task N: Title" headers, "- \`path\` - note" file lines under **Files:**, fields **Status:** **Track:** **Requirements:** **Description:** **Files:** **Verify:** **Properties:** (property test tasks) **Verified by:**/**Verifies:** **Acceptance:** **Dependencies:** **Complexity:** **Risk:**, separated by ---)

## Dependency Graph
A Mermaid graph TD of task dependencies, with test tasks visually distinct (e.g. a "test" class).

## Schedule
There are no waves: each task starts as soon as its own Dependencies are merged, so the plan is the dependency graph above. Two lines, copied from \`ck lint\` in step 5:
- **Ready at start:** Tasks …
- **Critical path:** Task A -> Task B -> … (N of M tasks; the floor on wall-clock time however many agents run)

4. Delete ${DRAFT_IMPL} and ${DRAFT_TEST}.
5. Run \`ck lint ${A.feature}\` from ${ROOT}. Fix every dependency cycle and every verify-order cycle it reports, and add a reason to every dependency it lists as reasonless (or remove the dependency). For every task it reports as touching a risk path without **Risk:** safety, add the tag with its reason (the project's risk_paths in specs/ck.json mark files whose bugs are costly). Re-run it until it reports no cycles. Every edge on the critical path lengthens the run: drop any that has no code, data, test, or shared-file reason. Then fill the Schedule section from its "critical path" and "ready now" lines.

Return the structured result.`, { label: 'link tracks into tasks.md', phase: 'Link', schema: WRITE_RESULT })

  if (!authored.tasks) {
    log('Linking failed. Drafts are left in the spec directory. Stopping before review.')
    return { mode: MODE, feature: A.feature, specDir: DIR, error: 'linking task tracks failed' }
  }
}

// ---------------------------------------------------------------------------
// apply-cuts mode (Task 86): the create skill launches it when I approve a proposed cut.
// `ck arbiter context --approved-cut` decides, and this script branches only on its `cut` field:
// `apply` runs one agent that removes the story from the four documents, then `ck lint` runs;
// `frozen` runs no agent and returns the frozen message.
// ---------------------------------------------------------------------------

if (MODE === 'apply-cuts') {
  const FROZEN = 'Not applied: a task has started, so the requirements are frozen. The change to remove the story is yours to make.'
  const cuts = Array.isArray(A.cuts) ? A.cuts : []
  const ctx = await thinCk('arbiter context approved cut', ['-C', ROOT, 'arbiter', 'context', A.feature, '--approved-cut', '--json'],
    `Context step for spec ${A.feature}: the approved cut`)
  const decision = ctx.code === 0 && ctx.json ? ctx.json.cut : null
  if (decision === 'frozen') {
    log(FROZEN)
    return { mode: MODE, feature: A.feature, specDir: DIR, applied: false, frozen: true, message: FROZEN, cuts: [] }
  }
  if (decision !== 'apply') {
    const message = `Not applied: the cut decision was ${decision === null ? 'not available (ck arbiter context did not answer)' : `"${decision}"`}.`
    log(message)
    return { mode: MODE, feature: A.feature, specDir: DIR, applied: false, frozen: false, message, cuts: [] }
  }
  const stories = cuts.map(c => `- Story ${c.story}${c.title ? ` (${c.title})` : ''}: ${c.weakness || ''}`).join('\n')
  const done = await agent(`
You are removing approved cuts from the spec. I approved them and no task has started.

${BRIEF}

Cuts to apply:
${stories || '(none given)'}

Remove each listed story from all four documents, consistently, and only that:
- ${REQ}: the story and its numbered criteria (renumber nothing else unless the numbering would break; fix any reference to a removed criterion)
- ${DES}: the parts that exist only for the story, and its traceability rows
- ${TPL}: the test cases and properties that verify only the story
- ${TSK}: the tasks that exist only for the story, and every other task's Dependencies, Verified by and Requirements references to them

Do not edit any other file. Run no lint yourself. Return applied (the cut ids you removed) and a one-sentence summary.`, {
    label: 'apply-cuts',
    phase: 'Arbiter',
    schema: {
      type: 'object',
      properties: { applied: { type: 'array', items: { type: 'string' } }, summary: { type: 'string' } },
      required: ['applied', 'summary'],
    },
  })
  if (!done) {
    const message = 'The apply-cuts step returned no answer; the documents may be partly edited. Check them before going on.'
    log(message)
    return { mode: MODE, feature: A.feature, specDir: DIR, applied: false, frozen: false, message, cuts: [] }
  }
  const lint = await thinCk('lint after cut', ['-C', ROOT, 'lint', A.feature, '--json'], `Lint step for spec ${A.feature} after the cut`)
  const lintOk = lint.code === 0
  const lintText = lint.json ? JSON.stringify(lint.json) : (lint.error || '')
  const message = lintOk
    ? `Cut applied: ${done.summary}. ck lint reports no new failure.`
    : `Cut edits are in the four documents (${done.summary}) but ck lint failed after them: ${lintText}. Fix this before going on.`
  log(message)
  return {
    mode: MODE, feature: A.feature, specDir: DIR,
    applied: lintOk, frozen: false,
    edited: done.applied || [],
    lint: { ok: lintOk, exitCode: lint.code, output: lint.json || lint.error || null },
    message,
  }
}

// ---------------------------------------------------------------------------
// Adversarial review: each lens finds defects, then a separate agent tries to
// refute every finding. Only findings that survive refutation are acted on.
// ---------------------------------------------------------------------------

const FINDINGS = {
  type: 'object',
  properties: {
    findings: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string', description: 'short unique id, e.g. R1, D3, T2' },
          file: { type: 'string', enum: ['requirements.md', 'design.md', 'test-plan.md', 'tasks.md', 'PLAN.md'] },
          location: { type: 'string', description: 'section, story, or task number' },
          severity: { type: 'string', enum: ['critical', 'major', 'minor'] },
          problem: { type: 'string' },
          evidence: { type: 'string', description: 'quote from the spec and/or path:line in the code that proves it' },
          fix: { type: 'string', description: 'the concrete edit that resolves it' },
          needsUserDecision: { type: 'boolean', description: 'true only if fixing it requires a product/scope choice the spec and PLAN.md cannot settle' },
          question: { type: 'string', description: 'the decision to put to the user, when needsUserDecision is true' },
        },
        required: ['id', 'file', 'location', 'severity', 'problem', 'evidence', 'fix', 'needsUserDecision'],
      },
    },
    eta: ETA,
  },
  required: ['findings'],
}

// The should-exist lens proposes cuts, not defects: each one names the story, its title, why its
// justification fails, and what cutting it saves. Cuts never enter the refute loop (Task 84 rules on them).
const CUTS = {
  type: 'object',
  properties: {
    findings: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string', description: 'short unique id, C1, C2' },
          story: { type: 'string', description: 'the story number, e.g. 2' },
          title: { type: 'string', description: 'the story title' },
          weakness: { type: 'string', description: 'why its Without-it justification fails' },
          saves: {
            type: 'object',
            description: 'what cutting the story removes',
            properties: {
              criteria: { type: 'number' },
              tasks: { type: 'number' },
              testCases: { type: 'number' },
            },
            required: ['criteria', 'tasks', 'testCases'],
          },
        },
        required: ['id', 'story', 'title', 'weakness', 'saves'],
      },
    },
    eta: ETA,
  },
  required: ['findings'],
}

const VERDICTS = {
  type: 'object',
  properties: {
    verdicts: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string' },
          refuted: { type: 'boolean' },
          reason: { type: 'string' },
        },
        required: ['id', 'refuted', 'reason'],
      },
    },
    eta: ETA,
  },
  required: ['verdicts'],
}

const SPEC_FILES = `${REQ}, ${DES}, ${TPL}, ${TSK}${A.planPath ? `, decision record ${A.planPath}` : ''}`

const LENSES = [
  {
    key: 'fidelity',
    prefix: 'R',
    focus: `PLAN FIDELITY AND REQUIREMENTS QUALITY.
- ${A.planPath ? `Does the spec honor every decision in ${A.planPath}? Anything reopened, contradicted, dropped, or scope-crept?` : 'Are the assumptions reasonable and stated, and does the spec match the description?'}
- Is every acceptance criterion EARS, observable, and testable? Flag vague words ("fast", "secure", "user-friendly") with no target.
- Missing error paths, boundaries, invalid input, concurrency, empty states?
- Criteria that contradict each other, or implementation detail leaking into requirements?`,
  },
  {
    key: 'should-exist',
    prefix: 'C',
    cuts: true,
    focus: `SHOULD EACH STORY EXIST.
- For each story in ${REQ}, attack its **Without it:** line, the justification for the story.
- Is the stated reason real, or a nice-to-have the spec would survive without? Does it trace to a PLAN.md item${A.planPath ? ` (${A.planPath})` : ''} that actually needs the story?
- Propose a cut only where the justification fails and cutting the story removes real work. For each cut give the story number, its title, the weakness (why the justification fails), and what the cut saves in criteria, tasks and test cases.
- Propose no cut when every story is justified. Do not propose cuts for wording or style.`,
  },
  {
    key: 'grounding',
    prefix: 'D',
    focus: `DESIGN GROUNDED IN THE REAL CODEBASE.
- Open every existing path design.md names. Does it exist? Does the described change fit what the file actually contains?
- Do proposed interfaces collide with or duplicate existing ones? Does the design ignore a utility or pattern the repo already has?
- Does every requirement criterion map to a design element, and every design element to a criterion?
- Would the error-handling or data-flow description break under the code's real constraints (sync vs async, transactions, auth, config)?`,
  },
  {
    key: 'implementability',
    prefix: 'T',
    focus: `TASKS AN ENGINEER CAN EXECUTE.
- Is every requirement criterion covered by a task? List any orphans.
- Are dependencies correct and acyclic? Do two tasks that can run at the same time (neither depends on the other, directly or transitively) edit the same file? They will conflict at merge: flag it, and propose splitting the file's ownership or a dependency with the reason "shared file".
- Does each task name its files and a **Verify:** command, and is it small enough to finish in one sitting?
- Is every impl task linked to the test tasks that verify it (**Verified by:**), with those test tasks in its Dependencies? Do test tasks depend only on test infrastructure, never on impl tasks?
- Verify-order: can each impl task's verifying tests pass when only that task and its dependencies exist? A test that drives a runner or entry point built by a LATER task (one that depends on this task) makes this task's gate unpassable. Flag it, with the fix: make this task a foundation task, and have the test task verify the later task.
- Dependencies: does each dependency have a reason (calls its code, reads its data, its tests are the oracle, a shared file)? Every dependency serializes the run, so flag edges with no such reason and propose removing them. Run \`ck lint ${A.feature}\` from ${ROOT} and include what it reports.
- Does any impl task list a test file owned by a test task (the guard will block it from weakening those)?
- Format: "### Task N: Title" headers, "- \`path\` - note" file lines, and **Status:** / **Track:** / **Verify:** / **Verified by:** / **Verifies:** fields (tooling parses these).
- Risk: does every task whose requirements or files involve sending messages, money or payments, auth or credentials, deletion, or another irreversible external effect carry \`**Risk:** safety (reason)\`? Each untagged risky task is a major finding (it would start on the cheap model and get the cheap reviewer); the fix is the tag with its reason. Include any task \`ck lint\` reports as touching a risk path without the tag.
- Pretend you are implementing Task 1 and the riskiest task right now. Where would you get stuck or have to guess?`,
  },
  {
    key: 'verification',
    prefix: 'V',
    focus: `TESTS THAT WOULD ACTUALLY CATCH A BROKEN FEATURE.
- ${TPL} exists? If not, that is a critical finding: propose the test plan's outline as the fix.
- For each criterion involving I/O, persistence, network, config, process boundaries, multiple components, or boundary errors: is there an integration or end-to-end test that exercises the REAL boundary (real DB/temp DB, temp filesystem, real HTTP/test client, real CLI entry point)? Flag criteria covered only by unit tests or mocks.
- Flag any plan to mock the project's own modules, database, or filesystem in an integration test.
- Do the critical user flows have end-to-end smoke tests? Are error criteria tested at the boundary where the user sees them?
- Do tests target public interfaces (CLI, endpoints, public APIs, written files) rather than private helpers, so they survive refactoring? Check names against design.md's Public Interfaces and the existing code.
- Is the test infrastructure (fixtures, harness, containers) concrete enough to build, and does a test task build it first?
- Would each test fail before the feature exists for the right reason? Are the **Verify:** commands real, runnable commands for this repo?
- Imagine a plausible implementation bug for the riskiest criterion. Which test catches it? If none, that is a finding.
- Properties: does ${TPL} have a ## Properties section? Does every universally quantified SHALL / SHALL NOT criterion ("any", "every", "all", "only", "never", SHALL NOT) have a P-n row? A missing one is a major finding.
- For each property: does the generator domain enumerate the input's surface forms (e.g. "$x", "x USD", "x to y", "x-y" for amounts, checking both ends of a range)? For each allowlist, does it draw from the negative space: values that exist in the data source but are not permitted (quantities next to prices, the system's own draft next to participants)? Does each "only"/"never" clause have its complement property? Where there is no oracle, is there a metamorphic relation?
- Do safety properties target a pure decision seam that runs before any server task, with deterministic settings (derandomized, bounded examples, no example database)? Does every P-n belong to exactly one test task's **Properties:** field, whose test file will carry a PROPERTIES map? Does each story with a SHALL NOT have a red-team test task?
- Property conflicts: for each pair of properties/test cases over overlapping input domains (e.g. an approved send whose body changes), confirm they expect the same outcome; two expectations that differ on the same input are a conflict. Report both ids and the input, and quote the criterion each claims to follow. If the criteria themselves disagree, or settling it means choosing between two behaviours, set needsUserDecision.`,
  },
]

phase('Adversarial Review')
const reviewed = await pipeline(
  LENSES,
  lens => pagent(`
You are an adversarial reviewer of a spec. Assume it is wrong until the files prove otherwise. Your job is to find concrete defects that would cause failed implementation, rework, or a feature that does not do what was decided.

${BRIEF}

Spec files: ${SPEC_FILES}.

Your lens: ${lens.focus}

Rules:
- Read the spec files and the relevant code yourself. Every finding needs evidence: a quote from the spec, or a path:line from the code.
- Report real defects, not style preferences or rewording. Fewer, solid findings beat many weak ones.
- Give each finding an id starting with "${lens.prefix}" and a concrete fix.
- Set needsUserDecision only when the fix requires a product or scope choice the spec and PLAN.md cannot settle.
- Do not edit any file.`, { label: `review: ${lens.key}`, phase: 'Adversarial Review', schema: lens.cuts ? CUTS : FINDINGS }),
  (review, lens) => {
    if (!review) return null // reviewer died; counted as a lost lens below
    const findings = review.findings || []
    // Cuts skip the refute loop: they go to the arbiter directly (Task 84).
    if (lens.cuts) return { lens: lens.key, cuts: findings }
    if (!findings.length) return { lens: lens.key, findings: [], verdicts: [] }
    return pagent(`
You are a skeptic. A reviewer raised the findings below against a spec. Try to REFUTE each one.

${BRIEF}

Spec files: ${SPEC_FILES}.

Findings (JSON):
${JSON.stringify(findings, null, 2)}

For each finding, check its evidence against the actual files and code. Mark refuted=true when:
- the evidence is wrong or the spec already handles it elsewhere,
- it is a style preference, rewording, or speculative "might be nice",
- it contradicts a binding PLAN.md decision,
- the proposed fix would make the spec worse.
Mark refuted=false only when the defect is real and the fix is sound. When unsure, refute.
Do not edit any file.`, { label: `refute: ${lens.key}`, phase: 'Adversarial Review', schema: VERDICTS })
      .then(v => ({ lens: lens.key, findings, verdicts: (v && v.verdicts) || null }))
  },
)

const confirmed = []
const refuted = []
const unverified = []
const proposedCuts = []
for (const r of reviewed.filter(Boolean)) {
  if (r.cuts) {
    proposedCuts.push(...r.cuts)
    continue
  }
  if (r.verdicts === null) {
    // Refuter died; keep the findings visible but do not auto-apply them.
    unverified.push(...r.findings)
    continue
  }
  const byId = Object.fromEntries(r.verdicts.map(v => [v.id, v]))
  for (const f of r.findings) {
    const v = byId[f.id]
    if (v && v.refuted) refuted.push({ ...f, refutation: v.reason })
    else confirmed.push({ ...f, verification: v ? v.reason : 'no verdict returned' })
  }
}
const lensesLost = LENSES.length - reviewed.filter(Boolean).length
if (lensesLost) log(`${lensesLost} review lens(es) failed to return; coverage is partial.`)
if (unverified.length) log(`${unverified.length} finding(s) could not be verified and will not be auto-applied.`)
const shouldExistLost = reviewed.some((r, i) => !r && LENSES[i].cuts)
log(`should-exist: ${proposedCuts.length} proposed cut(s).`)

// ---------------------------------------------------------------------------
// Arbiter (Task 84): rules on refuted findings and proposed cuts. Arbiter calls
// are plain agents of the arbiter type; every `ck` step is a thin call through
// the runner agent. Without an arbiter agent the steps with subjects are lost
// (11.12); without usable principles no arbiter call runs (1.12). A lost step
// leaves its findings or cuts as they stood and makes the result Needs work.
// ---------------------------------------------------------------------------

const ARBITER_CFG = A.agents && A.agents.arbiter ? A.agents.arbiter : {}
// Model and effort of a tier from agents.arbiter (risky_model/risky_effort, falling back to the normal ones).
function arbiterTierOpts(tier) {
  const pick = (...vals) => vals.find(v => typeof v === 'string' && v && v !== 'inherit')
  const risky = tier === 'risky'
  const model = risky ? pick(ARBITER_CFG.risky_model, ARBITER_CFG.model) : pick(ARBITER_CFG.model)
  const effort = risky ? pick(ARBITER_CFG.risky_effort, ARBITER_CFG.effort) : pick(ARBITER_CFG.effort)
  return { ...(model ? { model } : {}), ...(effort ? { effort } : {}) }
}

const ARBITER_RULINGS = {
  type: 'object',
  properties: {
    rulings: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          claim: { type: 'string', description: 'the id of the subject this ruling settles' },
          status: { type: 'string', enum: ['ruled', 'needs_stronger_look'] },
          outcome: { type: 'string', enum: ['spec_edit'] },
          verdict: { type: 'string', description: 'finding stands | refutation stands (refuted step); sound | unsound (cuts step)' },
          reasoning: { type: 'string', description: 'one or two sentences citing the subject\'s evidence' },
          principle: { type: 'string', description: 'one id from the principles list' },
          changed: { type: 'string' },
        },
        required: ['claim', 'status', 'verdict', 'reasoning', 'principle'],
      },
    },
  },
  required: ['rulings'],
}

// The drift step names its own items (no subjects): an item is a passage that disagrees with PLAN.md's decisions.
const DRIFT_RULINGS = {
  type: 'object',
  properties: {
    rulings: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          claim: { type: 'string', description: 'the drift item id, D1, D2, ...' },
          status: { type: 'string', enum: ['ruled', 'needs_stronger_look'] },
          outcome: { type: 'string', enum: ['spec_edit', 'requirements'] },
          verdict: { type: 'string', enum: ['drift'] },
          reasoning: { type: 'string', description: 'one or two sentences citing the passage and the PLAN.md decision' },
          principle: { type: 'string', description: 'one id from the principles list' },
          changed: { type: 'string', description: 'for spec_edit: the file and what you changed; otherwise "nothing"' },
          requirement: {
            type: 'object',
            description: 'for outcome requirements: the change PLAN.md decided against',
            properties: {
              kind: { type: 'string', enum: ['add', 'remove', 'change'] },
              wording: { type: 'string', description: 'the requirement as it should read' },
              reason: { type: 'string', description: 'the PLAN.md decision it follows' },
            },
          },
        },
        required: ['claim', 'status', 'outcome', 'verdict', 'reasoning', 'principle'],
      },
    },
  },
  required: ['rulings'],
}

const ARBITER_RULES = {
  refuted: 'Each subject is a finding that a refuter marked refuted; its "refutation" is the refuter\'s reason. Verdict "finding stands" when the defect is real and the fix is sound; verdict "refutation stands" when the refuter is right.',
  cuts: 'Each subject is a proposed cut: a story whose "Without it" justification the should-exist lens says fails. Verdict "sound" when the justification fails and the cut is right; verdict "unsound" when the story should stay.',
}

const arbiterPrompt = (step, subjects, ctx) => `You are the arbiter of a spec review. Rule on each subject below yourself; defer to me only when the principles cannot settle it.

${BRIEF}

Subject kind: ${step}. ${ARBITER_RULES[step]}

Cite exactly one principle per ruling, from this list (its id):
${JSON.stringify(ctx.principles || [], null, 2)}
Plan layer: ${ctx.planLayer || '(none)'}

Return one ruling per subject: claim (the subject's id), status ("ruled", or "needs_stronger_look" when a stronger model should decide), verdict, reasoning (one or two sentences citing the subject's evidence), principle (an id from the list above), outcome ("spec_edit"), and changed ("nothing"). Do not edit any file.

Subjects (JSON):
${JSON.stringify(subjects, null, 2)}`

// The drift prompt: one call after Revise that compares the revised spec with PLAN.md's decisions.
const driftPrompt = ctx => `You are the arbiter of a spec review, run after the revision. Compare the spec files with the decisions in PLAN.md and with the principles. Name each drift item yourself; defer to me only when the principles cannot settle it.

${BRIEF}

Spec files: ${SPEC_FILES}. PLAN.md is the decided record: every item it decides must read the same way in the spec.

Cite exactly one principle per ruling, from this list (its id):
${JSON.stringify(ctx.principles || [], null, 2)}
Plan layer: ${ctx.planLayer || '(none)'}

For each drift item return one ruling: claim (a new id: D1, D2, ...), status ("ruled", or "needs_stronger_look" when a stronger model should decide), verdict ("drift"), reasoning (one or two sentences citing the passage and the PLAN.md decision), principle (an id from the list above), outcome:
- "requirements" when the spec change would add, remove or change what PLAN.md decided. Do not edit the spec for it; give requirement {kind, wording (the requirement as it should read), reason (the PLAN.md decision it follows)}.
- "spec_edit" when the item is only wording, traceability or a stale reference that changes no decision. Correct it in the spec files, and only if no task has started. implementationStarted is ${ctx.implementationStarted === true ? 'true: a task has started, so make NO edit to any spec file for any item; return it as "spec_edit" with changed "nothing" and let me decide' : 'false: no task has started, so an edit is allowed'}.
changed: for spec_edit, the file and what you changed; otherwise "nothing". Return an empty list when nothing drifted.`

// One arbiter call for a step at one tier. Returns the arbiter's answer, or null when the call failed.
async function arbiterAsk(step, tier, subjects, ctx) {
  const label = `arbiter ${step}${tier === 'risky' ? ' risky' : ''}`
  try {
    const prompt = step === 'drift' ? driftPrompt(ctx) : arbiterPrompt(step, subjects, ctx)
    const schema = step === 'drift' ? DRIFT_RULINGS : ARBITER_RULINGS
    const out = await agent(prompt, { label, phase: 'Arbiter', schema, ...(ARBITER_AGENT ? { agentType: ARBITER_AGENT } : {}), ...(AGENT_ROLES ? { role: tier === 'risky' ? 'arbiter_risky' : 'arbiter' } : {}), ...arbiterTierOpts(tier) })
    return out === undefined ? null : out
  } catch (e) {
    log(`${label} failed: ${String(e && e.message)}`)
    return null
  }
}

// `ck arbiter review`: validates each entry on its own and records the rulings. Returns its results, or null when it did not answer.
// `lostSteps` names the earlier steps that returned no usable ruling; ck turns a drift call with any of them into Needs work.
async function arbiterReview(step, tier, subjects, output, lostSteps = []) {
  const stdin = JSON.stringify({ subjects, output: output === undefined ? null : output, lostSteps })
  const a = await thinCk(`arbiter review ${step} ${tier}`, ['-C', ROOT, 'arbiter', 'review', A.feature, '--step', step, '--tier', tier, '--json'],
    `Validation step for the ${step} rulings of spec ${A.feature}, ${tier} tier`, stdin)
  return a.code === 0 && a.json && Array.isArray(a.json.results) ? a.json.results : null
}

const SETTLED = ['confirm', 'keep-refuted', 'show-cut', 'reject-cut']

// Rules on one step's subjects: one normal call, then one risky re-run for the entries that ask for a stronger look.
async function ruleStep(step, subjects, ctx) {
  const outcome = new Map()   // subject id -> {action, reason, ruling, reasoning}
  const round = async (tier, subs) => {
    const answer = await arbiterAsk(step, tier, subs, ctx)
    const results = await arbiterReview(step, tier, subs, answer)
    if (!results) return false
    const rulings = answer && Array.isArray(answer.rulings) ? answer.rulings : []
    for (const r of results) {
      const entry = rulings.find(x => x && typeof x === 'object' && String((x.claim ?? x.id)) === String(r.id))
      outcome.set(String(r.id), { action: r.action, reason: r.reason, ruling: r.ruling, reasoning: entry ? String(entry.reasoning || '') : '' })
    }
    return true
  }
  const ran = await round('normal', subjects)
  const stronger = subjects.filter(s => { const o = outcome.get(String(s.id)); return o && o.action === 'unchecked' && o.reason === 'stronger-look' })
  if (stronger.length) await round('risky', stronger)
  const lost = subjects.map(s => String(s.id)).filter(id => { const o = outcome.get(id); return !(o && SETTLED.includes(o.action)) })
  // Entries, not the Map: the Workflow runtime's parallel() returns plain objects, so a Map loses its methods.
  return { ran, outcome: [...outcome], lost }
}

const arb = { ran: [], lost: [], rulings: [], missing: null }
const shownCuts = []     // proposed cuts not rejected by the arbiter (sound, reported, or lost): they reach the report
const cutOutcome = new Map()  // proposed cut id -> the arbiter's outcome for it, when it ruled
const standing = []      // refuted findings the arbiter ruled standing: they join the confirmed set
const refutedBefore = refuted.length
if (refuted.length || proposedCuts.length) {
  phase('Arbiter')
  const want = [refuted.length ? 'refuted' : null, proposedCuts.length ? 'cuts' : null].filter(Boolean)
  const context = await thinCk('arbiter context', ['-C', ROOT, 'arbiter', 'context', A.feature, '--json'], `Context step for spec ${A.feature} before the arbiter`)
  const ctx = context.code === 0 && context.json ? context.json : null
  if (ctx && ctx.missing) arb.missing = String(ctx.missing)
  const usable = !!ctx && !ctx.missing && !!ARBITER_AGENT
  if (!usable) {
    arb.lost.push(...want)
    if (ctx && ctx.missing) log(`Arbiter did not run: ${ctx.missing} is missing or unusable. Run ck principles init.`)
    else if (!ctx) log('Arbiter did not run: ck arbiter context did not answer.')
    else log('Arbiter did not run: no arbiter agent is configured (arbiterAgent).')
  } else {
    await thinCk('arbiter lane open', ['-C', ROOT, 'arbiter', 'lane', 'open', A.feature, '--json'], `Lane step for spec ${A.feature}: the arbiter's ticket`)
    const subjectsOf = {
      refuted,
      cuts: proposedCuts.map(c => ({ id: String(c.id), story: c.story, title: c.title, weakness: c.weakness, saves: c.saves })),
    }
    const outs = await parallel(want.map(step => () => ruleStep(step, subjectsOf[step], ctx)))
    want.forEach((step, i) => {
      const out = { ...outs[i], outcome: new Map(outs[i].outcome || []) }
      if (out.ran) arb.ran.push(step)
      if (out.lost.length) arb.lost.push(step)
      for (const o of out.outcome.values()) if (o.ruling != null) arb.rulings.push(o.ruling)
      if (step === 'refuted') {
        for (const f of refuted) {
          const o = out.outcome.get(String(f.id))
          if (!o) continue
          if (o.action === 'confirm') standing.push({ ...f, verification: o.reasoning || o.reason })
          else if (o.action === 'keep-refuted') f.arbiter = { ruling: o.ruling, reasoning: o.reasoning }
        }
      } else {
        for (const [id, o] of out.outcome) cutOutcome.set(id, o)
      }
    })
    const standingIds = new Set(standing.map(f => String(f.id)))
    refuted.splice(0, refuted.length, ...refuted.filter(f => !standingIds.has(String(f.id))))
  }
  // A cut is listed unless the arbiter rejected it: a reported cut (it removes something PLAN.md decided) and a lost
  // one (the step did not rule, so it stands as it was, 11.12, 1.12) are both shown to me and never applied.
  // status: 'sound' (the arbiter found it sound), 'reported' (it removes something PLAN.md decided, so it is listed for my
  // decision and never called sound), 'unchecked' (no usable ruling; it stands as it was).
  for (const c of proposedCuts) {
    const o = cutOutcome.get(String(c.id))
    if (o && o.action === 'reject-cut') continue
    const status = o && o.action === 'show-cut' ? 'sound' : o && o.action === 'report' ? 'reported' : 'unchecked'
    shownCuts.push({ id: String(c.id), story: c.story, title: c.title, weakness: c.weakness, saves: c.saves,
      status, ruling: o ? o.ruling : null, reasoning: o ? o.reasoning : '' })
  }
  if (shownCuts.length) log(`${shownCuts.length} proposed cut(s) listed in review.md, not applied; awaiting your approval.`)
  if (arb.lost.length) log(`Arbiter: no usable ruling for ${arb.lost.join(', ')}; those stand as they were and the result is Needs work.`)
}
confirmed.push(...standing)

const toFix = confirmed.filter(f => !f.needsUserDecision)
const forUser = confirmed.filter(f => f.needsUserDecision)
log(`Review: ${confirmed.length} confirmed (${toFix.length} to fix, ${forUser.length} need your decision), ${refuted.length} refuted.`)

// Drift check (after Revise, only when PLAN.md exists): one arbiter call compares the revised spec with PLAN.md.
// It validates and records its rulings through `ck arbiter review --step drift`, which also updates review.md's
// Needs Your Decision and Result line; a lost step still makes that call (output null) so review.md says Needs work.
// Returns {edited, decisions}: edited when the arbiter changed a spec file, decisions for what I must decide.
async function driftCheck() {
  const none = { edited: false, decisions: [] }
  // A lost drift step still makes its ck call (output null, lostSteps = every lost step), so review.md gets the lost row
  // and the Needs work Result, as Revise and the workflow result say (11.12). ck records the lost row only when it reads
  // review.md's plan, so the call is made for every lost drift step.
  const lostDrift = async () => {
    arb.lost.push('drift')
    await arbiterReview('drift', 'normal', [], null, [...arb.lost])
    return none
  }
  const context = await thinCk('arbiter context', ['-C', ROOT, 'arbiter', 'context', A.feature, '--json'], `Context step for spec ${A.feature} before the arbiter's drift check`)
  const ctx = context.code === 0 && context.json ? context.json : null
  if (!ctx) { log('Arbiter did not run: ck arbiter context did not answer.'); return lostDrift() }
  // PLAN.md exists: `plan` is set by ck arbiter context; planLayer covers a plan with a ## Principles section.
  if (ctx.plan !== 'present' && ctx.planLayer !== 'present') return none
  if (ctx.missing) { arb.missing = String(ctx.missing); log(`Arbiter did not run: ${ctx.missing} is missing or unusable. Run ck principles init.`); return lostDrift() }
  if (!ARBITER_AGENT) { log('Arbiter did not run: no arbiter agent is configured (arbiterAgent).'); return lostDrift() }

  await thinCk('arbiter lane open', ['-C', ROOT, 'arbiter', 'lane', 'open', A.feature, '--json'], `Lane step for spec ${A.feature}: the arbiter's ticket`)
  const answer = await arbiterAsk('drift', 'normal', [], ctx)
  // Earlier lost steps go to ck now; a lost drift step is marked by ck itself from its null or unchecked output.
  let results = await arbiterReview('drift', 'normal', [], answer, [...arb.lost])
  let finalAnswer = answer
  // One risky-tier re-run for the items that ask for a stronger look (5.6, 5.7, 11.9); only items still unchecked after it are lost.
  const stronger = results ? results.filter(r => r.action === 'unchecked' && r.reason === 'stronger-look').map(r => ({ id: String(r.id) })) : []
  if (stronger.length) {
    const answer2 = await arbiterAsk('drift', 'risky', stronger, ctx)
    const results2 = await arbiterReview('drift', 'risky', stronger, answer2, [...arb.lost])
    const have = new Map(results.map(r => [String(r.id), r]))
    for (const r of results2 || []) have.set(String(r.id), r)
    // An id the risky call did not return stays as the normal tier left it (unchecked, stronger-look): it is lost.
    results = [...have.values()]
    const merged = []
    for (const src of [answer, answer2]) for (const x of (src && Array.isArray(src.rulings) ? src.rulings : [])) {
      if (!x || typeof x !== 'object') continue
      const id = String(x.claim ?? x.id)
      const isStronger = stronger.some(s => s.id === id)
      const fromRisky = src === answer2
      if (isStronger === fromRisky || !stronger.length) merged.push(x)
    }
    finalAnswer = { rulings: merged }
  }
  await thinCk('arbiter lane close', ['-C', ROOT, 'arbiter', 'lane', 'close', A.feature, '--json'], `Lane step for spec ${A.feature}: close the arbiter's ticket`)

  const rulings = finalAnswer && Array.isArray(finalAnswer.rulings) ? finalAnswer.rulings : []
  const entryOf = id => rulings.find(x => x && typeof x === 'object' && String(x.claim ?? x.id) === String(id)) || null
  if (!results) { arb.lost.push('drift'); log('Arbiter: the drift check returned no usable ruling; the result is Needs work.'); return none }
  const usable = !!answer && Array.isArray(answer.rulings)
  if (!usable || results.some(r => r.action === 'unchecked')) arb.lost.push('drift')
  else arb.ran.push('drift')
  for (const r of results) if (r.ruling != null) arb.rulings.push(r.ruling)

  const edited = results.some(r => r.action === 'apply' && !/^\s*nothing\s*$/i.test(String((entryOf(r.id) || {}).changed || 'nothing')))
  const decisions = results.filter(r => r.action === 'report').map(r => {
    const e = entryOf(r.id) || {}
    const req = e.requirement && typeof e.requirement === 'object' ? e.requirement : {}
    return { id: r.id, question: String(req.wording || e.reasoning || r.id), conflictsWith: String(req.reason || ''), reason: r.reason }
  })
  if (decisions.length) log(`Drift: ${decisions.length} item(s) that change what PLAN.md decided, for your decision: ${decisions.map(d => d.id).join(', ')}.`)
  return { edited, decisions }
}

// ---------------------------------------------------------------------------
// Revise: apply confirmed fixes and write the review record.
// ---------------------------------------------------------------------------

// The lenses reviewed the pre-revision spec. One revise agent then applies every
// fix in one pass, and a fix can quietly turn into a behaviour change that
// contradicts a criterion nobody touched (a real incident: a fix made the system
// refuse a changed body after an operator Approve, while 9.16 said re-evaluate it).
// So: snapshot the four files first, tell the reviser to check each behaviour fix
// against its governing criteria and escalate instead of deciding, and afterwards
// have a consistency check diff the result against the snapshot.
const FILE_NAMES = ['requirements.md', 'design.md', 'test-plan.md', 'tasks.md']
const SNAP = `${DIR}/.pre-revision`

phase('Revise')
let snapshot = null
if (toFix.length) {
  // Workflow scripts have no filesystem access, so a cheap agent copies the files.
  snapshot = await agent(`
Mechanical step. Do exactly this, nothing else, and edit no file.

Copy the spec files that exist into a fresh snapshot directory, so the revision that follows can be diffed against them:
1. \`rm -rf ${SNAP}\`
2. \`mkdir -p ${SNAP}\`
3. For each of ${FILE_NAMES.map(f => `${DIR}/${f}`).join(', ')}: if it exists, \`cp -p\` it into ${SNAP}/ under the same name.
4. \`ls ${SNAP}\` and return the file names it lists as "copied".`, {
    label: 'snapshot spec before revision',
    phase: 'Revise',
    effort: 'low',
    schema: {
      type: 'object',
      properties: { copied: { type: 'array', items: { type: 'string' } } },
      required: ['copied'],
    },
  })
  if (!snapshot || !(snapshot.copied || []).length) {
    log('Snapshot before revision failed; the consistency check will review the whole spec instead of a diff.')
    snapshot = null
  }
}

const GOVERNING_RULE = `**Fixes that change behaviour.** A fix changes behaviour when it changes what the system does, refuses, sends, or stores, a refusal reason, a number or limit, who may act, or the order of states. Before applying such a fix in design.md, test-plan.md, or tasks.md:
   a. Find every requirement criterion (EARS id, N.M) and every row of test-plan.md's ## Properties (P-n) that governs that behaviour, including ones the finding does not mention, and quote them to yourself. Search requirements.md for the behaviour's nouns and states (e.g. "Approve", "body changes", "hold"), not just the ids the finding names.
   b. If the fix can conform to all of them, apply it in a form that does, and cite the criterion id in the passage you write (a new test case or property names its governing criterion id).
   c. If the fix needs behaviour that differs from any of them (it would refuse what a criterion accepts or re-evaluates, add a state, change a number or an actor), do NOT apply it, and do not edit the criterion to make room for it. Choosing between the two is a product decision. Return it under "escalated": the finding id, the question (state both behaviours plainly), 2-3 options (one of them "follow criterion N.M as written" and what that means for the finding), and conflictsWith (the criterion ids and P-ids, with a short quote).
   A finding you escalate goes in "escalated" only, not in "fixed" or "notFixed".`

const FROZEN_RULE = `**Frozen spec.** First read the Status line of every task in ${DIR}/tasks.md. If any task is not Not Started, implementation has started and requirements.md and test-plan.md are the contract it is checked against. Then a fix that changes or removes existing text in requirements.md or test-plan.md (rewording, renumbering, narrowing, weakening or deleting an existing requirement, criterion, test case or property) is one you do NOT apply, whatever the finding says. Return it under "escalated" instead: the finding id, the question (for example "Change <id> although implementation has started?"), and 2-3 options: one with the proposed text verbatim, and one "leave the spec as is". It goes in "escalated" only, not in "fixed" or "notFixed". Fixes that only add (a new requirement or criterion, a new test case or property, a new task, design or tasks.md edits) are add-only and are applied as usual. When every task is Not Started, this rule does not apply.`

// Only the lens's silence is reported here. Cuts reach this prompt only as listed proposals, never as fixes (cutsNote).
const shouldExistNote = shouldExistLost || proposedCuts.length
  ? ''
  : '\n## Should-exist\nThe should-exist lens found nothing to cut. Say so in one sentence under this heading.\n'
// Each cut's status says what the arbiter found, and review.md must word it the same way: only "sound" is called sound.
const cutsNote = shownCuts.length
  ? `\n## Proposed cuts\nEach cut's status is what the arbiter found: "sound" (the arbiter found the cut sound), "reported" (the cut removes something PLAN.md decided, so it is listed for my decision and is not called sound), or "unchecked" (the arbiter did not check it, so it stands as it was). Do NOT apply any of them and do NOT edit any spec file for them. List each under "## Proposed cuts" in review.md with its story, title, weakness, what it saves and its status, marked as not applied and awaiting my approval.\n${JSON.stringify(shownCuts.map(c => ({ id: c.id, status: c.status, story: c.story, title: c.title, weakness: c.weakness, saves: c.saves })), null, 2)}\n`
  : ''
const arbiterNote = arb.missing || arb.lost.length
  ? `\n## Arbiter\n${arb.missing ? `${arb.missing} is missing or unusable, so the arbiter did not run. Name that file and the command \`ck principles init\` in this section.\n` : ''}${arb.lost.length ? `These arbiter steps returned no usable ruling: ${arb.lost.join(', ')}. Their findings and cuts stand as they were, and **Result:** must be Needs work.\n` : ''}`
  : ''

const revision = await pagent(`
You are revising a spec after adversarial review.

${BRIEF}

Spec files: ${SPEC_FILES}.

1. Apply each of these confirmed findings by editing the spec files. Keep the documents consistent with each other (if you change a criterion, update design traceability, the test plan's cases and properties, and the covering impl and test tasks). Keep the tasks.md format intact ("### Task N: Title", "- \`path\` - note").
${JSON.stringify(toFix, null, 2)}

   ${GOVERNING_RULE}

   ${FROZEN_RULE}

2. Do NOT resolve these; they need the user's decision. Leave the spec as is for them:
${JSON.stringify(forUser.map(f => ({ id: f.id, question: f.question || f.problem })), null, 2)}

3. Write ${REVIEW}:

# Spec Review: ${A.feature}

**Date:** ${A.date || ''}
**Mode:** ${MODE}
**Result:** [Ready | Ready after decisions | Needs work]  (Ready after decisions whenever "Needs Your Decision" has a row, including ones you escalated; Needs work whenever the Arbiter section below lists a step)

## Fixed
| ID | File | Severity | Problem | Fix applied |

## Needs Your Decision
| ID | Question | Options | Conflicts with | Raised by |
The items from step 2 ("adversarial review"), then every finding you escalated in step 1 ("raised while applying fixes").

## Refuted
| ID | Problem | Why it was refuted |
${JSON.stringify(refuted.map(f => ({ id: f.id, problem: f.problem, why: f.refutation, ...(f.arbiter ? { arbiterRuling: f.arbiter.reasoning } : {}) })), null, 2)}

## Unverified
${unverified.length ? JSON.stringify(unverified.map(f => ({ id: f.id, problem: f.problem })), null, 2) : 'None'}
${shouldExistNote}${cutsNote}${arbiterNote}
## Schedule
Re-run \`ck lint ${A.feature}\` from ${ROOT} after your fixes. Update the Schedule section of tasks.md from its "critical path" and "ready now" lines, and copy those two lines here.
${snapshot ? `\nDo not touch ${SNAP}/; it is the pre-revision snapshot a later check diffs against.\n` : ''}
Return the structured result.`, {
  label: 'revise spec + write review.md',
  phase: 'Revise',
  ...(toFix.length ? {} : { effort: 'low' }),
  schema: {
    type: 'object',
    properties: {
      fixed: { type: 'array', items: { type: 'string' }, description: 'ids applied' },
      notFixed: {
        type: 'array',
        items: { type: 'object', properties: { id: { type: 'string' }, reason: { type: 'string' } }, required: ['id', 'reason'] },
      },
      escalated: {
        type: 'array',
        description: 'fixes not applied because they would change behaviour a criterion or property governs',
        items: {
          type: 'object',
          properties: {
            id: { type: 'string', description: 'the finding id' },
            question: { type: 'string' },
            options: { type: 'array', items: { type: 'string' } },
            conflictsWith: { type: 'string', description: 'criterion ids / P-ids with a short quote' },
          },
          required: ['id', 'question', 'conflictsWith'],
        },
      },
      result: { type: 'string', enum: ['Ready', 'Ready after decisions', 'Needs work'] },
      schedule: { type: 'string', description: 'the ready-at-start and critical-path lines' },
      eta: ETA,
    },
    required: ['fixed', 'notFixed', 'escalated', 'result', 'schedule'],
  },
})
const escalated = (revision && revision.escalated) || []
if (escalated.length) log(`Revise: ${escalated.length} fix(es) would change governed behaviour and were raised for your decision: ${escalated.map(e => e.id).join(', ')}.`)

// Drift check: runs after Revise whether or not Revise applied fixes (only when PLAN.md exists).
const drift = await driftCheck()
// Revise fixed something only when there were confirmed fixes to apply.
const revisionFixed = toFix.length && revision && Array.isArray(revision.fixed) ? revision.fixed.length : 0

// ---------------------------------------------------------------------------
// Consistency check: re-review what the revision changed, against the criteria
// and properties. Fixes wording/traceability drift itself; behaviour conflicts
// become decisions. A pass that fixed something gets one more pass (max 2).
// ---------------------------------------------------------------------------

const CONTRADICTIONS = {
  type: 'object',
  properties: {
    contradictions: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string', description: 'C<pass>.<n>, e.g. C1.3' },
          kind: { type: 'string', enum: ['drift', 'behaviour', 'property-conflict'] },
          description: { type: 'string' },
          changedSide: { type: 'string', description: 'file:line and a quote of the changed passage' },
          otherSide: { type: 'string', description: 'file:line and a quote of the criterion, property, or passage it contradicts' },
          input: { type: 'string', description: 'for property conflicts: the input both expectations cover' },
          resolution: { type: 'string', enum: ['fixed', 'decision'] },
          fix: { type: 'string', description: 'the edit made, when resolution is fixed' },
          question: { type: 'string', description: 'the decision to put to the user, when resolution is decision' },
          options: { type: 'array', items: { type: 'string' } },
        },
        required: ['id', 'kind', 'description', 'changedSide', 'otherSide', 'resolution'],
      },
    },
    eta: ETA,
  },
  required: ['contradictions'],
}

const MAX_CONSISTENCY_PASSES = 2
const consistency = { passes: 0, fixed: [], decisions: [], lost: false }

// The check runs when Revise fixed something or the arbiter edited a spec document (Task 85).
if (revisionFixed > 0 || drift.edited) {
  phase('Consistency Check')
  const applied = revision ? revision.fixed : []
  let lastFixed = []
  for (let pass = 1; pass <= MAX_CONSISTENCY_PASSES; pass++) {
    const scope = snapshot
      ? `The revision step just edited the spec. The pre-revision copies are in ${SNAP}/ (${snapshot.copied.join(', ')}). Diff each spec file against its snapshot (\`diff -u ${SNAP}/<file> ${DIR}/<file>\`; a file with no snapshot is new, so all of it changed). Every changed passage is in scope.`
      : `There is no snapshot of the pre-revision spec, so you cannot diff (no snapshot was taken: either no fix was confirmed, so only the arbiter may have edited a spec file, or the snapshot step failed). Read all four files in full. Treat every passage the applied findings below touched as changed, if there are any.`
    const previous = pass > 1
      ? `\nThis is pass ${pass}. Pass ${pass - 1} fixed these contradictions; check its edits especially, since a fix can introduce a new contradiction:\n${JSON.stringify(lastFixed.map(c => ({ id: c.id, fix: c.fix, changedSide: c.changedSide })), null, 2)}\nDo not re-report contradictions already resolved; report only what remains or is new.\n`
      : ''
    const check = await pagent(`
You are the consistency check of a spec, run after a revision that applied many review fixes in one pass. The review lenses only saw the spec before those fixes, so nobody has checked the fixes against each other or against the criteria they did not mention. A fix that silently changes governed behaviour (for example making the system refuse something a criterion says it re-evaluates) is the defect you are here to catch.

${BRIEF}

Spec files: ${SPEC_FILES}.

${scope}

Findings the revision applied (ids): ${JSON.stringify(applied)}. Their details:
${JSON.stringify(toFix.filter(f => applied.includes(f.id)).map(f => ({ id: f.id, file: f.file, location: f.location, fix: f.fix })), null, 2)}
${previous}
Check:
1. Every changed passage in design.md, test-plan.md, and tasks.md against requirements.md's criteria (EARS ids) and test-plan.md's ## Properties: does it contradict any of them on behaviour (what the system does, refuses, sends, stores), states and their order, refusal reasons, numbers and limits, or actors (who may act)? Search requirements.md for the passage's nouns and states, not just the ids it cites.
2. Every changed criterion in requirements.md against design.md, test-plan.md (cases and properties), and tasks.md: does anything still describe the old behaviour?
3. Property conflicts: for each pair of properties/test cases over overlapping input domains (e.g. an approved send whose body changes), confirm they expect the same outcome. Two expectations that differ on the same input are a conflict: report both ids and the input.

For each contradiction, give evidence on both sides as file:line with a quote.
- **Drift** (wording, traceability, a stale reference, a number copied wrong, a test or task that lags a criterion whose meaning is clear): fix it directly in the spec files, resolution "fixed".
- **Behaviour conflict** (the two sides want different behaviour, and choosing is a product decision): do NOT edit either side. Resolution "decision", with a question that states both behaviours plainly and 2-3 options (one is "follow criterion N.M as written").
- Never resolve a conflict by editing a criterion to match a fix.

Then update ${REVIEW}: append each decision as a row to its "Needs Your Decision" table, with "found by the consistency check" in its Raised by column; if there is any decision, set its **Result:** line to "Ready after decisions" (leave "Needs work" as is). Append (or extend) a "## Consistency Check" section: pass ${pass}, one line per contradiction (id, kind, both sides, fixed or decision). If ${REVIEW} does not exist, create it with just those sections.
Do not modify or delete ${SNAP}/.
Use ids C${pass}.1, C${pass}.2, ... If you find nothing, return an empty list. Return the structured result.`, {
      label: `consistency check: pass ${pass}`,
      phase: 'Consistency Check',
      effort: 'high',
      schema: CONTRADICTIONS,
    })
    if (!check) {
      log(`Consistency check pass ${pass} failed to return; the revision is not fully checked.`)
      consistency.lost = true
      break
    }
    consistency.passes = pass
    const found = check.contradictions || []
    lastFixed = found.filter(c => c.resolution === 'fixed')
    const decided = found.filter(c => c.resolution !== 'fixed')
    consistency.fixed.push(...lastFixed)
    consistency.decisions.push(...decided)
    log(`Consistency check pass ${pass}: ${found.length} contradiction(s), ${lastFixed.length} fixed, ${decided.length} for your decision.`)
    if (!lastFixed.length) break
  }
} else {
  log('No fixes applied and the arbiter changed no spec file; skipping the consistency check.')
}

// The snapshot is removed whenever one was taken, whether or not the check ran (a revision that fixed nothing must not leave it in the spec tree).
if (snapshot) {
  await agent(`
Mechanical step. Run \`rm -rf ${SNAP}\` and nothing else. Return removed: true if ${SNAP} no longer exists.`, {
    label: 'remove pre-revision snapshot',
    phase: 'Consistency Check',
    effort: 'low',
    schema: { type: 'object', properties: { removed: { type: 'boolean' } }, required: ['removed'] },
  })
}

const byFindingId = Object.fromEntries(toFix.map(f => [f.id, f]))
const openQuestions = [
  ...forUser.map(f => ({ id: f.id, source: 'review', file: f.file, location: f.location, question: f.question || f.problem, fix: f.fix })),
  ...escalated.map(e => {
    const f = byFindingId[e.id] || {}
    return { id: e.id, source: 'revise', file: f.file || null, location: f.location || null, question: e.question, options: e.options || [], conflictsWith: e.conflictsWith, fix: f.fix || null }
  }),
  ...consistency.decisions.map(c => ({ id: c.id, source: 'consistency', file: (c.changedSide || '').split(':')[0] || null, location: c.changedSide, question: c.question || c.description, options: c.options || [], conflictsWith: c.otherSide, fix: null })),
  ...drift.decisions.map(d => ({ id: d.id, source: 'drift', file: 'requirements.md', location: null, question: d.question, options: [], conflictsWith: d.conflictsWith, fix: null })),
]

let result = revision ? revision.result : 'Needs work'
if (result === 'Ready' && openQuestions.length) result = 'Ready after decisions'
if (arb.lost.length) result = 'Needs work'

return {
  mode: MODE,
  feature: A.feature,
  specDir: DIR,
  files: MODE === 'create' ? [REQ, DES, TPL, TSK, REVIEW] : [REVIEW],
  authored: MODE === 'create'
    ? Object.fromEntries(Object.entries(authored).map(([k, v]) => [k, { summary: v.summary, assumptions: v.assumptions, concerns: v.concerns }]))
    : null,
  lensesLost,
  review: {
    result,
    fixed: revision ? revision.fixed : [],
    notFixed: revision ? revision.notFixed : toFix.map(f => ({ id: f.id, reason: 'revise step failed' })),
    escalated,
    openQuestions,
    refutedCount: refutedBefore,
    unverified: unverified.map(f => ({ id: f.id, problem: f.problem })),
    lensesLost,
    proposedCuts: shownCuts,
    arbiter: arb,
  },
  consistency,
  schedule: revision ? revision.schedule : null,
}
