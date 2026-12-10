# ADR-0031: pr-ticket never pushes

**Decision:** `pr-ticket` MUST NOT run `git push`, and MUST halt when the ticket branch has commits `origin` lacks.

**Reason:** Two alternatives lost. Keeping plain `git push` allowed in headless sessions would leave a way to push around the commit tool, which the deny rule exists to close. A push-only mode on the commit tool would not reach `pr-ticket`, since it ships in the base plugin without the helper skill. Every station commit already pushes through the tool, so a push in `pr-ticket` has nothing left to send, and a branch with unpushed commits means some step skipped the tool.

**Consequence:** A branch reaches `pr-ticket` fully pushed or the station stops. Adding a push back into `pr-ticket` hits the headless deny rule and shows up as a denied call. The empty start commit `ticket-pr.md` makes when a station opens a branch keeps its plain `git commit` and `git push`, since no headless station opens a branch.

**Scope:** `kanban/pr-ticket/SKILL.md`

**Date:** 2026-12-10
