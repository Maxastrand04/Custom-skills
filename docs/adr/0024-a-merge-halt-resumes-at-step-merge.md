# ADR-0024: A merge halt resumes at step `merge`

**Decision:** Every halt the orchestrator raises while bringing the ticket branch up to date MUST name the step `merge`, and a `--resume` at step `merge` MUST NOT start a station session.

**Reason:** The alternative was a new `--resolved` flag telling a restart to skip the station. It lost because it adds an argument the wrapper has to learn, while `tdd-ticket` already passes the halt's `Step` back as printed, so a reserved step name needs no change outside the orchestrator.

**Consequence:** No station may use `merge` as a step name of its own, since a resume there would skip the station. A restart at step `merge` only brings the branch up to date and judges it, then moves to the next station. Dropping the reserved step means a restart after a conflict reruns a station that already finished.

**Scope:** `kanban/tdd-ticket/orchestrator.py`, `run`

**Date:** 2026-12-07
