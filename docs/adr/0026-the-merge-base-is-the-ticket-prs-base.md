# ADR-0026: The branch is kept up to date with its ticket PR's base

**Decision:** The orchestrator MUST merge from the ticket PR's base branch, or the repo's default branch when the ticket has no open PR, and MUST NOT infer the base from git history.

**Reason:** The alternative was finding the branch the ticket branch was created from with `git merge-base` against each branch. It lost because git records no parent branch, so the guess is ambiguous whenever two candidates share the same newest commit, while the PR's base is where the code lands and is set by whoever stacked the branch.

**Consequence:** A branch stacked on another ticket's branch stays current with that branch only when its PR targets it. A PR opened against the wrong base merges the wrong branch in, and the fix is retargeting the PR, not changing the orchestrator.

**Scope:** `kanban/tdd-ticket/orchestrator.py`

**Date:** 2026-12-07
