# ADR-0015: Orchestrator state lives in its arguments and git

**Decision:** The `tdd-ticket` orchestrator MUST get the station, the step and every answer from its arguments on a restart, and everything else from the branch's commits. It MAY send station progress to the ticket pane, but MUST NOT read anything back from the pane or write a file recording where its run is.

**Reason:** The alternative was a state file under `.git/` that the orchestrator writes on a hard stop, so the wrapper reruns it with only the new answer. It lost because the file is a second record of the run's position beside the branch itself, and the two can disagree once someone commits by hand or the run crashes. It is also most of what resuming an interrupted run would need, which #92 left out of scope. Progress sent to the pane doesn't carry that risk, since nothing the orchestrator decides ever depends on it.

**Consequence:** The wrapper has to keep every answer it gave a station and pass them all on each restart, since nothing else remembers them. A crashed run leaves nothing to resume from, so it starts over through the rerun guard. A pane that missed an update or holds a stale one can show the wrong station, but it can't change where a run resumes. Reading the pane's state back, or adding a state file, means amending this record.

**Scope:** `kanban/tdd-ticket/`

**Date:** 2026-12-08
