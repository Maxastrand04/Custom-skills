# ADR-0018: The orchestrator's allow list lives in permissions.py

**Decision:** Every tool rule the `tdd-ticket` orchestrator needs MUST live in `ALLOWED_TOOLS` or `DISALLOWED_TOOLS` in `kanban/tdd-ticket/lib/permissions.py`. No repo's `.claude/settings.json` gets a rule added for the orchestrator's sake, a test command for another kind of project included.

**Reason:** Two alternatives lost. Allowing a project's test command in that project's own settings, as the module's docstring used to advise, spreads the list across repos, so nobody can read in one file what a station may run. Making the list complete by starting stations with `--setting-sources` limited would also drop the user's own deny rules and hooks from every station, which costs more than the extra strictness gains.

**Consequence:** A station that halts on a denied tool is fixed by editing `permissions.py`, never a repo's settings. Stations still read the user's and the repo's local settings, so those add rules on top of this list, and the list is where the orchestrator's rules are kept, not a complete record of what a station may do.

**Scope:** `kanban/tdd-ticket/`

**Date:** 2026-12-05
