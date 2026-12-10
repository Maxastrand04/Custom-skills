# ADR-0034: A code-break bounce is marked by its own commit

**Decision:** The `tdd-ticket` orchestrator MUST treat a ticket's one code-break bounce as spent exactly when the first-parent chain from the ticket PR's base to `origin/<branch>` holds a commit with the leg words `code break`, and a bounced refactor-ticket MUST make that commit to pass validation.

**Reason:** Four alternatives lost. A counter inside one run forgets on every restart, so a ticket restarted after the bounce would bounce again. A flag `tdd-ticket` passes on each restart works only while a model wrapper remembers to pass it. Reading the halt comment on the ticket PR would make the orchestrator read GitHub comments, which ADR-0015 rules out. Reusing the `regression` leg proves nothing, since refactor-ticket's first run may already have made one. A commit is already where ADR-0015 says the orchestrator learns everything but the station, step and answers.

**Consequence:** A bounce that fixes nothing fails validation and reaches the user without starting test-fold again, so a bounce can't loop. The `fix:` commit comes after refactor-ticket's review note, so `pr-ticket` reports the fix as unreviewed. Anyone who commits `code break` by hand spends the bounce. Counting bounces anywhere else, or giving the leg words to another station, means amending this record.

**Scope:** `kanban/tdd-ticket/orchestrator.py`, `run`; `kanban/helper-skill/commit.py`, `LEGS`

**Date:** 2026-12-10
