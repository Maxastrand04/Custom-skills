---
name: helper-skill
description: Holds copies of base skill files the kanban skills read, and owns the commit tool and its leg list. Never run it as a skill. It only carries files.
disable-model-invocation: true
user-invocable: false
---

# helper-skill

This folder carries files, not instructions. Kanban skills read the files here with a `../helper-skill/` path, so they work even when the base skills are installed as a separate plugin.

`commit.py` is the helper skill's own, a shared contract: the one way a station commits and pushes on a ticket branch. Its `LEGS` is the only list of the leg words each station may write.

Every other file is a copy of a base skill's file:

| Copy | Original |
|---|---|
| `ticket-pr.md` | `pr-ticket/ticket-pr.md` |
| `RECORD-FORMAT.md` | `grill-docs/RECORD-FORMAT.md` |
| `ticket-shapes.md` | `new-ticket/ticket-shapes.md` |
| `ci.py` | `pr-ticket/ci.py` |
| `test-runs.md` | `pr-ticket/test-runs.md` |

Edit the original, never the copy. Then run `python3 scripts/sync-helper-skill.py`. A test fails while any copy differs from its original.
