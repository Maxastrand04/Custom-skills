# ADR-0021: The orchestrator owns its settings as JSON

**Decision:** The `tdd-ticket` orchestrator's station settings MUST live in one JSON file, `kanban/tdd-ticket/settings.json`, whose shape and checks belong to the orchestrator, and any other tool that changes them, the ticket pane included, MUST edit that file rather than keep a copy of its own.

**Reason:** The settings are meant to be changed from the ticket pane later, so both Python and a Mod have to read and write them. JSON is the one format both do with nothing added: Python through `json`, a Mod through `$.fs` and `JSON.parse`. A pane-owned file lost because the orchestrator runs through a symlinked skill folder and would have to reach across into `mods/`, and because the checks that stop a bad run before its first station would then sit far from the code that relies on them. A `settings.ts` like the pane's own lost because Python can't read it, a `.py` file because the pane can't, and TOML because Python's standard library can't write it and a Mod can't read it.

**Consequence:** A new setting changes `settings.json` and `lib/settings.py` together, and a tool that writes the file has to keep the shape `load` checks or the next run stops. The file is plain data with no comments, since a JSON writer would drop them, and it is kept in `JSON.stringify(..., null, 2)` layout so that a pane save shows as a small diff. The pane's own colours and symbols stay in `mods/ticket-pane/lib/settings.ts`; this record covers only the orchestrator's settings.

**Scope:** `kanban/tdd-ticket/settings.json`, `kanban/tdd-ticket/lib/settings.py`

**Date:** 2026-12-06
