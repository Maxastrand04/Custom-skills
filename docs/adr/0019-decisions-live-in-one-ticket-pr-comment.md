# ADR-0019: Decisions live in one ticket PR comment

**Decision:** Every decision an orchestrated station writes MUST live in one decisions comment on the ticket PR, which each station edits in place, and MUST NOT be copied into the PR body, a station's report comment, or anywhere that keeps its own tick state.

**Reason:** Before this, each station posted a separate `## <station> decisions` comment and `pr-ticket` turned every unchecked and override line into a yellow reviewer item, so a PR carried 15 to 20 items about how the branch was built rather than what the code does. Three homes were weighed. A folded block inside each station's report comment lost because an override left the old line behind in an earlier comment, possibly already ticked, and the reviewer had to open one fold per station. A folded section in the PR body lost because the body describes the code, and `pr-ticket` writes it only at the end, so nothing could be ticked while the run was still going. Ticks kept only in the ticket pane lost because they would be a second list that disagrees with GitHub.

**Consequence:** A tick made in the ticket pane or on GitHub lands on the same checkbox, so the pane writes to GitHub. A station edits a comment it didn't create and must keep every tick already in it. An override rewrites the earlier line in place, showing the old and new decision, and resets it to unticked. Decisions never block marking the PR ready and never reach the PR body, so a reviewer who skips the comment merges unread decisions. Branches with old per-station decisions comments get no special handling.

**Scope:** `kanban/pr-ticket/ticket-pr.md`, `kanban/pr-ticket/`, the orchestrated stations, `mods/ticket-pane/`

**Date:** 2026-12-06
