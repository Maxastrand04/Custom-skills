# ADR-0033: The station judges a commit's kind for the commit tool

**Decision:** The commit tool MUST take from the station whether the staged change is tests only or docs only, and MUST NOT decide either from the staged files.

**Reason:** The alternative was a path rule in the tool, such as anything under `docs/` or named `test_*`. It lost because what counts as docs differs between projects. Docs can be files under `docs/`, `.md` files or docstrings, and no path rule sees a docstring. The tool exists to enforce the subject's format, not to second-guess the station, and the model staging the change can tell what it staged.

**Consequence:** A wrong judgement types a code change `test` or `docs`, which leaves a review note current, so a station that mislabels code hides it from review. Adding a staged-file check to the tool duplicates a judgement the station already made.

**Scope:** `kanban/helper-skill/commit.py`, `commit`

**Date:** 2026-12-10
