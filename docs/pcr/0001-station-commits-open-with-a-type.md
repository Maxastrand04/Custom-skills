# PCR-0001: Station commits open with a type

**Decision:** Every commit a station makes on a ticket branch MUST have the subject `<type>: #<N> <leg words>`, where the type is a Conventional Commits type (`chore`, `test`, `feat`, `fix`, `refactor`, `docs`) that matches what the commit changes, and the leg words are fixed per station.

**Reason:** The alternative was keeping each station's own subject, such as `Tests #<N>: tidy and fold`, and listing those subjects in `pr-ticket`'s skip rule. It lost because `pr-ticket` decides whether a review still covers a branch from the commit type, and a list of station-specific subjects goes stale the moment a station is added or renamed. One shape lets `pr-ticket` read every commit the same way, whether a station or a person wrote it.

**Consequence:** A new station, or a new commit in an existing one, has to pick a type that matches its change. `test:`, `docs:` and `chore:` commits after a review leave it current, so a station that labels a code change with one of them hides that change from review. The leg words after the issue number are what `tdd-ticket`'s rerun guard reads, so renaming them means updating the guard. Branches started before this record keep their old subjects and get no special handling.

**Date:** 2026-12-04
