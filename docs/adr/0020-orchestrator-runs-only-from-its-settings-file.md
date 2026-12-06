# ADR-0020: The orchestrator runs only from its settings file

**Decision:** The `tdd-ticket` orchestrator MUST take every station's harness, model, rerun harness and rerun model on every route, and every harness's limits, from its settings file, MUST NOT hold a default for any of them in code, and MUST stop before the first station when the file is missing, an entry is missing, or an entry names a harness that is not installed.

**Reason:** The alternative was keeping today's routes in code as a fallback, with the settings file optional on top. It lost because the defaults would then live in two places, and a run with a missing or partial file would quietly do something the file doesn't say. The repo ships the file filled with today's flow instead, so the defaults are a setting like any other.

**Consequence:** Changing which harness or model a station runs on, or where a failed check reruns, means editing the settings file, never the orchestrator's code. A checkout without the file cannot run the orchestrator at all, so the file has to stay committed. Every new setting needs a value in the shipped file and a check before the first station.

**Scope:** `kanban/tdd-ticket/`

**Date:** 2026-12-06
