# ADR-0023: Ticket setup is its own orchestrator step

**Decision:** On a `tdd-ticket` run, the orchestrator's `setup` MUST create the branch, its start commit, the ticket PR and the decisions comment, after `gate` and before any station, and `gate` and `run` MUST NOT create any of them.

**Reason:** Two other homes were weighed. Inside `gate` lost because `gate` is the read-only check `tdd-ticket` runs before anything else, and a check that also writes to GitHub can't be rerun freely. Inside `run` lost because on `medium` and `major` the architect grill starts before `run`, so the PR and the comment would land after the architect commit, in a different place on every route.

**Consequence:** Every orchestrated ticket PR opens with its body, the empty start commit and the header-only decisions comment, in that order. `setup` works on `origin` only and never touches the user's checkout, so it has to reuse whatever an earlier, interrupted `setup` left. Stations started directly still open their own branch and PR per `ticket-pr.md`.

**Scope:** `kanban/tdd-ticket/orchestrator.py`, `setup`, `gate` and `run`

**Date:** 2026-12-07
