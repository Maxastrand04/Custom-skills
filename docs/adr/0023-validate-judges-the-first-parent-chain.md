# ADR-0023: Validate judges only the ticket branch's own commits

**Decision:** The `tdd-ticket` orchestrator's `validate` MUST judge a station by the non-merge commits on the first-parent chain of `before..origin/<branch>`, and MUST NOT count a merge commit or any commit a merge brought in.

**Reason:** The alternative was passing `validate` the commit the station left the branch at and judging `before..<that commit>`. It lost because a station rerun after a merge has the merge inside its own range again, and a conflict the user resolves by hand lands there too. Walking first parents covers both without a new parameter.

**Consequence:** A merge from the base branch never fails the commit, records or base-test checks, whoever made it. A station that merges something itself gets no credit for the merge and no blame for what it brought in. Judging by a plain `before..origin/<branch>` range again would fail every station that follows a base merge.

**Scope:** `kanban/tdd-ticket/orchestrator.py`, `validate`

**Date:** 2026-12-07
