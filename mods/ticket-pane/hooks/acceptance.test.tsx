import { expect, mock, test } from 'claude-code/testing'
import type { On } from 'claude-code'

import { SETTINGS } from '../lib/settings'
import { INBOX_ENV, PANE_ID, readUpdate } from './register'
import type { StationState, Update } from './register'

const C = SETTINGS.colours
const S = SETTINGS.symbols

const NOW = 1_800_000_000_000
const MIN = 60_000
const PR_URL = 'https://github.com/o/r/pull/9'

type Checks = { status: string; conclusion: string }[]

/**
 * The world beneath the Mod: a clock at NOW, a branch, one issue, a ticket PR
 * whose checks the test sets, a file system in memory, and the environment
 * the Mod sets. Every pane open and close is recorded.
 */
function world(on: On) {
  const w = {
    clock: mock.clock(on, { now: NOW }),
    branch: '5-add-search',
    files: new Map<string, string>(),
    removed: [] as string[],
    env: {} as Record<string, string | undefined>,
    pr: { url: PR_URL, checks: [] as Checks } as undefined | { url: string; checks: Checks },
    isPrDown: false,
    isGitHubDown: false,
    subjects: [] as string[],
    opens: [] as string[],
    closes: [] as string[],
  }
  const ran = (exitCode: number, stdout: string) => ({
    value: { exitCode, stdout, stderr: exitCode ? 'error' : '', isStdoutTruncated: false, isStderrTruncated: false },
  })
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.end', (_, e) => ({ sessionId: e.sessionId }))
  on('skill.prompt', (_, e) => ({ text: e.text }))
  on('prompt.submit', (_, e) => ({ text: e.text }))
  on('command.run', () => ({ text: 'engine' }))
  on('tool.call', (_, e: any) => ({
    result: { stdout: '', stderr: '', interrupted: false, ...(e.run_in_background ? { backgroundTaskId: 'task-1' } : {}) },
  }))
  on('env.set', (_, e) => {
    w.env[e.name] = e.value
    return { value: {} }
  })
  on('process.hookEnv', () => ({
    value: { CLAUDE_PLUGIN_DATA: '/data/ticket-pane', CLAUDE_CODE_SESSION_ID: 'session-1' },
  }))
  on('fs.read', (_, e) => {
    const text = w.files.get(e.path)
    if (text === undefined) throw new Error(`ENOENT: ${e.path}`)
    return { value: text }
  })
  on('fs.exists', (_, e) => ({ value: w.files.has(e.path) }))
  on('fs.write', (_, e) => {
    w.files.set(e.path, e.text)
    return { value: undefined }
  })
  on('fs.remove', (_, e) => {
    w.removed.push(e.path)
    w.files.delete(e.path)
    return { value: undefined }
  })
  on('process.run', async (_, e) => {
    if (e.argv[0] === 'git' && e.argv.includes('log')) return ran(0, w.subjects.map(s => `${Math.floor(NOW / 1000)} ${s}\n`).join(''))
    if (e.argv[0] === 'git') return ran(0, `${w.branch}\n`)
    if (e.argv[0] === 'gh' && e.argv.includes('issue')) {
      if (w.isGitHubDown) return ran(1, '')
      const labels = [{ name: 'effort:medium' }]
      return ran(0, JSON.stringify({ title: 'Add search', body: 'Search body.', labels }))
    }
    if (e.argv[0] === 'gh' && e.argv.includes('pr') && e.argv.includes('view')) {
      if (w.isPrDown || !w.pr) return ran(1, '')
      const statusCheckRollup = w.pr.checks.map(c => ({ __typename: 'CheckRun', name: 'test', ...c }))
      return ran(0, JSON.stringify({ url: w.pr.url, statusCheckRollup, comments: [] }))
    }
    return ran(1, '')
  })
  on('ui.open', (_, e) => {
    w.opens.push(e.id)
    return { value: { isPlaced: true } }
  })
  on('ui.close', (_, e) => {
    w.closes.push(e.id)
    return { value: undefined }
  })
  on('ui.toast', () => ({ value: undefined }))
  return w
}

const MEDIUM = ['architect-ticket', 'implement-ticket', 'refactor-ticket', 'unit-test-ticket', 'pr-ticket']

const PASSED = { status: 'COMPLETED', conclusion: 'SUCCESS' }
const FAILED = { status: 'COMPLETED', conclusion: 'FAILURE' }
const RUNNING = { status: 'IN_PROGRESS', conclusion: '' }

/** An update with every station before `at` done, `at` in `state`, the rest not started. */
function update(at: number, state: 'running' | 'halted' = 'running', since = NOW - 2 * MIN, route = MEDIUM): Update {
  return {
    stations: route.map((name, i) => {
      if (i < at) return { name, state: 'done' as StationState }
      if (i > at) return { name, state: 'not started' as StationState }
      return state === 'running' ? { name, state, since } : { name, state }
    }),
  }
}

/** The mailbox path the Mod set, failing the test when it set none. */
function inbox(w: ReturnType<typeof world>): string {
  const path = w.env[INBOX_ENV]
  if (!path) throw new Error(`the Mod set no ${INBOX_ENV}`)
  return path
}

/** The orchestrator's side of ADR-0029: drops raw text in the mailbox, then lets the Mod's next read run. */
async function deliverText(w: ReturnType<typeof world>, text: string) {
  w.files.set(inbox(w), text)
  await w.clock.advance(1000)
}

async function deliver(w: ReturnType<typeof world>, u: Update) {
  await deliverText(w, JSON.stringify(u))
}

async function start($: any) {
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
}

async function skill($: any, name: string, args?: string) {
  const text = args === undefined ? 'Skill text.' : `Skill text.\n\nARGUMENTS: ${args}`
  return $.skill.prompt({ skill: name, text, frontmatter: {}, source: 'userSettings' })
}

async function orchestrator($: any) {
  const command = `python3 "/Users/me/.claude/skills/tdd-ticket/orchestrator.py" run "5" "5-add-search" "medium" --acceptance "pytest"`
  return $.tool.call({ tool: 'Bash', command, run_in_background: true })
}

async function exited($: any, code: number) {
  const text =
    `<task-notification>\n<task-id>task-1</task-id>\n<status>${code ? 'failed' : 'completed'}</status>\n` +
    `<summary>Background command "Run the orchestrator" ${code ? 'failed with' : 'completed'} (exit code ${code})</summary>\n` +
    `</task-notification>`
  return $.prompt.submit({ text, origin: { kind: 'task-notification' } })
}

async function mount($: any) {
  return $.ui.mount({
    plugin: 'ticket-pane',
    surface: 'terminal',
    component: 'Pane',
    requestId: PANE_ID,
    props: {
      title: 'Ticket',
      isFocused: true,
      bodyColumns: 60,
      placement: 'dock',
      scroll: { offset: 0, bodyRows: 30 },
      view: {},
    },
  })
}

/** A session with the pane open on ticket 5, on its branch. */
async function opened($: any, on: On) {
  const w = world(on)
  await start($)
  await skill($, 'tdd-ticket', '5')
  return w
}

/** Matches the station row for `name`, in `state` when given, whatever its symbol, padding or timer. */
function rowOf(name: string, state?: string) {
  return new RegExp(`^\\S ${name} ${state === undefined ? '' : ` +${state}( {2}|$)`}`)
}

async function row(ui: any, name: string) {
  const found = await ui.find({ type: 'Text', text: rowOf(name) })
  if (!found) throw new Error(`no row for ${name}`)
  return found
}

async function rows(ui: any): Promise<string[]> {
  return (await ui.findAll({ type: 'Text', text: /^\S [a-z]+-[a-z]+ / })).map((t: any) => t.text)
}

// readUpdate

test('readUpdate reads a well-formed update', () => {
  const u = update(1)
  expect(readUpdate(JSON.stringify(u))).toEqual(u)
})

test('readUpdate keeps the stations in the order given', () => {
  const u = { stations: [{ name: 'b-ticket', state: 'done' }, { name: 'a-ticket', state: 'not started' }] }
  expect(readUpdate(JSON.stringify(u))?.stations.map(s => s.name)).toEqual(['b-ticket', 'a-ticket'])
})

test('readUpdate reads an update with every station done', () => {
  const u = update(MEDIUM.length)
  expect(readUpdate(JSON.stringify(u))).toEqual(u)
})

test('readUpdate reads a halted station with no start time', () => {
  const u = update(2, 'halted')
  expect(readUpdate(JSON.stringify(u))).toEqual(u)
})

test('readUpdate drops a start time on a station that is not running', () => {
  const text = JSON.stringify({ stations: [{ name: 'a-ticket', state: 'done', since: NOW }] })
  expect(readUpdate(text)).toEqual({ stations: [{ name: 'a-ticket', state: 'done' }] })
})

test('readUpdate ignores keys it does not know', () => {
  const text = JSON.stringify({ ticket: 5, stations: [{ name: 'a-ticket', state: 'done', note: 'x' }] })
  expect(readUpdate(text)).toEqual({ stations: [{ name: 'a-ticket', state: 'done' }] })
})

test('readUpdate gives undefined for empty text', () => {
  expect(readUpdate('')).toBeUndefined()
})

test('readUpdate gives undefined for broken JSON', () => {
  expect(readUpdate('{"stations": [')).toBeUndefined()
})

test('readUpdate gives undefined for JSON that is not an object', () => {
  expect(readUpdate('[]')).toBeUndefined()
})

test('readUpdate gives undefined when stations is missing', () => {
  expect(readUpdate('{}')).toBeUndefined()
})

test('readUpdate gives undefined for an empty station list', () => {
  expect(readUpdate('{"stations": []}')).toBeUndefined()
})

test('readUpdate gives undefined for a station with no name', () => {
  expect(readUpdate(JSON.stringify({ stations: [{ state: 'done' }] }))).toBeUndefined()
})

test('readUpdate gives undefined for a station with an empty name', () => {
  expect(readUpdate(JSON.stringify({ stations: [{ name: '', state: 'done' }] }))).toBeUndefined()
})

test('readUpdate gives undefined for a state it does not know', () => {
  expect(readUpdate(JSON.stringify({ stations: [{ name: 'a-ticket', state: 'next' }] }))).toBeUndefined()
})

test('readUpdate gives undefined for a running station with no start time', () => {
  expect(readUpdate(JSON.stringify({ stations: [{ name: 'a-ticket', state: 'running' }] }))).toBeUndefined()
})

test('readUpdate gives undefined for a running station whose start time is not a number', () => {
  expect(readUpdate(JSON.stringify({ stations: [{ name: 'a-ticket', state: 'running', since: 'now' }] }))).toBeUndefined()
})

test('readUpdate gives undefined for two running stations', () => {
  const stations = [
    { name: 'a-ticket', state: 'running', since: NOW },
    { name: 'b-ticket', state: 'running', since: NOW },
  ]
  expect(readUpdate(JSON.stringify({ stations }))).toBeUndefined()
})

test('readUpdate gives undefined for two stations with one name', () => {
  const stations = [{ name: 'a-ticket', state: 'done' }, { name: 'a-ticket', state: 'not started' }]
  expect(readUpdate(JSON.stringify({ stations }))).toBeUndefined()
})

// The mailbox

test('the session start names a mailbox in the environment', async ($, on) => {
  const w = world(on)
  await start($)
  expect(inbox(w)).toBeTruthy()
})

test('the session start deletes a mailbox file left from before', async ($, on) => {
  const w = world(on)
  await start($)
  w.files.set(inbox(w), JSON.stringify(update(1)))
  await start($)
  expect(w.files.has(inbox(w))).toBe(false)
})

test('the Mod deletes the mailbox file once it reads an update', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  expect(w.files.has(inbox(w))).toBe(false)
})

test('the Mod deletes a mailbox file it could not read as an update', async ($, on) => {
  const w = await opened($, on)
  await deliverText(w, 'not json')
  expect(w.files.has(inbox(w))).toBe(false)
})

test('the session ending deletes the mailbox file', async ($, on) => {
  const w = await opened($, on)
  const path = inbox(w)
  w.files.set(path, JSON.stringify(update(1)))
  await $.session.end({ reason: 'logout', sessionId: 's' })
  expect(w.files.has(path)).toBe(false)
})

// Behaviour 1: before the first update

test('the progress view before any update shows no stations', async ($, on) => {
  await opened($, on)
  const ui = await mount($)
  await ui.press({ key: 'Show progress' })
  expect(await rows(ui)).toEqual([])
  await ui.unmount()
})

test('the progress view before any update still shows the CI row', async ($, on) => {
  const w = await opened($, on)
  w.pr!.checks = [PASSED]
  await w.clock.advance(5000)
  const ui = await mount($)
  await ui.press({ key: 'Show progress' })
  expect(await ui.find({ type: 'Text', text: 'CI green' })).toBeDefined()
  await ui.unmount()
})

test('a station commit on the branch does not show a station as done', async ($, on) => {
  const w = await opened($, on)
  w.subjects = ['feat: #5 implement green', 'feat: #5 architect red']
  await w.clock.advance(5000)
  const ui = await mount($)
  expect(await ui.find({ type: 'Markdown' })).toBeDefined()
  await ui.unmount()
})

test('a station skill started by hand does not show as running', async ($, on) => {
  const w = await opened($, on)
  await skill($, 'implement-ticket', '5')
  await w.clock.advance(5000)
  const ui = await mount($)
  await ui.press({ key: 'Show progress' })
  expect(await rows(ui)).toEqual([])
  await ui.unmount()
})

// Behaviour 3: the first update

test('the first update switches the pane to the progress view', async ($, on) => {
  const w = await opened($, on)
  const ui = await mount($)
  await deliver(w, update(1))
  expect(await ui.find({ type: 'Button', key: 'Show ticket' })).toBeDefined()
  await ui.unmount()
})

test('the progress view draws the stations in the order the update lists them', async ($, on) => {
  const w = await opened($, on)
  const route = ['pr-ticket', 'execute-ticket', 'review-diff']
  await deliver(w, update(0, 'running', NOW, route))
  const ui = await mount($)
  expect((await rows(ui)).map(r => r.split(/\s+/)[1])).toEqual(route)
  await ui.unmount()
})

test('each station row shows the state the update gave it', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  const ui = await mount($)
  const states = await Promise.all(
    [['architect-ticket', 'done'], ['implement-ticket', 'running'], ['refactor-ticket', 'not started']].map(
      async ([name, state]) => Boolean(await ui.find({ type: 'Text', text: rowOf(name, state) })),
    ),
  )
  expect(states).toEqual([true, true, true])
  await ui.unmount()
})

test('the running station shows a timer from its start time', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1, 'running', NOW - 3 * MIN))
  const ui = await mount($)
  expect((await row(ui, 'implement-ticket')).text).toMatch(/ {2}3m 01s$/)
  await ui.unmount()
})

test('the running timer counts up between updates', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1, 'running', NOW))
  const ui = await mount($)
  await w.clock.advance(4000)
  expect((await row(ui, 'implement-ticket')).text).toMatch(/ {2}0m 05s$/)
  await ui.unmount()
})

test('a done station shows no timer', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  const ui = await mount($)
  expect((await row(ui, 'architect-ticket')).text).toMatch(/done$/)
  await ui.unmount()
})

test('a not-started station shows no timer', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  const ui = await mount($)
  expect((await row(ui, 'refactor-ticket')).text).toMatch(/not started$/)
  await ui.unmount()
})

test('a done station draws its symbol in the done colour', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  const ui = await mount($)
  const r = await row(ui, 'architect-ticket')
  expect([r.text.startsWith(`${S.done} `), r.props.color]).toEqual([true, C.done])
  await ui.unmount()
})

test('a running station draws a spinner frame in the running colour', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  const ui = await mount($)
  const r = await row(ui, 'implement-ticket')
  expect([S.spinner.includes(r.text[0]), r.props.color]).toEqual([true, C.running])
  await ui.unmount()
})

test('a not-started station draws the idle symbol dim', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  const ui = await mount($)
  const r = await row(ui, 'refactor-ticket')
  expect([r.text.startsWith(`${S.idle} `), r.props.dimColor]).toEqual([true, true])
  await ui.unmount()
})

test('the header counts done stations out of the update', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(2))
  const ui = await mount($)
  expect(await ui.find({ type: 'Text', text: '2 of 5' })).toBeDefined()
  await ui.unmount()
})

// Behaviour 4 and 6: later updates replace the picture

test('a later update replaces the stations the pane held', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  await deliver(w, update(0, 'running', NOW, ['execute-ticket', 'review-diff']))
  const ui = await mount($)
  expect((await rows(ui)).map(r => r.split(/\s+/)[1])).toEqual(['execute-ticket', 'review-diff'])
  await ui.unmount()
})

test('an update with the next station running moves the timer to it', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1, 'running', NOW - 9 * MIN))
  await deliver(w, update(2, 'running', NOW))
  const ui = await mount($)
  expect((await row(ui, 'refactor-ticket')).text).toMatch(/running {2}0m 0\ds$/)
  await ui.unmount()
})

test('a resumed run restarts the timer from its new start time', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1, 'halted'))
  await deliver(w, update(1, 'running', NOW))
  const ui = await mount($)
  expect((await row(ui, 'implement-ticket')).text).toMatch(/running {2}0m 0\ds$/)
  await ui.unmount()
})

test('a mailbox file that is not an update keeps the stations the pane held', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  await deliverText(w, '{"stations": "broken"}')
  const ui = await mount($)
  expect(await ui.find({ type: 'Text', text: rowOf('implement-ticket', 'running') })).toBeDefined()
  await ui.unmount()
})

// Behaviour 5: a halt

test('a halted station shows as halted', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1, 'halted'))
  const ui = await mount($)
  expect(await ui.find({ type: 'Text', text: rowOf('implement-ticket', 'halted') })).toBeDefined()
  await ui.unmount()
})

test('a halted station draws the halted symbol in the halted colour', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1, 'halted'))
  const ui = await mount($)
  const r = await row(ui, 'implement-ticket')
  expect([r.text.startsWith(`${S.halted} `), r.props.color]).toEqual([true, C.halted])
  await ui.unmount()
})

test('a halted station shows no timer', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1, 'halted'))
  const ui = await mount($)
  expect((await row(ui, 'implement-ticket')).text).toMatch(/halted$/)
  await ui.unmount()
})

// Behaviour 7: the finish

test('a finished run shows every station done', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(MEDIUM.length))
  const ui = await mount($)
  expect(await ui.find({ type: 'Text', text: '5 of 5' })).toBeDefined()
  await ui.unmount()
})

// The orchestrator's exit

test('an orchestrator that exits with a station running shows it halted', async ($, on) => {
  const w = await opened($, on)
  await orchestrator($)
  await deliver(w, update(1))
  await exited($, 3)
  const ui = await mount($)
  expect(await ui.find({ type: 'Text', text: rowOf('implement-ticket', 'halted') })).toBeDefined()
  await ui.unmount()
})

test('an orchestrator that exits 0 with a station still running shows it halted', async ($, on) => {
  const w = await opened($, on)
  await orchestrator($)
  await deliver(w, update(1))
  await exited($, 0)
  const ui = await mount($)
  expect(await ui.find({ type: 'Text', text: rowOf('implement-ticket', 'halted') })).toBeDefined()
  await ui.unmount()
})

test('an orchestrator that exits after its last update leaves every station done', async ($, on) => {
  const w = await opened($, on)
  await orchestrator($)
  await deliver(w, update(MEDIUM.length))
  await exited($, 0)
  const ui = await mount($)
  expect(await ui.find({ type: 'Text', text: '5 of 5' })).toBeDefined()
  await ui.unmount()
})

test('an orchestrator exit reads an update still in the mailbox before marking the halt', async ($, on) => {
  const w = await opened($, on)
  await orchestrator($)
  await deliver(w, update(1))
  w.files.set(inbox(w), JSON.stringify(update(2)))
  await exited($, 3)
  const ui = await mount($)
  expect(await ui.find({ type: 'Text', text: rowOf('refactor-ticket', 'halted') })).toBeDefined()
  await ui.unmount()
})

test('an orchestrator exit leaves the stations before the running one done', async ($, on) => {
  const w = await opened($, on)
  await orchestrator($)
  await deliver(w, update(2))
  await exited($, 3)
  const ui = await mount($)
  expect(await ui.find({ type: 'Text', text: rowOf('implement-ticket', 'done') })).toBeDefined()
  await ui.unmount()
})

test('an orchestrator run in the foreground is not watched for its exit', async ($, on) => {
  const w = await opened($, on)
  const command = `python3 "/x/orchestrator.py" run "5" "5-add-search" "medium"`
  await $.tool.call({ tool: 'Bash', command, run_in_background: false })
  await deliver(w, update(1))
  await exited($, 3)
  const ui = await mount($)
  expect(await ui.find({ type: 'Text', text: rowOf('implement-ticket', 'running') })).toBeDefined()
  await ui.unmount()
})

// State in memory for the session

test('an update that arrives before the pane opens shows when it opens', async ($, on) => {
  const w = world(on)
  await start($)
  await deliver(w, update(2))
  await skill($, 'tdd-ticket', '5')
  const ui = await mount($)
  expect(await ui.find({ type: 'Text', text: rowOf('refactor-ticket', 'running') })).toBeDefined()
  await ui.unmount()
})

test('the pane opens on the progress view when it already holds stations', async ($, on) => {
  const w = world(on)
  await start($)
  await deliver(w, update(1))
  await skill($, 'tdd-ticket', '5')
  const ui = await mount($)
  expect(await ui.find({ type: 'Button', key: 'Show ticket' })).toBeDefined()
  await ui.unmount()
})

test('the pane on another ticket shows the stations it holds', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  await skill($, 'tdd-ticket', '6')
  const ui = await mount($)
  expect(await ui.find({ type: 'Text', text: rowOf('implement-ticket', 'running') })).toBeDefined()
  await ui.unmount()
})

test('the session ending drops the stations the pane held', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  await $.session.end({ reason: 'clear', sessionId: 's' })
  await skill($, 'tdd-ticket', '5')
  const ui = await mount($)
  await ui.press({ key: 'Show progress' })
  expect(await rows(ui)).toEqual([])
  await ui.unmount()
})

// Behaviour 8: CI

test('CI shows green when every check passed', async ($, on) => {
  const w = await opened($, on)
  w.pr!.checks = [PASSED, PASSED]
  await deliver(w, update(1))
  await w.clock.advance(5000)
  const ui = await mount($)
  expect((await ui.find({ type: 'Text', text: 'CI green' }))?.props.color).toBe(C.done)
  await ui.unmount()
})

test('CI shows red once a check failed and none runs', async ($, on) => {
  const w = await opened($, on)
  w.pr!.checks = [PASSED, FAILED]
  await deliver(w, update(1))
  await w.clock.advance(5000)
  const ui = await mount($)
  expect((await ui.find({ type: 'Text', text: 'CI red' }))?.props.color).toBe(C.halted)
  await ui.unmount()
})

test('CI shows running while a check runs, even after one failed', async ($, on) => {
  const w = await opened($, on)
  w.pr!.checks = [FAILED, RUNNING]
  await deliver(w, update(1))
  await w.clock.advance(5000)
  const ui = await mount($)
  expect((await ui.find({ type: 'Text', text: 'CI running' }))?.props.color).toBe(C.waiting)
  await ui.unmount()
})

test('CI shows unavailable, dim, when the head commit has no checks', async ($, on) => {
  const w = await opened($, on)
  w.pr!.checks = []
  await deliver(w, update(1))
  await w.clock.advance(5000)
  const ui = await mount($)
  expect((await ui.find({ type: 'Text', text: 'CI unavailable' }))?.props.dimColor).toBe(true)
  await ui.unmount()
})

test('CI shows unavailable when there is no ticket PR', async ($, on) => {
  const w = await opened($, on)
  w.pr = undefined
  await deliver(w, update(1))
  await w.clock.advance(5000)
  const ui = await mount($)
  expect(await ui.find({ type: 'Text', text: 'CI unavailable' })).toBeDefined()
  await ui.unmount()
})

test('CI shows unavailable when GitHub cannot be reached', async ($, on) => {
  const w = await opened($, on)
  w.pr!.checks = [PASSED]
  await w.clock.advance(5000)
  w.isPrDown = true
  await deliver(w, update(1))
  await w.clock.advance(5000)
  const ui = await mount($)
  expect(await ui.find({ type: 'Text', text: 'CI unavailable' })).toBeDefined()
  await ui.unmount()
})

test('the CI row links the ticket PR beside the CI state', async ($, on) => {
  const w = await opened($, on)
  w.pr!.checks = [PASSED]
  await deliver(w, update(1))
  await w.clock.advance(5000)
  const ui = await mount($)
  expect((await ui.find({ type: 'Link' }))?.props.href).toBe(PR_URL)
  await ui.unmount()
})

test('the CI row shows no PR link when there is no ticket PR', async ($, on) => {
  const w = await opened($, on)
  w.pr = undefined
  await deliver(w, update(1))
  await w.clock.advance(5000)
  const ui = await mount($)
  expect(await ui.find({ type: 'Link' })).toBeUndefined()
  await ui.unmount()
})

test('red CI leaves a done station done', async ($, on) => {
  const w = await opened($, on)
  w.pr!.checks = [FAILED]
  await deliver(w, update(2))
  await w.clock.advance(5000)
  const ui = await mount($)
  expect(await ui.find({ type: 'Text', text: rowOf('implement-ticket', 'done') })).toBeDefined()
  await ui.unmount()
})

test('running CI leaves a done station done', async ($, on) => {
  const w = await opened($, on)
  w.pr!.checks = [RUNNING]
  await deliver(w, update(2))
  await w.clock.advance(5000)
  const ui = await mount($)
  expect(await ui.find({ type: 'Text', text: rowOf('implement-ticket', 'done') })).toBeDefined()
  await ui.unmount()
})

test('the progress view shows no commit subject', async ($, on) => {
  const w = await opened($, on)
  w.subjects = ['feat: #5 implement green']
  await deliver(w, update(2))
  await w.clock.advance(5000)
  const ui = await mount($)
  expect(await ui.find({ type: 'Text', text: 'feat: #5 implement green' })).toBeUndefined()
  await ui.unmount()
})

// What stays as it was, on the progress view

test('the flip key shows the ticket view from the progress view', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  const ui = await mount($)
  await ui.press({ key: 'Show ticket' })
  expect(await ui.find({ type: 'Markdown' })).toBeDefined()
  await ui.unmount()
})

test('a flip back to the ticket view stays after the next update', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  const ui = await mount($)
  await ui.press({ key: 'Show ticket' })
  await deliver(w, update(2))
  expect(await ui.find({ type: 'Markdown' })).toBeDefined()
  await ui.unmount()
})

test('the progress view keeps the ticket title in bold', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  const ui = await mount($)
  expect((await ui.find({ type: 'Text', text: 'Add search' }))?.props.bold).toBe(true)
  await ui.unmount()
})

test('the progress view shows the unreachable line in the warning colour', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  w.isGitHubDown = true
  await skill($, 'tdd-ticket', '5')
  const ui = await mount($)
  const line = await ui.find({ type: 'Text', text: "Couldn't reach GitHub. Showing the last copy." })
  expect(line?.props.color).toBe(C.warning)
  await ui.unmount()
})

test('the progress view shows the off-branch line in the warning colour', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  w.branch = 'main'
  await w.clock.advance(5000)
  const ui = await mount($)
  expect((await ui.find({ type: 'Text', text: 'Off its branch: on main.' }))?.props.color).toBe(C.warning)
  await ui.unmount()
})
