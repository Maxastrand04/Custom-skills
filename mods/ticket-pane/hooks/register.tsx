import type { Elements, Engine, Register, RenderElement, RenderSurface } from 'claude-code'

/** The id of the one pane this Mod opens, and its `ui.render` matcher. */
export const PANE_ID = 'ticket-pane'

/** The slash command, without its slash, that opens the pane by hand. */
export const COMMAND = 'ticket'

/**
 * The skills whose start opens the pane, matched on `skill.prompt`'s `skill`.
 * A skill under a plugin prefix (`ais:pr-ticket`) matches on the part after
 * the last colon.
 */
export const TRIGGER_SKILLS: readonly string[] = [
  'tdd-ticket',
  'architect-ticket',
  'implement-ticket',
  'refactor-ticket',
  'unit-test-ticket',
  'execute-ticket',
  'review-diff',
  'pr-ticket',
]

/**
 * The ticket finder: the issue number a trigger is about, or undefined.
 *
 * @param ref the skill's argument or `/ticket`'s, as given; undefined or
 *   blank when there was none. Its first whitespace-separated word counts when
 *   it is `42`, `#42` or a GitHub issue URL (`https://github.com/<owner>/<repo>/issues/42`,
 *   any trailing path, query or fragment ignored). Anything else, such as prose,
 *   a pull request URL or a flag, gives no number from `ref`.
 * @param branch the current branch name; undefined when there is none.
 *   Counts only through the digits that start it, ended by `-` or the name's
 *   end: `96-ticket-pane-opens` and `96` give 96, `v2-docs` and `96x` none.
 * @returns the number from `ref` when it gives one, else the one from
 *   `branch`, else undefined. Never 0: a `0` reads as no number from that
 *   source, so `ref` `0` falls back to `branch`. Pure: it reads nothing and raises nothing.
 */
export function findTicket(
  ref: string | undefined,
  branch: string | undefined,
): number | undefined {
  const word = ref?.trim().split(/\s+/)[0] ?? ''
  const fromRef =
    /^#?(\d+)$/.exec(word) ?? /^https:\/\/github\.com\/[^/]+\/[^/]+\/issues\/(\d+)(?:[/?#].*)?$/.exec(word)
  const fromBranch = /^(\d+)(?:-|$)/.exec(branch ?? '')
  for (const m of [fromRef, fromBranch]) {
    const n = m ? Number(m[1]) : 0
    if (n > 0) return n
  }
  return undefined
}

/** The ticket the pane shows, and the two notes that can sit above it. */
export type ShownTicket = {
  /** The issue number, always above 0. */
  number: number
  /** The issue's title as GitHub gives it. */
  title: string
  /** The issue's body as GitHub gives it, Markdown, `''` when empty. */
  body: string
  /** The current branch when it carries no ticket number, else undefined. */
  offBranch?: string
  /** True while the last `gh` read of this ticket failed. */
  isUnreachable: boolean
}

/**
 * The ticket view: the pane's body for one ticket, drawn with the surface's
 * own elements from `$.ui.resolve(e)` in the `ui.render` hook on
 * `{ component: 'Pane', requestId: PANE_ID }`. The pane's title is
 * `Ticket #<number>`.
 *
 * Top to bottom, every line only when it applies:
 * 1. `Couldn't reach GitHub. Showing the last copy.`, when `isUnreachable`.
 * 2. `Off its branch: on <offBranch>.`, when `offBranch` is set.
 * 3. The title, bold, in a `Text`.
 * 4. The body in a `Markdown`, or a dim `Text` reading `No description.`
 *    when the body is empty or only whitespace.
 *
 * The notes sit above the title so a long body can't push them out of sight.
 * It draws the same on every surface, reads nothing and raises nothing.
 *
 * @param elements the surface's elements, as `$.ui.resolve(e)` returns them
 * @param ticket the ticket to draw
 * @returns the pane's body
 */
export function TicketView(
  elements: Elements[RenderSurface],
  ticket: ShownTicket,
): RenderElement {
  const { Box, Text, Markdown } = elements
  return (
    <Box flexDirection="column">
      {ticket.isUnreachable && <Text>Couldn't reach GitHub. Showing the last copy.</Text>}
      {ticket.offBranch !== undefined && <Text>{`Off its branch: on ${ticket.offBranch}.`}</Text>}
      <Text bold>{ticket.title}</Text>
      {ticket.body.trim() ? <Markdown text={ticket.body} /> : <Text dimColor>No description.</Text>}
    </Box>
  )
}

/** Why a trigger opened no pane. */
export type CantOpen =
  /** `findTicket` gave no number. */
  | { kind: 'no-ticket' }
  /** `$.ui.open` answered `isPlaced: false`; `reason` is its reason, as is. */
  | { kind: 'not-placed'; reason: string; byCommand: boolean }
  /** `gh` failed and the pane had no ticket to keep showing. */
  | { kind: 'unreachable'; number: number }

/**
 * The toast text for a pane that couldn't open, shown with `$.ui.toast`:
 * - `no-ticket`: `No ticket found. Give /ticket a number, or switch to a
 *   branch that starts with one.`
 * - `not-placed`: `Ticket pane can't open: <reason>. Run /ticket to open it.`
 *   When `byCommand`, the run came from `/ticket` already, so the text stops
 *   after `<reason>.`
 * - `unreachable`: `Couldn't reach GitHub for #<number>. No pane opened.`
 *
 * Pure: it reads nothing and raises nothing.
 *
 * @param why the case, from the trigger watcher
 * @returns the one line to toast
 */
export function cantOpenToast(why: CantOpen): string {
  switch (why.kind) {
    case 'no-ticket':
      return 'No ticket found. Give /ticket a number, or switch to a branch that starts with one.'
    case 'not-placed':
      return `Ticket pane can't open: ${why.reason}.${why.byCommand ? '' : ' Run /ticket to open it.'}`
    case 'unreachable':
      return `Couldn't reach GitHub for #${why.number}. No pane opened.`
  }
}

// shortcut: one registration's pane state lives in memory, so a reload forgets it; move to $.state if that bites.
type Pane = {
  shown?: ShownTicket
  branchSeen?: string
  timer?: { cancel: () => void }
}

const BRANCH_CHECK_MS = 5000

async function currentBranch($: Engine): Promise<string | undefined> {
  const ran = await $.process.run(['git', 'branch', '--show-current']).catch(() => undefined)
  return (ran?.exitCode === 0 && ran.stdout.trim()) || undefined
}

async function readIssue($: Engine, n: number): Promise<{ title: string; body: string } | undefined> {
  const ran = await $.process.run(['gh', 'issue', 'view', String(n), '--json', 'title,body']).catch(() => undefined)
  if (ran?.exitCode !== 0) return undefined
  try {
    const { title, body } = JSON.parse(ran.stdout)
    return { title: String(title ?? ''), body: String(body ?? '') }
  } catch {
    return undefined
  }
}

// Opening an id already open retitles it and redraws it from `pane.shown`.
async function show($: Engine, pane: Pane): Promise<{ isPlaced: boolean; reason?: string }> {
  return $.ui
    .open({ id: PANE_ID, title: `Ticket #${pane.shown!.number}` })
    .catch((err: unknown) => ({ isPlaced: false, reason: String(err) }))
}

function offBranchOf(branch: string | undefined): string | undefined {
  return findTicket(undefined, branch) === undefined ? branch : undefined
}

/** Reads ticket `n` into `pane.shown`, or marks the shown one unreachable; true when GitHub answered. */
async function load($: Engine, pane: Pane, n: number, branch: string | undefined): Promise<boolean> {
  const issue = await readIssue($, n)
  if (issue) pane.shown = { number: n, ...issue, isUnreachable: false, offBranch: offBranchOf(branch) }
  else if (pane.shown) pane.shown = { ...pane.shown, isUnreachable: true }
  return issue !== undefined
}

async function followBranch($: Engine, pane: Pane): Promise<void> {
  if (!pane.shown) return
  const branch = await currentBranch($)
  if (branch === pane.branchSeen) return
  const n = findTicket(undefined, branch)
  if (n === undefined || n === pane.shown.number) pane.shown = { ...pane.shown, offBranch: offBranchOf(branch) }
  // A failed fetch leaves the branch unseen, so the next check retries it.
  else if (!(await load($, pane, n, branch))) {
    await show($, pane)
    return
  }
  pane.branchSeen = branch
  await show($, pane)
}

function toast($: Engine, why: CantOpen): string {
  const text = cantOpenToast(why)
  $.ui.toast(text)
  return text
}

/** One trigger, from finding the ticket to any toast; returns the line `/ticket` answers with. */
async function trigger($: Engine, pane: Pane, ref: string | undefined, byCommand: boolean): Promise<string> {
  const branch = await currentBranch($)
  const n = findTicket(ref, branch)
  if (n === undefined) return toast($, { kind: 'no-ticket' })

  const isRead = await load($, pane, n, branch)
  if (!pane.shown) return toast($, { kind: 'unreachable', number: n })
  pane.branchSeen = branch

  const opened = await show($, pane)
  pane.timer ??= $.clock.every(BRANCH_CHECK_MS, () => void followBranch($, pane).catch(() => undefined))
  if (!opened.isPlaced) return toast($, { kind: 'not-placed', reason: opened.reason ?? 'not placed', byCommand })
  return isRead ? `Ticket pane shows #${n}.` : `Couldn't reach GitHub for #${n}. The pane keeps #${pane.shown.number}.`
}

function stop(pane: Pane): void {
  pane.timer?.cancel()
  pane.timer = undefined
  pane.shown = undefined
}

/**
 * The trigger watcher. Registers every hook the Mod has.
 *
 * Triggers:
 * - `skill.prompt` for a skill in TRIGGER_SKILLS, typed or called through the
 *   Skill tool. Its argument is the `ARGUMENTS:` line of `e.text`, if any. The
 *   hook always passes the prompt through unchanged with `next(e)`.
 * - `/ticket [ref]`, registered at `session.start`. `ref` is the argument as
 *   typed. It answers `{ text }` with one line saying what it did.
 * Any other skill does nothing.
 *
 * On a trigger it calls `findTicket(ref, branch)`, `branch` being the current
 * branch from `git branch --show-current` (undefined outside a repo or on a
 * detached HEAD). Then:
 * - No number: a toast says no ticket was found, and no pane opens.
 * - A number: it reads the issue with `gh issue view <n> --json title,body`
 *   and opens PANE_ID, or reuses it when already open, on that ticket.
 *   An open the surface does not place (`isPlaced: false`) shows a toast
 *   naming the reason and pointing at `/ticket`. A `gh` that fails with no
 *   ticket shown yet opens no pane and shows a toast instead.
 * Every toast's text comes from `cantOpenToast`.
 *
 * While the pane is open it reads the branch again every 5 seconds on
 * `$.clock`, so a switch made anywhere shows. A branch starting with another
 * number swaps the pane to that ticket, and a branch with no number keeps the
 * shown ticket with an off-branch line. A `gh` that fails keeps the shown
 * ticket and adds a line saying GitHub couldn't be reached.
 *
 * The pane closes only when the person closes it or on `session.end` with
 * reason `clear`. It raises nothing to the engine: every failure is a toast
 * or a line in the pane.
 */
export const register: Register = on => {
  const pane: Pane = {}

  on('session.start', async ($, e, next) => {
    await $.command.register({ name: COMMAND, description: 'Show the current ticket in a pane' })
    return next(e)
  })

  on('command.run', { command: COMMAND }, async ($, e) => ({ text: await trigger($, pane, e.args, true) }))

  on('skill.prompt', async ($, e, next) => {
    if (TRIGGER_SKILLS.includes(e.skill.split(':').at(-1)!)) {
      const ref = /^ARGUMENTS:(.*)$/m.exec(e.text)?.[1]
      await trigger($, pane, ref, false).catch(() => undefined)
    }
    return next(e)
  })

  on('ui.render', { component: 'Pane', requestId: PANE_ID }, async ($, e, next) =>
    pane.shown ? TicketView($.ui.resolve(e), pane.shown) : next(e),
  )

  on('ui.close', async ($, e, next) => {
    if (e.id === PANE_ID) stop(pane)
    return next(e)
  })

  on('session.end', async ($, e, next) => {
    if (e.reason === 'clear' && pane.shown) {
      stop(pane)
      await $.ui.close({ id: PANE_ID }).catch(() => undefined)
    }
    return next(e)
  })
}
