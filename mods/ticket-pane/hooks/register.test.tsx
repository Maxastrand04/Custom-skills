import { expect, mock, test } from 'claude-code/testing'
import type { On } from 'claude-code'

import { cantOpenToast, findTicket, FLIP_KEY, PANE_ID, readProgress, ROUTES } from './register'
import type { ProgressInput, StationState } from './register'

type Issue = { title: string; body: string; labels?: string[] }

type Checks = 'pending' | 'passing' | 'failing'

/**
 * The world beneath the Mod: a git branch, GitHub issues and one ticket PR the
 * test can change, with every pane open, close and toast recorded, and a Bash
 * tool that starts background tasks.
 */
function world(on: On, start: { branch?: string; issues?: Record<number, Issue>; placed?: string } = {}) {
  const w = {
    branch: start.branch ?? '',
    issues: start.issues ?? {},
    isGitHubDown: false,
    // Commit subjects on the branch, newest first.
    subjects: [] as string[],
    // `rollup`, when set, is the raw statusCheckRollup, in place of the one check run `checks` makes.
    pr: undefined as undefined | { url: string; checks?: Checks; rollup?: object[]; comments: string[] },
    isPrDown: false,
    // undefined: every open is placed; a string: refused with that reason.
    notPlaced: start.placed,
    opens: [] as { id: string; title?: string }[],
    closes: [] as string[],
    toasts: [] as string[],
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
  on('process.run', (_, e) => {
    if (e.argv[0] === 'git' && e.argv.includes('log')) return ran(0, w.subjects.map(s => `${s}\n`).join(''))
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
      const comments = w.pr.comments.map(body => ({ body }))
      const statusCheckRollup = w.pr.rollup ?? rollup(w.pr.checks)
      return ran(0, JSON.stringify({ url: w.pr.url, statusCheckRollup, comments }))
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
  const clock = mock.clock(on)
  const w = world(on, { branch: `${n}-add-search`, issues: ISSUES })
  w.pr = { url: PR_URL, comments: [] }
  return { clock, w, ready: async () => (await start($), await skill($, 'tdd-ticket', String(n))) }
}

/** Guard: fails the test unless the progress view is drawn, so an absence check means something. */
async function onProgress(ui: any) {
  if (!(await ui.find({ type: 'Text', text: /^architect-ticket {2}|^execute-ticket {2}/ }))) {
    throw new Error('the progress view is not drawn')
  }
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

// readProgress

const MEDIUM: ProgressInput = { number: 5, level: 'medium', subjects: [] }

function states(input: ProgressInput): Record<string, StationState> {
  return Object.fromEntries(readProgress(input).stations.map(s => [s.name, s.state]))
}

function pr(checks?: Checks, commentHeads: string[] = []) {
  return { url: PR_URL, checks, commentHeads }
}

test('readProgress lists every station on the route, in route order', () => {
  expect(readProgress(MEDIUM).stations.map(s => s.name)).toEqual([...ROUTES.medium])
})

test('readProgress marks a station done by its commit', () => {
  expect(states({ ...MEDIUM, subjects: ['feat: #5 architect red'] })['architect-ticket']).toBe('done')
})

test('readProgress counts a hand-made commit with a station subject, any type, as that station', () => {
  const subjects = ['chore: #5 implement green', 'feat: #5 architect red']
  expect(states({ ...MEDIUM, subjects })['implement-ticket']).toBe('done')
})

test('readProgress ignores a station subject naming another issue', () => {
  expect(states({ ...MEDIUM, subjects: ['feat: #6 architect red'] })['architect-ticket']).not.toBe('done')
})

test('readProgress ignores a subject with no type', () => {
  expect(states({ ...MEDIUM, subjects: ['#5 architect red'] })['architect-ticket']).not.toBe('done')
})

test('readProgress marks review-diff done by its note with no commit', () => {
  const input: ProgressInput = {
    number: 5,
    level: 'minor',
    subjects: ['feat: #5 green', 'test: #5 red'],
    pr: pr(undefined, ['## review-diff note']),
  }
  expect(states(input)['review-diff']).toBe('done')
})

test('readProgress marks pr-ticket done by its note', () => {
  const input: ProgressInput = {
    ...MEDIUM,
    subjects: ['test: #5 tidy and fold'],
    pr: pr('passing', ['## pr-ticket note']),
  }
  expect(states(input)['pr-ticket']).toBe('done')
})

test('readProgress ignores a note for a station off the route', () => {
  expect(readProgress({ ...MEDIUM, pr: pr(undefined, ['## review-diff note']) }).hasStarted).toBe(false)
})

test('readProgress with no label ignores a note naming no station', () => {
  const input: ProgressInput = { number: 5, subjects: [], pr: pr(undefined, ['## design note']) }
  expect(readProgress(input).stations).toEqual([])
})

test('readProgress shows the head station as waiting on CI while its checks run', () => {
  const subjects = ['feat: #5 implement green', 'feat: #5 architect red']
  expect(states({ ...MEDIUM, subjects, pr: pr('pending') })['implement-ticket']).toBe('waiting on CI')
})

test('readProgress shows the head station as failed when a check fails', () => {
  const subjects = ['feat: #5 implement green', 'feat: #5 architect red']
  expect(states({ ...MEDIUM, subjects, pr: pr('failing') })['implement-ticket']).toBe('failed')
})

test('readProgress shows the head station as done once its checks pass', () => {
  const subjects = ['feat: #5 implement green', 'feat: #5 architect red']
  expect(states({ ...MEDIUM, subjects, pr: pr('passing') })['implement-ticket']).toBe('done')
})

test('readProgress shows the head station as done when its commit has no checks', () => {
  const subjects = ['feat: #5 implement green', 'feat: #5 architect red']
  expect(states({ ...MEDIUM, subjects, pr: pr(undefined) })['implement-ticket']).toBe('done')
})

test('readProgress keeps an earlier station done while the head checks fail', () => {
  const subjects = ['feat: #5 implement green', 'feat: #5 architect red']
  expect(states({ ...MEDIUM, subjects, pr: pr('failing') })['architect-ticket']).toBe('done')
})

test('readProgress gives no station the CI state when a commit no station made is newest', () => {
  const subjects = ['fix the typo', 'feat: #5 implement green', 'feat: #5 architect red']
  expect(states({ ...MEDIUM, subjects, pr: pr('failing') })['implement-ticket']).toBe('done')
})

test('readProgress shows no CI state when no PR exists', () => {
  const subjects = ['feat: #5 implement green', 'feat: #5 architect red']
  expect(states({ ...MEDIUM, subjects })['implement-ticket']).toBe('done')
})

test('readProgress shows the first unfinished station as running while the orchestrator lives', () => {
  const input: ProgressInput = {
    ...MEDIUM,
    subjects: ['feat: #5 architect red'],
    run: { kind: 'orchestrator', isAlive: true },
  }
  expect(states(input)['implement-ticket']).toBe('running')
})

test('readProgress shows the station after the running one as next', () => {
  const input: ProgressInput = {
    ...MEDIUM,
    subjects: ['feat: #5 architect red'],
    run: { kind: 'orchestrator', isAlive: true },
  }
  expect(states(input)['refactor-ticket']).toBe('next')
})

test('readProgress shows the stations past next as not started', () => {
  const input: ProgressInput = {
    ...MEDIUM,
    subjects: ['feat: #5 architect red'],
    run: { kind: 'orchestrator', isAlive: true },
  }
  expect(states(input)['unit-test-ticket']).toBe('not started')
})

test('readProgress shows a station started by hand in this session as running', () => {
  const input: ProgressInput = {
    ...MEDIUM,
    subjects: ['feat: #5 architect red'],
    run: { kind: 'by-hand', station: 'implement-ticket' },
  }
  expect(states(input)['implement-ticket']).toBe('running')
})

test('readProgress shows the station after a by-hand run as next', () => {
  const input: ProgressInput = {
    ...MEDIUM,
    subjects: ['feat: #5 architect red'],
    run: { kind: 'by-hand', station: 'implement-ticket' },
  }
  expect(states(input)['refactor-ticket']).toBe('next')
})

test('readProgress ignores a by-hand run for a station off the route', () => {
  const input: ProgressInput = {
    ...MEDIUM,
    subjects: ['feat: #5 architect red'],
    run: { kind: 'by-hand', station: 'execute-ticket' },
  }
  expect(states(input)['implement-ticket']).toBe('next')
})

test('readProgress ignores a by-hand run for a station already finished', () => {
  const input: ProgressInput = {
    ...MEDIUM,
    subjects: ['feat: #5 implement green', 'feat: #5 architect red'],
    run: { kind: 'by-hand', station: 'architect-ticket' },
  }
  expect(states(input)['refactor-ticket']).toBe('next')
})

test('readProgress shows the first unfinished station as next when this session runs nothing', () => {
  expect(states({ ...MEDIUM, subjects: ['feat: #5 architect red'] })['implement-ticket']).toBe('next')
})

test('readProgress shows no station as running when this session runs nothing', () => {
  const all = Object.values(states({ ...MEDIUM, subjects: ['feat: #5 architect red'] }))
  expect(all).not.toContain('running')
})

test('readProgress shows the next station as next after the orchestrator stopped', () => {
  const input: ProgressInput = {
    ...MEDIUM,
    subjects: ['feat: #5 architect red'],
    run: { kind: 'orchestrator', isAlive: false },
  }
  expect(states(input)['implement-ticket']).toBe('next')
})

test('readProgress says the orchestrator stopped after it exited with a stop or halt', () => {
  const input: ProgressInput = { ...MEDIUM, run: { kind: 'orchestrator', isAlive: false } }
  expect(readProgress(input).hasOrchestratorStopped).toBe(true)
})

test('readProgress does not say the orchestrator stopped while it lives', () => {
  const input: ProgressInput = { ...MEDIUM, run: { kind: 'orchestrator', isAlive: true } }
  expect(readProgress(input).hasOrchestratorStopped).toBe(false)
})

test('readProgress has not started before any station finishes', () => {
  expect(readProgress({ ...MEDIUM, subjects: ['chore: #5 start'] }).hasStarted).toBe(false)
})

test('readProgress has not started a minor ticket on its start commit', () => {
  expect(readProgress({ number: 6, level: 'minor', subjects: ['chore: #6 start'] }).hasStarted).toBe(false)
})

test('readProgress has started once the first station commits', () => {
  expect(readProgress({ ...MEDIUM, subjects: ['feat: #5 architect red'] }).hasStarted).toBe(true)
})

test('readProgress gives the PR URL when a PR exists', () => {
  expect(readProgress({ ...MEDIUM, pr: pr() }).prUrl).toBe(PR_URL)
})

test('readProgress gives no PR URL when no PR exists', () => {
  expect(readProgress(MEDIUM).prUrl).toBeUndefined()
})

test('readProgress counts refactor for execute-ticket on the minor route', () => {
  const input: ProgressInput = { number: 5, level: 'minor', subjects: ['refactor: #5 refactor'] }
  expect(states(input)['execute-ticket']).toBe('done')
})

test('readProgress counts refactor for refactor-ticket on the medium route', () => {
  const subjects = ['refactor: #5 refactor', 'feat: #5 implement green', 'feat: #5 architect red']
  expect(states({ ...MEDIUM, subjects })['refactor-ticket']).toBe('done')
})

test('readProgress says the label is missing when the ticket has no level', () => {
  expect(readProgress({ number: 5, subjects: [] }).isLabelMissing).toBe(true)
})

test('readProgress does not say the label is missing when the ticket has a level', () => {
  expect(readProgress(MEDIUM).isLabelMissing).toBe(false)
})

test('readProgress with no label lists only the finished stations, oldest first', () => {
  const subjects = ['feat: #5 implement green', 'feat: #5 architect red']
  const names = readProgress({ number: 5, subjects }).stations.map(s => s.name)
  expect(names).toEqual(['architect-ticket', 'implement-ticket'])
})

test('readProgress with no label lists a station finished only by its note', () => {
  const input: ProgressInput = { number: 5, subjects: ['feat: #5 green'], pr: pr(undefined, ['## review-diff note']) }
  expect(readProgress(input).stations.map(s => s.name)).toContain('review-diff')
})

test('readProgress with no label shows nothing running or next while the orchestrator lives', () => {
  const input: ProgressInput = {
    number: 5,
    subjects: ['feat: #5 architect red'],
    run: { kind: 'orchestrator', isAlive: true },
  }
  const all = readProgress(input).stations.map(s => s.state)
  expect(all.filter(s => s === 'running' || s === 'next')).toEqual([])
})

test('readProgress with no label counts refactor for refactor-ticket after an implement green commit', () => {
  const subjects = ['refactor: #5 refactor', 'feat: #5 implement green']
  expect(readProgress({ number: 5, subjects }).stations.map(s => s.name)).toContain('refactor-ticket')
})

test('readProgress with no label counts refactor for execute-ticket with no implement green commit', () => {
  const subjects = ['refactor: #5 refactor', 'feat: #5 green']
  const names = readProgress({ number: 5, subjects }).stations.map(s => s.name)
  expect(names).not.toContain('refactor-ticket')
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
  const clock = mock.clock(on)
  const w = world(on, { issues: ISSUES, branch: '34-add-login' })
  await start($)
  await skill($, 'tdd-ticket')
  w.branch = '56-fix-logout'
  await clock.advance(5000)
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: 'Fix logout' })).toBeDefined()
  await ui.unmount()
})

test('switching to a branch with another number retitles the pane', async ($, on) => {
  const clock = mock.clock(on)
  const w = world(on, { issues: ISSUES, branch: '34-add-login' })
  await start($)
  await skill($, 'tdd-ticket')
  w.branch = '56-fix-logout'
  await clock.advance(5000)
  expect(lastTitle(w)).toBe('Ticket #56')
})

test('a branch switch GitHub fails on keeps the shown ticket', async ($, on) => {
  const clock = mock.clock(on)
  const w = world(on, { issues: ISSUES, branch: '34-add-login' })
  await start($)
  await skill($, 'tdd-ticket')
  w.branch = '56-fix-logout'
  w.isGitHubDown = true
  await clock.advance(5000)
  expect(lastTitle(w)).toBe('Ticket #34')
})

test('a branch switch GitHub failed on swaps the ticket once GitHub answers', async ($, on) => {
  const clock = mock.clock(on)
  const w = world(on, { issues: ISSUES, branch: '34-add-login' })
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
  const clock = mock.clock(on)
  const w = world(on, { issues: ISSUES, branch: '34-add-login' })
  await start($)
  await skill($, 'tdd-ticket')
  w.branch = 'main'
  await clock.advance(5000)
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: 'Add login' })).toBeDefined()
  await ui.unmount()
})

test('switching to a branch with no number adds the off-branch line', async ($, on) => {
  const clock = mock.clock(on)
  const w = world(on, { issues: ISSUES, branch: '34-add-login' })
  await start($)
  await skill($, 'tdd-ticket')
  w.branch = 'main'
  await clock.advance(5000)
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: 'Off its branch: on main.' })).toBeDefined()
  await ui.unmount()
})

test('coming back to the ticket branch drops the off-branch line', async ($, on) => {
  const clock = mock.clock(on)
  const w = world(on, { issues: ISSUES, branch: '34-add-login' })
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
  await $.session.end({ reason: 'clear', sessionId: 's' })
  expect(w.closes).toContain(PANE_ID)
})

test('a session ending for another reason leaves the pane open', async ($, on) => {
  const w = world(on, { issues: ISSUES })
  await start($)
  await skill($, 'tdd-ticket', '34')
  await $.session.end({ reason: 'logout', sessionId: 's' })
  expect(w.closes).toHaveLength(0)
})

test('the branch check never closes the pane on its own', async ($, on) => {
  const clock = mock.clock(on)
  const w = world(on, { issues: ISSUES, branch: '34-add-login' })
  await start($)
  await skill($, 'tdd-ticket')
  w.branch = 'main'
  await clock.advance(20000)
  expect(w.closes).toHaveLength(0)
})

// The progress view and the effort label

for (const surface of SURFACES) {
  test(`the progress view lists the route the effort label picks, on ${surface}`, async ($, on) => {
    const { w, ready } = await open($, on, 6)
    w.subjects = ['test: #6 red']
    await ready()
    const ui = await mount($, surface)
    expect(await ui.find({ type: 'Text', text: /^review-diff {2}/ })).toBeDefined()
    await ui.unmount()
  })
}

test('the progress view takes the first effort label when the ticket has two', async ($, on) => {
  const { w, ready } = await open($, on, 8)
  w.subjects = ['feat: #8 architect red']
  await ready()
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: /^implement-ticket {2}/ })).toBeDefined()
  await ui.unmount()
})

test('the progress view says the label is missing for a ticket with no effort label', async ($, on) => {
  const { w, ready } = await open($, on, 7)
  w.subjects = ['feat: #7 architect red']
  await ready()
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: 'No effort label, so only finished stations show.' })).toBeDefined()
  await ui.unmount()
})

test('the progress view lists only the finished stations for a ticket with no effort label', async ($, on) => {
  const { w, ready } = await open($, on, 7)
  w.subjects = ['feat: #7 architect red']
  await ready()
  const ui = await mount($, 'terminal')
  await onProgress(ui)
  expect(await ui.find({ type: 'Text', text: /^implement-ticket {2}/ })).toBeUndefined()
  await ui.unmount()
})

// Switching to the progress view

test('the pane switches to the progress view once the first station commits', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  await ready()
  const ui = await mount($, 'terminal')
  w.subjects = ['feat: #5 architect red']
  await clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: 'architect-ticket  done' })).toBeDefined()
  await ui.unmount()
})

test('the pane opens a ticket already started on the progress view', async ($, on) => {
  const { w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: 'architect-ticket  done' })).toBeDefined()
  await ui.unmount()
})

test('the progress view keeps the ticket title in bold', async ($, on) => {
  const { w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  const ui = await mount($, 'terminal')
  await onProgress(ui)
  expect((await ui.find({ type: 'Text', text: 'Add search' }))?.props.bold).toBe(true)
  await ui.unmount()
})

test('the progress view draws a not-started station dim', async ($, on) => {
  const { w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  const ui = await mount($, 'terminal')
  expect((await ui.find({ type: 'Text', text: 'pr-ticket  not started' }))?.props.dimColor).toBe(true)
  await ui.unmount()
})

test('the progress view keeps the unreachable line when GitHub fails for the issue', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  const ui = await mount($, 'terminal')
  w.branch = '6-small-fix'
  w.issues = {}
  await clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: "Couldn't reach GitHub. Showing the last copy." })).toBeDefined()
  await ui.unmount()
})

// Running and next

test('a live orchestrator run for the shown ticket shows the next station as running', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  await orchestrator($, 5)
  const ui = await mount($, 'terminal')
  await clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: 'implement-ticket  running' })).toBeDefined()
  await ui.unmount()
})

test('a live orchestrator run shows the station after the running one as next', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  await orchestrator($, 5)
  const ui = await mount($, 'terminal')
  await clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: 'refactor-ticket  next' })).toBeDefined()
  await ui.unmount()
})

test('an orchestrator run for another ticket leaves the next station as next', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  await orchestrator($, 12)
  const ui = await mount($, 'terminal')
  await clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: 'implement-ticket  next' })).toBeDefined()
  await ui.unmount()
})

test('an orchestrator run in the foreground leaves the next station as next', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  await orchestrator($, 5, false)
  const ui = await mount($, 'terminal')
  await clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: 'implement-ticket  next' })).toBeDefined()
  await ui.unmount()
})

test('a station skill started by hand for the shown ticket shows as running', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  await skill($, 'refactor-ticket', '5')
  const ui = await mount($, 'terminal')
  await clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: 'refactor-ticket  running' })).toBeDefined()
  await ui.unmount()
})

test('a station started by hand stops showing as running once its commit lands', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  await skill($, 'implement-ticket', '5')
  const ui = await mount($, 'terminal')
  w.subjects = ['feat: #5 implement green', ...w.subjects]
  w.pr = { url: PR_URL, checks: 'passing', comments: [] }
  await clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: 'implement-ticket  done' })).toBeDefined()
  await ui.unmount()
})

test('a station run in another window shows as next', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  const ui = await mount($, 'terminal')
  await clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: 'implement-ticket  next' })).toBeDefined()
  await ui.unmount()
})

// Done, and CI on the head station

test('a station commit landing while the pane is open marks it done', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  const ui = await mount($, 'terminal')
  w.subjects = ['feat: #5 implement green', ...w.subjects]
  w.pr = { url: PR_URL, checks: 'passing', comments: [] }
  await clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: 'implement-ticket  done' })).toBeDefined()
  await ui.unmount()
})

test('the head station shows waiting on CI while the PR checks run', async ($, on) => {
  const { w, ready } = await open($, on)
  w.subjects = ['feat: #5 implement green', 'feat: #5 architect red']
  w.pr = { url: PR_URL, checks: 'pending', comments: [] }
  await ready()
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: 'implement-ticket  waiting on CI' })).toBeDefined()
  await ui.unmount()
})

test('the head station shows failed when a PR check fails', async ($, on) => {
  const { w, ready } = await open($, on)
  w.subjects = ['feat: #5 implement green', 'feat: #5 architect red']
  w.pr = { url: PR_URL, checks: 'failing', comments: [] }
  await ready()
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: 'implement-ticket  failed' })).toBeDefined()
  await ui.unmount()
})

test('the head station shows waiting on CI while a commit status is pending', async ($, on) => {
  const { w, ready } = await open($, on)
  w.subjects = ['feat: #5 implement green', 'feat: #5 architect red']
  w.pr = { url: PR_URL, rollup: [{ __typename: 'StatusContext', context: 'ci', state: 'PENDING' }], comments: [] }
  await ready()
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: 'implement-ticket  waiting on CI' })).toBeDefined()
  await ui.unmount()
})

test('the head station shows failed when a commit status errors', async ($, on) => {
  const { w, ready } = await open($, on)
  w.subjects = ['feat: #5 implement green', 'feat: #5 architect red']
  w.pr = { url: PR_URL, rollup: [{ __typename: 'StatusContext', context: 'ci', state: 'ERROR' }], comments: [] }
  await ready()
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: 'implement-ticket  failed' })).toBeDefined()
  await ui.unmount()
})

test('a station note on the ticket PR marks it done', async ($, on) => {
  const { w, ready } = await open($, on, 6)
  w.subjects = ['feat: #6 green', 'test: #6 red']
  w.pr = { url: PR_URL, comments: ['Ticket PR body', '## review-diff note\n\nAll clear.'] }
  await ready()
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: 'review-diff  done' })).toBeDefined()
  await ui.unmount()
})

test('a station note heading with leading space marks it done', async ($, on) => {
  const { w, ready } = await open($, on, 6)
  w.subjects = ['feat: #6 green', 'test: #6 red']
  w.pr = { url: PR_URL, comments: ['  ## review-diff note'] }
  await ready()
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: 'review-diff  done' })).toBeDefined()
  await ui.unmount()
})

test('a station note heading below the first line of a comment does not count', async ($, on) => {
  const { w, ready } = await open($, on, 6)
  w.subjects = ['feat: #6 green', 'test: #6 red']
  w.pr = { url: PR_URL, comments: ['Thanks.\n\n## review-diff note'] }
  await ready()
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: 'review-diff  next' })).toBeDefined()
  await ui.unmount()
})

test("the progress view shows no PR link on another ticket's branch", async ($, on) => {
  const { w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  w.branch = '6-small-fix'
  await ready()
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Link' })).toBeUndefined()
  await ui.unmount()
})

test('the progress view keeps its stations when the branch switches to one with no number', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  const ui = await mount($, 'terminal')
  w.branch = 'main'
  w.subjects = []
  await clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: 'architect-ticket  done' })).toBeDefined()
  await ui.unmount()
})

test('the progress view links the ticket PR', async ($, on) => {
  const { w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  const ui = await mount($, 'terminal')
  expect((await ui.find({ type: 'Link' }))?.props.href).toBe(PR_URL)
  await ui.unmount()
})

test('the progress view shows no PR link when no PR exists', async ($, on) => {
  const { w, ready } = await open($, on)
  w.subjects = ['feat: #5 implement green', 'feat: #5 architect red']
  w.pr = undefined
  await ready()
  const ui = await mount($, 'terminal')
  await onProgress(ui)
  expect(await ui.find({ type: 'Link' })).toBeUndefined()
  await ui.unmount()
})

test('the progress view shows the head station done when no PR exists', async ($, on) => {
  const { w, ready } = await open($, on)
  w.subjects = ['feat: #5 implement green', 'feat: #5 architect red']
  w.pr = undefined
  await ready()
  const ui = await mount($, 'terminal')
  expect(await ui.find({ type: 'Text', text: 'implement-ticket  done' })).toBeDefined()
  await ui.unmount()
})

test('a failed PR read keeps the last progress', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 implement green', 'feat: #5 architect red']
  w.pr = { url: PR_URL, checks: 'pending', comments: [] }
  await ready()
  const ui = await mount($, 'terminal')
  w.isPrDown = true
  await clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: 'implement-ticket  waiting on CI' })).toBeDefined()
  await ui.unmount()
})

// The orchestrator stops

test('an orchestrator that exits with a stop or halt adds a line saying it stopped', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  await orchestrator($, 5)
  await exited($, 3)
  const ui = await mount($, 'terminal')
  await clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: 'The orchestrator stopped.' })).toBeDefined()
  await ui.unmount()
})

test('an orchestrator that stopped leaves its next station as next', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  await orchestrator($, 5)
  await exited($, 1)
  const ui = await mount($, 'terminal')
  await clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: 'implement-ticket  next' })).toBeDefined()
  await ui.unmount()
})

test('an orchestrator that exits 0 adds no stopped line', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  await orchestrator($, 5)
  await exited($, 0)
  const ui = await mount($, 'terminal')
  await clock.advance(5000)
  await onProgress(ui)
  expect(await ui.find({ type: 'Text', text: 'The orchestrator stopped.' })).toBeUndefined()
  await ui.unmount()
})

test('an orchestrator that exits 0 leaves the next station as next', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  await orchestrator($, 5)
  await exited($, 0)
  const ui = await mount($, 'terminal')
  await clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: 'implement-ticket  next' })).toBeDefined()
  await ui.unmount()
})

// The flip key

test('the flip button presses on the flip key', async ($, on) => {
  const { ready } = await open($, on)
  await ready()
  const ui = await mount($, 'terminal')
  expect((await ui.find({ type: 'Button', key: 'Show progress' }))?.props.hotkey).toBe(FLIP_KEY)
  await ui.unmount()
})

for (const surface of SURFACES) {
  test(`the flip key shows the progress view from the ticket view, on ${surface}`, async ($, on) => {
    const { ready } = await open($, on)
    await ready()
    const ui = await mount($, surface)
    await ui.press({ key: 'Show progress' })
    expect(await ui.find({ type: 'Text', text: 'architect-ticket  next' })).toBeDefined()
    await ui.unmount()
  })

  test(`the flip key shows the ticket view from the progress view, on ${surface}`, async ($, on) => {
    const { w, ready } = await open($, on)
    w.subjects = ['feat: #5 architect red']
    await ready()
    const ui = await mount($, surface)
    await ui.press({ key: 'Show ticket' })
    expect(await ui.find({ type: 'Markdown' })).toBeDefined()
    await ui.unmount()
  })
}

test('a flip back to the ticket view stays after the next tick', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  const ui = await mount($, 'terminal')
  await ui.press({ key: 'Show ticket' })
  w.subjects = ['feat: #5 implement green', ...w.subjects]
  await clock.advance(5000)
  expect(await ui.find({ type: 'Markdown' })).toBeDefined()
  await ui.unmount()
})

test('the pane opens a new ticket on its own view after a flip on the last one', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  const ui = await mount($, 'terminal')
  await ui.press({ key: 'Show ticket' })
  w.branch = '6-small-fix'
  w.subjects = ['test: #6 red']
  await clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: /^execute-ticket {2}/ })).toBeDefined()
  await ui.unmount()
})
