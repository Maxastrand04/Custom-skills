# ADR-0026: A clean base merge is a `chore` commit

**Decision:** The merge commit the orchestrator makes MUST have the subject `chore: #<N> merge <base>`.

**Reason:** The alternative was a type off `pr-ticket`'s skip list, such as `fix`, so the merge marks a review stale. It lost because a clean merge holds no line a human chose, every line in it was reviewed on one side already, and the review stations diff against the merge base, so a fresh review would find nothing new.

**Consequence:** A review stays current across the orchestrator's merges. A conflict the user resolves by hand is the user's own commit, and git's default `Merge branch ...` subject has no type, so it marks the review stale. Typing the orchestrator's merge as code sends every moved-base ticket back for an empty review.

**Scope:** `kanban/tdd-ticket/orchestrator.py`

**Date:** 2026-12-07
