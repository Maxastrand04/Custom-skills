# ADR-0022: The harness module imports its pieces inside `get`

**Decision:** `lib/harness.py` MUST import each harness piece, such as `lib.claude`, inside `get` and MUST NOT import it at module level.

**Reason:** Unknown. Found as a comment in `kanban/tdd-ticket/lib/harness.py`, quoted:

> here, since claude imports HarnessHalt from this module

**Consequence:** Moving the import to the top of `lib/harness.py` makes the two modules import each other while each is half loaded, so importing either one fails. A new harness piece that imports `HarnessHalt` gets its import inside `get` too.

**Scope:** `kanban/tdd-ticket/lib/harness.py`, `get`

**Status:** found

**Date:** 2026-12-06
