import { expect, mock, test } from 'claude-code/testing'
import type { On } from 'claude-code'

import { FLIP_KEY, PANE_ID, readProgress, ROUTES } from './register'
import type { ProgressInput, StationState } from './register'

// readProgress, the progress reader

const MEDIUM: ProgressInput = { number: 5, level: 'medium', subjects: [] }

function states(input: ProgressInput): Record<string, StationState> {
  return Object.fromEntries(readProgress(input).stations.map(s => [s.name, s.state]))
}

function pr(checks?: 'pending' | 'passing' | 'failing', commentHeads: string[] = []) {
  return { url: 'https://github.com/o/r/pull/9', checks, commentHeads }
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

test('readProgress has started once the first station commits', () => {
  expect(readProgress({ ...MEDIUM, subjects: ['feat: #5 architect red'] }).hasStarted).toBe(true)
})

test('readProgress gives the PR URL when a PR exists', () => {
  expect(readProgress({ ...MEDIUM, pr: pr() }).prUrl).toBe('https://github.com/o/r/pull/9')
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

// The pane: the world beneath the Mod

type Issue = { title: string; body: string; labels?: string[] }

/**
 * A git branch, GitHub issues and one ticket PR the test can change, with
 * every pane open recorded, and a Bash tool that starts background tasks.
 */
function world(on: On, start: { branch?: string; issues?: Record<number, Issue> } = {}) {
  const w = {
    branch: start.branch ?? '',
    issues: start.issues ?? {},
    // Commit subjects on the branch, newest first.
    subjects: [] as string[],
    pr: undefined as undefined | { url: string; checks?: 'pending' | 'passing' | 'failing'; comments: string[] },
    isPrDown: false,
    opens: [] as { id: string; title?: string }[],
  }
  const ran = (exitCode: number, stdout: string) => ({
    value: { exitCode, stdout, stderr: exitCode ? 'error' : '', isStdoutTruncated: false, isStderrTruncated: false },
  })
  const rollup = (checks?: 'pending' | 'passing' | 'failing') =>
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
      const n = Number(e.argv.find(a => /^\d+$/.test(a)))
      const issue = w.issues[n]
      if (!issue) return ran(1, '')
      const labels = (issue.labels ?? []).map(name => ({ name }))
      return ran(0, JSON.stringify({ title: issue.title, body: issue.body, labels }))
    }
    if (e.argv[0] === 'gh' && e.argv.includes('pr') && e.argv.includes('view')) {
      if (w.isPrDown || !w.pr) return ran(1, '')
      const comments = w.pr.comments.map(body => ({ body }))
      return ran(0, JSON.stringify({ url: w.pr.url, statusCheckRollup: rollup(w.pr.checks), comments }))
    }
    return ran(1, '')
  })
  on('ui.open', (_, e) => {
    w.opens.push({ id: e.id, title: e.title })
    return { value: { isPlaced: true } }
  })
  on('ui.close', () => ({ value: undefined }))
  on('ui.toast', () => ({ value: undefined }))
  return w
}

const PR_URL = 'https://github.com/o/r/pull/9'

const ISSUES: Record<number, Issue> = {
  5: { title: 'Station view', body: 'Body.', labels: ['ticket:task', 'effort:medium'] },
  6: { title: 'Small fix', body: 'Body.', labels: ['effort:minor'] },
  7: { title: 'No label', body: 'Body.', labels: ['ticket:task'] },
  8: { title: 'Two labels', body: 'Body.', labels: ['effort:major', 'effort:minor'] },
}

const SURFACES = ['terminal', 'desktop'] as const

async function start($: any) {
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
}

async function skill($: any, name: string, args?: string) {
  const text = args === undefined ? 'Skill text.' : `Skill text.\n\nARGUMENTS: ${args}`
  return $.skill.prompt({ skill: name, text, frontmatter: {}, source: 'userSettings' })
}

async function orchestrator($: any, n: number, background = true) {
  const command = `python3 "/Users/me/.claude/skills/tdd-ticket/orchestrator.py" run "${n}" "${n}-station-view" "medium"`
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

/** Starts a session with the pane on ticket 5, its branch checked out, and the clock mocked. */
async function open($: any, on: On, n = 5) {
  const clock = mock.clock(on)
  const w = world(on, { branch: `${n}-station-view`, issues: ISSUES })
  w.pr = { url: PR_URL, comments: [] }
  return { clock, w, ready: async () => (await start($), await skill($, 'tdd-ticket', String(n))) }
}

async function line(ui: any, text: string | RegExp) {
  return ui.find({ type: 'Text', text })
}

/** Guard: fails the test unless the progress view is drawn, so an absence check means something. */
async function onProgress(ui: any) {
  if (!(await line(ui, /^architect-ticket {2}|^execute-ticket {2}/))) throw new Error('the progress view is not drawn')
}

// The ticket finder reads the effort label

for (const surface of SURFACES) {
  test(`the progress view lists the route the effort label picks, on ${surface}`, async ($, on) => {
    const { w, ready } = await open($, on, 6)
    w.subjects = ['test: #6 red']
    await ready()
    const ui = await mount($, surface)
    expect(await line(ui, /^review-diff {2}/)).toBeDefined()
    await ui.unmount()
  })
}

test('the progress view takes the first effort label when the ticket has two', async ($, on) => {
  const { w, ready } = await open($, on, 8)
  w.subjects = ['feat: #8 architect red']
  await ready()
  const ui = await mount($, 'terminal')
  expect(await line(ui, /^implement-ticket {2}/)).toBeDefined()
  await ui.unmount()
})

test('the progress view says the label is missing for a ticket with no effort label', async ($, on) => {
  const { w, ready } = await open($, on, 7)
  w.subjects = ['feat: #7 architect red']
  await ready()
  const ui = await mount($, 'terminal')
  expect(await line(ui, 'No effort label, so only finished stations show.')).toBeDefined()
  await ui.unmount()
})

test('the progress view lists only the finished stations for a ticket with no effort label', async ($, on) => {
  const { w, ready } = await open($, on, 7)
  w.subjects = ['feat: #7 architect red']
  await ready()
  const ui = await mount($, 'terminal')
  await onProgress(ui)
  expect(await line(ui, /^implement-ticket {2}/)).toBeUndefined()
  await ui.unmount()
})

// Behaviour 1: the pane switches once the first station commits

test('the pane switches to the progress view once the first station commits', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  await ready()
  const ui = await mount($, 'terminal')
  w.subjects = ['feat: #5 architect red']
  await clock.advance(5000)
  expect(await line(ui, 'architect-ticket  done')).toBeDefined()
  await ui.unmount()
})

test('the pane opens a ticket already started on the progress view', async ($, on) => {
  const { w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  const ui = await mount($, 'terminal')
  expect(await line(ui, 'architect-ticket  done')).toBeDefined()
  await ui.unmount()
})

test('the progress view keeps the ticket title in bold', async ($, on) => {
  const { w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  const ui = await mount($, 'terminal')
  await onProgress(ui)
  expect((await line(ui, 'Station view'))?.props.bold).toBe(true)
  await ui.unmount()
})

test('the progress view draws a not-started station dim', async ($, on) => {
  const { w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  const ui = await mount($, 'terminal')
  expect((await line(ui, 'pr-ticket  not started'))?.props.dimColor).toBe(true)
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
  expect(await line(ui, "Couldn't reach GitHub. Showing the last copy.")).toBeDefined()
  await ui.unmount()
})

// Behaviour 2: running and next

test('a live orchestrator run for the shown ticket shows the next station as running', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  await orchestrator($, 5)
  const ui = await mount($, 'terminal')
  await clock.advance(5000)
  expect(await line(ui, 'implement-ticket  running')).toBeDefined()
  await ui.unmount()
})

test('a live orchestrator run shows the station after the running one as next', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  await orchestrator($, 5)
  const ui = await mount($, 'terminal')
  await clock.advance(5000)
  expect(await line(ui, 'refactor-ticket  next')).toBeDefined()
  await ui.unmount()
})

test('an orchestrator run for another ticket leaves the next station as next', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  await orchestrator($, 12)
  const ui = await mount($, 'terminal')
  await clock.advance(5000)
  expect(await line(ui, 'implement-ticket  next')).toBeDefined()
  await ui.unmount()
})

test('an orchestrator run in the foreground leaves the next station as next', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  await orchestrator($, 5, false)
  const ui = await mount($, 'terminal')
  await clock.advance(5000)
  expect(await line(ui, 'implement-ticket  next')).toBeDefined()
  await ui.unmount()
})

test('a station skill started by hand for the shown ticket shows as running', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  await skill($, 'refactor-ticket', '5')
  const ui = await mount($, 'terminal')
  await clock.advance(5000)
  expect(await line(ui, 'refactor-ticket  running')).toBeDefined()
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
  expect(await line(ui, 'implement-ticket  done')).toBeDefined()
  await ui.unmount()
})

test('a station run in another window shows as next', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  const ui = await mount($, 'terminal')
  await clock.advance(5000)
  expect(await line(ui, 'implement-ticket  next')).toBeDefined()
  await ui.unmount()
})

// Behaviour 3: done, and CI on the head station

test('a station commit landing while the pane is open marks it done', async ($, on) => {
  const { clock, w, ready } = await open($, on)
  w.subjects = ['feat: #5 architect red']
  await ready()
  const ui = await mount($, 'terminal')
  w.subjects = ['feat: #5 implement green', ...w.subjects]
  w.pr = { url: PR_URL, checks: 'passing', comments: [] }
  await clock.advance(5000)
  expect(await line(ui, 'implement-ticket  done')).toBeDefined()
  await ui.unmount()
})

test('the head station shows waiting on CI while the PR checks run', async ($, on) => {
  const { w, ready } = await open($, on)
  w.subjects = ['feat: #5 implement green', 'feat: #5 architect red']
  w.pr = { url: PR_URL, checks: 'pending', comments: [] }
  await ready()
  const ui = await mount($, 'terminal')
  expect(await line(ui, 'implement-ticket  waiting on CI')).toBeDefined()
  await ui.unmount()
})

test('the head station shows failed when a PR check fails', async ($, on) => {
  const { w, ready } = await open($, on)
  w.subjects = ['feat: #5 implement green', 'feat: #5 architect red']
  w.pr = { url: PR_URL, checks: 'failing', comments: [] }
  await ready()
  const ui = await mount($, 'terminal')
  expect(await line(ui, 'implement-ticket  failed')).toBeDefined()
  await ui.unmount()
})

test('a station note on the ticket PR marks it done', async ($, on) => {
  const { w, ready } = await open($, on, 6)
  w.subjects = ['feat: #6 green', 'test: #6 red']
  w.pr = { url: PR_URL, comments: ['Ticket PR body', '## review-diff note\n\nAll clear.'] }
  await ready()
  const ui = await mount($, 'terminal')
  expect(await line(ui, 'review-diff  done')).toBeDefined()
  await ui.unmount()
})

test('a station note heading below the first line of a comment does not count', async ($, on) => {
  const { w, ready } = await open($, on, 6)
  w.subjects = ['feat: #6 green', 'test: #6 red']
  w.pr = { url: PR_URL, comments: ['Thanks.\n\n## review-diff note'] }
  await ready()
  const ui = await mount($, 'terminal')
  expect(await line(ui, 'review-diff  next')).toBeDefined()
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
  expect(await line(ui, 'implement-ticket  done')).toBeDefined()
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
  expect(await line(ui, 'implement-ticket  waiting on CI')).toBeDefined()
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
  expect(await line(ui, 'The orchestrator stopped.')).toBeDefined()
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
  expect(await line(ui, 'implement-ticket  next')).toBeDefined()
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
  expect(await line(ui, 'The orchestrator stopped.')).toBeUndefined()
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
  expect(await line(ui, 'implement-ticket  next')).toBeDefined()
  await ui.unmount()
})

// Behaviour 4: the flip key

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
    expect(await line(ui, 'architect-ticket  next')).toBeDefined()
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
  expect(await line(ui, /^execute-ticket {2}/)).toBeDefined()
  await ui.unmount()
})
