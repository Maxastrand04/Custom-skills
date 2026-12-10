import type { Elements, Engine, Register, RenderElement, RenderSurface } from 'claude-code'

import { SETTINGS } from '../lib/settings'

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
 * The environment variable naming this session's mailbox file, per ADR-0029.
 * The orchestrator's `lib/pane.py` reads the same name.
 */
export const INBOX_ENV = 'TICKET_PANE_INBOX'

/**
 * Where a station stands, as the orchestrator's last update says, per
 * ADR-0017. `done` means the orchestrator accepted it, whatever check it ran.
 */
export type StationState = 'not started' | 'running' | 'done' | 'halted'

/** One orchestrator update: the whole picture, replacing whatever the pane held. */
export type Update = {
  /**
   * Every station on the run's route, in route order, names unique. `since`
   * is set on the `running` station only: when it started, in milliseconds
   * since the epoch.
   */
  stations: readonly { name: string; state: StationState; since?: number }[]
}

/**
 * The update reader: one mailbox file's text as an update, or undefined.
 *
 * The text must be a JSON object whose `stations` is a non-empty array, each
 * entry an object with a non-empty string `name` and a `state` from
 * StationState. A `running` entry needs a finite number `since`; any other
 * entry's `since` is dropped. Other keys, at the top or on an entry, are
 * ignored. At most one entry may be `running`, and no two may share a name.
 * Anything else, empty text and broken JSON included, gives undefined, so the
 * pane keeps what it held.
 *
 * Pure: it reads nothing and raises nothing.
 *
 * @param text the mailbox file's contents, as read
 * @returns the update, entries in the order given
 */
export function readUpdate(text: string): Update | undefined {
  let parsed: unknown
  try {
    parsed = JSON.parse(text)
  } catch {
    return undefined
  }
  const list = (parsed as { stations?: unknown } | null)?.stations
  if (!Array.isArray(list) || list.length === 0) return undefined
  const names = new Set<string>()
  let running = 0
  const stations: Update['stations'][number][] = []
  for (const entry of list) {
    const { name, state, since } = (entry ?? {}) as { name?: unknown; state?: unknown; since?: unknown }
    if (typeof name !== 'string' || name === '' || names.has(name)) return undefined
    if (state !== 'not started' && state !== 'running' && state !== 'done' && state !== 'halted') return undefined
    names.add(name)
    if (state !== 'running') {
      stations.push({ name, state })
      continue
    }
    if (typeof since !== 'number' || !Number.isFinite(since) || ++running > 1) return undefined
    stations.push({ name, state, since })
  }
  return { stations }
}

/** The ticket PR as one poll read it. */
type TicketPr = {
  /** The PR's web URL; undefined when there is no PR. */
  url?: string
  ci: Ci
}

/**
 * The ticket PR's CI, from its head commit's checks, per ADR-0017. Never
 * changes a station's state.
 * - `running`: any check is still running.
 * - `red`: none runs and at least one failed.
 * - `green`: every check passed.
 * - `unavailable`: no ticket PR, no checks on its head commit, or GitHub
 *   couldn't be reached.
 */
export type Ci = 'running' | 'red' | 'green' | 'unavailable'

/** The progress view's content. */
export type Progress = {
  /** The stations of the last update the pane holds, as given; empty before the first. */
  stations: Update['stations']
  /** The ticket PR's URL; undefined when none exists. */
  prUrl?: string
  ci: Ci
}

/** One checkbox in the ticket PR's decisions comment, per ADR-0019. */
export type Decision = {
  /** The summary of the fold it sits in, trimmed: the station that decided it. */
  station: string
  /** The line after its box, trimmed, Markdown as is: `Was: ... Now: ...` for an override. */
  text: string
  /** True for `[x]` or `[X]`, false for `[ ]`. */
  isTicked: boolean
}

/**
 * The decisions reader: every checkbox in one decisions comment's body.
 *
 * A checkbox is a line reading `- [ ] <text>`, `- [x] <text>` or `- [X] <text>`,
 * `*` in place of `-` too, inside a `<details><summary><station></summary>`
 * fold. Plain bullets, lines outside a fold, and a box with no text after it
 * are not checkboxes. The caller picks the comment: this reads any body as
 * given, so an older `## <station> decisions` comment never reaches it.
 *
 * Pure: it reads nothing and raises nothing.
 *
 * @param body the comment's body, Markdown, as GitHub gives it
 * @returns its checkboxes in the order they appear, ticked or not; empty when
 *   it has none
 */
export function readDecisions(body: string): Decision[] {
  return scanDecisions(body).map(({ station, text, isTicked }) => ({ station, text, isTicked }))
}

/** `readDecisions`' checkboxes, each with the index of the character inside its `[ ]`. */
function scanDecisions(body: string): (Decision & { at: number })[] {
  const found: (Decision & { at: number })[] = []
  let station: string | undefined
  let offset = 0
  for (const raw of body.split('\n')) {
    const line = raw.replace(/\r$/, '')
    const opened = /<details>\s*<summary>(.*?)<\/summary>/.exec(line)
    if (opened) station = opened[1].trim()
    const box = station !== undefined && !opened ? /^(\s*[-*] \[)([ xX])\] +(\S.*?)\s*$/.exec(line) : null
    if (box) found.push({ station: station!, text: box[3], isTicked: box[2] !== ' ', at: offset + box[1].length })
    if (line.includes('</details>')) station = undefined
    offset += raw.length + 1
  }
  return found
}

/**
 * The decisions writer: a decisions comment's body with one checkbox set.
 *
 * It finds the first checkbox `readDecisions` would read from `body` whose
 * `station` and `text` equal `decision`'s, whatever its tick, and sets its
 * box to `[x]` when `isTicked`, else `[ ]`. Every other character of `body`,
 * other boxes and line endings included, stays as it was. A box already in
 * that state still counts as found.
 *
 * Pure: it reads nothing and raises nothing.
 *
 * @param body the comment's body as GitHub gives it, read fresh just before
 *   the write so ticks and lines added since the pane's last read survive
 * @param decision the checkbox to set; only its `station` and `text` count
 * @param isTicked the state to set it to
 * @returns the new body, or undefined when no checkbox in `body` matches,
 *   such as when a station has since rewritten that line
 */
export function tickDecision(body: string, decision: Decision, isTicked: boolean): string | undefined {
  const hit = scanDecisions(body).find(d => d.station === decision.station && d.text === decision.text)
  return hit && body.slice(0, hit.at) + boxMark(isTicked) + body.slice(hit.at + 1)
}

/** The character inside a checkbox's `[ ]`: `x` when ticked, else a space. */
function boxMark(isTicked: boolean): string {
  return isTicked ? 'x' : ' '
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
 * The timer text: how long a station has run, as its row shows it.
 *
 * Under an hour, `<m>m <ss>s`, seconds always two digits: `0m 42s`, `4m 05s`,
 * `59m 59s`. From an hour, `<h>h <mm>m`, minutes always two digits and the
 * seconds dropped: `1h 03m`, `27h 00m`. Partial seconds round down. A negative
 * `ms`, a commit stamped ahead of this machine's clock, reads as `0m 00s`.
 *
 * Pure: it reads nothing and raises nothing.
 *
 * @param ms the time run, in milliseconds
 * @returns the timer text
 */
export function formatElapsed(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000))
  const two = (n: number) => String(n).padStart(2, '0')
  return s >= 3600 ? `${Math.floor(s / 3600)}h ${two(Math.floor((s % 3600) / 60))}m` : `${Math.floor(s / 60)}m ${two(s % 60)}s`
}

/**
 * The progress view: the pane's body while it shows progress, drawn with
 * the surface's own elements, the pane's title still `Ticket #<number>`.
 *
 * Top to bottom, every line only when it applies. Every colour and symbol
 * comes from `SETTINGS`, per ADR-0020:
 * 1. `Couldn't reach GitHub. Showing the last copy.`, when
 *    `ticket.isUnreachable`, in `warning`.
 * 2. `Off its branch: on <offBranch>.`, when `ticket.offBranch` is set, in `warning`.
 * 3. The ticket's title, bold, in a `Text`.
 * 4. The header, when `ticket.level` is set and `progress.stations` is not
 *    empty: one row of `Text`s reading `<level>  <bar>  <n> of <total>`, the
 *    count `<n> of <total>` a `Text` of its own. `total` counts
 *    `progress.stations`; `n` counts those `done`. The bar has one `Text`
 *    per station in `progress.stations` order, holding only its cell: the
 *    state's `glyph` from `SETTINGS.symbols.bar`, dim when its `dim` is set,
 *    else in the state's colour.
 * 5. One `Text` per station, in `progress.stations` order, reading
 *    `<symbol> <station>  <state>`, the name padded with spaces to the
 *    longest name in `progress.stations`, then `  <timer>` on the `running`
 *    station, the timer `formatElapsed(now - since)`. The symbol comes from
 *    `SETTINGS.symbols`: `done` for `done`, `halted` for `halted`, `idle`
 *    for `not started`, and for `running` the `spinner` frame at index
 *    `floor(now / 1000)` modulo its length, so it turns once a second.
 *    The row is in its state's colour; `not started` has none and is dim.
 * 6. The CI row, always: a `Link` to `progress.prUrl` labelled `PR` and two
 *    spaces when it is set, then a `Text` reading `CI <ci>`: `CI green` in
 *    `done`, `CI red` in `halted`, `CI running` in `waiting`, and
 *    `CI unavailable` dim.
 * The header, the stations and the CI row each start after one empty row.
 * With no stations, before the orchestrator's first update, it draws lines
 * 1 to 3 and the CI row only.
 *
 * It draws the same on every surface, reads nothing and raises nothing.
 *
 * @param elements the surface's elements, as `$.ui.resolve(e)` returns them
 * @param ticket the ticket the pane shows
 * @param progress the stations the pane holds and the PR's CI
 * @param now the time to draw at, in milliseconds since the epoch, as
 *   `$.clock.now()` resolves it; the timers and the spinner read it
 * @returns the pane's body
 */
export function ProgressView(
  elements: Elements[RenderSurface],
  ticket: ShownTicket,
  progress: Progress,
  now: number,
): RenderElement {
  const { Box, Text, Link } = elements
  const { colours, symbols } = SETTINGS
  const frame = symbols.spinner[Math.floor(now / 1000) % symbols.spinner.length]
  const { bar } = symbols
  const looks: Record<StationState, { colour?: string; symbol: string; cell: { glyph: string; dim: boolean } }> = {
    'done': { colour: colours.done, symbol: symbols.done, cell: bar.done },
    'running': { colour: colours.running, symbol: frame, cell: bar.running },
    'halted': { colour: colours.halted, symbol: symbols.halted, cell: bar.halted },
    'not started': { symbol: symbols.idle, cell: bar.notStarted },
  }
  const width = Math.max(0, ...progress.stations.map(s => s.name.length))
  const count = progress.stations.filter(s => s.state === 'done').length
  const ciLooks: Record<Ci, { colour?: string; dim?: boolean }> = {
    green: { colour: colours.done },
    red: { colour: colours.halted },
    running: { colour: colours.waiting },
    unavailable: { dim: true },
  }
  const ci = ciLooks[progress.ci]
  return (
    <Box flexDirection="column">
      {ticket.isUnreachable && <Text color={colours.warning}>Couldn't reach GitHub. Showing the last copy.</Text>}
      {ticket.offBranch !== undefined && <Text color={colours.warning}>{`Off its branch: on ${ticket.offBranch}.`}</Text>}
      <Text bold>{ticket.title}</Text>
      {ticket.level !== undefined && progress.stations.length > 0 && (
        <>
          <Text> </Text>
          <Box>
            <Text>{`${ticket.level}  `}</Text>
            {progress.stations.map(({ name, state }) => {
              const { colour, cell } = looks[state]
              return cell.dim ? (
                <Text key={name} dimColor>{cell.glyph}</Text>
              ) : (
                <Text key={name} color={colour}>{cell.glyph}</Text>
              )
            })}
            <Text>{'  '}</Text>
            <Text>{`${count} of ${progress.stations.length}`}</Text>
          </Box>
        </>
      )}
      {progress.stations.length > 0 && <Text> </Text>}
      {progress.stations.map(s => (
        <Text key={s.name} color={looks[s.state].colour} dimColor={s.state === 'not started'}>
          {`${looks[s.state].symbol} ${s.name.padEnd(width)}  ${s.state}${s.state === 'running' && s.since !== undefined ? `  ${formatElapsed(now - s.since)}` : ''}`}
        </Text>
      ))}
      <Text> </Text>
      <Box>
        {progress.prUrl !== undefined && (
          <>
            <Link href={progress.prUrl}>PR</Link>
            <Text>{'  '}</Text>
          </>
        )}
        {ci.dim ? <Text dimColor>{`CI ${progress.ci}`}</Text> : <Text color={ci.colour}>{`CI ${progress.ci}`}</Text>}
      </Box>
    </Box>
  )
}

/**
 * The decisions checklist: the decisions comment's checkboxes as buttons,
 * drawn with the surface's own elements. The pane draws it below
 * `ProgressView` and above the flip button, in the progress view only.
 *
 * Top to bottom:
 * 1. One empty row.
 * 2. A `Text` reading `Decisions  <n> of <total> ticked`, `total` counting
 *    `decisions` and `n` those ticked.
 * 3. One `Button` per decision, the unticked ones first, then the ticked
 *    ones, each group in `decisions` order. Its label reads
 *    `[ ] <station>: <text>`, or `[x] ...` when ticked, and is also its `key`.
 *    The first nine carry hotkeys `1` to `9` in that order, so a tick that
 *    moves a decision to the ticked group moves the hotkeys of those after it.
 *    Pressing one calls `onPress` with that decision as given.
 *
 * It draws the same on every surface, reads nothing and raises nothing.
 *
 * @param elements the surface's elements, as `$.ui.resolve(e)` returns them
 * @param decisions the checkboxes `readDecisions` gave, in comment order
 * @param onPress what a press does; the view itself changes no state
 * @returns the checklist, or undefined when `decisions` is empty, so no
 *   header shows
 */
export function DecisionsView(
  elements: Elements[RenderSurface],
  decisions: readonly Decision[],
  onPress: (decision: Decision) => void,
): RenderElement | undefined {
  if (decisions.length === 0) return undefined
  const { Box, Text, Button } = elements
  const ticked = decisions.filter(d => d.isTicked)
  const ordered = [...decisions.filter(d => !d.isTicked), ...ticked]
  return (
    <Box flexDirection="column">
      <Text> </Text>
      <Text>{`Decisions  ${ticked.length} of ${decisions.length} ticked`}</Text>
      {ordered.map((d, i) => {
        const label = `[${boxMark(d.isTicked)}] ${d.station}: ${d.text}`
        return (
          <Button key={label} hotkey={i < HOTKEY_COUNT ? String(i + 1) : undefined} onPress={() => onPress(d)}>
            {label}
          </Button>
        )
      })}
    </Box>
  )
}

/** How many checklist buttons carry a digit hotkey, `1` up to this. */
const HOTKEY_COUNT = 9

/** The toast for a tick or untick that didn't land on GitHub, shown with `$.ui.toast`. */
export const TICK_FAILED_TOAST = "Couldn't save that to GitHub. The box is as it was."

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
  /** Redraws the pane every second so timers and the spinner move between reads. */
  ticker?: { cancel: () => void }
  /** The last good read of the shown ticket's PR; a failed read on its own branch gives `unavailable`. */
  pr?: TicketPr
  /** The stations of the last update, held for the whole session and outliving the pane. */
  stations?: Update['stations']
  /** The mailbox file this session set, and the timer that reads it. */
  inbox?: string
  mailTimer?: { cancel: () => void }
  /** The id of the latest session to open a mailbox. */
  session?: string
  /** The orchestrator's background task id, while its run is watched. */
  taskId?: string
  /** The view the person flipped to; undefined follows whether the pane holds stations. */
  view?: 'ticket' | 'progress'
  /** The last good read of the decisions comment: its id and checkboxes. */
  decisions?: { id: number; list: Decision[] }
  /** The last queued checkbox save, retained across ticket changes until it finishes. */
  decisionWrite?: Promise<void>
}

function progressOf(pane: Pane): Progress {
  return { stations: pane.stations ?? [], prUrl: pane.pr?.url, ci: pane.pr?.ci ?? 'unavailable' }
}

/** Forgets what was read for the shown ticket. The stations and the watched run belong to the session, so they stay. */
function forget(pane: Pane): void {
  pane.pr = pane.view = pane.decisions = undefined
}

const BRANCH_CHECK_MS = 5000
/** How often the open pane redraws, so timers count and spinners turn between reads. */
const REDRAW_MS = 1000
/** How often the session reads the mailbox, open pane or not. */
const MAILBOX_MS = 1000

async function currentBranch($: Engine): Promise<string | undefined> {
  const ran = await $.process.run(['git', 'branch', '--show-current']).catch(() => undefined)
  return (ran?.exitCode === 0 && ran.stdout.trim()) || undefined
}

async function readIssue(
  $: Engine,
  n: number,
): Promise<{ title: string; body: string; level?: Level } | undefined> {
  const ran = await $.process
    .run(['gh', 'issue', 'view', String(n), '--json', 'title,body,labels'])
    .catch(() => undefined)
  if (ran?.exitCode !== 0) return undefined
  try {
    const { title, body, labels } = JSON.parse(ran.stdout)
    const level = (labels ?? [])
      .map((l: { name?: string }) => /^effort:(minor|medium|major)$/.exec(String(l?.name))?.[1])
      .find(Boolean) as Level | undefined
    return { title: String(title ?? ''), body: String(body ?? ''), level }
  } catch {
    return undefined
  }
}

type Check = { status?: string; conclusion?: string; state?: string }

function checksOf(rollup: Check[]): Ci {
  if (!rollup.length) return 'unavailable'
  const isRunning = (c: Check) =>
    c.state !== undefined ? ['PENDING', 'EXPECTED'].includes(c.state) : c.status !== 'COMPLETED'
  const isFailed = (c: Check) =>
    c.state !== undefined
      ? ['FAILURE', 'ERROR'].includes(c.state)
      : ['FAILURE', 'CANCELLED', 'TIMED_OUT', 'ACTION_REQUIRED', 'STARTUP_FAILURE'].includes(c.conclusion ?? '')
  if (rollup.some(isRunning)) return 'running'
  return rollup.some(isFailed) ? 'red' : 'green'
}

/** The first line of the ticket PR's decisions comment, per ADR-0019. */
const DECISIONS_HEADING = '## Decisions'

/**
 * The ticket PR and its decisions comment, undefined when `gh` fails, which is also how it answers when there is none.
 * `decisions` is undefined when the PR has no decisions comment.
 */
async function readPr($: Engine): Promise<{ pr: TicketPr; decisions: Pane['decisions'] } | undefined> {
  const ran = await $.process
    .run(['gh', 'pr', 'view', '--json', 'url,statusCheckRollup,comments'])
    .catch(() => undefined)
  if (ran?.exitCode !== 0) return undefined
  try {
    const { url, statusCheckRollup, comments } = JSON.parse(ran.stdout)
    const all: { body?: string; url?: string }[] = comments ?? []
    const pr: TicketPr = { url: String(url), ci: checksOf(statusCheckRollup ?? []) }
    const heads = all.map(c => String(c?.body ?? '').split('\n')[0].trim())
    const at = heads.indexOf(DECISIONS_HEADING)
    const id = at < 0 ? undefined : Number(/#issuecomment-(\d+)/.exec(String(all[at].url))?.[1])
    return {
      pr,
      decisions: id ? { id, list: readDecisions(String(all[at].body)) } : undefined,
    }
  } catch {
    return undefined
  }
}

/**
 * Reads the shown ticket's PR for its CI and decisions. A failed read or no PR makes CI `unavailable`
 * and keeps the last decisions. Reads only on the shown ticket's branch, since `gh pr view` reads the
 * current branch; elsewhere it keeps the last read.
 */
async function readTicketProgress($: Engine, pane: Pane, branch: string | undefined): Promise<void> {
  if (findTicket(undefined, branch) !== pane.shown!.number) return
  const read = await readPr($)
  pane.pr = read?.pr ?? { ci: 'unavailable' }
  if (read) pane.decisions = read.decisions
}

function invalidate($: Engine): Promise<void> {
  return Promise.resolve($.ui.invalidate('ui.render')).then(() => undefined, () => undefined)
}

// Opening an id already open retitles it and redraws it from `pane.shown`.
async function show($: Engine, pane: Pane): Promise<{ isPlaced: boolean; reason?: string }> {
  const opened = await $.ui
    .open({ id: PANE_ID, title: `Ticket #${pane.shown!.number}` })
    .catch((err: unknown) => ({ isPlaced: false, reason: String(err) }))
  await invalidate($)
  return opened
}

function offBranchOf(branch: string | undefined): string | undefined {
  return findTicket(undefined, branch) === undefined ? branch : undefined
}

/** Reads ticket `n` into `pane.shown`, or marks the shown one unreachable; true when GitHub answered. */
async function load($: Engine, pane: Pane, n: number, branch: string | undefined): Promise<boolean> {
  const issue = await readIssue($, n)
  if (issue) {
    if (pane.shown?.number !== n) forget(pane)
    pane.shown = { number: n, ...issue, isUnreachable: false, offBranch: offBranchOf(branch) }
  } else if (pane.shown) pane.shown = { ...pane.shown, isUnreachable: true }
  return issue !== undefined
}

async function followBranch($: Engine, pane: Pane): Promise<void> {
  if (!pane.shown) return
  const branch = await currentBranch($)
  if (branch !== pane.branchSeen) {
    const n = findTicket(undefined, branch)
    if (n === undefined || n === pane.shown.number) {
      pane.shown = { ...pane.shown, offBranch: offBranchOf(branch) }
      pane.branchSeen = branch
    }
    // A failed fetch leaves the branch unseen, so the next check retries it.
    else if (await load($, pane, n, branch)) pane.branchSeen = branch
  }
  await readTicketProgress($, pane, branch)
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
  await readTicketProgress($, pane, branch)

  const opened = await show($, pane)
  pane.timer ??= $.clock.every(BRANCH_CHECK_MS, () => void followBranch($, pane).catch(() => undefined))
  pane.ticker ??= $.clock.every(REDRAW_MS, () => void invalidate($))
  if (!opened.isPlaced) return toast($, { kind: 'not-placed', reason: opened.reason ?? 'not placed', byCommand })
  return isRead ? `Ticket pane shows #${n}.` : `Couldn't reach GitHub for #${n}. The pane keeps #${pane.shown.number}.`
}

function stop(pane: Pane): void {
  pane.timer?.cancel()
  pane.timer = undefined
  pane.ticker?.cancel()
  pane.ticker = undefined
  pane.shown = undefined
  forget(pane)
}

/** The comment body in a `gh api` comment answer, empty when it has none. Throws on output that isn't JSON. */
function commentBody(stdout: string): string {
  return String(JSON.parse(stdout).body ?? '')
}

/** Queues a checkbox save after earlier presses finish, keeping the comment id from this press. */
function tickOnGitHub($: Engine, pane: Pane, decision: Decision): Promise<void> {
  const id = pane.decisions?.id
  const write = () => writeDecision($, pane, id, decision)
  pane.decisionWrite = (pane.decisionWrite ?? Promise.resolve()).then(write, write)
  return pane.decisionWrite
}

/** Flips one checkbox on GitHub: fresh read, set, write, then shows what GitHub saved. A failure toasts and changes nothing shown. */
async function writeDecision($: Engine, pane: Pane, id: number | undefined, decision: Decision): Promise<void> {
  const fail = () => void $.ui.toast(TICK_FAILED_TOAST)
  if (id === undefined) return fail()
  const path = `repos/{owner}/{repo}/issues/comments/${id}`
  try {
    const read = await $.process.run(['gh', 'api', path])
    if (read.exitCode !== 0) return fail()
    const next = tickDecision(commentBody(read.stdout), decision, !decision.isTicked)
    if (next === undefined) return fail()
    const wrote = await $.process.run(['gh', 'api', '-X', 'PATCH', path, '-f', `body=${next}`])
    if (wrote.exitCode !== 0) return fail()
    pane.decisions = { id, list: readDecisions(commentBody(wrote.stdout)) }
    await invalidate($)
  } catch {
    fail()
  }
}

/**
 * Sets this session's mailbox in the environment and starts reading it every second. Any file
 * already there is deleted. A mailbox another session left open is closed first, as its
 * `session.end` would. A failure, a refused `$.env.set` included, leaves the pane without
 * updates and reading no file, and raises nothing.
 */
async function openMailbox($: Engine, pane: Pane): Promise<void> {
  try {
    const env = (await $.process.hookEnv()) as Record<string, string | undefined>
    const dir = env.CLAUDE_PLUGIN_DATA ?? '/tmp/ticket-pane'
    const session = env.CLAUDE_CODE_SESSION_ID ?? 'session'
    const path = `${dir}/inbox-${session}.json`
    await takeOverMailbox($, pane, session)
    pane.mailTimer?.cancel()
    pane.mailTimer = undefined
    const { deny } = await $.env.set('TICKET_PANE_INBOX', path)
    if (deny !== undefined) throw new Error(deny)
    await clearMailbox($, path)
    pane.inbox = path
    pane.mailTimer = $.clock.every(MAILBOX_MS, () => void readMailbox($, pane).catch(() => undefined))
  } catch {
    pane.inbox = undefined
  }
}

/**
 * Makes `session` the one holding the mailbox, so only its `session.end` closes it. When another
 * session held it, closes the mailbox that one left open.
 */
async function takeOverMailbox($: Engine, pane: Pane, session: string): Promise<void> {
  const previous = pane.session
  pane.session = session
  if (previous === undefined || previous === session) return
  await closeMailbox($, pane)
}

/** Whether `sessionId` is the session holding the mailbox, or no session holds one yet. */
function holdsMailbox(pane: Pane, sessionId: string): boolean {
  return pane.session === undefined || pane.session === sessionId
}

/** Deletes any file at the mailbox `path` and makes sure its folder exists for the orchestrator to write into. */
async function clearMailbox($: Engine, path: string): Promise<void> {
  await $.fs.write(path, '')
  await $.fs.remove(path)
}

/** Reads the mailbox once: an update replaces the held stations, any other text is dropped, and the file goes either way. */
async function readMailbox($: Engine, pane: Pane): Promise<void> {
  const path = pane.inbox
  if (!path || !(await $.fs.exists(path))) return
  const text = await $.fs.read(path).catch(() => undefined)
  await $.fs.remove(path).catch(() => undefined)
  const update = text === undefined ? undefined : readUpdate(text)
  if (!update) return
  pane.stations = update.stations
  await invalidate($)
}

/** Ends the session's station state: stops reading, deletes the file and drops the stations. */
async function closeMailbox($: Engine, pane: Pane): Promise<void> {
  pane.mailTimer?.cancel()
  pane.mailTimer = undefined
  pane.stations = undefined
  const path = pane.inbox
  pane.inbox = undefined
  if (path) await $.fs.remove(path).catch(() => undefined)
}

/** The orchestrator's process ended: reads what it left, then turns a station still `running` to `halted`. */
async function orchestratorExited($: Engine, pane: Pane): Promise<void> {
  await readMailbox($, pane).catch(() => undefined)
  if (!pane.stations?.some(s => s.state === 'running')) return
  pane.stations = pane.stations.map(s => (s.state === 'running' ? { name: s.name, state: 'halted' as const } : s))
  await invalidate($)
}

/** The pane's body: the view the person flipped to, else progress once it holds stations, with the flip button below. */
async function body($: Engine, e: Parameters<Engine['ui']['resolve']>[0], pane: Pane): Promise<RenderElement> {
  const now = await $.clock.now()
  const elements = $.ui.resolve(e)
  const { Box, Button } = elements
  const progress = progressOf(pane)
  const view = pane.view ?? (progress.stations.length > 0 ? 'progress' : 'ticket')
  const label = view === 'progress' ? 'Show ticket' : 'Show progress'
  const flip = () => {
    pane.view = view === 'progress' ? 'ticket' : 'progress'
    void show($, pane).catch(() => undefined)
  }
  return (
    <Box flexDirection="column">
      {view === 'progress' ? ProgressView(elements, pane.shown!, progress, now) : TicketView(elements, pane.shown!)}
      {view === 'progress' && DecisionsView(elements, pane.decisions?.list ?? [], d => void tickOnGitHub($, pane, d))}
      <Button key={label} hotkey={FLIP_KEY} onPress={flip}>
        {label}
      </Button>
    </Box>
  )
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
 * Station state, per ADR-0017 and ADR-0029. At `session.start` it sets
 * INBOX_ENV with `$.env.set` to a mailbox path private to this session and
 * deletes any file already there. From then on, every second for the whole
 * session, open pane or not, it reads that file: text `readUpdate` accepts
 * replaces the stations it holds and redraws; any other text is dropped and
 * the stations stay as they were. Either way it deletes the file, so the
 * stations in memory are the only copy. Closing the pane keeps them, and
 * reopening it, on any ticket, draws the latest. `session.end`, whatever its
 * reason, drops them and deletes the file. A `session.start` under another
 * session id does the same to the mailbox it takes over from. A
 * `session.end` under any id but the latest session's leaves the mailbox and
 * stations alone.
 *
 * The orchestrator's exit. A Bash call whose command runs
 * `orchestrator.py run` with `run_in_background` is watched once its result
 * gives a background task id; a newer one replaces an older one. Its
 * task's notification, a `prompt.submit` with origin `task-notification`
 * naming that id in a `<task-id>` tag, reads the mailbox once more, then
 * turns a held `running` station `halted`, whatever the exit code. A
 * foreground run is not watched.
 *
 * CI. On the same 5-second tick, on the shown ticket's own branch, it reads
 * the ticket PR with `gh pr view --json url,statusCheckRollup,comments` and
 * takes the PR's URL and its `Ci` from the head commit's checks. A failed
 * read or no PR gives `unavailable` and no URL; off the ticket's branch it
 * keeps the last read. CI never changes a station's state, and nothing reads
 * the branch's commits for progress.
 *
 * Views. While the pane is open it redraws every second on `$.clock`, drawing
 * `ProgressView` at `$.clock.now()`, so the timer counts and the spinner
 * turns between reads. The pane draws `TicketView` until it holds stations,
 * then switches to `ProgressView` once, when the first update arrives; it
 * opens on `ProgressView` when it already holds stations. Below either body
 * sits one `Button` with hotkey FLIP_KEY, labelled `Show progress` or
 * `Show ticket`, that flips to the other view at any time, stations or not;
 * after a flip the pane stays where the person put it until the shown ticket
 * changes.
 *
 * Decisions. From the same `gh pr view` read, which also asks for each
 * comment's `url`, it takes the oldest comment whose first line is exactly
 * `## Decisions` and reads its body with `readDecisions`; the comment's id is
 * the number after `#issuecomment-` in its `url`. A read with no such comment
 * clears the decisions; a read that fails, or none because the pane is off the
 * ticket's branch, keeps the last ones. The progress view draws
 * `DecisionsView` with them below `ProgressView` and above the flip button;
 * the ticket view never does. Each press waits for earlier checkbox saves to
 * finish, keeping the comment id from the press, then:
 * 1. Reads that comment fresh with `gh api repos/{owner}/{repo}/issues/comments/<id>`.
 * 2. Sets it with `tickDecision(<fresh body>, decision, !decision.isTicked)`.
 * 3. Writes the result with
 *    `gh api -X PATCH repos/{owner}/{repo}/issues/comments/<id> -f body=<new body>`.
 * 4. Reads GitHub's answer, the saved comment, with `readDecisions`, makes
 *    that the shown decisions and redraws.
 * A failed read, an undefined from `tickDecision`, or a failed write toasts
 * TICK_FAILED_TOAST and changes nothing shown. Writing works off the
 * ticket's branch too, since it needs only the id from the last read.
 *
 * The pane closes only when the person closes it or on `session.end` with
 * reason `clear`. It raises nothing to the engine: every failure is a toast
 * or a line in the pane.
 */
export const register: Register = on => {
  const pane: Pane = {}

  on('session.start', async ($, e, next) => {
    await $.command.register({ name: COMMAND, description: 'Show the current ticket in a pane' })
    await openMailbox($, pane)
    return next(e)
  })

  on('command.run', { command: COMMAND }, async ($, e) => ({ text: await trigger($, pane, e.args, true) }))

  on('skill.prompt', async ($, e, next) => {
    const name = e.skill.split(':').at(-1)!
    if (TRIGGER_SKILLS.includes(name)) {
      const ref = /^ARGUMENTS:(.*)$/m.exec(e.text)?.[1]
      await trigger($, pane, ref, false).catch(() => undefined)
    }
    return next(e)
  })

  on('tool.call', async ($, e: any, next) => {
    const out: any = await next(e)
    const isRun = /orchestrator\.py["']?\s+run\b/.test(String(e.command ?? ''))
    const taskId = out?.result?.backgroundTaskId
    if (e.tool === 'Bash' && e.run_in_background && isRun && taskId) pane.taskId = String(taskId)
    return out
  })

  on('prompt.submit', async ($, e: any, next) => {
    const text = String(e.text ?? '')
    if (e.origin?.kind === 'task-notification' && pane.taskId && text.includes(`<task-id>${pane.taskId}</task-id>`)) {
      pane.taskId = undefined
      await orchestratorExited($, pane)
    }
    return next(e)
  })

  on('ui.render', { component: 'Pane', requestId: PANE_ID }, async ($, e, next) =>
    pane.shown ? body($, e, pane) : next(e),
  )

  on('ui.close', async ($, e, next) => {
    if (e.id === PANE_ID) stop(pane)
    return next(e)
  })

  on('session.end', async ($, e, next) => {
    if (holdsMailbox(pane, e.sessionId)) await closeMailbox($, pane)
    if (e.reason === 'clear' && pane.shown) {
      stop(pane)
      await $.ui.close({ id: PANE_ID }).catch(() => undefined)
    }
    return next(e)
  })
}
