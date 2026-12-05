# ADR-0014: Stations resume at the halted step

**Decision:** When the `tdd-ticket` orchestrator restarts a station after a hard stop, the new headless session MUST receive the step the station halted at and every answer given to that station, oldest first, and MUST continue from that step rather than rerun the station from the top.

**Reason:** The alternative was rerunning the station from step 1 with the answer added to the prompt, which keeps the prompt simpler. It lost because the stations' early steps assume a clean start. `unit-test-ticket` stops with "the fold already ran" once the acceptance file is gone, and `refactor-ticket` would reach step 3 again on a branch already carrying its `Fix #<N>` commit. A rerun hits guards written for a first run.

**Consequence:** The halt block every station returns has to carry the step it stopped at, and the orchestrator in `kanban/tdd-ticket/` has to pass the step and the answers back into the station's prompt. A station whose steps get renumbered or merged can break a resume, so a change to a station's step structure means checking how `tdd-ticket` resumes it.

**Scope:** `kanban/tdd-ticket/`

**Date:** 2026-12-04
