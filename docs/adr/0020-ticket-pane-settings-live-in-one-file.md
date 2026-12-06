# ADR-0020: The ticket pane's settings live in one file

**Decision:** Every setting of the ticket pane, its colours first, MUST live in `mods/ticket-pane/lib/settings.ts`, and the pane's code MUST NOT name a colour, a theme key or any other setting value itself.

**Reason:** The pane is growing into a Mod for Claude Code's whole look and feel, with settings such as which agent a session uses or which parts of the pane show, so one file has to hold them all. Two homes for the colours lost. Claude Code's theme keys follow the person's theme, but the theme has no cyan or white, so the pane would mix theme keys with fixed names and have two sources. A `settings.json` read through `$.fs` lost because a Mod can't import JSON: the file would be read at runtime, and a missing or broken file needs fallback values in code, a second source again. A `.ts` file is imported, so it can't fail at runtime. Colour names lost to hex: a terminal has only 16, their spelling is easy to get wrong, and a misspelt one draws no colour without an error.

**Consequence:** Changing a setting means editing `settings.ts` only, and a new setting goes there, not beside the code that reads it. The file is read once when the Mod loads, so a choice the person makes while the session runs is state, not a setting. Every colour is six-digit hex, `#rrggbb`, with its colour named in a comment, so it draws the same on every surface and doesn't follow a light or dark theme or the terminal's palette.

**Scope:** `mods/ticket-pane/`

**Date:** 2026-12-06
