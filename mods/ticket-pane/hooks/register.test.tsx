import { expect, mock, test } from 'claude-code/testing'
import type { On } from 'claude-code'

import { SETTINGS } from '../lib/settings'
import {
  cantOpenToast,
  findTicket,
  FLIP_KEY,
  formatElapsed,
  INBOX_ENV,
  PANE_ID,
  readDecisions,
  readUpdate,
  TICK_FAILED_TOAST,
  tickDecision,
} from './register'
import type { StationState, Update } from './register'

const C = SETTINGS.colours
const S = SETTINGS.symbols

type Issue = { title: string; body: string; labels?: string[] }

type Checks = 'pending' | 'passing' | 'failing'

const NOW = 1_800_000_000_000
const MIN = 60_000
const HOUR = 60 * MIN

/** Answers `git log` for any `--format`/`--pretty` the pane asks, from commits newest first. */
function gitLog(argv: readonly string[], commits: readonly { subject: string; at: number }[]): string {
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

/**
 * The world beneath the Mod: a clock at NOW, a git branch, GitHub issues and
 * one ticket PR the test can change, with every pane open, close and toast
 * recorded, and a Bash tool that starts background tasks.
 */
function world(on: On, start: { branch?: string; issues?: Record<number, Issue>; placed?: string } = {}) {
  const w = {
    clock: mock.clock(on, { now: NOW }),
    branch: start.branch ?? '',
    issues: start.issues ?? {},
    isGitHubDown: false,
    // Commit subjects on the branch, newest first.
    subjects: [] as string[],
    // When the newest of `subjects` was committed; the older ones share it.
    newestAt: NOW - HOUR,
    // `rollup`, when set, is the raw statusCheckRollup, in place of the one check run `checks` makes.
    pr: undefined as undefined | { url: string; checks?: Checks; rollup?: object[]; comments: string[] },
    isPrDown: false,
    // Reading one PR comment fails, or editing it does.
    isCommentReadDown: false,
    isWriteDown: false,
    commentWriteGate: undefined as Promise<void> | undefined,
    // Every edit made to a PR comment, by id (701 plus its index in `pr.comments`).
    writes: [] as { id: number; body: string }[],
    // undefined: every open is placed; a string: refused with that reason.
    notPlaced: start.placed,
    opens: [] as { id: string; title?: string }[],
    closes: [] as string[],
    toasts: [] as string[],
    // The file system in memory, and the environment the Mod sets.
    files: new Map<string, string>(),
    env: {} as Record<string, string | undefined>,
    // The engine refuses the Mod's environment writes.
    isEnvDenied: false,
    // The id the environment gives for the current session.
    sessionId: 'session-1',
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
  on('session.end', (_, e) => ({ sessionId: e.sessionId }))
  on('skill.prompt', (_, e) => ({ text: e.text }))
  on('prompt.submit', (_, e) => ({ text: e.text }))
  on('command.run', () => ({ text: 'engine' }))
  on('tool.call', (_, e: any) => ({
    result: {
      stdout: '',
      stderr: '',
      interrupted: false,
      ...(e.run_in_background ? { backgroundTaskId: 'task-1' } : {}),
    },
  }))
  on('env.set', (_, e) => {
    if (w.isEnvDenied) return { value: { deny: 'refused by policy' } }
    w.env[e.name] = e.value
    return { value: {} }
  })
  on('process.hookEnv', () => ({
    value: { CLAUDE_PLUGIN_DATA: '/data/ticket-pane', CLAUDE_CODE_SESSION_ID: w.sessionId },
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
    w.files.delete(e.path)
    return { value: undefined }
  })
  on('process.run', async (_, e) => {
    if (e.argv[0] === 'git' && e.argv.includes('log')) return ran(0, gitLog(e.argv, w.subjects.map(subject => ({ subject, at: w.newestAt }))))
    if (e.argv[0] === 'git') return ran(0, w.branch ? `${w.branch}\n` : '')
    if (e.argv[0] === 'gh' && e.argv.includes('issue') && e.argv.includes('view')) {
      if (w.isGitHubDown) return ran(1, '')
      const n = Number(e.argv.find(a => /^\d+$/.test(a)))
      const issue = w.issues[n]
      if (!issue) return ran(1, '')
      const labels = (issue.labels ?? []).map(name => ({ name }))
      return ran(0, JSON.stringify({ title: issue.title, body: issue.body, labels }))
    }
    if (e.argv[0] === 'gh' && e.argv.includes('pr') && e.argv.includes('view')) {
      if (w.isPrDown || !w.pr) return ran(1, '')
      const comments = w.pr.comments.map((body, i) => ({ body, url: `${w.pr!.url}#issuecomment-${COMMENT_ID + i}` }))
      const statusCheckRollup = w.pr.rollup ?? rollup(w.pr.checks)
      return ran(0, JSON.stringify({ url: w.pr.url, statusCheckRollup, comments }))
    }
    if (e.argv[0] === 'gh' && e.argv[1] === 'api') {
      const id = Number(e.argv.map(a => /^repos\/[^/]+\/[^/]+\/issues\/comments\/(\d+)$/.exec(a)?.[1]).find(Boolean))
      const at = id - COMMENT_ID
      const body = w.pr?.comments[at]
      const isPatch = e.argv.some((a, i) => (a === '-X' || a === '--method') && e.argv[i + 1] === 'PATCH')
      if (body === undefined) return ran(1, '')
      if (!isPatch) return w.isCommentReadDown ? ran(1, '') : ran(0, JSON.stringify({ body }))
      const isWriteDown = w.isWriteDown
      await w.commentWriteGate
      if (isWriteDown) return ran(1, '')
      const field = e.argv.find((a, i) => e.argv[i - 1] === '-f' && a.startsWith('body='))
      if (field === undefined) return ran(1, '')
      w.pr!.comments[at] = field.slice('body='.length)
      w.writes.push({ id, body: w.pr!.comments[at] })
      return ran(0, JSON.stringify({ body: w.pr!.comments[at] }))
    }
    return ran(1, '')
  })
  on('ui.open', (_, e) => {
    w.opens.push({ id: e.id, title: e.title })
    return { value: w.notPlaced === undefined ? { isPlaced: true } : { isPlaced: false, reason: w.notPlaced } }
  })
  on('ui.close', (_, e) => {
    w.closes.push(e.id)
    return { value: undefined }
  })
  on('ui.toast', (_, e) => {
    w.toasts.push(e.text)
    return { value: undefined }
  })
  return w
}

const ISSUES: Record<number, Issue> = {
  5: { title: 'Add search', body: 'Body.', labels: ['ticket:task', 'effort:medium'] },
  6: { title: 'Small fix', body: 'Body.', labels: ['effort:minor'] },
  7: { title: 'No label', body: 'Body.', labels: ['ticket:task'] },
  8: { title: 'Two labels', body: 'Body.', labels: ['effort:major', 'effort:minor'] },
  12: { title: 'Twelve', body: 'Body of twelve.' },
  34: { title: 'Add login', body: '## Goal\n\nA login form.' },
  56: { title: 'Fix logout', body: 'Logout body.' },
  78: { title: 'Empty one', body: '  \n' },
}

const PR_URL = 'https://github.com/o/r/pull/9'

// The id GitHub gives the first comment on the ticket PR.
const COMMENT_ID = 701

const SURFACES = ['terminal', 'desktop'] as const

async function start($: any) {
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
}

async function skill($: any, name: string, args?: string) {
  const text = args === undefined ? 'Skill text.' : `Skill text.\n\nARGUMENTS: ${args}`
  return $.skill.prompt({ skill: name, text, frontmatter: {}, source: 'userSettings' })
}

async function ticket($: any, args: string) {
  return $.command.run({
    command: 'ticket',
    args,
    origin: { kind: 'composer' },
    presentation: { isFullscreen: false, columns: 80 },
  })
}

async function orchestrator($: any, n: number, background = true) {
  const command = `python3 "/Users/me/.claude/skills/tdd-ticket/orchestrator.py" run "${n}" "${n}-add-search" "medium"`
  return $.tool.call({ tool: 'Bash', command, run_in_background: background })
}

async function exited($: any, code: number) {
  const text =
    `<task-notification>\n<task-id>task-1</task-id>\n<status>${code ? 'failed' : 'completed'}</status>\n` +
    `<summary>Background command "Run the orchestrator" ${code ? 'failed with' : 'completed'} (exit code ${code})</summary>\n` +
    `</task-notification>`
  return $.prompt.submit({ text, origin: { kind: 'task-notification' } })
}

async function mount($: any, surface: (typeof SURFACES)[number]) {
  return $.ui.mount({
    plugin: 'ticket-pane',
    surface,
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

/** Starts a session with the pane on ticket `n`, its branch checked out with an open PR, and the clock mocked. */
async function open($: any, on: On, n = 5) {
  const w = world(on, { branch: `${n}-add-search`, issues: ISSUES })
  w.pr = { url: PR_URL, comments: [] }
  return { clock: w.clock, w, ready: async () => (await start($), await skill($, 'tdd-ticket', String(n))) }
}

function lastTitle(w: ReturnType<typeof world>) {
  return w.opens.filter(o => o.id === PANE_ID).at(-1)?.title
}

// findTicket

test('findTicket reads a bare number from the argument', () => {
  expect(findTicket('42', undefined)).toBe(42)
})

test('findTicket reads a #-prefixed number from the argument', () => {
  expect(findTicket('#42', undefined)).toBe(42)
})

test('findTicket reads the number from a GitHub issue URL, ignoring a trailing fragment', () => {
  expect(findTicket('https://github.com/owner/repo/issues/42#issuecomment-1', undefined)).toBe(42)
})

test('findTicket reads only the first word of the argument', () => {
  expect(findTicket('42 and some notes', undefined)).toBe(42)
})

test('findTicket prefers the argument over the branch', () => {
  expect(findTicket('42', '34-add-login')).toBe(42)
})

test('findTicket falls back to the branch when the argument is prose', () => {
  expect(findTicket('fix the login bug', '34-add-login')).toBe(34)
})

test('findTicket gives no number from a pull request URL', () => {
  expect(findTicket('https://github.com/owner/repo/pull/42', undefined)).toBeUndefined()
})

test('findTicket gives no number from a flag', () => {
  expect(findTicket('-42', undefined)).toBeUndefined()
})

test('findTicket falls back to the branch when the argument is blank', () => {
  expect(findTicket('   ', '34-add-login')).toBe(34)
})

test('findTicket reads a branch that is only a number', () => {
  expect(findTicket(undefined, '34')).toBe(34)
})

test('findTicket gives no number for a branch that does not start with digits', () => {
  expect(findTicket(undefined, 'v2-docs')).toBeUndefined()
})

test('findTicket gives no number for a branch whose digits run into letters', () => {
  expect(findTicket(undefined, '34x-login')).toBeUndefined()
})

test('findTicket reads an argument of 0 as no number and falls back to the branch', () => {
  expect(findTicket('0', '34-add-login')).toBe(34)
})

test('findTicket gives no number when neither argument nor branch has one', () => {
  expect(findTicket(undefined, undefined)).toBeUndefined()
})

// cantOpenToast

test('cantOpenToast tells how to give a ticket when none was found', () => {
  expect(cantOpenToast({ kind: 'no-ticket' })).toBe(
    'No ticket found. Give /ticket a number, or switch to a branch that starts with one.',
  )
})

test('cantOpenToast names the reason and points at /ticket when the pane was not placed', () => {
  expect(cantOpenToast({ kind: 'not-placed', reason: 'the terminal is too narrow', byCommand: false })).toBe(
    "Ticket pane can't open: the terminal is too narrow. Run /ticket to open it.",
  )
})

test('cantOpenToast leaves out the /ticket pointer when /ticket itself was refused', () => {
  expect(cantOpenToast({ kind: 'not-placed', reason: 'no surface', byCommand: true })).toBe(
    "Ticket pane can't open: no surface.",
  )
})

test('cantOpenToast names the ticket GitHub could not be reached for', () => {
  expect(cantOpenToast({ kind: 'unreachable', number: 34 })).toBe("Couldn't reach GitHub for #34. No pane opened.")
})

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

// Triggers and opening

test('a listed skill with a ticket argument opens the pane on that ticket', async ($, on) => {
  const w = world(on, { issues: ISSUES })
  await start($)
  await skill($, 'tdd-ticket', '34')
  expect(lastTitle(w)).toBe('Ticket #34')
})

test('every listed skill opens the pane', async ($, on) => {
  const w = world(on, { issues: ISSUES })
  await start($)
  const listed = ['tdd-ticket', 'architect-ticket', 'implement-ticket', 'refactor-ticket',
    'unit-test-ticket', 'execute-ticket', 'review-diff', 'pr-ticket']
  for (const name of listed) await skill($, name, '34')
  expect(w.opens.filter(o => o.id === PANE_ID)).toHaveLength(listed.length)
})

test('a listed skill under a plugin prefix opens the pane', async ($, on) => {
  const w = world(on, { issues: ISSUES })
  await start($)
  await skill($, 'ais:pr-ticket', '34')
  expect(lastTitle(w)).toBe('Ticket #34')
})

test('a skill that is not listed opens no pane', async ($, on) => {
  const w = world(on, { issues: ISSUES, branch: '34-add-login' })
  await start($)
  await skill($, 'grill-docs', '34')
  expect(w.opens).toHaveLength(0)
})

test('a skill that is not listed shows no toast', async ($, on) => {
  const w = world(on, { issues: ISSUES })
  await start($)
  await skill($, 'grill-docs')
  expect(w.toasts).toHaveLength(0)
})

test('a listed skill passes its prompt text through unchanged', async ($, on) => {
  world(on, { issues: ISSUES })
  await start($)
  const result = await skill($, 'tdd-ticket', '34')
  expect(result.text).toBe('Skill text.\n\nARGUMENTS: 34')
})

test('a listed skill with no argument takes the ticket from the branch', async ($, on) => {
  const w = world(on, { issues: ISSUES, branch: '56-fix-logout' })
  await start($)
  await skill($, 'implement-ticket')
  expect(lastTitle(w)).toBe('Ticket #56')
})

test('/ticket with a number opens the pane on that ticket', async ($, on) => {
  const w = world(on, { issues: ISSUES })
  await start($)
  await ticket($, '12')
  expect(lastTitle(w)).toBe('Ticket #12')
})

test('/ticket with no argument takes the ticket from the branch', async ($, on) => {
  const w = world(on, { issues: ISSUES, branch: '34-add-login' })
  await start($)
  await ticket($, '')
  expect(lastTitle(w)).toBe('Ticket #34')
})

test('/ticket answers with one line of text', async ($, on) => {
  world(on, { issues: ISSUES })
  await start($)
  const result = await ticket($, '12')
  expect(result.text).toMatch(/^[^\n]+$/)
})

// The ticket view

for (const surface of SURFACES) {
  test(`the pane shows the issue title in bold, on ${surface}`, async ($, on) => {
    world(on, { issues: ISSUES })
    await start($)
    await skill($, 'tdd-ticket', '34')
    const ui = await mount($, surface)
    const title = await ui.find({ type: 'Text', text: 'Add login' })
    expect(title?.props.bold).toBe(true)
    await ui.unmount()
  })

  test(`the pane shows the issue body as Markdown, on ${surface}`, async ($, on) => {
    world(on, { issues: ISSUES })
    await start($)
    await skill($, 'tdd-ticket', '34')
    const ui = await mount($, surface)
    expect((await ui.find({ type: 'Markdown' }))?.text).toBe('## Goal\n\nA login form.')
    await ui.unmount()
  })

  test(`the pane says there is no description for an empty body, on ${surface}`, async ($, on) => {
    world(on, { issues: ISSUES })
    await start($)
    await skill($, 'tdd-ticket', '78')
    const ui = await mount($, surface)
    expect(await ui.find({ type: 'Text', text: 'No description.' })).toBeDefined()
    await ui.unmount()
  })
}

test('a second trigger reuses the open pane instead of closing it', async ($, on) => {
  const w = world(on, { issues: ISSUES })
  await start($)
  await skill($, 'tdd-ticket', '34')
  await ticket($, '12')
  expect(w.closes).toHaveLength(0)
})

test('a second trigger on another ticket shows that ticket', async ($, on) => {
  world(on, { issues: ISSUES })
  await start($)
  await skill($, 'tdd-ticket', '34')
  await ticket($, '12')
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: 'Twelve' })).toBeDefined()
  await ui.unmount()
})

// When the pane can't open

test('no ticket number shows the no-ticket toast', async ($, on) => {
  const w = world(on, { issues: ISSUES, branch: 'main' })
  await start($)
  await skill($, 'tdd-ticket')
  expect(w.toasts).toEqual([cantOpenToast({ kind: 'no-ticket' })])
})

test('no ticket number opens no pane', async ($, on) => {
  const w = world(on, { issues: ISSUES, branch: 'main' })
  await start($)
  await skill($, 'tdd-ticket')
  expect(w.opens).toHaveLength(0)
})

test('a pane the terminal is too narrow for shows a toast pointing at /ticket', async ($, on) => {
  const w = world(on, { issues: ISSUES, placed: 'the terminal is too narrow' })
  await start($)
  await skill($, 'tdd-ticket', '34')
  expect(w.toasts).toEqual([
    cantOpenToast({ kind: 'not-placed', reason: 'the terminal is too narrow', byCommand: false }),
  ])
})

test('a pane /ticket could not place shows a toast without the /ticket pointer', async ($, on) => {
  const w = world(on, { issues: ISSUES, placed: 'no surface' })
  await start($)
  await ticket($, '34')
  expect(w.toasts).toEqual([cantOpenToast({ kind: 'not-placed', reason: 'no surface', byCommand: true })])
})

test('GitHub unreachable with no ticket shown yet shows the unreachable toast', async ($, on) => {
  const w = world(on, { issues: ISSUES })
  w.isGitHubDown = true
  await start($)
  await skill($, 'tdd-ticket', '34')
  expect(w.toasts).toEqual([cantOpenToast({ kind: 'unreachable', number: 34 })])
})

test('GitHub unreachable with no ticket shown yet opens no pane', async ($, on) => {
  const w = world(on, { issues: ISSUES })
  w.isGitHubDown = true
  await start($)
  await skill($, 'tdd-ticket', '34')
  expect(w.opens).toHaveLength(0)
})

// GitHub unreachable with a ticket shown

test('GitHub unreachable keeps the ticket already shown', async ($, on) => {
  const w = world(on, { issues: ISSUES })
  await start($)
  await skill($, 'tdd-ticket', '34')
  w.isGitHubDown = true
  await ticket($, '12')
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: 'Add login' })).toBeDefined()
  await ui.unmount()
})

test('GitHub unreachable adds a line saying so to the pane', async ($, on) => {
  const w = world(on, { issues: ISSUES })
  await start($)
  await skill($, 'tdd-ticket', '34')
  w.isGitHubDown = true
  await ticket($, '12')
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: "Couldn't reach GitHub. Showing the last copy." })).toBeDefined()
  await ui.unmount()
})

test('a pane that read GitHub fine shows no unreachable line', async ($, on) => {
  world(on, { issues: ISSUES })
  await start($)
  await skill($, 'tdd-ticket', '34')
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: /Couldn't reach GitHub/ })).toBeUndefined()
  await ui.unmount()
})

// Following the branch

test('switching to a branch with another number swaps the pane to that ticket', async ($, on) => {
  const w = world(on, { issues: ISSUES, branch: '34-add-login' })
  const { clock } = w
  await start($)
  await skill($, 'tdd-ticket')
  w.branch = '56-fix-logout'
  await clock.advance(5000)
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: 'Fix logout' })).toBeDefined()
  await ui.unmount()
})

test('switching to a branch with another number retitles the pane', async ($, on) => {
  const w = world(on, { issues: ISSUES, branch: '34-add-login' })
  const { clock } = w
  await start($)
  await skill($, 'tdd-ticket')
  w.branch = '56-fix-logout'
  await clock.advance(5000)
  expect(lastTitle(w)).toBe('Ticket #56')
})

test('a branch switch GitHub fails on keeps the shown ticket', async ($, on) => {
  const w = world(on, { issues: ISSUES, branch: '34-add-login' })
  const { clock } = w
  await start($)
  await skill($, 'tdd-ticket')
  w.branch = '56-fix-logout'
  w.isGitHubDown = true
  await clock.advance(5000)
  expect(lastTitle(w)).toBe('Ticket #34')
})

test('a branch switch GitHub failed on swaps the ticket once GitHub answers', async ($, on) => {
  const w = world(on, { issues: ISSUES, branch: '34-add-login' })
  const { clock } = w
  await start($)
  await skill($, 'tdd-ticket')
  w.branch = '56-fix-logout'
  w.isGitHubDown = true
  await clock.advance(5000)
  w.isGitHubDown = false
  await clock.advance(5000)
  expect(lastTitle(w)).toBe('Ticket #56')
})

test('switching to a branch with no number keeps the shown ticket', async ($, on) => {
  const w = world(on, { issues: ISSUES, branch: '34-add-login' })
  const { clock } = w
  await start($)
  await skill($, 'tdd-ticket')
  w.branch = 'main'
  await clock.advance(5000)
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: 'Add login' })).toBeDefined()
  await ui.unmount()
})

test('switching to a branch with no number adds the off-branch line', async ($, on) => {
  const w = world(on, { issues: ISSUES, branch: '34-add-login' })
  const { clock } = w
  await start($)
  await skill($, 'tdd-ticket')
  w.branch = 'main'
  await clock.advance(5000)
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: 'Off its branch: on main.' })).toBeDefined()
  await ui.unmount()
})

test('coming back to the ticket branch drops the off-branch line', async ($, on) => {
  const w = world(on, { issues: ISSUES, branch: '34-add-login' })
  const { clock } = w
  await start($)
  await skill($, 'tdd-ticket')
  w.branch = 'main'
  await clock.advance(5000)
  w.branch = '34-add-login'
  await clock.advance(5000)
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: /Off its branch/ })).toBeUndefined()
  await ui.unmount()
})

// Closing

test('/clear closes the pane', async ($, on) => {
  const w = world(on, { issues: ISSUES })
  await start($)
  await skill($, 'tdd-ticket', '34')
  await $.session.end({ reason: 'clear', sessionId: 'session-1' })
  expect(w.closes).toContain(PANE_ID)
})

test('a session ending for another reason leaves the pane open', async ($, on) => {
  const w = world(on, { issues: ISSUES })
  await start($)
  await skill($, 'tdd-ticket', '34')
  await $.session.end({ reason: 'logout', sessionId: 'session-1' })
  expect(w.closes).toHaveLength(0)
})

test('the branch check never closes the pane on its own', async ($, on) => {
  const w = world(on, { issues: ISSUES, branch: '34-add-login' })
  const { clock } = w
  await start($)
  await skill($, 'tdd-ticket')
  w.branch = 'main'
  await clock.advance(20000)
  expect(w.closes).toHaveLength(0)
})

// The flip key

test('the flip button presses on the flip key', async ($, on) => {
  const { ready } = await open($, on)
  await ready()
  const ui = await mount($, 'terminal')
  expect((await ui.find({ type: 'Button', key: 'Show progress' }))?.props.hotkey).toBe(FLIP_KEY)
  await ui.unmount()
})

// The decisions checklist

const fold = (station: string, ...lines: string[]) =>
  [`<details><summary>${station}</summary>`, '', ...lines, '', '</details>'].join('\n')

const SPLIT = 'Split parse from load, because the CLI reads stdin.'
const CACHED = 'Cached the token per session, because requests refetched it.'
const OVERRIDE = 'Was: Cached per request. Now: Cached per session, because it refetched.'

/** Three checkboxes over two folds, one ticked, plus a plain bullet. */
const DECISIONS = [
  '## Decisions',
  '',
  fold('implement-ticket', '- Kept retries at 3, because the API rate-limits.', `- [ ] ${SPLIT}`, `- [x] ${CACHED}`),
  fold('refactor-ticket', `- [ ] ${OVERRIDE}`),
].join('\n')

const SPLIT_LABEL = `[ ] implement-ticket: ${SPLIT}`
const CACHED_LABEL = `[x] implement-ticket: ${CACHED}`
const OVERRIDE_LABEL = `[ ] refactor-ticket: ${OVERRIDE}`

/** Starts a session with the pane on ticket 5, its decisions comment `body` when given, and mounts it. */
async function openDecisions($: any, on: On, body: string | undefined = DECISIONS, surface: (typeof SURFACES)[number] = 'terminal') {
  const { clock, w, ready } = await open($, on)
  if (body !== undefined) w.pr!.comments = [body]
  await ready()
  const ui = await mount($, surface)
  await ui.press({ key: 'Show progress' })
  return { clock, w, ui }
}

/** Lets a press's reads and write finish. */
async function settle(clock: ReturnType<typeof world>['clock']) {
  for (let i = 0; i < 20; i++) await Promise.resolve()
  await clock.advance(0)
}

/** The checklist's buttons, in the order drawn. */
async function labels(ui: any): Promise<string[]> {
  return (await ui.findAll({ type: 'Button' })).map((b: any) => String(b.key)).filter((k: string) => /^\[[ x]\] /.test(k))
}

/** Guard: fails the test unless the checklist is drawn, so an absence check after it means something. */
async function checklistShown(ui: any) {
  if (!(await ui.find({ type: 'Text', text: /^Decisions / }))) throw new Error('the checklist is not drawn')
}

// readDecisions

test('readDecisions reads an unticked checkbox with the station of its fold', () => {
  expect(readDecisions(fold('implement-ticket', `- [ ] ${SPLIT}`))).toEqual([
    { station: 'implement-ticket', text: SPLIT, isTicked: false },
  ])
})

test('readDecisions reads a box holding x as ticked', () => {
  expect(readDecisions(fold('implement-ticket', `- [x] ${CACHED}`))[0]?.isTicked).toBe(true)
})

test('readDecisions reads a box holding a capital X as ticked', () => {
  expect(readDecisions(fold('implement-ticket', `- [X] ${CACHED}`))[0]?.isTicked).toBe(true)
})

test('readDecisions reads a checkbox written with a star bullet', () => {
  expect(readDecisions(fold('implement-ticket', `* [ ] ${SPLIT}`))).toHaveLength(1)
})

test('readDecisions skips plain bullets', () => {
  expect(readDecisions(fold('implement-ticket', '- Kept retries at 3, because the API rate-limits.'))).toEqual([])
})

test('readDecisions skips a checkbox outside any fold', () => {
  expect(readDecisions(`## Decisions\n\n- [ ] ${SPLIT}\n`)).toEqual([])
})

test('readDecisions skips a box with no text after it', () => {
  expect(readDecisions(fold('implement-ticket', '- [ ]'))).toEqual([])
})

test('readDecisions keeps an override line whole as its text', () => {
  expect(readDecisions(fold('refactor-ticket', `- [ ] ${OVERRIDE}`))[0]?.text).toBe(OVERRIDE)
})

test('readDecisions gives every checkbox in comment order across folds', () => {
  expect(readDecisions(DECISIONS).map(d => d.text)).toEqual([SPLIT, CACHED, OVERRIDE])
})

test('readDecisions gives nothing for a body with no checkboxes', () => {
  expect(readDecisions('## Decisions\n\nNothing yet.')).toEqual([])
})

// tickDecision

const split = { station: 'implement-ticket', text: SPLIT, isTicked: false }
const cached = { station: 'implement-ticket', text: CACHED, isTicked: true }

test('tickDecision ticks an unticked box', () => {
  expect(tickDecision(DECISIONS, split, true)).toBe(DECISIONS.replace(`- [ ] ${SPLIT}`, `- [x] ${SPLIT}`))
})

test('tickDecision unticks a ticked box', () => {
  expect(tickDecision(DECISIONS, cached, false)).toBe(DECISIONS.replace(`- [x] ${CACHED}`, `- [ ] ${CACHED}`))
})

test('tickDecision leaves CRLF line endings as they were', () => {
  const crlf = DECISIONS.replace(/\n/g, '\r\n')
  expect(tickDecision(crlf, split, true)).toBe(crlf.replace(`- [ ] ${SPLIT}`, `- [x] ${SPLIT}`))
})

test('tickDecision sets only the line in the named station fold when two folds share the text', () => {
  const body = [fold('implement-ticket', `- [ ] ${SPLIT}`), fold('refactor-ticket', `- [ ] ${SPLIT}`)].join('\n')
  const want = [fold('implement-ticket', `- [ ] ${SPLIT}`), fold('refactor-ticket', `- [x] ${SPLIT}`)].join('\n')
  expect(tickDecision(body, { ...split, station: 'refactor-ticket' }, true)).toBe(want)
})

test('tickDecision sets only the first of two identical lines', () => {
  const body = fold('implement-ticket', `- [ ] ${SPLIT}`, `- [ ] ${SPLIT}`)
  expect(tickDecision(body, split, true)).toBe(fold('implement-ticket', `- [x] ${SPLIT}`, `- [ ] ${SPLIT}`))
})

test('tickDecision finds a box already in the asked state and gives the body unchanged', () => {
  expect(tickDecision(DECISIONS, cached, true)).toBe(DECISIONS)
})

test('tickDecision matches on station and text whatever the tick the caller holds', () => {
  expect(tickDecision(DECISIONS, { ...split, isTicked: true }, true)).toBe(
    DECISIONS.replace(`- [ ] ${SPLIT}`, `- [x] ${SPLIT}`),
  )
})

test('tickDecision gives undefined when no checkbox matches', () => {
  expect(tickDecision(DECISIONS, { ...split, text: 'Something rewritten since.' }, true)).toBeUndefined()
})

test('tickDecision gives undefined for a plain bullet with the same text', () => {
  const body = fold('implement-ticket', `- ${SPLIT}`)
  expect(tickDecision(body, split, true)).toBeUndefined()
})

// The checklist

test('the checklist header counts ticked decisions out of all of them', async ($, on) => {
  const { ui } = await openDecisions($, on)
  expect(await ui.find({ type: 'Text', text: 'Decisions  1 of 3 ticked' })).toBeDefined()
  await ui.unmount()
})

test('the checklist lists unticked decisions first, then ticked, each in comment order', async ($, on) => {
  const { ui } = await openDecisions($, on)
  expect(await labels(ui)).toEqual([SPLIT_LABEL, OVERRIDE_LABEL, CACHED_LABEL])
  await ui.unmount()
})

test('the checklist gives its buttons hotkeys 1 to 9 in the order drawn', async ($, on) => {
  const { ui } = await openDecisions($, on)
  const hotkeys = await Promise.all([SPLIT_LABEL, OVERRIDE_LABEL, CACHED_LABEL].map(async key => (await ui.find({ type: 'Button', key }))?.props.hotkey))
  expect(hotkeys).toEqual(['1', '2', '3'])
  await ui.unmount()
})

test('the checklist gives no hotkey to a tenth decision', async ($, on) => {
  const lines = Array.from({ length: 10 }, (_, i) => `- [ ] Decision ${i + 1}, because ${i + 1}.`)
  const { ui } = await openDecisions($, on, ['## Decisions', '', fold('implement-ticket', ...lines)].join('\n'))
  const tenth = await ui.find({ type: 'Button', key: '[ ] implement-ticket: Decision 10, because 10.' })
  if (!tenth) throw new Error('the tenth decision is not drawn')
  expect(tenth.props.hotkey).toBeUndefined()
  await ui.unmount()
})

test('a decisions comment with no checkboxes shows no checklist', async ($, on) => {
  const { clock, w, ui } = await openDecisions($, on)
  await checklistShown(ui)
  w.pr!.comments[0] = ['## Decisions', '', fold('implement-ticket', '- Kept retries at 3, because limits.')].join('\n')
  await clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: /^Decisions / })).toBeUndefined()
  await ui.unmount()
})

test('an older per-station decisions comment shows no checklist', async ($, on) => {
  const { clock, w, ui } = await openDecisions($, on)
  await checklistShown(ui)
  w.pr!.comments[0] = DECISIONS.replace('## Decisions', '## implement-ticket decisions')
  await clock.advance(5000)
  expect(await labels(ui)).toEqual([])
  await ui.unmount()
})

test('plain bullets in the decisions comment show no button', async ($, on) => {
  const { ui } = await openDecisions($, on)
  await checklistShown(ui)
  expect((await labels(ui)).some(l => l.includes('Kept retries'))).toBe(false)
  await ui.unmount()
})

test('with two decisions comments the checklist reads the oldest', async ($, on) => {
  const { clock, w, ui } = await openDecisions($, on)
  w.pr!.comments.push(['## Decisions', '', fold('pr-ticket', '- [ ] Newer one, because.')].join('\n'))
  await clock.advance(5000)
  expect(await labels(ui)).toEqual([SPLIT_LABEL, OVERRIDE_LABEL, CACHED_LABEL])
  await ui.unmount()
})

test('the ticket view shows no checklist', async ($, on) => {
  const { ui } = await openDecisions($, on)
  await checklistShown(ui)
  await ui.press({ key: 'Show ticket' })
  expect(await ui.find({ type: 'Text', text: /^Decisions / })).toBeUndefined()
  await ui.unmount()
})

// Reading the checklist

test('a tick made on GitHub shows in the pane on its next read', async ($, on) => {
  const { clock, w, ui } = await openDecisions($, on)
  w.pr!.comments[0] = DECISIONS.replace(`- [ ] ${SPLIT}`, `- [x] ${SPLIT}`)
  await clock.advance(5000)
  expect(await ui.find({ type: 'Button', key: `[x] implement-ticket: ${SPLIT}` })).toBeDefined()
  await ui.unmount()
})

test('a ticket PR whose decisions comment is gone shows no checklist on the next read', async ($, on) => {
  const { clock, w, ui } = await openDecisions($, on)
  await checklistShown(ui)
  w.pr!.comments = []
  await clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: /^Decisions / })).toBeUndefined()
  await ui.unmount()
})

test('a failed PR read keeps the last checklist', async ($, on) => {
  const { clock, w, ui } = await openDecisions($, on)
  w.isPrDown = true
  await clock.advance(5000)
  expect(await labels(ui)).toEqual([SPLIT_LABEL, OVERRIDE_LABEL, CACHED_LABEL])
  await ui.unmount()
})

test('off the ticket branch the checklist keeps its last read', async ($, on) => {
  const { clock, w, ui } = await openDecisions($, on)
  w.branch = 'main'
  w.pr!.comments[0] = DECISIONS.replace(`- [ ] ${SPLIT}`, `- [x] ${SPLIT}`)
  await clock.advance(5000)
  expect(await labels(ui)).toEqual([SPLIT_LABEL, OVERRIDE_LABEL, CACHED_LABEL])
  await ui.unmount()
})

// Ticking a decision

for (const surface of SURFACES) {
  test(`pressing an unticked decision ticks it in the decisions comment on GitHub, on ${surface}`, async ($, on) => {
    const { clock, w, ui } = await openDecisions($, on, DECISIONS, surface)
    await ui.press({ key: SPLIT_LABEL })
    await settle(clock)
    expect(w.writes).toEqual([{ id: COMMENT_ID, body: DECISIONS.replace(`- [ ] ${SPLIT}`, `- [x] ${SPLIT}`) }])
    await ui.unmount()
  })
}

test('pressing a ticked decision unticks it in the decisions comment on GitHub', async ($, on) => {
  const { clock, w, ui } = await openDecisions($, on)
  await ui.press({ key: CACHED_LABEL })
  await settle(clock)
  expect(w.writes).toEqual([{ id: COMMENT_ID, body: DECISIONS.replace(`- [x] ${CACHED}`, `- [ ] ${CACHED}`) }])
  await ui.unmount()
})

test('a tick GitHub confirms shows ticked in the pane', async ($, on) => {
  const { clock, ui } = await openDecisions($, on)
  await ui.press({ key: SPLIT_LABEL })
  await settle(clock)
  expect(await ui.find({ type: 'Button', key: `[x] implement-ticket: ${SPLIT}` })).toBeDefined()
  await ui.unmount()
})

test('a tick GitHub confirms updates the header count', async ($, on) => {
  const { clock, ui } = await openDecisions($, on)
  await ui.press({ key: SPLIT_LABEL })
  await settle(clock)
  expect(await ui.find({ type: 'Text', text: 'Decisions  2 of 3 ticked' })).toBeDefined()
  await ui.unmount()
})

test('a press keeps a tick made on GitHub since the last read', async ($, on) => {
  const { clock, w, ui } = await openDecisions($, on)
  w.pr!.comments[0] = DECISIONS.replace(`- [ ] ${OVERRIDE}`, `- [x] ${OVERRIDE}`)
  await ui.press({ key: SPLIT_LABEL })
  await settle(clock)
  expect(w.writes[0]?.body).toContain(`- [x] ${OVERRIDE}`)
  await ui.unmount()
})

for (const firstWriteFails of [false, true]) {
  test(`two overlapping presses save the second tick when the first save ${firstWriteFails ? 'fails' : 'succeeds'}`, async ($, on) => {
    const { clock, w, ui } = await openDecisions($, on)
    let release!: () => void
    w.commentWriteGate = new Promise<void>(resolve => { release = resolve })
    w.isWriteDown = firstWriteFails
    await ui.press({ key: SPLIT_LABEL })
    await settle(clock)
    await ui.press({ key: OVERRIDE_LABEL })
    await settle(clock)
    w.isWriteDown = false
    release()
    await settle(clock)
    const afterFirst = firstWriteFails ? DECISIONS : DECISIONS.replace(`- [ ] ${SPLIT}`, `- [x] ${SPLIT}`)
    expect(w.pr!.comments[0]).toBe(afterFirst.replace(`- [ ] ${OVERRIDE}`, `- [x] ${OVERRIDE}`))
    await ui.unmount()
  })
}

test('ticking works off the ticket branch', async ($, on) => {
  const { clock, w, ui } = await openDecisions($, on)
  w.branch = 'main'
  await clock.advance(5000)
  await ui.press({ key: SPLIT_LABEL })
  await settle(clock)
  expect(w.writes).toHaveLength(1)
  await ui.unmount()
})

// A failed write

test('a failed write shows the tick-failed toast', async ($, on) => {
  const { clock, w, ui } = await openDecisions($, on)
  w.isWriteDown = true
  await ui.press({ key: SPLIT_LABEL })
  await settle(clock)
  expect(w.toasts).toEqual([TICK_FAILED_TOAST])
  await ui.unmount()
})

test('a failed write leaves the box as it was', async ($, on) => {
  const { clock, w, ui } = await openDecisions($, on)
  w.isWriteDown = true
  await ui.press({ key: SPLIT_LABEL })
  await settle(clock)
  expect(await labels(ui)).toEqual([SPLIT_LABEL, OVERRIDE_LABEL, CACHED_LABEL])
  await ui.unmount()
})

test('a failed fresh read before the write shows the tick-failed toast', async ($, on) => {
  const { clock, w, ui } = await openDecisions($, on)
  w.isCommentReadDown = true
  await ui.press({ key: SPLIT_LABEL })
  await settle(clock)
  expect(w.toasts).toEqual([TICK_FAILED_TOAST])
  await ui.unmount()
})

test('a decision rewritten on GitHub since the last read shows the tick-failed toast', async ($, on) => {
  const { clock, w, ui } = await openDecisions($, on)
  w.pr!.comments[0] = DECISIONS.replace(SPLIT, 'Was: Split parse. Now: Kept them together, because one caller.')
  await ui.press({ key: SPLIT_LABEL })
  await settle(clock)
  expect(w.toasts).toEqual([TICK_FAILED_TOAST])
  await ui.unmount()
})

test('a decision rewritten on GitHub since the last read writes nothing', async ($, on) => {
  const { clock, w, ui } = await openDecisions($, on)
  w.pr!.comments[0] = DECISIONS.replace(SPLIT, 'Was: Split parse. Now: Kept them together, because one caller.')
  await ui.press({ key: SPLIT_LABEL })
  await settle(clock)
  expect(w.writes).toEqual([])
  await ui.unmount()
})

// The progress view

const MEDIUM = ['architect-ticket', 'implement-ticket', 'refactor-ticket', 'unit-test-ticket', 'pr-ticket']

const checkRun = (status: string, conclusion: string) => ({ __typename: 'CheckRun', name: 'test', status, conclusion })
const PASSED = checkRun('COMPLETED', 'SUCCESS')
const FAILED = checkRun('COMPLETED', 'FAILURE')
const RUNNING = checkRun('IN_PROGRESS', '')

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

/** A session with the pane open on ticket 5, on its branch. */
async function opened($: any, on: On) {
  const { w, ready } = await open($, on)
  await ready()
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

test('a refused mailbox variable leaves the pane reading no mailbox file', async ($, on) => {
  const w = world(on)
  w.isEnvDenied = true
  const path = '/data/ticket-pane/inbox-session-1.json'
  w.files.set(path, JSON.stringify(update(1)))
  await start($)
  await w.clock.advance(1000)
  expect(w.files.get(path)).toBe(JSON.stringify(update(1)))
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
  await $.session.end({ reason: 'logout', sessionId: 'session-1' })
  expect(w.files.has(path)).toBe(false)
})

// A new session after /clear

/** Starts the session `/clear` opens, leaving the old session's `session.end` still to run. */
async function startNext($: any, w: ReturnType<typeof world>) {
  w.sessionId = 'session-2'
  await start($)
}

/** The old session's `session.end`, landing after the new session started. */
async function endPrevious($: any) {
  await $.session.end({ reason: 'clear', sessionId: 'session-1' })
}

test('the new mailbox is read within a second after the old session ends late', async ($, on) => {
  const w = await opened($, on)
  await startNext($, w)
  await endPrevious($)
  await deliver(w, update(1))
  expect(w.files.has(inbox(w))).toBe(false)
})

test('the old session ending late leaves the new mailbox file in place', async ($, on) => {
  const w = await opened($, on)
  await startNext($, w)
  w.files.set(inbox(w), JSON.stringify(update(1)))
  await endPrevious($)
  expect(w.files.has(inbox(w))).toBe(true)
})

test('the old session ending late keeps the stations the new session read', async ($, on) => {
  const w = await opened($, on)
  await startNext($, w)
  await deliver(w, update(1))
  await endPrevious($)
  await skill($, 'tdd-ticket', '5')
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: rowOf('implement-ticket', 'running') })).toBeDefined()
  await ui.unmount()
})

test("the new session's start deletes the old session's mailbox file", async ($, on) => {
  const w = await opened($, on)
  const old = inbox(w)
  w.files.set(old, JSON.stringify(update(1)))
  await startNext($, w)
  await endPrevious($)
  expect(w.files.has(old)).toBe(false)
})

test('the new mailbox is read when the old session ends before the new one starts', async ($, on) => {
  const w = await opened($, on)
  await endPrevious($)
  await startNext($, w)
  await deliver(w, update(1))
  expect(w.files.has(inbox(w))).toBe(false)
})

test('the first session ending after two clears leaves the newest mailbox read', async ($, on) => {
  const w = await opened($, on)
  await startNext($, w)
  w.sessionId = 'session-3'
  await start($)
  await endPrevious($)
  await deliver(w, update(1))
  expect(w.files.has(inbox(w))).toBe(false)
})

test('a session that ends having opened no mailbox raises nothing', async ($, on) => {
  const w = world(on)
  w.isEnvDenied = true
  await start($)
  await $.session.end({ reason: 'logout', sessionId: 'session-1' })
  expect(w.toasts).toEqual([])
})

// Before the first update

test('the progress view before any update shows no stations', async ($, on) => {
  await opened($, on)
  const ui = await mount($, 'terminal')
  await ui.press({ key: 'Show progress' })
  expect(await rows(ui)).toEqual([])
  await ui.unmount()
})

test('the progress view before any update still shows the CI row', async ($, on) => {
  const w = await opened($, on)
  w.pr!.rollup = [PASSED]
  await w.clock.advance(5000)
  const ui = await mount($, 'terminal')
  await ui.press({ key: 'Show progress' })
  expect(await ui.find({ type: 'Text', text: 'CI green' })).toBeDefined()
  await ui.unmount()
})

test('a station commit on the branch does not show a station as done', async ($, on) => {
  const w = await opened($, on)
  w.subjects = ['feat: #5 implement green', 'feat: #5 architect red']
  await w.clock.advance(5000)
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Markdown' })).toBeDefined()
  await ui.unmount()
})

test('a station skill started by hand does not show as running', async ($, on) => {
  const w = await opened($, on)
  await skill($, 'implement-ticket', '5')
  await w.clock.advance(5000)
  const ui = await mount($, 'terminal')
  await ui.press({ key: 'Show progress' })
  expect(await rows(ui)).toEqual([])
  await ui.unmount()
})

// The first update

test('the first update switches the pane to the progress view', async ($, on) => {
  const w = await opened($, on)
  const ui = await mount($, 'terminal')
  await deliver(w, update(1))
  expect(await ui.find({ type: 'Button', key: 'Show ticket' })).toBeDefined()
  await ui.unmount()
})

test('the progress view draws the stations in the order the update lists them', async ($, on) => {
  const w = await opened($, on)
  const route = ['pr-ticket', 'execute-ticket', 'review-diff']
  await deliver(w, update(0, 'running', NOW, route))
  const ui = await mount($, 'terminal')
  expect((await rows(ui)).map(r => r.split(/\s+/)[1])).toEqual(route)
  await ui.unmount()
})

test('each station row shows the state the update gave it', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  const ui = await mount($, 'terminal')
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
  const ui = await mount($, 'terminal')
  expect((await row(ui, 'implement-ticket')).text).toMatch(/ {2}3m 01s$/)
  await ui.unmount()
})

test('the running timer counts up between updates', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1, 'running', NOW))
  const ui = await mount($, 'terminal')
  await w.clock.advance(4000)
  expect((await row(ui, 'implement-ticket')).text).toMatch(/ {2}0m 05s$/)
  await ui.unmount()
})

test('a done station shows no timer', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  const ui = await mount($, 'terminal')
  expect((await row(ui, 'architect-ticket')).text).toMatch(/done$/)
  await ui.unmount()
})

test('a not-started station shows no timer', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  const ui = await mount($, 'terminal')
  expect((await row(ui, 'refactor-ticket')).text).toMatch(/not started$/)
  await ui.unmount()
})

test('a done station draws its symbol in the done colour', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  const ui = await mount($, 'terminal')
  const r = await row(ui, 'architect-ticket')
  expect([r.text.startsWith(`${S.done} `), r.props.color]).toEqual([true, C.done])
  await ui.unmount()
})

test('a running station draws a spinner frame in the running colour', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  const ui = await mount($, 'terminal')
  const r = await row(ui, 'implement-ticket')
  expect([S.spinner.includes(r.text[0]), r.props.color]).toEqual([true, C.running])
  await ui.unmount()
})

test('a not-started station draws the idle symbol dim', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  const ui = await mount($, 'terminal')
  const r = await row(ui, 'refactor-ticket')
  expect([r.text.startsWith(`${S.idle} `), r.props.dimColor]).toEqual([true, true])
  await ui.unmount()
})

test('the header counts done stations out of the update', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(2))
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: '2 of 5' })).toBeDefined()
  await ui.unmount()
})

/** The header bar's cell for the station at `index` in the update, by position among the bar glyphs. */
async function cell(ui: any, index: number) {
  const glyphs = new Set(Object.values(S.bar).map(c => c.glyph))
  return (await ui.findAll({ type: 'Text' })).filter((t: any) => glyphs.has(t.text))[index]
}

test('the header shows the effort level', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: /^medium/ })).toBeDefined()
  await ui.unmount()
})

test('the header takes the first effort label when the ticket has two', async ($, on) => {
  const { w, ready } = await open($, on, 8)
  await ready()
  await deliver(w, update(1))
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: /^major/ })).toBeDefined()
  await ui.unmount()
})

test('with no effort label the header shows no bar', async ($, on) => {
  const { w, ready } = await open($, on, 7)
  await ready()
  await deliver(w, update(1))
  const ui = await mount($, 'terminal')
  await row(ui, 'architect-ticket')
  expect(await cell(ui, 0)).toBeUndefined()
  await ui.unmount()
})

for (const [state, index, bar, colour] of [
  ['done', 0, S.bar.done, C.done],
  ['running', 1, S.bar.running, C.running],
  ['not started', 2, S.bar.notStarted, undefined],
] as const) {
  test(`a ${state} station draws its bar cell from the settings`, async ($, on) => {
    const w = await opened($, on)
    await deliver(w, update(1))
    const ui = await mount($, 'terminal')
    const found = await cell(ui, index)
    // A cell with no colour of its own draws dim.
    expect([found?.text, colour ? found?.props.color : found?.props.dimColor]).toEqual([bar.glyph, colour ?? true])
    await ui.unmount()
  })
}

test('a halted station draws its bar cell from the settings', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1, 'halted'))
  const ui = await mount($, 'terminal')
  const found = await cell(ui, 1)
  expect([found?.text, found?.props.color]).toEqual([S.bar.halted.glyph, C.halted])
  await ui.unmount()
})

test('station names are padded so the state words line up', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  const ui = await mount($, 'terminal')
  expect((await row(ui, 'pr-ticket')).text).toBe(`${S.idle} ${'pr-ticket'.padEnd('architect-ticket'.length)}  not started`)
  await ui.unmount()
})

// Later updates replace the picture

test('a later update replaces the stations the pane held', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  await deliver(w, update(0, 'running', NOW, ['execute-ticket', 'review-diff']))
  const ui = await mount($, 'terminal')
  expect((await rows(ui)).map(r => r.split(/\s+/)[1])).toEqual(['execute-ticket', 'review-diff'])
  await ui.unmount()
})

test('an update with the next station running moves the timer to it', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1, 'running', NOW - 9 * MIN))
  await deliver(w, update(2, 'running', NOW))
  const ui = await mount($, 'terminal')
  expect((await row(ui, 'refactor-ticket')).text).toMatch(/running {2}0m 0\ds$/)
  await ui.unmount()
})

test('a resumed run restarts the timer from its new start time', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1, 'halted'))
  await deliver(w, update(1, 'running', NOW))
  const ui = await mount($, 'terminal')
  expect((await row(ui, 'implement-ticket')).text).toMatch(/running {2}0m 0\ds$/)
  await ui.unmount()
})

test('a mailbox file that is not an update keeps the stations the pane held', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  await deliverText(w, '{"stations": "broken"}')
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: rowOf('implement-ticket', 'running') })).toBeDefined()
  await ui.unmount()
})

// A halt

test('a halted station shows as halted', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1, 'halted'))
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: rowOf('implement-ticket', 'halted') })).toBeDefined()
  await ui.unmount()
})

test('a halted station draws the halted symbol in the halted colour', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1, 'halted'))
  const ui = await mount($, 'terminal')
  const r = await row(ui, 'implement-ticket')
  expect([r.text.startsWith(`${S.halted} `), r.props.color]).toEqual([true, C.halted])
  await ui.unmount()
})

test('a halted station shows no timer', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1, 'halted'))
  const ui = await mount($, 'terminal')
  expect((await row(ui, 'implement-ticket')).text).toMatch(/halted$/)
  await ui.unmount()
})

// The finish

test('a finished run shows every station done', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(MEDIUM.length))
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: '5 of 5' })).toBeDefined()
  await ui.unmount()
})

// The orchestrator's exit

test('an orchestrator that exits with a station running shows it halted', async ($, on) => {
  const w = await opened($, on)
  await orchestrator($, 5)
  await deliver(w, update(1))
  await exited($, 3)
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: rowOf('implement-ticket', 'halted') })).toBeDefined()
  await ui.unmount()
})

test('an orchestrator that exits 0 with a station still running shows it halted', async ($, on) => {
  const w = await opened($, on)
  await orchestrator($, 5)
  await deliver(w, update(1))
  await exited($, 0)
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: rowOf('implement-ticket', 'halted') })).toBeDefined()
  await ui.unmount()
})

test('an orchestrator that exits after its last update leaves every station done', async ($, on) => {
  const w = await opened($, on)
  await orchestrator($, 5)
  await deliver(w, update(MEDIUM.length))
  await exited($, 0)
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: '5 of 5' })).toBeDefined()
  await ui.unmount()
})

test('an orchestrator exit reads an update still in the mailbox before marking the halt', async ($, on) => {
  const w = await opened($, on)
  await orchestrator($, 5)
  await deliver(w, update(1))
  w.files.set(inbox(w), JSON.stringify(update(2)))
  await exited($, 3)
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: rowOf('refactor-ticket', 'halted') })).toBeDefined()
  await ui.unmount()
})

test('an orchestrator exit leaves the stations before the running one done', async ($, on) => {
  const w = await opened($, on)
  await orchestrator($, 5)
  await deliver(w, update(2))
  await exited($, 3)
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: rowOf('implement-ticket', 'done') })).toBeDefined()
  await ui.unmount()
})

test('an orchestrator run in the foreground is not watched for its exit', async ($, on) => {
  const w = await opened($, on)
  await orchestrator($, 5, false)
  await deliver(w, update(1))
  await exited($, 3)
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: rowOf('implement-ticket', 'running') })).toBeDefined()
  await ui.unmount()
})

// State in memory for the session

test('an update that arrives before the pane opens shows when it opens', async ($, on) => {
  const { w } = await open($, on)
  await start($)
  await deliver(w, update(2))
  await skill($, 'tdd-ticket', '5')
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: rowOf('refactor-ticket', 'running') })).toBeDefined()
  await ui.unmount()
})

test('the pane opens on the progress view when it already holds stations', async ($, on) => {
  const { w } = await open($, on)
  await start($)
  await deliver(w, update(1))
  await skill($, 'tdd-ticket', '5')
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Button', key: 'Show ticket' })).toBeDefined()
  await ui.unmount()
})

test('the pane on another ticket shows the stations it holds', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  await skill($, 'tdd-ticket', '6')
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: rowOf('implement-ticket', 'running') })).toBeDefined()
  await ui.unmount()
})

test('the session ending drops the stations the pane held', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  await $.session.end({ reason: 'clear', sessionId: 'session-1' })
  await skill($, 'tdd-ticket', '5')
  const ui = await mount($, 'terminal')
  await ui.press({ key: 'Show progress' })
  expect(await rows(ui)).toEqual([])
  await ui.unmount()
})

// CI

test('CI shows green when every check passed', async ($, on) => {
  const w = await opened($, on)
  w.pr!.rollup = [PASSED, PASSED]
  await deliver(w, update(1))
  await w.clock.advance(5000)
  const ui = await mount($, 'terminal')
  expect((await ui.find({ type: 'Text', text: 'CI green' }))?.props.color).toBe(C.done)
  await ui.unmount()
})

test('CI shows red once a check failed and none runs', async ($, on) => {
  const w = await opened($, on)
  w.pr!.rollup = [PASSED, FAILED]
  await deliver(w, update(1))
  await w.clock.advance(5000)
  const ui = await mount($, 'terminal')
  expect((await ui.find({ type: 'Text', text: 'CI red' }))?.props.color).toBe(C.halted)
  await ui.unmount()
})

test('CI shows running while a check runs, even after one failed', async ($, on) => {
  const w = await opened($, on)
  w.pr!.rollup = [FAILED, RUNNING]
  await deliver(w, update(1))
  await w.clock.advance(5000)
  const ui = await mount($, 'terminal')
  expect((await ui.find({ type: 'Text', text: 'CI running' }))?.props.color).toBe(C.waiting)
  await ui.unmount()
})

test('CI shows unavailable, dim, when the head commit has no checks', async ($, on) => {
  const w = await opened($, on)
  w.pr!.rollup = []
  await deliver(w, update(1))
  await w.clock.advance(5000)
  const ui = await mount($, 'terminal')
  expect((await ui.find({ type: 'Text', text: 'CI unavailable' }))?.props.dimColor).toBe(true)
  await ui.unmount()
})

test('CI shows unavailable when there is no ticket PR', async ($, on) => {
  const w = await opened($, on)
  w.pr = undefined
  await deliver(w, update(1))
  await w.clock.advance(5000)
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: 'CI unavailable' })).toBeDefined()
  await ui.unmount()
})

test('CI shows unavailable when GitHub cannot be reached', async ($, on) => {
  const w = await opened($, on)
  w.pr!.rollup = [PASSED]
  await w.clock.advance(5000)
  w.isPrDown = true
  await deliver(w, update(1))
  await w.clock.advance(5000)
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: 'CI unavailable' })).toBeDefined()
  await ui.unmount()
})

test('the CI row links the ticket PR beside the CI state', async ($, on) => {
  const w = await opened($, on)
  w.pr!.rollup = [PASSED]
  await deliver(w, update(1))
  await w.clock.advance(5000)
  const ui = await mount($, 'terminal')
  expect((await ui.find({ type: 'Link' }))?.props.href).toBe(PR_URL)
  await ui.unmount()
})

test('the CI row shows no PR link when there is no ticket PR', async ($, on) => {
  const w = await opened($, on)
  w.pr = undefined
  await deliver(w, update(1))
  await w.clock.advance(5000)
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Link' })).toBeUndefined()
  await ui.unmount()
})

test('red CI leaves a done station done', async ($, on) => {
  const w = await opened($, on)
  w.pr!.rollup = [FAILED]
  await deliver(w, update(2))
  await w.clock.advance(5000)
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: rowOf('implement-ticket', 'done') })).toBeDefined()
  await ui.unmount()
})

test('running CI leaves a done station done', async ($, on) => {
  const w = await opened($, on)
  w.pr!.rollup = [RUNNING]
  await deliver(w, update(2))
  await w.clock.advance(5000)
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: rowOf('implement-ticket', 'done') })).toBeDefined()
  await ui.unmount()
})

test('the progress view shows no commit subject', async ($, on) => {
  const w = await opened($, on)
  w.subjects = ['feat: #5 implement green']
  await deliver(w, update(2))
  await w.clock.advance(5000)
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: 'feat: #5 implement green' })).toBeUndefined()
  await ui.unmount()
})

// The flip key and the lines on the progress view

test('the flip key shows the ticket view from the progress view', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  const ui = await mount($, 'terminal')
  await ui.press({ key: 'Show ticket' })
  expect(await ui.find({ type: 'Markdown' })).toBeDefined()
  await ui.unmount()
})

test('the pane opens a new ticket on its own view after a flip on the last one', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  const ui = await mount($, 'terminal')
  await ui.press({ key: 'Show ticket' })
  w.branch = '6-small-fix'
  await w.clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: rowOf('architect-ticket') })).toBeDefined()
  await ui.unmount()
})

test('a flip back to the ticket view stays after the next update', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  const ui = await mount($, 'terminal')
  await ui.press({ key: 'Show ticket' })
  await deliver(w, update(2))
  expect(await ui.find({ type: 'Markdown' })).toBeDefined()
  await ui.unmount()
})

test('the progress view keeps the ticket title in bold', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  const ui = await mount($, 'terminal')
  expect((await ui.find({ type: 'Text', text: 'Add search' }))?.props.bold).toBe(true)
  await ui.unmount()
})

test('the progress view shows the unreachable line in the warning colour', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  w.isGitHubDown = true
  await skill($, 'tdd-ticket', '5')
  const ui = await mount($, 'terminal')
  const line = await ui.find({ type: 'Text', text: "Couldn't reach GitHub. Showing the last copy." })
  expect(line?.props.color).toBe(C.warning)
  await ui.unmount()
})

test('the progress view shows the off-branch line in the warning colour', async ($, on) => {
  const w = await opened($, on)
  await deliver(w, update(1))
  w.branch = 'main'
  await w.clock.advance(5000)
  const ui = await mount($, 'terminal')
  expect((await ui.find({ type: 'Text', text: 'Off its branch: on main.' }))?.props.color).toBe(C.warning)
  await ui.unmount()
})
