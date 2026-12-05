import type { Elements, Register, RenderElement, RenderSurface } from 'claude-code'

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
  throw new Error('not implemented')
}

/** The ticket the pane shows, and the two notes that can sit under it. */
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
  throw new Error('not implemented')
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
  throw new Error('not implemented')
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
  throw new Error('not implemented')
}
