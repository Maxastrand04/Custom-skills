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
    /** A `done` station's row and bar cell, and `CI green`. */
    done: Hex
    /** A `running` station's row and bar cell. */
    running: Hex
    /** `CI running`. */
    waiting: Hex
    /** A `halted` station's row and bar cell, and `CI red`. */
    halted: Hex
    /** The unreachable and off-branch lines. */
    warning: Hex
  }
  /** The symbols that lead a station row, each one character. */
  symbols: {
    /** A `done` station's. */
    done: string
    /** A `halted` station's. */
    halted: string
    /** A `not started` station's. */
    idle: string
    /** The frames a `running` station's turns through, one a second. */
    spinner: readonly string[]
    /**
     * Each station state's cell in the header bar: its one-character glyph, and
     * whether it draws dim instead of in the state's colour.
     */
    bar: Record<'done' | 'running' | 'halted' | 'notStarted', { glyph: string; dim: boolean }>
  }
} = {
  colours: {
    done: '#22c55e', // green
    running: '#06b6d4', // cyan
    waiting: '#eab308', // yellow
    halted: '#ef4444', // red
    warning: '#eab308', // yellow
  },
  symbols: {
    done: '✓',
    halted: '✗',
    idle: '○',
    spinner: ['⠋', '⠙', '⠹', '⠸', '⠼', '⠴', '⠦', '⠧', '⠇', '⠏'],
    bar: {
      done: { glyph: '█', dim: false },
      running: { glyph: '░', dim: false },
      halted: { glyph: '█', dim: false },
      notStarted: { glyph: '░', dim: true },
    },
  },
}
