# ADR-0032: A review note hands off a refactor with no commit

**Decision:** `unit-test-ticket` MUST accept refactor-ticket's review note on the ticket PR as the refactor handoff when the branch has no commit with the leg words `refactor`.

**Reason:** The alternative was refactor-ticket making an empty `refactor` commit when it changed nothing. It lost because the commit tool refuses an empty commit, and refactor-ticket posts its review note on every run, so the note already proves the refactor ran.

**Consequence:** A refactor that changes nothing leaves no commit, and the next station starts anyway. A handoff check that only looks for a `refactor` commit refuses every branch whose refactor found nothing to change.

**Scope:** `kanban/unit-test-ticket/SKILL.md`

**Date:** 2026-12-10
