# ADR-0036: agy stations read the Claude skills folder

**Decision:** The Antigravity harness MUST point a station at its skill in `~/.claude/skills/<station>/`, and MUST NOT rely on `agy` to find the skill from its slash command.

**Reason:** The alternative was sending the same slash command Claude Code gets. It lost because `agy` 1.5.32 resolved `/implement-ticket` to the copy in `~/.agents/skills`, built for Codex and different from the source, and found no skill at all for `/execute-ticket`. The plugin copies under `~/.gemini/config/plugins/` change only when a Release is installed. `~/.claude/skills` links to the source, and the commit tool already runs from there.

**Consequence:** Running a station in `agy` needs the skills installed for Claude Code too. Moving to the Antigravity plugin's own copies after a Release means amending this record.

**Scope:** `kanban/tdd-ticket/lib/agy.py`

**Date:** 2026-12-17
