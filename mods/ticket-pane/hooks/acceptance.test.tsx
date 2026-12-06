import { expect, mock, test } from 'claude-code/testing'
import type { On } from 'claude-code'

import { SETTINGS } from '../lib/settings'
import { formatElapsed, PANE_ID, readProgress } from './register'
import type { ProgressInput } from './register'

// #104 acceptance: progress view colours, timer and header.

const NOW = 1_800_000_000_000
const MIN = 60_000
const HOUR = 60 * MIN
const PR_URL = 'https://github.com/o/r/pull/9'
const C = SETTINGS.colours
const S = SETTINGS.symbols

type Checks = 'pending' | 'passing' | 'failing'
type Commit = { subject: string; at: number }

/** Answers `git log` for any `--format`/`--pretty` the pane asks, from commits newest first. */
function gitLog(argv: readonly string[], commits: readonly Commit[]): string {
  const fmtArg = argv.find(a => a.startsWith('--format=') || a.startsWith('--pretty='))
  const fmt = (fmtArg ?? '--format=%s').replace(/^--(format|pretty)=(tformat:|format:)?/, '')
  const nArg = argv.find(a => /^-n?\d+$/.test(a) || a.startsWith('--max-count='))
  const n = nArg ? Number(nArg.replace(/^(-n?|--max-count=)/, '')) : Infinity
  return commits
    .slice(0, n)
    .map((c, i) =>
      fmt
        .replace(/%x([0-9a-fA-F]{2})/g, (_, h) => String.fromCharCode(parseInt(h, 16)))
        .replace(/%n/g, '\n')
        .replace(/%[ca]t/g, String(Math.floor(c.at / 1000)))
        .replace(/%[ca]I/g, new Date(c.at).toISOString())
        .replace(/%H/g, String(i).padStart(40, 'a'))
        .replace(/%h/g, String(i).padStart(7, 'a'))
        .replace(/%s/g, c.subject),
    )
    .map(line => `${line}\n`)
    .join('')
}

function world(on: On) {
  const w = {
    branch: '5-add-search',
    issues: {
      5: { title: 'Add search', body: 'Body.', labels: ['effort:medium'] },
      7: { title: 'No label', body: 'Body.', labels: [] as string[] },
    } as Record<number, { title: string; body: string; labels: string[] }>,
    // Commits on the branch and not on main, newest first.
    commits: [] as Commit[],
    pr: { url: PR_URL, comments: [] } as undefined | { url: string; checks?: Checks; comments: string[] },
  }
  const ran = (exitCode: number, stdout: string) => ({
    value: { exitCode, stdout, stderr: exitCode ? 'error' : '', isStdoutTruncated: false, isStderrTruncated: false },
  })
  const rollup = (checks?: Checks) =>
    checks === undefined
      ? []
      : [
          {
            __typename: 'CheckRun',
            name: 'test',
            status: checks === 'pending' ? 'IN_PROGRESS' : 'COMPLETED',
            conclusion: checks === 'pending' ? '' : checks === 'passing' ? 'SUCCESS' : 'FAILURE',
          },
        ]
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('skill.prompt', (_, e) => ({ text: e.text }))
  on('prompt.submit', (_, e) => ({ text: e.text }))
  on('tool.call', (_, e: any) => ({
    result: { stdout: '', stderr: '', interrupted: false, ...(e.run_in_background ? { backgroundTaskId: 'task-1' } : {}) },
  }))
  on('process.run', (_, e) => {
    if (e.argv[0] === 'git' && e.argv.includes('log')) return ran(0, gitLog(e.argv, w.commits))
    if (e.argv[0] === 'git') return ran(0, w.branch ? `${w.branch}\n` : '')
    if (e.argv[0] === 'gh' && e.argv.includes('issue')) {
      const issue = w.issues[Number(e.argv.find(a => /^\d+$/.test(a)))]
      if (!issue) return ran(1, '')
      return ran(0, JSON.stringify({ ...issue, labels: issue.labels.map(name => ({ name })) }))
    }
    if (e.argv[0] === 'gh' && e.argv.includes('pr')) {
      if (!w.pr) return ran(1, '')
      const { url, checks, comments } = w.pr
      return ran(0, JSON.stringify({ url, statusCheckRollup: rollup(checks), comments: comments.map(body => ({ body })) }))
    }
    return ran(1, '')
  })
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.close', () => ({ value: undefined }))
  on('ui.toast', () => ({ value: undefined }))
  return w
}

/** A clock at NOW, the world on ticket `n`'s branch with an open PR, and `ready` to start the session and open the pane. */
function open($: any, on: On, n = 5) {
  const clock = mock.clock(on, { now: NOW })
  const w = world(on)
  if (n !== 5) w.branch = `${n}-other`
  const ready = async () => {
    await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
    await $.skill.prompt({ skill: 'tdd-ticket', text: `Skill text.\n\nARGUMENTS: ${n}`, frontmatter: {}, source: 'userSettings' })
  }
  return { clock, w, ready }
}

async function orchestrator($: any, n = 5) {
  const command = `python3 "/Users/me/.claude/skills/tdd-ticket/orchestrator.py" run "${n}" "${n}-add-search" "medium"`
  return $.tool.call({ tool: 'Bash', command, run_in_background: true })
}

async function exited($: any, code: number) {
  const text =
    `<task-notification>\n<task-id>task-1</task-id>\n<status>failed</status>\n` +
    `<summary>Background command "Run the orchestrator" failed with (exit code ${code})</summary>\n</task-notification>`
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
      scroll: { offset: 0, bodyRows: 40 },
      view: {},
    },
  })
}

/** The station row for `name`, failing the test when it isn't drawn. */
async function row(ui: any, name: string) {
  const found = await ui.find({ type: 'Text', text: new RegExp(`^\\S ${name} `) })
  if (!found) throw new Error(`no row for ${name}`)
  return found
}

const MEDIUM_ROUTE = ['architect-ticket', 'implement-ticket', 'refactor-ticket', 'unit-test-ticket', 'pr-ticket']

/** The bar cell for `name`, by its place on the medium route; undefined when the bar isn't drawn. */
async function cell(ui: any, name: string) {
  const cells = await ui.findAll({ type: 'Text', text: /^[█░]$/ })
  return cells[MEDIUM_ROUTE.indexOf(name)]
}

const ARCHITECT: Commit = { subject: 'feat: #5 architect red', at: NOW - HOUR }
const GREEN: Commit = { subject: 'feat: #5 implement green', at: NOW - 4 * MIN - 12_000 }

// formatElapsed

test('formatElapsed shows seconds under a minute as 0m and two digits', () => {
  expect(formatElapsed(42_000)).toBe('0m 42s')
})

test('formatElapsed pads seconds to two digits', () => {
  expect(formatElapsed(4 * MIN + 5_000)).toBe('4m 05s')
})

test('formatElapsed keeps minutes and seconds just under an hour', () => {
  expect(formatElapsed(HOUR - 1)).toBe('59m 59s')
})

test('formatElapsed switches to hours and minutes at an hour', () => {
  expect(formatElapsed(HOUR)).toBe('1h 00m')
})

test('formatElapsed pads minutes to two digits past an hour and drops the seconds', () => {
  expect(formatElapsed(HOUR + 3 * MIN + 59_000)).toBe('1h 03m')
})

test('formatElapsed keeps counting hours past a day', () => {
  expect(formatElapsed(27 * HOUR)).toBe('27h 00m')
})

test('formatElapsed rounds a partial second down', () => {
  expect(formatElapsed(999)).toBe('0m 00s')
})

test('formatElapsed reads a negative time as zero', () => {
  expect(formatElapsed(-5_000)).toBe('0m 00s')
})

// readProgress: timers, checks and the newest subject

const MEDIUM: ProgressInput = { number: 5, level: 'medium', subjects: ['feat: #5 architect red'], newestCommitAt: NOW - HOUR }

function station(input: ProgressInput, name: string) {
  return readProgress(input).stations.find(s => s.name === name)
}

test('readProgress times a running station from its run start when the run started after the newest commit', () => {
  const input = { ...MEDIUM, run: { kind: 'orchestrator', isAlive: true, startedAt: NOW } } as const
  expect(station(input, 'implement-ticket')?.since).toBe(NOW)
})

test('readProgress times a running station from the newest commit when it landed after the run started', () => {
  const input = { ...MEDIUM, newestCommitAt: NOW, run: { kind: 'orchestrator', isAlive: true, startedAt: NOW - HOUR } } as const
  expect(station(input, 'implement-ticket')?.since).toBe(NOW)
})

test('readProgress times a by-hand run from when this session started it', () => {
  const input = { ...MEDIUM, run: { kind: 'by-hand', station: 'implement-ticket', startedAt: NOW } } as const
  expect(station(input, 'implement-ticket')?.since).toBe(NOW)
})

test('readProgress times a station waiting on CI from the newest commit', () => {
  const input: ProgressInput = {
    ...MEDIUM,
    subjects: ['feat: #5 implement green', 'feat: #5 architect red'],
    newestCommitAt: NOW - MIN,
    pr: { url: PR_URL, checks: 'pending', commentHeads: [] },
    run: { kind: 'orchestrator', isAlive: true, startedAt: NOW },
  }
  expect(station(input, 'implement-ticket')?.since).toBe(NOW - MIN)
})

test('readProgress passes the PR checks through', () => {
  expect(readProgress({ ...MEDIUM, pr: { url: PR_URL, checks: 'failing', commentHeads: [] } }).checks).toBe('failing')
})

test('readProgress gives the newest subject', () => {
  expect(readProgress({ ...MEDIUM, subjects: ['docs: tidy', 'feat: #5 architect red'] }).newestSubject).toBe('docs: tidy')
})

// Settings

test('every colour in the settings is six-digit hex', () => {
  for (const colour of Object.values(C)) expect(colour).toMatch(/^#[0-9a-fA-F]{6}$/)
})

test('every row symbol in the settings is one character', () => {
  for (const symbol of [S.done, S.failed, S.idle, ...S.spinner]) expect([...symbol]).toHaveLength(1)
})

// Station rows

test('a done station draws its symbol in the done colour', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [ARCHITECT]
  await ready()
  const ui = await mount($)
  const r = await row(ui, 'architect-ticket')
  expect([r.text.startsWith(`${S.done} `), r.props.color]).toEqual([true, C.done])
  await ui.unmount()
})

test('a failed station draws its symbol in the failed colour', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [GREEN, ARCHITECT]
  w.pr = { url: PR_URL, checks: 'failing', comments: [] }
  await ready()
  const ui = await mount($)
  const r = await row(ui, 'implement-ticket')
  expect([r.text.startsWith(`${S.failed} `), r.props.color]).toEqual([true, C.failed])
  await ui.unmount()
})

test('a station waiting on CI draws a spinner frame in the waiting colour', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [GREEN, ARCHITECT]
  w.pr = { url: PR_URL, checks: 'pending', comments: [] }
  await ready()
  const ui = await mount($)
  const r = await row(ui, 'implement-ticket')
  expect([S.spinner.includes(r.text[0]), r.props.color]).toEqual([true, C.waiting])
  await ui.unmount()
})

test('a running station draws a spinner frame in the running colour', async ($, on) => {
  const { clock, w, ready } = open($, on)
  w.commits = [ARCHITECT]
  await ready()
  await orchestrator($)
  const ui = await mount($)
  await clock.advance(1000)
  const r = await row(ui, 'implement-ticket')
  expect([S.spinner.includes(r.text[0]), r.props.color]).toEqual([true, C.running])
  await ui.unmount()
})

test('a next station draws the idle symbol in the next colour', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [ARCHITECT]
  await ready()
  const ui = await mount($)
  const r = await row(ui, 'implement-ticket')
  expect([r.text.startsWith(`${S.idle} `), r.props.color]).toEqual([true, C.next])
  await ui.unmount()
})

test('a not-started station draws the idle symbol dim', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [ARCHITECT]
  await ready()
  const ui = await mount($)
  const r = await row(ui, 'pr-ticket')
  expect([r.text.startsWith(`${S.idle} `), r.props.dimColor]).toEqual([true, true])
  await ui.unmount()
})

test('a not-started station has no colour of its own', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [ARCHITECT]
  await ready()
  const ui = await mount($)
  expect((await row(ui, 'pr-ticket')).props.color).toBeUndefined()
  await ui.unmount()
})

test('station names are padded so the state words line up', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [ARCHITECT]
  await ready()
  const ui = await mount($)
  expect((await row(ui, 'pr-ticket')).text).toBe(`${S.idle} ${'pr-ticket'.padEnd('architect-ticket'.length)}  not started`)
  await ui.unmount()
})

test('the spinner turns each second', async ($, on) => {
  const { clock, w, ready } = open($, on)
  w.commits = [ARCHITECT]
  await ready()
  await orchestrator($)
  const ui = await mount($)
  await clock.advance(1000)
  const before = (await row(ui, 'implement-ticket')).text[0]
  await clock.advance(1000)
  expect((await row(ui, 'implement-ticket')).text[0]).not.toBe(before)
  await ui.unmount()
})

// Timers

test('a running row times from when this session started the orchestrator', async ($, on) => {
  const { clock, w, ready } = open($, on)
  w.commits = [ARCHITECT]
  await ready()
  await orchestrator($)
  const ui = await mount($)
  await clock.advance(4 * MIN + 12_000)
  expect((await row(ui, 'implement-ticket')).text).toMatch(/running {2}4m 12s$/)
  await ui.unmount()
})

test('a running row times from a commit that landed after the run started', async ($, on) => {
  const { clock, w, ready } = open($, on)
  w.commits = [ARCHITECT]
  await ready()
  await orchestrator($)
  const ui = await mount($)
  await clock.advance(MIN)
  w.commits = [{ subject: 'docs: note', at: NOW + MIN }, ARCHITECT]
  await clock.advance(MIN + 12_000)
  expect((await row(ui, 'implement-ticket')).text).toMatch(/running {2}1m 12s$/)
  await ui.unmount()
})

test('a running row counts up each second between reads', async ($, on) => {
  const { clock, w, ready } = open($, on)
  w.commits = [ARCHITECT]
  await ready()
  await orchestrator($)
  const ui = await mount($)
  await clock.advance(6_000)
  expect((await row(ui, 'implement-ticket')).text).toMatch(/running {2}0m 06s$/)
  await ui.unmount()
})

test('a station started by hand times from when its skill started', async ($, on) => {
  const { clock, w, ready } = open($, on)
  w.commits = [ARCHITECT]
  await ready()
  await $.skill.prompt({ skill: 'implement-ticket', text: 'Skill text.\n\nARGUMENTS: 5', frontmatter: {}, source: 'userSettings' })
  const ui = await mount($)
  await clock.advance(42_000)
  expect((await row(ui, 'implement-ticket')).text).toMatch(/running {2}0m 42s$/)
  await ui.unmount()
})

test('a row waiting on CI times from the newest commit', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [GREEN, ARCHITECT]
  w.pr = { url: PR_URL, checks: 'pending', comments: [] }
  await ready()
  const ui = await mount($)
  expect((await row(ui, 'implement-ticket')).text).toMatch(/waiting on CI {2}4m 12s$/)
  await ui.unmount()
})

test('a station run outside this session shows as next with no timer', async ($, on) => {
  const { clock, w, ready } = open($, on)
  w.commits = [ARCHITECT]
  await ready()
  const ui = await mount($)
  await clock.advance(5000)
  expect((await row(ui, 'implement-ticket')).text).toMatch(/ {2}next$/)
  await ui.unmount()
})

test('a failed row shows no timer', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [GREEN, ARCHITECT]
  w.pr = { url: PR_URL, checks: 'failing', comments: [] }
  await ready()
  const ui = await mount($)
  expect((await row(ui, 'implement-ticket')).text).toMatch(/ {2}failed$/)
  await ui.unmount()
})

test('a running row shows no timer when the branch has no commits of its own', async ($, on) => {
  const { clock, w, ready } = open($, on)
  w.pr = undefined
  await ready()
  await orchestrator($)
  const ui = await mount($)
  await ui.press({ key: 'Show progress' })
  await clock.advance(1000)
  expect((await row(ui, 'architect-ticket')).text).toMatch(/ {2}running$/)
  await ui.unmount()
})

test('a branch with no commits of its own shows no commit subject', async ($, on) => {
  const { clock, w, ready } = open($, on)
  w.pr = undefined
  await ready()
  await orchestrator($)
  const ui = await mount($)
  await ui.press({ key: 'Show progress' })
  await clock.advance(1000)
  await row(ui, 'architect-ticket')
  const texts = await ui.findAll({ type: 'Text' })
  const dimNotRowOrCell = texts.filter(
    (t: any) => t.props.dimColor && !/^[█░]$/.test(t.text) && !/^\S \S+-ticket /.test(t.text),
  )
  expect(dimNotRowOrCell).toEqual([])
  await ui.unmount()
})

test('a done row shows no timer', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [GREEN, ARCHITECT]
  w.pr = { url: PR_URL, checks: 'passing', comments: [] }
  await ready()
  const ui = await mount($)
  expect((await row(ui, 'implement-ticket')).text).toMatch(/ {2}done$/)
  await ui.unmount()
})

// Header

test('the header shows the effort level', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [ARCHITECT]
  await ready()
  const ui = await mount($)
  expect(await ui.find({ type: 'Text', text: /^medium/ })).toBeDefined()
  await ui.unmount()
})

test('the header counts finished stations out of the route', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [GREEN, ARCHITECT]
  w.pr = { url: PR_URL, checks: 'passing', comments: [] }
  await ready()
  const ui = await mount($)
  expect(await ui.find({ type: 'Text', text: '2 of 5' })).toBeDefined()
  await ui.unmount()
})

test('the header counts a station waiting on CI as finished', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [GREEN, ARCHITECT]
  w.pr = { url: PR_URL, checks: 'pending', comments: [] }
  await ready()
  const ui = await mount($)
  expect(await ui.find({ type: 'Text', text: '2 of 5' })).toBeDefined()
  await ui.unmount()
})

test('the header counts a failed station as finished', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [GREEN, ARCHITECT]
  w.pr = { url: PR_URL, checks: 'failing', comments: [] }
  await ready()
  const ui = await mount($)
  expect(await ui.find({ type: 'Text', text: '2 of 5' })).toBeDefined()
  await ui.unmount()
})

test('a done station fills its bar cell in the done colour', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [ARCHITECT]
  await ready()
  const ui = await mount($)
  const found = await cell(ui, 'architect-ticket')
  expect([found?.text, found?.props.color]).toEqual(['█', C.done])
  await ui.unmount()
})

test('a station waiting on CI fills its bar cell in the waiting colour', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [GREEN, ARCHITECT]
  w.pr = { url: PR_URL, checks: 'pending', comments: [] }
  await ready()
  const ui = await mount($)
  const found = await cell(ui, 'implement-ticket')
  expect([found?.text, found?.props.color]).toEqual(['█', C.waiting])
  await ui.unmount()
})

test('a failed station fills its bar cell in the failed colour', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [GREEN, ARCHITECT]
  w.pr = { url: PR_URL, checks: 'failing', comments: [] }
  await ready()
  const ui = await mount($)
  const found = await cell(ui, 'implement-ticket')
  expect([found?.text, found?.props.color]).toEqual(['█', C.failed])
  await ui.unmount()
})

test('a running station leaves its bar cell empty in the running colour', async ($, on) => {
  const { clock, w, ready } = open($, on)
  w.commits = [ARCHITECT]
  await ready()
  await orchestrator($)
  const ui = await mount($)
  await clock.advance(1000)
  const found = await cell(ui, 'implement-ticket')
  expect([found?.text, found?.props.color]).toEqual(['░', C.running])
  await ui.unmount()
})

test('an unstarted station leaves its bar cell empty and dim', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [ARCHITECT]
  await ready()
  const ui = await mount($)
  const found = await cell(ui, 'pr-ticket')
  expect([found?.text, found?.props.dimColor]).toEqual(['░', true])
  await ui.unmount()
})

test('with no effort label the header shows no bar', async ($, on) => {
  const { w, ready } = open($, on, 7)
  w.commits = [{ subject: 'feat: #7 architect red', at: NOW - HOUR }]
  await ready()
  const ui = await mount($)
  await row(ui, 'architect-ticket')
  expect(await cell(ui, 'architect-ticket')).toBeUndefined()
  await ui.unmount()
})

// PR line

test('the PR line shows passing checks in the done colour', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [ARCHITECT]
  w.pr = { url: PR_URL, checks: 'passing', comments: [] }
  await ready()
  const ui = await mount($)
  expect((await ui.find({ type: 'Text', text: 'checks passing' }))?.props.color).toBe(C.done)
  await ui.unmount()
})

test('the PR line shows running checks in the waiting colour', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [ARCHITECT]
  w.pr = { url: PR_URL, checks: 'pending', comments: [] }
  await ready()
  const ui = await mount($)
  expect((await ui.find({ type: 'Text', text: 'checks running' }))?.props.color).toBe(C.waiting)
  await ui.unmount()
})

test('the PR line shows failing checks in the failed colour', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [ARCHITECT]
  w.pr = { url: PR_URL, checks: 'failing', comments: [] }
  await ready()
  const ui = await mount($)
  expect((await ui.find({ type: 'Text', text: 'checks failing' }))?.props.color).toBe(C.failed)
  await ui.unmount()
})

test('the PR line shows no check words when the head commit has no checks', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [ARCHITECT]
  await ready()
  const ui = await mount($)
  await row(ui, 'architect-ticket')
  expect(await ui.find({ type: 'Text', text: /checks/ })).toBeUndefined()
  await ui.unmount()
})

test('the PR line keeps the link to the ticket PR', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [ARCHITECT]
  w.pr = { url: PR_URL, checks: 'passing', comments: [] }
  await ready()
  const ui = await mount($)
  expect((await ui.find({ type: 'Link', text: 'PR' }))?.props.href).toBe(PR_URL)
  await ui.unmount()
})

// Newest commit subject

test('the newest commit subject shows dimmed', async ($, on) => {
  const { w, ready } = open($, on)
  w.commits = [{ subject: 'docs: tidy the readme', at: NOW - MIN }, ARCHITECT]
  await ready()
  const ui = await mount($)
  expect((await ui.find({ type: 'Text', text: 'docs: tidy the readme' }))?.props.dimColor).toBe(true)
  await ui.unmount()
})

test('a commit landing while the pane is open shows as the newest subject on the next read', async ($, on) => {
  const { clock, w, ready } = open($, on)
  w.commits = [ARCHITECT]
  await ready()
  const ui = await mount($)
  w.commits = [{ subject: 'docs: tidy the readme', at: NOW }, ARCHITECT]
  await clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: 'docs: tidy the readme' })).toBeDefined()
  await ui.unmount()
})

// Warning lines

test('the unreachable line shows in the warning colour', async ($, on) => {
  const { clock, w, ready } = open($, on)
  w.commits = [ARCHITECT]
  await ready()
  const ui = await mount($)
  w.branch = '6-small-fix'
  await clock.advance(5000)
  expect((await ui.find({ type: 'Text', text: "Couldn't reach GitHub. Showing the last copy." }))?.props.color).toBe(C.warning)
  await ui.unmount()
})

test('the off-branch line shows in the warning colour', async ($, on) => {
  const { clock, w, ready } = open($, on)
  w.commits = [ARCHITECT]
  await ready()
  const ui = await mount($)
  w.branch = 'docs-tidy'
  await clock.advance(5000)
  expect((await ui.find({ type: 'Text', text: 'Off its branch: on docs-tidy.' }))?.props.color).toBe(C.warning)
  await ui.unmount()
})

test('the no-effort-label line shows in the warning colour', async ($, on) => {
  const { w, ready } = open($, on, 7)
  w.commits = [{ subject: 'feat: #7 architect red', at: NOW - HOUR }]
  await ready()
  const ui = await mount($)
  expect((await ui.find({ type: 'Text', text: 'No effort label, so only finished stations show.' }))?.props.color).toBe(C.warning)
  await ui.unmount()
})

test('the orchestrator-stopped line shows in the stopped colour', async ($, on) => {
  const { clock, w, ready } = open($, on)
  w.commits = [ARCHITECT]
  await ready()
  await orchestrator($)
  await exited($, 3)
  const ui = await mount($)
  await clock.advance(5000)
  expect((await ui.find({ type: 'Text', text: 'The orchestrator stopped.' }))?.props.color).toBe(C.stopped)
  await ui.unmount()
})
