# ADR-0018: Each harness keeps its own allow list

**Decision:** Every **Harness** the `tdd-ticket` orchestrator can run a station in MUST have its own hand-written allow list, deny list, and list of folders a station reads outside the project, all kept with that harness's code in `kanban/tdd-ticket/`, and no repo's own settings file gets a rule added for the orchestrator's sake, a test command for another kind of project included.

**Reason:** Three alternatives lost. One shared list that each harness translates into its own rule syntax was rejected because Claude Code and Antigravity spell rules differently and allow different things, so a translator is fragile code that hides what each harness may actually run. Allowing a project's test command in that project's own settings spreads the list across repos, so nobody can read in one place what a station may run. Starting Claude stations with `--setting-sources` limited would drop the user's own deny rules and hooks from every station, which costs more than the extra strictness gains.

**Consequence:** A station that halts on a denied tool is fixed by editing that harness's list, never a repo's settings and never another harness's list. The lists are kept in step by hand, so a station can be allowed a command in one harness and denied it in another, and adding a harness means writing its list from scratch. A Claude read outside the project gets a folder in its added folders, since no path-scoped `Read` rule matched `~/.claude/skills/` in a headless session and a bare `Read` would allow every file. Stations still read the user's and the repo's local settings, so those add rules on top of each list, and a list is where the orchestrator's rules are kept, not a complete record of what a station may do.

**Scope:** `kanban/tdd-ticket/`

**Date:** 2026-12-06
