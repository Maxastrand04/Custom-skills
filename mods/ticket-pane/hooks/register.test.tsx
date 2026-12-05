import { expect, mock, test } from 'claude-code/testing'
import type { On } from 'claude-code'

import { cantOpenToast, findTicket, PANE_ID } from './register'

type Issue = { title: string; body: string }

/**
 * The world beneath the Mod: a git branch and GitHub issues the test can
 * change, with every pane open, close and toast recorded.
 */
function world(on: On, start: { branch?: string; issues?: Record<number, Issue>; placed?: string } = {}) {
  const w = {
    branch: start.branch ?? '',
    issues: start.issues ?? {},
    isGitHubDown: false,
    // undefined: every open is placed; a string: refused with that reason.
    notPlaced: start.placed,
    opens: [] as { id: string; title?: string }[],
    closes: [] as string[],
    toasts: [] as string[],
  }
  const ran = (exitCode: number, stdout: string) => ({
    value: { exitCode, stdout, stderr: exitCode ? 'error' : '', isStdoutTruncated: false, isStderrTruncated: false },
  })
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.end', (_, e) => ({ sessionId: e.sessionId }))
  on('skill.prompt', (_, e) => ({ text: e.text }))
  on('command.run', () => ({ text: 'engine' }))
  on('process.run', (_, e) => {
    if (e.argv[0] === 'git') return ran(0, w.branch ? `${w.branch}\n` : '')
    if (e.argv[0] === 'gh' && e.argv.includes('issue') && e.argv.includes('view')) {
      if (w.isGitHubDown) return ran(1, '')
      const n = Number(e.argv.find(a => /^\d+$/.test(a)))
      const issue = w.issues[n]
      return issue ? ran(0, JSON.stringify(issue)) : ran(1, '')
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
  12: { title: 'Twelve', body: 'Body of twelve.' },
  34: { title: 'Add login', body: '## Goal\n\nA login form.' },
  56: { title: 'Fix logout', body: 'Logout body.' },
  78: { title: 'Empty one', body: '  \n' },
}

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

async function mount($: any, surface: (typeof SURFACES)[number]) {
  return $.ui.mount({
    plugin: 'ticket-pane',
    surface,
    component: 'Pane',
    requestId: PANE_ID,
    props: {
      title: 'Ticket',
      isFocused: false,
      bodyColumns: 60,
      placement: 'dock',
      scroll: { offset: 0, bodyRows: 30 },
      view: {},
    },
  })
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

test('a branch switch GitHub failed on swaps the ticket once GitHub answers', async ($, on) => {
  const clock = mock.clock(on)
  const w = world(on, { issues: ISSUES, branch: '34-add-login' })
  await start($)
  await skill($, 'tdd-ticket')
  w.branch = '56-fix-logout'
  w.isGitHubDown = true
  await clock.advance(5000)
  expect(lastTitle(w)).toBe('Ticket #34')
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
