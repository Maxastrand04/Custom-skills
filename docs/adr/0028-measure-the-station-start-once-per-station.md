# ADR-0028: Measure a station's starting commit once per station

**Decision:** `run` MUST read `before`, the commit a station starts at, once per station and MUST NOT read it again for a retry.

**Reason:** Unknown. Found as a comment in `kanban/tdd-ticket/orchestrator.py`, quoted:

> Once per station, so a retry is credited with the commits its first attempt pushed.

**Consequence:** Moving the read inside the retry loop makes `validate` miss the commits the first attempt pushed.

**Scope:** `kanban/tdd-ticket/orchestrator.py`, `run`

**Status:** found

**Date:** 2026-12-08
