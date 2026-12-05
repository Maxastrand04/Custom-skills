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

/** A ticket's effort, from its `effort:<level>` label. */
export type Level = 'minor' | 'medium' | 'major'

/**
 * Each level's route: the stations a ticket at that level runs, in order,
 * named as their skills are. `medium` and `major` start with architect-ticket,
 * the grill `tdd-ticket` runs before its orchestrator, since its `architect red`
 * commit is the first a station makes on the branch.
 */
export const ROUTES: Readonly<Record<Level, readonly string[]>> = {
  minor: ['execute-ticket', 'review-diff', 'pr-ticket'],
  medium: ['architect-ticket', 'implement-ticket', 'refactor-ticket', 'unit-test-ticket', 'pr-ticket'],
  major: ['architect-ticket', 'implement-ticket', 'refactor-ticket', 'unit-test-ticket', 'pr-ticket'],
}

/**
 * The leg words each station's commits carry, per PCR-0001: a subject
 * `<type>: #<N> <leg words>`, any type, counts as that station's commit,
 * whoever made it. `refactor` is on two stations; it names the one on the
 * ticket's route, and with no level, refactor-ticket when an
 * `implement green` commit is on the branch, else execute-ticket.
 */
export const LEG_WORDS: Readonly<Record<string, readonly string[]>> = {
  'architect-ticket': ['architect red'],
  'implement-ticket': ['implement green'],
  'refactor-ticket': ['refactor', 'regression', 'spec gap', 'module halt'],
  'unit-test-ticket': ['tidy and fold'],
  'execute-ticket': ['start', 'red', 'green', 'refactor'],
  'review-diff': ['work before review', 'smells and records', 'spec drift'],
}

/**
 * Where a station stands. `waiting on CI` and `failed` go only to the
 * station that made the PR's head commit, while its checks run or after
 * one fails; it is `done` once they pass.
 */
export type StationState = 'done' | 'running' | 'next' | 'waiting on CI' | 'failed' | 'not started'

/** The ticket PR as one poll read it. */
export type TicketPr = {
  /** The PR's web URL. */
  url: string
  /**
   * The head commit's checks together: `pending` while any runs, `failing`
   * once any failed and none runs, `passing` when all passed. Undefined when
   * the head commit has no checks.
   */
  checks?: 'pending' | 'passing' | 'failing'
  /** The first line of every comment on the PR, oldest first. */
  commentHeads: readonly string[]
}

/**
 * What this session knows that git and GitHub don't. Undefined when this
 * session started no station, or after an orchestrator run exited 0.
 * - `orchestrator`, `isAlive` true: an `orchestrator.py run` started in this
 *   session is still going. False: it exited with any other code.
 * - `by-hand`: this session started `station` through its skill, and no
 *   commit or note for it has landed since. The trigger watcher drops it
 *   when one lands.
 */
export type SessionRun =
  | { kind: 'orchestrator'; isAlive: boolean }
  | { kind: 'by-hand'; station: string }

/** One poll's reading, everything `readProgress` works from. */
export type ProgressInput = {
  /** The ticket's issue number; only subjects naming `#<number>` count. */
  number: number
  /** The ticket's level; undefined when it has no effort label. */
  level?: Level
  /** The subject of every commit on the branch and not on its base, newest first. */
  subjects: readonly string[]
  /** The ticket PR; undefined when none exists. */
  pr?: TicketPr
  run?: SessionRun
}

/** The progress view's content, as `readProgress` works it out. */
export type Progress = {
  /** Every station on the route, in route order. With no level, only the stations finished, in the order their first commit or note landed. */
  stations: readonly { name: string; state: StationState }[]
  /** The ticket PR's URL; undefined when none exists. */
  prUrl?: string
  /** True when the ticket has no effort label. */
  isLabelMissing: boolean
  /** True when the session's orchestrator run exited with anything but 0. */
  hasOrchestratorStopped: boolean
  /** True once any station is finished; the pane switches to this view then. */
  hasStarted: boolean
}

/**
 * The progress reader: every station's state from one poll.
 *
 * A station is finished when one of its commits is on the branch, or the PR
 * has a comment whose first line is `## <station> note`. A finished station
 * is `done`, save the one whose commit is the newest subject, which shows the
 * PR's `checks`: `waiting on CI` for `pending`, `failed` for `failing`,
 * `done` for `passing` or no checks. With no PR every finished station is `done`.
 *
 * The first unfinished station after the last finished one is `running`
 * while `run` is a live orchestrator, and the station after it `next`.
 * A `by-hand` run makes its station `running` and the station after it
 * `next`. With no run, a stopped orchestrator, or a run elsewhere, the first
 * unfinished station after the last finished one is `next`. Every other
 * unfinished station is `not started`.
 *
 * With no level there is no route: it lists the finished stations only,
 * none `running` or `next`.
 *
 * Pure: it reads nothing and raises nothing.
 *
 * @param input one poll's reading
 * @returns the view's content
 */
export function readProgress(input: ProgressInput): Progress {
  throw new Error('not implemented')
}

/** The ticket the pane shows, and the two notes that can sit above it. */
export type ShownTicket = {
  /** The issue number, always above 0. */
  number: number
  /** The issue's title as GitHub gives it. */
  title: string
  /** The issue's body as GitHub gives it, Markdown, `''` when empty. */
  body: string
  /**
   * The level from the issue's first label reading `effort:minor`,
   * `effort:medium` or `effort:major`, in the order GitHub lists them;
   * undefined when it has none. Any other `effort:` label is ignored.
   */
  level?: Level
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

/**
 * The progress view: the pane's body while it shows progress, drawn with
 * the surface's own elements, the pane's title still `Ticket #<number>`.
 *
 * Top to bottom, every line only when it applies:
 * 1. `Couldn't reach GitHub. Showing the last copy.`, when `ticket.isUnreachable`.
 * 2. `Off its branch: on <offBranch>.`, when `ticket.offBranch` is set.
 * 3. The ticket's title, bold, in a `Text`.
 * 4. `No effort label, so only finished stations show.`, when
 *    `progress.isLabelMissing`.
 * 5. `The orchestrator stopped.`, when `progress.hasOrchestratorStopped`.
 * 6. One `Text` per station, in `progress.stations` order, reading
 *    `<station>  <state>`, dim when `not started`.
 * 7. A `Link` to `progress.prUrl` labelled `PR`, when it is set.
 *
 * It draws the same on every surface, reads nothing and raises nothing.
 *
 * @param elements the surface's elements, as `$.ui.resolve(e)` returns them
 * @param ticket the ticket the pane shows
 * @param progress what `readProgress` gave for it
 * @returns the pane's body
 */
export function ProgressView(
  elements: Elements[RenderSurface],
  ticket: ShownTicket,
  progress: Progress,
): RenderElement {
  throw new Error('not implemented')
}

/** The key that flips the pane between the ticket view and the progress view. */
export const FLIP_KEY = 'v'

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
 * - A number: it reads the issue with `gh issue view <n> --json title,body,labels`,
 *   taking the ticket's `level` from the labels, and opens PANE_ID, or reuses
 *   it when already open, on that ticket.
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
 * Progress. On the same 5-second tick it reads the subjects of the branch's
 * commits not on its base, and the ticket PR with
 * `gh pr view --json url,statusCheckRollup,comments`, and passes them to
 * `readProgress` with the shown ticket's number and level and the session's
 * run. A read that fails keeps the last progress. The pane draws
 * `TicketView` until `hasStarted` first turns true for the shown ticket, then
 * switches to `ProgressView` once; it opens a ticket already started on
 * `ProgressView`. Below either body sits one `Button` with hotkey FLIP_KEY,
 * labelled `Show progress` or `Show ticket`, that flips to the other view
 * at any time, started or not; after a flip the pane stays where the person
 * put it until the shown ticket changes.
 *
 * The session's run, for the shown ticket only:
 * - A Bash call whose command runs `orchestrator.py run <n>` with
 *   `run_in_background` sets `{ kind: 'orchestrator', isAlive: true }` once
 *   its result gives a background task id. The task's notification, a
 *   `prompt.submit` with origin `task-notification` naming that id in a
 *   `<task-id>` tag, ends it: `exit code 0` in its text clears the run, any
 *   other code sets `isAlive: false`. A foreground run is not watched.
 * - `skill.prompt` for a station on any route in ROUTES, with an argument
 *   `findTicket` reads as the shown ticket, sets `{ kind: 'by-hand', station }`.
 *   A tick that finds a commit or note for that station it didn't find when
 *   the skill started clears it.
 * A newer run replaces an older one.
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
