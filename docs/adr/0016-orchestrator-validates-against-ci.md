# ADR-0016: The orchestrator validates against the ticket PR's CI

**Decision:** The `tdd-ticket` orchestrator MUST decide whether a station left the branch passing from the CI checks on the ticket PR's head commit, and MUST NOT run a test command locally. A head commit with no checks MUST end the run as a hard stop, never count as a pass.

**Reason:** Two alternatives lost. Passing a local test command in from the wrapper needs every project's runner found by a model before each run, and finds only what that one command covers. Reading the workflow file and running its steps locally can't tell which `run:` line is the tests, and breaks on any step that needs a setup action, a service or a secret. The checks GitHub already runs are the project's own definition of passing, and they include lint and builds as well as tests.

**Consequence:** Every station has to push before it finishes, and each one adds a CI run's wait to the ticket. A repo with no workflow on pull requests, or one whose path filter skips a station's commit, stops the orchestrator for the user rather than passing silently. A station retried on a stronger model can't fix missing checks, so that case never retries.

**Scope:** `kanban/tdd-ticket/`

**Date:** 2026-12-04
