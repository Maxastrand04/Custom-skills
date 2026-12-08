# ADR-0017: The ticket pane holds station state the orchestrator sends it

**Decision:** The ticket pane MUST take each station's state only from the updates the `tdd-ticket` orchestrator sends it, hold that state in memory for the session, and keep CI state, read from the ticket PR's checks, apart from it. It MUST NOT infer station state from commit subjects, note comments or CI.

**Reason:** The alternative was inferring progress from the branch's commits, the ticket PR's CI checks and its `## <station> note` comments, so the orchestrator stayed unaware of the pane. It lost because the pane could only guess the running station as the one after the last finished one, couldn't tell a halt from a station waiting to start, and broke whenever a commit subject or note heading changed. A file on disk lost too, since the state only matters while the session that runs the orchestrator is alive.

**Consequence:** A station shows `not started`, `running`, `done` or `halted`, and `done` means the orchestrator accepted it, whatever check it ran. CI shows separately as `red`, `green`, `running` or `unavailable`. Runs the orchestrator doesn't drive, such as a station started by hand, show no progress. Ending the session drops the state, and a restarted run resends the whole picture. Commit subjects and note headings can change without checking the pane.

**Scope:** `mods/ticket-pane/`

**Date:** 2026-12-08
