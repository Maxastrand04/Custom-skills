import { expect, mock, test } from 'claude-code/testing'
import type { On } from 'claude-code'

import { PANE_ID, readDecisions, TICK_FAILED_TOAST, tickDecision } from './register'

const NOW = 1_800_000_000_000
const PR_URL = 'https://github.com/o/r/pull/9'
const SURFACES = ['terminal', 'desktop'] as const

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

/**
 * The world beneath the Mod: a clock at NOW, a git branch, one medium issue,
 * and a ticket PR whose comments GitHub serves and lets the Mod edit through
 * `gh api`, with every write and toast recorded.
 */
function world(on: On) {
  const w = {
    clock: mock.clock(on, { now: NOW }),
    branch: '5-add-search',
    subjects: ['feat: #5 architect red'],
    comments: [] as { id: number; body: string }[],
    isPrDown: false,
    isCommentReadDown: false,
    isWriteDown: false,
    writes: [] as { id: number; body: string }[],
    toasts: [] as string[],
  }
  const ran = (exitCode: number, stdout: string) => ({
    value: { exitCode, stdout, stderr: exitCode ? 'error' : '', isStdoutTruncated: false, isStderrTruncated: false },
  })
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('skill.prompt', (_, e) => ({ text: e.text }))
  on('process.run', (_, e) => {
    const argv = e.argv
    if (argv[0] === 'git' && argv.includes('log')) {
      return ran(0, w.subjects.map(s => `${Math.floor((NOW - 60_000) / 1000)} ${s}\n`).join(''))
    }
    if (argv[0] === 'git') return ran(0, `${w.branch}\n`)
    if (argv[0] === 'gh' && argv[1] === 'issue' && argv[2] === 'view') {
      return ran(0, JSON.stringify({ title: 'Add search', body: 'Body.', labels: [{ name: 'effort:medium' }] }))
    }
    if (argv[0] === 'gh' && argv[1] === 'pr' && argv[2] === 'view') {
      if (w.isPrDown) return ran(1, '')
      const comments = w.comments.map(c => ({ body: c.body, url: `${PR_URL}#issuecomment-${c.id}` }))
      return ran(0, JSON.stringify({ url: PR_URL, statusCheckRollup: [], comments }))
    }
    if (argv[0] === 'gh' && argv[1] === 'api') {
      const id = Number(argv.map(a => /^repos\/[^/]+\/[^/]+\/issues\/comments\/(\d+)$/.exec(a)?.[1]).find(Boolean))
      const comment = w.comments.find(c => c.id === id)
      const isPatch = argv.some((a, i) => (a === '-X' || a === '--method') && argv[i + 1] === 'PATCH')
      if (!comment) return ran(1, '')
      if (!isPatch) return w.isCommentReadDown ? ran(1, '') : ran(0, JSON.stringify(comment))
      if (w.isWriteDown) return ran(1, '')
      const field = argv.find((a, i) => argv[i - 1] === '-f' && a.startsWith('body='))
      if (field === undefined) return ran(1, '')
      comment.body = field.slice('body='.length)
      w.writes.push({ id, body: comment.body })
      return ran(0, JSON.stringify(comment))
    }
    return ran(1, '')
  })
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.close', () => ({ value: undefined }))
  on('ui.toast', (_, e) => {
    w.toasts.push(e.text)
    return { value: undefined }
  })
  return w
}

/** Starts a session with the pane on ticket 5, its decisions comment `body` when given, and mounts it. */
async function open($: any, on: On, body: string | undefined = DECISIONS, surface: (typeof SURFACES)[number] = 'terminal') {
  const w = world(on)
  if (body !== undefined) w.comments = [{ id: 701, body }]
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await $.skill.prompt({ skill: 'tdd-ticket', text: 'Skill text.\n\nARGUMENTS: 5', frontmatter: {}, source: 'userSettings' })
  const ui = await $.ui.mount({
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
  return { w, ui }
}

/** Lets a press's reads and write finish. */
async function settle(w: ReturnType<typeof world>) {
  for (let i = 0; i < 20; i++) await Promise.resolve()
  await w.clock.advance(0)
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
  const { ui } = await open($, on)
  expect(await ui.find({ type: 'Text', text: 'Decisions  1 of 3 ticked' })).toBeDefined()
  await ui.unmount()
})

test('the checklist lists unticked decisions first, then ticked, each in comment order', async ($, on) => {
  const { ui } = await open($, on)
  expect(await labels(ui)).toEqual([SPLIT_LABEL, OVERRIDE_LABEL, CACHED_LABEL])
  await ui.unmount()
})

test('the checklist gives its buttons hotkeys 1 to 9 in the order drawn', async ($, on) => {
  const { ui } = await open($, on)
  const hotkeys = await Promise.all([SPLIT_LABEL, OVERRIDE_LABEL, CACHED_LABEL].map(async key => (await ui.find({ type: 'Button', key }))?.props.hotkey))
  expect(hotkeys).toEqual(['1', '2', '3'])
  await ui.unmount()
})

test('the checklist gives no hotkey to a tenth decision', async ($, on) => {
  const lines = Array.from({ length: 10 }, (_, i) => `- [ ] Decision ${i + 1}, because ${i + 1}.`)
  const { ui } = await open($, on, ['## Decisions', '', fold('implement-ticket', ...lines)].join('\n'))
  const tenth = await ui.find({ type: 'Button', key: '[ ] implement-ticket: Decision 10, because 10.' })
  if (!tenth) throw new Error('the tenth decision is not drawn')
  expect(tenth.props.hotkey).toBeUndefined()
  await ui.unmount()
})

test('a decisions comment with no checkboxes shows no checklist', async ($, on) => {
  const { w, ui } = await open($, on)
  await checklistShown(ui)
  w.comments[0].body = ['## Decisions', '', fold('implement-ticket', '- Kept retries at 3, because limits.')].join('\n')
  await w.clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: /^Decisions / })).toBeUndefined()
  await ui.unmount()
})

test('an older per-station decisions comment shows no checklist', async ($, on) => {
  const { w, ui } = await open($, on)
  await checklistShown(ui)
  w.comments[0].body = DECISIONS.replace('## Decisions', '## implement-ticket decisions')
  await w.clock.advance(5000)
  expect(await labels(ui)).toEqual([])
  await ui.unmount()
})

test('plain bullets in the decisions comment show no button', async ($, on) => {
  const { ui } = await open($, on)
  await checklistShown(ui)
  expect((await labels(ui)).some(l => l.includes('Kept retries'))).toBe(false)
  await ui.unmount()
})

test('with two decisions comments the checklist reads the oldest', async ($, on) => {
  const { w, ui } = await open($, on)
  w.comments.push({ id: 702, body: ['## Decisions', '', fold('pr-ticket', '- [ ] Newer one, because.')].join('\n') })
  await w.clock.advance(5000)
  expect(await labels(ui)).toEqual([SPLIT_LABEL, OVERRIDE_LABEL, CACHED_LABEL])
  await ui.unmount()
})

test('the ticket view shows no checklist', async ($, on) => {
  const { ui } = await open($, on)
  await checklistShown(ui)
  await ui.press({ key: 'Show ticket' })
  expect(await ui.find({ type: 'Text', text: /^Decisions / })).toBeUndefined()
  await ui.unmount()
})

// Reading

test('a tick made on GitHub shows in the pane on its next read', async ($, on) => {
  const { w, ui } = await open($, on)
  w.comments[0].body = DECISIONS.replace(`- [ ] ${SPLIT}`, `- [x] ${SPLIT}`)
  await w.clock.advance(5000)
  expect(await ui.find({ type: 'Button', key: `[x] implement-ticket: ${SPLIT}` })).toBeDefined()
  await ui.unmount()
})

test('a ticket PR whose decisions comment is gone shows no checklist on the next read', async ($, on) => {
  const { w, ui } = await open($, on)
  await checklistShown(ui)
  w.comments = []
  await w.clock.advance(5000)
  expect(await ui.find({ type: 'Text', text: /^Decisions / })).toBeUndefined()
  await ui.unmount()
})

test('a failed PR read keeps the last checklist', async ($, on) => {
  const { w, ui } = await open($, on)
  w.isPrDown = true
  await w.clock.advance(5000)
  expect(await labels(ui)).toEqual([SPLIT_LABEL, OVERRIDE_LABEL, CACHED_LABEL])
  await ui.unmount()
})

test('off the ticket branch the checklist keeps its last read', async ($, on) => {
  const { w, ui } = await open($, on)
  w.branch = 'main'
  w.comments[0].body = DECISIONS.replace(`- [ ] ${SPLIT}`, `- [x] ${SPLIT}`)
  await w.clock.advance(5000)
  expect(await labels(ui)).toEqual([SPLIT_LABEL, OVERRIDE_LABEL, CACHED_LABEL])
  await ui.unmount()
})

// Ticking

for (const surface of SURFACES) {
  test(`pressing an unticked decision ticks it in the decisions comment on GitHub, on ${surface}`, async ($, on) => {
    const { w, ui } = await open($, on, DECISIONS, surface)
    await ui.press({ key: SPLIT_LABEL })
    await settle(w)
    expect(w.writes).toEqual([{ id: 701, body: DECISIONS.replace(`- [ ] ${SPLIT}`, `- [x] ${SPLIT}`) }])
    await ui.unmount()
  })
}

test('pressing a ticked decision unticks it in the decisions comment on GitHub', async ($, on) => {
  const { w, ui } = await open($, on)
  await ui.press({ key: CACHED_LABEL })
  await settle(w)
  expect(w.writes).toEqual([{ id: 701, body: DECISIONS.replace(`- [x] ${CACHED}`, `- [ ] ${CACHED}`) }])
  await ui.unmount()
})

test('a tick GitHub confirms shows ticked in the pane', async ($, on) => {
  const { w, ui } = await open($, on)
  await ui.press({ key: SPLIT_LABEL })
  await settle(w)
  expect(await ui.find({ type: 'Button', key: `[x] implement-ticket: ${SPLIT}` })).toBeDefined()
  await ui.unmount()
})

test('a tick GitHub confirms updates the header count', async ($, on) => {
  const { w, ui } = await open($, on)
  await ui.press({ key: SPLIT_LABEL })
  await settle(w)
  expect(await ui.find({ type: 'Text', text: 'Decisions  2 of 3 ticked' })).toBeDefined()
  await ui.unmount()
})

test('a press keeps a tick made on GitHub since the last read', async ($, on) => {
  const { w, ui } = await open($, on)
  w.comments[0].body = DECISIONS.replace(`- [ ] ${OVERRIDE}`, `- [x] ${OVERRIDE}`)
  await ui.press({ key: SPLIT_LABEL })
  await settle(w)
  expect(w.writes[0]?.body).toContain(`- [x] ${OVERRIDE}`)
  await ui.unmount()
})

test('ticking works off the ticket branch', async ($, on) => {
  const { w, ui } = await open($, on)
  w.branch = 'main'
  await w.clock.advance(5000)
  await ui.press({ key: SPLIT_LABEL })
  await settle(w)
  expect(w.writes).toHaveLength(1)
  await ui.unmount()
})

// A failed write

test('a failed write shows the tick-failed toast', async ($, on) => {
  const { w, ui } = await open($, on)
  w.isWriteDown = true
  await ui.press({ key: SPLIT_LABEL })
  await settle(w)
  expect(w.toasts).toEqual([TICK_FAILED_TOAST])
  await ui.unmount()
})

test('a failed write leaves the box as it was', async ($, on) => {
  const { w, ui } = await open($, on)
  w.isWriteDown = true
  await ui.press({ key: SPLIT_LABEL })
  await settle(w)
  expect(await labels(ui)).toEqual([SPLIT_LABEL, OVERRIDE_LABEL, CACHED_LABEL])
  await ui.unmount()
})

test('a failed fresh read before the write shows the tick-failed toast', async ($, on) => {
  const { w, ui } = await open($, on)
  w.isCommentReadDown = true
  await ui.press({ key: SPLIT_LABEL })
  await settle(w)
  expect(w.toasts).toEqual([TICK_FAILED_TOAST])
  await ui.unmount()
})

test('a decision rewritten on GitHub since the last read shows the tick-failed toast', async ($, on) => {
  const { w, ui } = await open($, on)
  w.comments[0].body = DECISIONS.replace(SPLIT, 'Was: Split parse. Now: Kept them together, because one caller.')
  await ui.press({ key: SPLIT_LABEL })
  await settle(w)
  expect(w.toasts).toEqual([TICK_FAILED_TOAST])
  await ui.unmount()
})

test('a decision rewritten on GitHub since the last read writes nothing', async ($, on) => {
  const { w, ui } = await open($, on)
  w.comments[0].body = DECISIONS.replace(SPLIT, 'Was: Split parse. Now: Kept them together, because one caller.')
  await ui.press({ key: SPLIT_LABEL })
  await settle(w)
  expect(w.writes).toEqual([])
  await ui.unmount()
})
