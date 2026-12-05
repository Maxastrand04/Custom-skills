# ADR-0015: Orchestrator state lives in its arguments and git

**Decision:** The `tdd-ticket` orchestrator MUST NOT write a file recording where its run is. A restart MUST get the station, the step and every answer from its arguments, and everything else from the branch's commits.

**Reason:** The alternative was a state file under `.git/` that the orchestrator writes on a hard stop, so the wrapper reruns it with only the new answer. It lost because the file is a second record of the run's position beside the branch itself, and the two can disagree once someone commits by hand or the run crashes. It is also most of what resuming an interrupted run would need, which #92 left out of scope.

**Consequence:** The wrapper has to keep every answer it gave a station and pass them all on each restart, since nothing else remembers them. A crashed run leaves nothing to resume from, so it starts over through the rerun guard. Adding a state file later means amending this record.

**Scope:** `kanban/tdd-ticket/`

**Date:** 2026-12-04
