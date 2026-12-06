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
 * Each level's route: the stations a ticket at that level runs, in order,
 * named as their skills are. `medium` and `major` start with architect-ticket,
 * the grill `tdd-ticket` runs before its orchestrator, since its `architect red`
 * commit is the first a station makes on the branch.
 */
export const ROUTES: Readonly<Record<Level, readonly string[]>> = {
  'minor': ['execute-ticket', 'review-diff', 'pr-ticket'],
  'medium': ['architect-ticket', 'implement-ticket', 'refactor-ticket', 'unit-test-ticket', 'pr-ticket'],
  'major': ['architect-ticket', 'implement-ticket', 'refactor-ticket', 'unit-test-ticket', 'pr-ticket'],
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
  'execute-ticket': ['red', 'green', 'refactor'],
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
 * `startedAt` is when this session started the run, in `$.clock.now()`'s
 * milliseconds: the Bash call's result for an orchestrator, the skill's
 * prompt for a by-hand run.
 */
export type SessionRun =
  | { kind: 'orchestrator'; isAlive: true; startedAt: number }
  | { kind: 'orchestrator'; isAlive: false }
  | { kind: 'by-hand'; station: string; startedAt: number }

/** One poll's reading, everything `readProgress` works from. */
export type ProgressInput = {
  /** The ticket's issue number; only subjects naming `#<number>` count. */
  number: number
  /** The ticket's level; undefined when it has no effort label. */
  level?: Level
  /** The subject of every commit on the branch and not on its base, newest first. */
  subjects: readonly string[]
  /**
   * When the newest of those commits was committed, in milliseconds since the
   * epoch; undefined when the branch has no commits of its own.
   */
  newestCommitAt?: number
  /** The ticket PR; undefined when none exists. */
  pr?: TicketPr
  run?: SessionRun
}

/** The progress view's content, as `readProgress` works it out. */
export type Progress = {
  /**
   * Every station on the route, in route order. With no level, only the stations finished, in the order their first commit or note landed.
   * `since` is when the station's timer counts from, in milliseconds since the
   * epoch, set only on a `running` or `waiting on CI` station:
   * - `running`: the later of `newestCommitAt` and the run's `startedAt`.
   * - `waiting on CI`: `newestCommitAt`.
   * Undefined on both when `newestCommitAt` is, so a branch with no commits of
   * its own shows no timer.
   */
  stations: readonly { name: string; state: StationState; since?: number }[]
  /** The ticket PR's URL; undefined when none exists. */
  prUrl?: string
  /** The ticket PR's `checks`, as `TicketPr` gives them; undefined with no PR or no checks. */
  checks?: TicketPr['checks']
  /** The newest commit's subject, `subjects[0]` as is; undefined when the branch has no commits of its own. */
  newestSubject?: string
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
  const { level, run, pr } = input
  const route = level ? ROUTES[level] : undefined
  const legs = legsOf(input.number, input.subjects)
  const hasGreen = legs.includes('implement green')
  const onRoute = (s: string) => (route ? route.includes(s) : true)
  // shortcut: a subject naming two stations' leg words outside `refactor` picks the first in LEG_WORDS order.
  const stationOf = (leg: string | undefined) => {
    if (leg === undefined) return undefined
    const all = Object.keys(LEG_WORDS).filter(s => LEG_WORDS[s].includes(leg) && onRoute(s))
    if (route || all.length < 2) return all[0]
    return hasGreen ? 'refactor-ticket' : 'execute-ticket'
  }

  const finished: string[] = []
  for (const leg of [...legs].reverse()) {
    const s = stationOf(leg)
    if (s && !finished.includes(s)) finished.push(s)
  }
  for (const head of pr?.commentHeads ?? []) {
    const s = /^## (\S+) note\s*$/.exec(head)?.[1]
    if (s && isStation(s) && onRoute(s) && !finished.includes(s)) finished.push(s)
  }

  const head = stationOf(legs[0])
  const finishedState = (s: string): StationState => {
    if (s !== head || !pr) return 'done'
    return pr.checks === 'pending' ? 'waiting on CI' : pr.checks === 'failing' ? 'failed' : 'done'
  }

  const names = route ?? finished
  const last = Math.max(-1, ...names.map((s, i) => (finished.includes(s) ? i : -1)))
  let running = -1
  let next = last + 1
  if (route && run?.kind === 'orchestrator' && run.isAlive) [running, next] = [last + 1, last + 2]
  if (route && run?.kind === 'by-hand') {
    const i = route.indexOf(run.station)
    if (i >= 0 && !finished.includes(run.station)) [running, next] = [i, i + 1]
  }
  if (!route) next = -1

  const at = input.newestCommitAt
  const stations = names.map((name, i) => {
    const state: StationState = finished.includes(name)
      ? finishedState(name)
      : i === running
        ? 'running'
        : i === next
          ? 'next'
          : 'not started'
    let since: number | undefined
    if (at !== undefined && state === 'waiting on CI') since = at
    if (at !== undefined && state === 'running') {
      since = run && 'startedAt' in run ? Math.max(at, run.startedAt) : at
    }
    return since === undefined ? { name, state } : { name, state, since }
  })

  return {
    stations,
    prUrl: pr?.url,
    checks: pr?.checks,
    newestSubject: input.subjects[0],
    isLabelMissing: !level,
    hasOrchestratorStopped: run?.kind === 'orchestrator' && !run.isAlive,
    hasStarted: finished.length > 0,
  }
}

/** True when `name` is a station on any route in ROUTES. */
function isStation(name: string): boolean {
  return Object.values(ROUTES).some(r => r.includes(name))
}

/** Each subject's leg words when it reads `<type>: #<number> <leg words>`, else undefined; same order. */
function legsOf(number: number, subjects: readonly string[]): (string | undefined)[] {
  return subjects.map(subject => {
    const m = /^\w+(?:\([^)]*\))?!?: #(\d+) (.+)$/.exec(subject.trim())
    return m && Number(m[1]) === number ? m[2].trim() : undefined
  })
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
 * 4. `No effort label, so only finished stations show.`, when
 *    `progress.isLabelMissing`, in `warning`.
 * 5. `The orchestrator stopped.`, when `progress.hasOrchestratorStopped`, in `stopped`.
 * 6. The header, when `ticket.level` is set: one row of `Text`s reading
 *    `<level>  <bar>  <n> of <total>`, the count `<n> of <total>` a `Text` of its own. `total` counts
 *    `progress.stations`; `n` counts those `done`. The bar has one `Text`
 *    per station in route order, holding only its cell: the state's `glyph`
 *    from `SETTINGS.symbols.bar`, dim when its `dim` is set, else in the
 *    state's colour.
 * 7. One `Text` per station, in `progress.stations` order, reading `<symbol> <station>  <state>`, the name padded with spaces to
 *    the longest name in `progress.stations`, then `  <timer>` when `since`
 *    is set, the timer `formatElapsed(now - since)`. The symbol comes from
 *    `SETTINGS.symbols`: `done` for `done`, `failed` for `failed`, `idle` for
 *    `next` and `not started`, and for `running` and `waiting on CI` the
 *    `spinner` frame at index `floor(now / 1000)` modulo its length, so it
 *    turns once a second.
 *    The row is in its state's colour; `not started` has none and is dim.
 * 8. The PR row, when `progress.prUrl` is set: a `Link` to it
 *    labelled `PR`, then two spaces and a `Text` reading `checks running` in `waiting`,
 *    `checks passing` in `done` or `checks failing` in `failed`, as
 *    `progress.checks` is `pending`, `passing` or `failing`; nothing after
 *    the link when it is undefined.
 * 9. `progress.newestSubject`, dim, when it is set.
 * The header, the stations and the rows from 8 on each start after one
 * empty row.
 *
 * It draws the same on every surface, reads nothing and raises nothing.
 *
 * @param elements the surface's elements, as `$.ui.resolve(e)` returns them
 * @param ticket the ticket the pane shows
 * @param progress what `readProgress` gave for it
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
    'waiting on CI': { colour: colours.waiting, symbol: frame, cell: bar.waiting },
    'failed': { colour: colours.failed, symbol: symbols.failed, cell: bar.failed },
    'running': { colour: colours.running, symbol: frame, cell: bar.running },
    'next': { colour: colours.next, symbol: symbols.idle, cell: bar.next },
    'not started': { symbol: symbols.idle, cell: bar.notStarted },
  }
  const width = Math.max(0, ...progress.stations.map(s => s.name.length))
  const count = progress.stations.filter(s => s.state === 'done').length
  const checkWords = {
    'pending': ['checks running', colours.waiting],
    'passing': ['checks passing', colours.done],
    'failing': ['checks failing', colours.failed],
  } as const
  const checks = progress.checks && checkWords[progress.checks]
  return (
    <Box flexDirection="column">
      {ticket.isUnreachable && <Text color={colours.warning}>Couldn't reach GitHub. Showing the last copy.</Text>}
      {ticket.offBranch !== undefined && <Text color={colours.warning}>{`Off its branch: on ${ticket.offBranch}.`}</Text>}
      <Text bold>{ticket.title}</Text>
      {progress.isLabelMissing && <Text color={colours.warning}>No effort label, so only finished stations show.</Text>}
      {progress.hasOrchestratorStopped && <Text color={colours.stopped}>The orchestrator stopped.</Text>}
      {ticket.level !== undefined && (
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
          {`${looks[s.state].symbol} ${s.name.padEnd(width)}  ${s.state}${s.since !== undefined ? `  ${formatElapsed(now - s.since)}` : ''}`}
        </Text>
      ))}
      {progress.prUrl !== undefined && (
        <>
          <Text> </Text>
          <Box>
            <Link href={progress.prUrl}>PR</Link>
            {checks && (
              <>
                <Text>{'  '}</Text>
                <Text color={checks[1]}>{checks[0]}</Text>
              </>
            )}
          </Box>
        </>
      )}
      {progress.newestSubject !== undefined && (
        <>
          <Text> </Text>
          <Text dimColor>{progress.newestSubject}</Text>
        </>
      )}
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
  /** The last good reads for the shown ticket; a failed read keeps the one before. */
  subjects?: readonly string[]
  newestCommitAt?: number
  /** Redraws the pane every second so timers and the spinner move between reads. */
  ticker?: { cancel: () => void }
  pr?: TicketPr
  run?: SessionRun
  /** The orchestrator's background task id, while `run` is a live orchestrator. */
  taskId?: string
  /** For a `by-hand` run, how many commits and notes its station had when it started. */
  marksAtStart?: number
  /** The view the person flipped to; undefined follows `hasStarted`. */
  view?: 'ticket' | 'progress'
  /** The last good read of the decisions comment: its id and checkboxes. */
  decisions?: { id: number; list: Decision[] }
  /** The last queued checkbox save, retained across ticket changes until it finishes. */
  decisionWrite?: Promise<void>
}

function progressOf(pane: Pane): Progress {
  const { number, level } = pane.shown!
  return readProgress({ number, level, subjects: pane.subjects ?? [], newestCommitAt: pane.newestCommitAt, pr: pane.pr, run: pane.run })
}

/** How many of the shown ticket's commits and notes name `station`. */
function marks(pane: Pane, station: string): number {
  const legs = legsOf(pane.shown!.number, pane.subjects ?? [])
  const commits = legs.filter(l => l !== undefined && (LEG_WORDS[station] ?? []).includes(l)).length
  const notes = (pane.pr?.commentHeads ?? []).filter(h => h === `## ${station} note`).length
  return commits + notes
}

function forget(pane: Pane): void {
  pane.subjects = pane.newestCommitAt = pane.pr = pane.run = pane.taskId = pane.marksAtStart = pane.view = pane.decisions = undefined
}

const BRANCH_CHECK_MS = 5000
/** How often the open pane redraws, so timers count and spinners turn between reads. */
const REDRAW_MS = 1000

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

/** Each commit's subject, newest first, and the newest one's committer time in milliseconds. */
async function readSubjects($: Engine): Promise<{ subjects: string[]; newestAt?: number } | undefined> {
  // shortcut: the base is always `main`; read the PR's baseRefName if tickets branch off anything else.
  const ran = await $.process.run(['git', 'log', '--format=%ct %s', 'main..HEAD']).catch(() => undefined)
  if (ran?.exitCode !== 0) return undefined
  const lines = ran.stdout.split('\n').filter(s => s.trim())
  const subjects = lines.map(l => l.replace(/^\d+ /, ''))
  const seconds = Number(/^(\d+) /.exec(lines[0] ?? '')?.[1])
  return { subjects, newestAt: Number.isFinite(seconds) ? seconds * 1000 : undefined }
}

type Check = { status?: string; conclusion?: string; state?: string }

function checksOf(rollup: Check[]): TicketPr['checks'] {
  if (!rollup.length) return undefined
  const isRunning = (c: Check) =>
    c.state !== undefined ? ['PENDING', 'EXPECTED'].includes(c.state) : c.status !== 'COMPLETED'
  const isFailed = (c: Check) =>
    c.state !== undefined
      ? ['FAILURE', 'ERROR'].includes(c.state)
      : ['FAILURE', 'CANCELLED', 'TIMED_OUT', 'ACTION_REQUIRED', 'STARTUP_FAILURE'].includes(c.conclusion ?? '')
  if (rollup.some(isRunning)) return 'pending'
  return rollup.some(isFailed) ? 'failing' : 'passing'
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
    const heads = all.map(c => String(c?.body ?? '').split('\n')[0].trim())
    const at = heads.indexOf(DECISIONS_HEADING)
    const id = at < 0 ? undefined : Number(/#issuecomment-(\d+)/.exec(String(all[at].url))?.[1])
    return {
      pr: { url: String(url), checks: checksOf(statusCheckRollup ?? []), commentHeads: heads },
      decisions: id ? { id, list: readDecisions(String(all[at].body)) } : undefined,
    }
  } catch {
    return undefined
  }
}

/**
 * Reads the shown ticket's commits and PR, keeping the last of each a read fails on, and ends a by-hand run whose station landed.
 * Reads only on the shown ticket's branch, since `git log` and `gh pr view` read the current branch.
 */
async function readTicketProgress($: Engine, pane: Pane, branch: string | undefined): Promise<void> {
  const isOwnBranch = findTicket(undefined, branch) === pane.shown!.number
  const [log, pr] = await Promise.all([isOwnBranch ? readSubjects($) : undefined, isOwnBranch ? readPr($) : undefined])
  if (log) [pane.subjects, pane.newestCommitAt] = [log.subjects, log.newestAt]
  if (pr) [pane.pr, pane.decisions] = [pr.pr, pr.decisions]
  if (pane.run?.kind === 'by-hand' && marks(pane, pane.run.station) > (pane.marksAtStart ?? 0)) pane.run = undefined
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

/** The pane's body: the view the person flipped to, else progress once started, with the flip button below. */
async function body($: Engine, e: Parameters<Engine['ui']['resolve']>[0], pane: Pane): Promise<RenderElement> {
  const now = await $.clock.now()
  const elements = $.ui.resolve(e)
  const { Box, Button } = elements
  const progress = progressOf(pane)
  const view = pane.view ?? (progress.hasStarted ? 'progress' : 'ticket')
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
 * Progress. On the same 5-second tick, on the shown ticket's own branch, it
 * reads the subjects of the branch's commits not on its base, with the newest
 * one's committer time as `newestCommitAt`, and the ticket PR with
 * `gh pr view --json url,statusCheckRollup,comments`, and passes them to
 * `readProgress` with the shown ticket's number and level and the session's
 * run. A read that fails keeps the last progress. While the pane is open it
 * also redraws every second on `$.clock`, drawing `ProgressView` at
 * `$.clock.now()`, so timers count and spinners turn between reads; it reads
 * nothing new on that tick. The pane draws
 * `TicketView` until `hasStarted` first turns true for the shown ticket, then
 * switches to `ProgressView` once; it opens a ticket already started on
 * `ProgressView`. Below either body sits one `Button` with hotkey FLIP_KEY,
 * labelled `Show progress` or `Show ticket`, that flips to the other view
 * at any time, started or not; after a flip the pane stays where the person
 * put it until the shown ticket changes.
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
 * The session's run, for the shown ticket only:
 * - A Bash call whose command runs `orchestrator.py run <n>` with
 *   `run_in_background` sets `{ kind: 'orchestrator', isAlive: true }` once
 *   its result gives a background task id, `startedAt` the `$.clock.now()`
 *   of that result. The task's notification, a
 *   `prompt.submit` with origin `task-notification` naming that id in a
 *   `<task-id>` tag, ends it: `exit code 0` in its text clears the run, any
 *   other code sets `isAlive: false`. A foreground run is not watched.
 * - `skill.prompt` for a station on any route in ROUTES, with an argument
 *   `findTicket` reads as the shown ticket, sets `{ kind: 'by-hand', station }`,
 *   `startedAt` the `$.clock.now()` of that prompt.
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
    const name = e.skill.split(':').at(-1)!
    if (TRIGGER_SKILLS.includes(name)) {
      const ref = /^ARGUMENTS:(.*)$/m.exec(e.text)?.[1]
      await trigger($, pane, ref, false).catch(() => undefined)
      if (isStation(name) && pane.shown && findTicket(ref, undefined) === pane.shown.number) {
        pane.run = { kind: 'by-hand', station: name, startedAt: await $.clock.now() }
        pane.marksAtStart = marks(pane, name)
        pane.taskId = undefined
      }
    }
    return next(e)
  })

  on('tool.call', async ($, e: any, next) => {
    const out: any = await next(e)
    const n = /orchestrator\.py["']?\s+run\s+["']?(\d+)/.exec(String(e.command ?? ''))?.[1]
    const taskId = out?.result?.backgroundTaskId
    if (e.tool === 'Bash' && e.run_in_background && taskId && pane.shown && Number(n) === pane.shown.number) {
      pane.run = { kind: 'orchestrator', isAlive: true, startedAt: await $.clock.now() }
      pane.taskId = String(taskId)
    }
    return out
  })

  on('prompt.submit', async ($, e: any, next) => {
    const text = String(e.text ?? '')
    if (e.origin?.kind === 'task-notification' && pane.taskId && text.includes(`<task-id>${pane.taskId}</task-id>`)) {
      const code = /exit code (\d+)/.exec(text)?.[1]
      pane.run = code === '0' ? undefined : { kind: 'orchestrator', isAlive: false }
      pane.taskId = undefined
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
    if (e.reason === 'clear' && pane.shown) {
      stop(pane)
      await $.ui.close({ id: PANE_ID }).catch(() => undefined)
    }
    return next(e)
  })
}
