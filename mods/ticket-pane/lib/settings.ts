/** A colour as six-digit hex, `#rrggbb`, such as `#22c55e`. Any colour picker gives one. */
export type Hex = `#${string}`

/**
 * Every setting of the ticket pane, per ADR-0020. The pane's code names no
 * colour or other setting value itself; it reads them from here. The Mod reads
 * this file once when it loads, so an edit shows after the next reload.
 */
export const SETTINGS: {
  /**
   * The pane's colours, each six-digit hex with its colour named in a comment.
   * A `not started` station has no colour; it draws dim.
   */
  colours: {
    /** A `done` station's row and bar cell, and the PR line's `checks passing`. */
    done: Hex
    /** A `running` station's row and bar cell. */
    running: Hex
    /** A `waiting on CI` station's row and bar cell, and the PR line's `checks running`. */
    waiting: Hex
    /** A `failed` station's row and bar cell, and the PR line's `checks failing`. */
    failed: Hex
    /** A `next` station's row. */
    next: Hex
    /** The unreachable, off-branch and no-effort-label lines. */
    warning: Hex
    /** The orchestrator-stopped line. */
    stopped: Hex
  }
  /** The symbols that lead a station row, each one character. */
  symbols: {
    /** A `done` station's. */
    done: string
    /** A `failed` station's. */
    failed: string
    /** A `next` or `not started` station's. */
    idle: string
    /** The frames a `running` or `waiting on CI` station's turns through, one a second. */
    spinner: readonly string[]
    /**
     * Each station state's cell in the header bar: its one-character glyph, and
     * whether it draws dim instead of in the state's colour.
     */
    bar: Record<'done' | 'running' | 'waiting' | 'failed' | 'next' | 'notStarted', { glyph: string; dim: boolean }>
  }
} = {
  colours: {
    done: '#22c55e', // green
    running: '#06b6d4', // cyan
    waiting: '#eab308', // yellow
    failed: '#ef4444', // red
    next: '#e5e5e5', // white
    warning: '#eab308', // yellow
    stopped: '#ef4444', // red
  },
  symbols: {
    done: '✓',
    failed: '✗',
    idle: '○',
    spinner: ['⠋', '⠙', '⠹', '⠸', '⠼', '⠴', '⠦', '⠧', '⠇', '⠏'],
    bar: {
      done: { glyph: '█', dim: false },
      running: { glyph: '░', dim: false },
      waiting: { glyph: '█', dim: false },
      failed: { glyph: '█', dim: false },
      next: { glyph: '░', dim: true },
      notStarted: { glyph: '░', dim: true },
    },
  },
}
