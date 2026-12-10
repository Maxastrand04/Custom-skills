# ADR-0023: Ticket setup is its own orchestrator step

**Decision:** On a `tdd-ticket` run, the orchestrator's `setup` MUST create the branch, its start commit, the ticket PR and the decisions comment, after `gate` and before any station; `gate` MUST NOT create any of them, and `run` MUST only call `setup` on a `minor` run when `origin/<branch>` does not exist yet.

**Reason:** Three homes were weighed. Inside `gate` lost because `gate` is the read-only check `tdd-ticket` runs before anything else, and a check that also writes to GitHub can't be rerun freely. Inside `run` for `medium` and `major` lost because the architect grill starts before `run`, so the PR and the comment would land after the architect commit. On a `minor` run invoked directly with no branch yet, no grill runs first and ADR-0031 forbids headless `execute-ticket` from opening the branch, so `run` calls `setup` only when `origin/<branch>` is absent.

**Consequence:** Every orchestrated ticket PR opens with its body, the start commit and the decisions comment, in that order. `setup` works on `origin` only, branches off the default branch, and never touches the user's checkout or working branch. When `origin/<branch>` already exists, `run` skips `setup`. Stations started directly still open their own branch and PR per `ticket-pr.md`.

**Scope:** `kanban/tdd-ticket/orchestrator.py`, `setup`, `gate` and `run`

**Date:** 2026-12-10
