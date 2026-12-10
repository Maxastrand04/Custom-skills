# ADR-0032: Stations never measure coverage

**Decision:** A station MUST NOT run a coverage tool or look for changed lines no test executed. A project that wants coverage on changed lines MUST enforce it as a check in its own CI.

**Reason:** Two alternatives lost. A script that intersects a coverage report with the diff lost because it reads only the formats it was written for, LCOV and Cobertura XML, so some languages, Go's native profile among them, would get no coverage step. A prose step where the model reads the report and the diff itself lost because it works in every language only by doing line arithmetic by eye, which slips. A project's own CI check knows its tool and its format, and stations already read its result through the shared CI script like any other check.

**Consequence:** The test-fold station writes no test just because a changed line went unexecuted. A coverage gap shows up only as a failing CI check, which a station treats like any other failure. Adding a coverage step to a station means amending this record first.

**Scope:** `kanban/refactor-ticket/`, `kanban/unit-test-ticket/`

**Date:** 2026-12-10
