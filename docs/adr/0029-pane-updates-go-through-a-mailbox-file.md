# ADR-0029: Pane updates go through a mailbox file

**Decision:** The orchestrator MUST send each ticket pane update by replacing the file the `TICKET_PANE_INBOX` environment variable names, through `kanban/tdd-ticket/lib/pane.py` alone, and the ticket pane MUST read that file into memory and delete it, so no other code on either side knows how an update travels.

**Reason:** A Mod can't listen on a port or a socket, so every option has the Mod poll or has Claude Code relay. A named pipe lost because the Mod would have to keep a reader child alive across reloads and lost workers. Reading the orchestrator's background task output lost because the Bash tool marks that path internal, and the update lines would land in the output the main session relays. An MCP channel, a server in the Mod's plugin that pushes each update into the session, lost because it adds a server process, a socket and a manifest entry to save a one-second poll the pane already runs for its timers. The Mod running the orchestrator itself lost because it moves starting runs and relaying halts out of `tdd-ticket`, and makes the Mod a required part of every run.

**Consequence:** The orchestrator never knows whether a pane exists. An unset variable or a failed write skips the update. The file holds at most the latest update, and only until the pane's next read, so the pane's memory stays the one holder of station state, per ADR-0017. A future iteration may move to an MCP channel or to the Mod running the orchestrator. That swap changes only `pane.py`, the pane's receive step and the tests' delivery helpers, and keeps the update's JSON shape, `run`'s calls and the pane's views as they are.

**Scope:** `kanban/tdd-ticket/lib/pane.py`, `mods/ticket-pane/`

**Date:** 2026-12-09
