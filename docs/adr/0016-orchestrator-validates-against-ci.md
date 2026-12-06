# ADR-0016: The orchestrator validates against the ticket PR's CI

**Decision:** The `tdd-ticket` orchestrator MUST decide whether unit-test-ticket, execute-ticket or review-diff left the branch passing from the CI checks on the ticket PR's head commit. It MUST decide it for implement-ticket and refactor-ticket by running the acceptance command `tdd-ticket` passed it, in the project root, and MUST NOT run any other test command locally. A head commit with no checks MUST end the run as a hard stop, never count as a pass, for every station judged by CI.

**Reason:** Three alternatives lost. Full CI for every station failed implement-ticket and refactor-ticket on suite tests their own change left stale, which only unit-test-ticket may update. A second CI job running only the acceptance file needs every project's workflow taught where that file lives. Reading the workflow file and running its steps locally can't tell which `run:` line is the tests, and breaks on any step that needs a setup action, a service or a secret. A command picked by a model can be wrong, so `tdd-ticket` proves it red on the architect commit before handing it over, and the full suite still runs at unit-test-ticket.

**Consequence:** Every station has to push before it finishes. implement-ticket and refactor-ticket no longer wait for CI, so a lint or build failure surfaces first at unit-test-ticket. The acceptance command runs on whatever the project root has installed, so a clean tree with `HEAD` at `origin/<branch>` is checked first. A repo with no workflow on pull requests, or one whose path filter skips a commit, stops the orchestrator at the first CI-judged station rather than passing silently. A station retried on a stronger model can't fix missing checks, so that case never retries.

**Scope:** `kanban/tdd-ticket/`

**Date:** 2026-12-06
