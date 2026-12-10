# Test runs

Shared contract. When a station on a ticket branch runs tests, which ones, and when it runs none, with CI's full-suite run on the pushed head as the only full-suite run. Any skill that works on a ticket branch may read it. `ci.py`, beside this file, reads CI. A station's own `SKILL.md` names any step where it departs from this.

## Read CI at entry

Before its first change, the station checks that `origin` has every commit on the branch (`git fetch origin`, then `git rev-list --count origin/<branch>..HEAD` must be `0`; otherwise halt and name the unpushed commits without pushing). Then it runs `python3 <this file's dir>/ci.py checks HEAD` and waits, with no time limit, for it to return. It runs no tests to learn where the branch stands.

- **Exit 0.** The branch starts green. Carry on.
- **Exit 1.** The branch starts with the printed failures. `ci.py failed HEAD` lists every test the logs report failing, and `ci.py tests HEAD <name>...` says whether a named test is among them. `failed` ends with a `check: <name>` line for each failing check whose log names no test, such as lint. That check failed for a reason other than a test. Carry on knowing which failures came before the station's own changes.
- **Exit 3.** CI ran nothing on this commit. See No CI checks. A run can take a moment to appear after a push, so when the repo has CI workflows that run on this branch, wait a minute and read once more first.
- **Exit 2 or 4.** CI couldn't be read. Report the script's stderr. Never treat it as green.

## Run the covering tests once

After its last change, the station runs only the tests that cover the files it touched, once. Not after each edit, and never the whole suite. After a fix, only the tests that failed run again. CI's run on the pushed head is the full-suite run.

A test covers a file when it imports, calls or reads it.

## No CI checks

On exit 3, the station may run the whole suite once, after its last change, unless the change is docs-only. That run replaces the covering run, so the same tests don't run twice.

## Docs-only

The model judges a change docs-only when it touches only markdown, docstrings and comments, in any language, unless the repo's agent instructions say some of those are code. A docs-only change runs no tests.

Judge from the diff itself, not from file names or commit types. One changed line of code makes the whole change not docs-only. So does a comment or docstring a program reads, such as a lint directive or a doctest.

## The code-markdown override

Before the docs-only call, read the repo's agent instructions, `AGENTS.md` or `CLAUDE.md` at its root, for this one line:

```text
Markdown that counts as code: <glob>, <glob>
```

A changed markdown file matching any of the globs is code, so the change isn't docs-only. Globs are paths from the repo root, and `**` crosses folders. Without the line, all markdown counts as docs.
