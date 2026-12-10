# Test runs

Shared contract. When a station on a ticket branch runs tests, which ones, and when it runs none, with CI's full-suite run on the pushed head as the only full-suite run. Any skill that works on a ticket branch may read it. `ci.py`, beside this file, reads CI. A station's own `SKILL.md` names any step where it departs from this.

## Read CI at entry

<!-- Push unpushed commits, then `ci.py checks HEAD`, waiting with no time limit. What the station does on exit 0, 1 and 3. -->

## Run the covering tests once

<!-- Only the tests that cover the files the station touched, once, after its last change. Only the failing ones run again after a fix. -->

## No CI checks

<!-- On exit 3, the station may run the whole suite once, after its last change, unless the change is docs-only. -->

## Docs-only

<!-- The model judges a change docs-only when it touches only markdown, docstrings and comments, in any language, unless the repo's agent instructions say some of those are code. A docs-only change runs no tests. -->

## The code-markdown override

<!-- The one line in a repo's agent instructions, `Markdown that counts as code: <glob>, <glob>`, read before the docs-only call. -->
