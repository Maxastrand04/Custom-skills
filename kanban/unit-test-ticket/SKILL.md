---
name: unit-test-ticket
description: Refactor leg, second session. Folds the acceptance set into the unit suite and tidies the changed modules' tests against test-standards.md. Runs after refactor-ticket.
disable-model-invocation: true
---

# unit-test-ticket

The second of the two sessions that make up the refactor leg of **red-green-refactor**. `refactor-ticket` settled the code: the acceptance tests are true to the ticket, every test passes except the stale ones it left red, and the refactor is committed. The **acceptance set** is every acceptance file `architect-ticket` added for this ticket, one per test runner. You settle the stale tests, fold each acceptance file into its own runner's unit suite, then tidy the tests around it.

**Fold** means every acceptance test ends as an ordinary unit test or is gone. A folded test sits in the test file of the module it exercises, in that file's naming and fixture style, and nothing in it points back at this ticket: no ticket number, no acceptance wording, no fixture shared only with other acceptance tests. Before you place, name or keep an acceptance test, ask whether someone reading that module's tests could tell it came from this ticket. If they could, it is not folded.

**You never edit code.** Every change you make is to a test file. A test that shows the code is wrong is a finding for the reviewer, not a fix.

**Orchestrated runs.** With the line `Option: orchestrated`, follow **Decisions comment** in `../helper-skill/ticket-pr.md`, and read the decisions comment before step 2. You may override only the earlier stations' test decisions, since you never edit code. No station runs after you, so write every decision as a checkbox. Write your fold before step 4's comment. Without the line, run exactly as written.

`test-standards.md`, `../helper-skill/ticket-pr.md`, `../helper-skill/test-runs.md` and `../helper-skill/ci.py` resolve from this skill's directory. Never read a same-named file from the repo.

Word every halt, question, and report per the `gloss-me` skill.

## 1. Pin the work and check the handoff

The branch carries its **GitHub issue number** in the name. Take the current branch, or the one the user names, extract the number, and fetch the ticket with `gh issue view <number> --comments`, read as the current Spec in `../helper-skill/ticket-pr.md`. If the name carries no number, ask the user which issue this is. Then open or reuse the branch's **ticket PR** per the same file.

The diff is `git diff main...HEAD`, three-dot, on that branch. Substitute the base the user names if it isn't `main`. Find each runner's command for its whole suite, one per file in the acceptance set, and how it runs a single test file or test.

Tests run per `../helper-skill/test-runs.md`. CI on the pushed head is the only full-suite run, and the steps below name every run you make.

**The stale list** is every test in the `## refactor-ticket note` comment on the ticket PR whose Reconciled row reads `stale` and `left red`. `refactor-ticket` judged each one contradicted by an acceptance test and left it for you.

**Read CI.** Follow **Read CI at entry** in `test-runs.md`. On exit 1, run `python3 ../helper-skill/ci.py failed HEAD` for the failing tests. On exit 3, CI ran nothing, so run the whole suite once, now, in its place. That is this station's one full-suite run.

Halt unless all three hold, naming the one that failed:

- **Refactored.** `git log main..HEAD` has a commit with the leg words `refactor`, a subject `<type>: #<N> refactor` of any type. With no such commit, the ticket PR has a comment whose first line is `## refactor-ticket note`, since a refactor that changed nothing commits nothing. With neither, say to run `/refactor-ticket` first.
- **Not yet folded.** The diff adds at least one acceptance file. If it adds none, the fold already ran, so say so and stop.
- **Only stale tests red.** Every failing test is on the stale list. A failing test that isn't, or a `check: <name>` line from `ci.py failed`, is a code break: the code is wrong, and you never edit code. Halt, name each such test or check, and say `/refactor-ticket` left it red. On an orchestrated run, the halt block's Point is exactly `code break` and its Evidence is every such test, as the runner names it, and every `check: <name>` line, comma-separated on one line. Any other reason to halt here never uses that Point.

The **module scope** is every non-test source file the diff changes, plus each one's module test file.

The rules are the **Test rules** in `test-standards.md`. A Project Convention Record (PCR) in `docs/pcr/` that covers tests, such as the runner or the layout, wins over any rule it contradicts.

## 2. Tidy and fold

1. **Settle the stale list.** **The newest requirement is the truth.** Rewrite each stale test to agree with the acceptance test that contradicts it, or delete it where that acceptance test now covers the same thing. No approval needed; the ticket already decided this when the user filed it.
2. **Filter the acceptance set.** Drop every tautological test. Rewrite a structure-sensitive test through the public interface when it is the only test of a behaviour, and drop it otherwise.
3. **Fold what survives.** Move each test into the test file for the module its entry point lives in, in the test tree of its acceptance file's runner, creating the module test file if none exists. Where an existing test already asserts the same thing, keep the acceptance version and drop the other. Delete every acceptance file.
4. **Tidy the module scope.** Apply every rule, and put each report-only hit in Found.
5. **Break check** every test this step wrote or rewrote.

**A new test that fails on the untouched code has found a bug.** Delete it from the branch, since a red suite can't merge. Record it in Found and in the PR comment at step 4, so the reviewer can decide whether it becomes a new ticket. Behaviour that `too few tests` reports as undefined goes to the same two places.

**Completion criterion:** every stale test is rewritten or deleted, with a Tests row saying which. The acceptance set is folded. Every acceptance file is gone, and every test they held is either in a module test file exactly once or a Tests row saying dropped or rewritten. Every fixable rule is applied across the module scope, every test written or rewritten was observed red in its break check, and every bug-exposing test is in Found.

## 3. Run and commit

Run the tests that cover the module scope, once, per **Run the covering tests once** in `test-runs.md`. They include every test file step 2 changed. The code hasn't moved, so red means a test edit is wrong. Fix the test, then run only the tests that failed. On green, stage the test files and commit with the commit tool, resolved from this skill's directory, never with `git commit` or `git push`:

```
python3 ../helper-skill/commit.py unit-test-ticket "tidy and fold" "Issue: #<N>"
```

The tool writes the subject, `test: #<N> tidy and fold`, and pushes, so step 4's comment points at commits the ticket PR shows. CI's run on that push is the full-suite check. A non-zero exit is a halt.

## 4. Comment on the ticket PR

`gh pr comment <PR> --body-file <file>`, the file written outside the repo, in this shape:

```md
Tests at <short hash>, <moved> moved, <rewritten> rewritten, <dropped> dropped

<details><summary>Per-test lines</summary>

- `<test name>` moved to `<new file>`
- `<test name>` rewritten in `<new file>`
- `<test name>` dropped, <kind>

</details>
```

The short hash is the `test: #<N> tidy and fold` commit. Every acceptance test gets one line in the fold, and the three counts add up to the number of lines. Rewritten counts the tests step 2 rewrote through the public interface. Moved counts the ones that moved as written. `pr-ticket` reads each test's new file from these lines.

A fold is a `<details>` block GitHub shows closed, with only its `<summary>` label visible. Keep the blank line after the `<summary>` line and before `</details>`, or GitHub won't render the list inside.

If Found holds a bug-exposing test or undefined behaviour, add a `For the reviewer` heading after the fold, outside it, with one line per item: the behaviour, what the test asserted, and what the code did. With no such item, the comment ends after the fold.

Never close the issue. Merging the branch closes it.

## 5. Report

Two tables.

- **Findings only.** No hit, no row. Never narrate what you checked, never wrap a table in prose.
- **Empty collapses.** A table with no rows becomes one line, `**Found, not fixed** none`. Nothing follows it.
- **Cap every cell.** Middle column 6 words, last column 8. No sentences, no trailing periods. Truncate a deep path from the left, `.../tests/test_order.py:30`.

**Tests**

| Test | Rule | Action |
|---|---|---|
| `test_order.py:30` | too many assertions | split into 5 |
| `test_total_nonneg` | tautological | dropped |
| `test_discount_rate` | folded | moved to `tests/test_pricing.py` |
| `test_discount_flat` | stale, contra `test_discount_rate` | rewritten to rate |

**Found, not fixed**

| File | Issue | Why |
|---|---|---|
| `src/cart.ts:12` | design worsened for testability | report only |
| `src/tax.ts:31` | negative total accepted | bug, test deleted, on PR |

Close with four lines. Nothing follows them except `gloss-me`'s footer. A new term in a table gets its gloss in a `gloss-me` block before that table.

```
Commits  tests e3f4a5b, pushed
Tests    covering tests green, 1 stale rewritten, acceptance folded into tests/test_order.py, 2 dropped
PR       commented #57, 1 item for the reviewer
Next     /pr-ticket pushes and marks the ticket PR ready
```
