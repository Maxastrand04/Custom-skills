# ADR-0017: The ticket pane reads progress from git and CI

**Decision:** The ticket pane MUST work out which station is running from the branch's commits and the ticket PR's CI checks, and MUST NOT read progress from anything the `tdd-ticket` orchestrator writes or prints for it.

**Reason:** The alternative was having the orchestrator report each station and step as it starts, which would also show the step inside a station. It lost because it needs a progress record the orchestrator writes, which ADR-0015 forbids for the same reason it applies here: a second record of the run's position can disagree with the branch. Every station already ends with a typed commit (PCR-0001) and a push the orchestrator validates against CI (ADR-0016), so git and the checks already say which stations are done.

**Consequence:** The pane shows progress per station, not per step, and infers the running station as the next one on the route after the last finished commit. The orchestrator stays unaware of the pane. A station whose commit subject changes, or two stations that share a subject, can make the pane name the wrong station, so a change to a station's commit subject means checking the pane.

**Scope:** `mods/ticket-pane/`

**Date:** 2026-12-05
