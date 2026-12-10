# ADR-0031: Stations read CI through one shared script

**Decision:** A station MUST read CI check results, and per-test results from job logs, through the shared CI script in `kanban/pr-ticket/`, and that script MUST NOT hold logic only one station uses.

**Reason:** Two alternatives lost. Prose telling the model which `gh` calls to run and how to read the log lost because matching test names in a long job log, and polling with no time limit, are what a model does unevenly, and prose can't be tested. Putting the PR station's ready-or-draft decision in the script lost because no other station marks a PR ready, so every station that copies the script would carry code it never runs. The docs-only call stays with the model, because a script that parses one language to spot a docstring-only change breaks on every project in another, and CI's full-suite run catches a wrong call anyway.

**Consequence:** The script lives in `pr-ticket/` because `pr-ticket` is a base skill and can't read `helper-skill/`, and the sync script copies it to `helper-skill/` for the kanban stations. A change to it reaches every station at once. A station's own decisions, such as the PR station's ready or draft, stay in that station's `SKILL.md`.

**Scope:** `kanban/pr-ticket/`, `kanban/helper-skill/`

**Date:** 2026-12-09
