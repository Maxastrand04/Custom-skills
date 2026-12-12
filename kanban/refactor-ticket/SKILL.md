---
name: refactor-ticket
description: Refactor leg, first session. Gates the green ticket branch true-to-spec, reconciles the suite, and refactors the code under it. unit-test-ticket runs after it.
disable-model-invocation: true
---

# refactor-ticket

The first of the two sessions that make up the refactor leg of **red-green-refactor**. The branch is **green** against its **acceptance set**, every acceptance file `architect-ticket` added for this ticket, one per test runner, and you refactor under that green. You own the code. `unit-test-ticket`, the second session, folds the acceptance set into the unit suite and tidies the tests.

**Refactor** means the behaviour is already right and only the shape changes. Before any edit, ask whether a caller would see a difference. If one would, it is not a refactor. A caller sees more than the signature. With enough callers, someone depends on every observable behaviour, such as the order of a returned list, an error message's text, a default value, or timing, so changing any of those is a behaviour change even when no signature moves. Steps 1 to 4 make the branch safe to refactor, step 5 is the refactor, and the rest records it. Wherever a step names no stop for the user, decide and act.

**Orchestrated runs.** With the line `Option: orchestrated`, follow **Decisions comment** in `../helper-skill/ticket-pr.md`, and read the decisions comment before step 2. These stops change:

- **Step 2, spec findings.** Fix the tests to the ticket yourself and note it. A Spec line that is itself wrong is a hard stop. When a fixed test goes red, build the missing behaviour behind the settled interface until the acceptance set is green, then commit the tests and code together as `fix: #<N> spec gap`.
- **Step 3, a regression fix that needs behaviour the ticket doesn't cover.** Choose the behaviour, fix it and note it. One that needs a signature change is a hard stop.
- **Step 4, the module halt.** Apply your own recommendation to every item and note each. Making private a function that is public on the base branch, and deleting a test that is on the base branch, are hard stops, so halt with those items alone. A real bug found here goes in Found, not fixed, and in a note.
- **Step 5.** Writing or amending an ADR is a hard stop. A found ADR is not.

`unit-test-ticket` edits only tests, so write every code decision as a checkbox and every test decision as a plain bullet. Write your fold before step 8's review note. Without the line, run exactly as written.

`code-standards.md`, `../unit-test-ticket/test-standards.md`, `../architect-ticket/docstring-format.md`, `../helper-skill/RECORD-FORMAT.md`, `../helper-skill/ticket-pr.md`, `../helper-skill/test-runs.md` and `../helper-skill/ci.py` resolve from this skill's directory. Never read a same-named file from the repo.

Word every question and report per the `gloss-me` skill.

**Commits.** Make every commit with the commit tool, resolved from this skill's directory, never with `git commit` or `git push`. Stage the files, then run `python3 ../helper-skill/commit.py refactor-ticket "<leg>" "<body>"`, where `<leg>` is `refactor`, `regression`, `spec gap`, `module halt` or `code break`. The tool writes the subject and pushes. The subjects named below show each leg's default type. Add `--kind test` or `--kind docs` when the staged change is only tests or only docs. A non-zero exit is a halt.

## 1. Pin the work and the diff

The branch carries its GitHub issue number in the name, following the branch-naming convention every ticket publishes. Take the current branch, or the one the user names, extract the number, and fetch the ticket with `gh issue view <number> --comments`.

**The spec is two things.** The ticket's current **Spec**, per `../helper-skill/ticket-pr.md`, is the intended bar. The **acceptance set** is the exact bar. Each test's name and docstring is one criterion. Step 2 asks whether the second is true to the first.

- If the branch name carries no issue number, the convention was skipped. Ask the user which issue this closes.
- Open or reuse the branch's **ticket PR** per `../helper-skill/ticket-pr.md`.

The diff is `git diff main...HEAD`, three-dot, against the merge-base, on that branch. Substitute the base the user names if it isn't `main`. Confirm the branch resolves, the diff is non-empty, and the diff adds at least one acceptance file. Every acceptance file it adds is the acceptance set. If one fails, stop and name it. Find each runner's command for its whole suite, and how it runs a single test file or test.

Tests run per `../helper-skill/test-runs.md`. CI on the pushed head is the only full-suite run, and the steps below name every run you make.

The **module scope** is every non-test source file the diff changes, plus each one's module test file. Step 4 works inside it, and so does `unit-test-ticket`.

**Completion criterion:** ticket fetched, all three checks pass, suite command found, module scope listed.

## 2. True-to-spec

**Make no edits in this step.** Work through the ticket's Spec one line at a time. Each **Interface** line must match a piece of the settled public interface; a missing or extra piece is a finding. For each **Behaviour** line:

- **Is a test true to it?** Find the acceptance test covering it. A test that asserts something weaker, stubs out the behaviour it should exercise, or is a **tautological test** per `../unit-test-ticket/test-standards.md` is not true to spec, green or not. A tautological test is a finding here only when it is the behaviour's sole cover. The rest are `unit-test-ticket`'s to delete.
- **Is it covered at all?** A behaviour the ticket asked for with no test behind it is the worst finding here, because a green suite says otherwise.
- **Does the diff meet it?** Where no test can reach the behaviour, read the code against the ticket directly.
- **Did anything arrive the ticket never asked for?** Check it against Out of scope. Scope creep is a spec finding too.

**Don't run the acceptance set here.** The branch is already green against it, and you are reading for true-to-spec, not for a pass.

**Completion criterion:** every Spec line in the ticket accounted for, each one either true-to-spec or a named finding.

Zero findings means the spec is settled, so go to step 3. Any finding goes to the user before you refactor.

### Spec findings

Print the findings as the **True-to-spec** table from step 8 and nothing else, then ask the user whether to fix the acceptance **tests** so they're true to the ticket. Only the tests. The ticket body is never edited here, and neither is a signature already settled on the branch. When the user says the Spec line itself is wrong, propose an amendment per `../helper-skill/ticket-pr.md` instead, and fix the tests to the amended line once it is approved.

With their go-ahead, fix the tests and run the acceptance set:

- **Still green.** The implementation was right and the test was merely thin. Continue to step 3.
- **Now red.** The weak test was hiding a real gap, and a red branch is not yours to refactor. Taking it green is `implement-ticket`'s job. Hand the failing tests back and wait.

## 3. Reconcile the suite

`implement-ticket` ran only the acceptance set, so CI's run on its head is the first time the ticket met every test written before it. Read that run, and run no tests to learn it:

1. Follow **Read CI at entry** in `../helper-skill/test-runs.md`. `ci.py checks HEAD` waits with no time limit while checks run.
2. On exit 1, run `python3 ../helper-skill/ci.py failed HEAD` for the failing tests. A `check: <name>` line is a failing check whose log names no test, such as lint. It is a regression in its own right, so fix it with the rest.
3. On exit 3, CI ran nothing. Run the whole suite once, now, in its place. That is this station's one full-suite run.

Every failing test outside the acceptance set is one of two things, and the acceptance set tells them apart:

- **Stale.** An acceptance test asserts the contrary. **The newest requirement is the truth**, but rewriting the old test is `unit-test-ticket`'s job, so leave it red and edit nothing. Its Reconciled row is how `unit-test-ticket` finds it.
- **A regression.** No acceptance test contradicts it, so the ticket never asked for this behaviour to change and the implementer broke it. Fix it inline when the fix stays behind the settled interface, no signature touched, then run only the tests that failed. A regression fix is not a refactor, so commit it on its own as `fix: #<N> regression`. Stop and ask when the fix would need a signature change or a behaviour the ticket doesn't cover. That is a contract problem, and taking it back through `/architect-ticket` is the user's call.

A failing test inside the acceptance set means the branch isn't green. Stop and hand it back to `implement-ticket`.

**Completion criterion:** every failing test has a Reconciled row naming it stale or a regression, every regression's tests pass when run again, and every stale test is untouched.

## 4. The module halt

Every question about what counts as public goes to the user here, all at once, before code or tests move. The definitions are `code-standards.md`'s **Leaky public interface** entry and the **Test rules** in `../unit-test-ticket/test-standards.md`.

List, across the module scope:

- every function Leaky public interface escalates,
- every test that calls a private function or reads a private field, counting helpers step 5 is about to make private,
- every other structure-sensitive test.

Give each a recommendation. A function gets public or private with the reason. A test gets **delete** by default, because a helper has no contract of its own. Recommend **rewrite** through the public interface only when deleting would leave a behaviour a caller can see untested, and **keep** only when the user rules its function public.

Nothing listed means no question, so go to step 5. Otherwise print the list as one table, `Item | Kind | Recommendation`, capped like the step 8 tables, ask, and wait.

With the answers, apply every test change, break check each rewrite per `test-standards.md`, and run only the tests you rewrote. No code has moved since step 3, so red means a rewrite is wrong or found a real bug. Fix a wrong rewrite; take a real bug to the user. On green, commit as `test: #<N> module halt`.

**Completion criterion:** every listed item has the user's answer applied, every rewrite observed red in its break check and green after, one commit. Or nothing was listed.

## 5. Refactor

Three tiers, read per `../helper-skill/RECORD-FORMAT.md`:

1. **PCRs in `docs/pcr/`** hold the project conventions. A breach is a **hard violation**. Fix the code, cite `PCR-NNNN` in the report, and never touch the file. A PCR you disagree with is not a finding. It binds until the user approves an amendment through `amend-pcr`, so comply, say so in one line, and load `amend-pcr` only if the user wants to take it on now.
2. **ADRs in `docs/adr/`** hold the design decisions. A breach is a hard violation too. Fix it and cite `ADR-NNNN`. Nothing pre-selects them, so take the whole set and judge yourself which the changed files fall under. Read each one's **Decision** for what's required and its **Consequence** for what a breach looks like in a diff.
   - **Amend an ADR only when it contradicts a signature already settled on this branch.** The architect settled that signature with the user, so the record is what moves. Amend it per the format file. Any other disagreement with an ADR is fixed in the code and reported, not amended.
   - **Write a new ADR when the diff introduces a shape neighbouring code will copy** and no record names it: a new layer, a new kind of module, a dependency direction the first of its kind establishes. Run it through **What earns an ADR** in the format file. Most refactors write none.
   - **Write a found ADR for every fence comment** the comment smell in `code-standards.md` moves out of the code, per the format file. Delete the comment in the same commit.
   - If the diff itself adds a file under `docs/adr/` or `docs/pcr/`, it is the architect's and you leave it alone.
   - If neither directory exists, this step runs on the baseline alone, and the Records table collapses to `**Records** no docs/pcr/ or docs/adr/`.
3. **The baseline in `code-standards.md`** applies everywhere no record covers. It carries its own gates for deciding which entries a given codebase has, and applying them is yours.

Then bring every public docstring the diff touched up to `../architect-ticket/docstring-format.md`. A docstring is not behaviour, so this is a refactor. Leave the docstrings the diff didn't touch alone.

Two standing rules, over all three tiers:

- **Tests are frozen.** Step 4 already settled the tests this step's visibility changes would break, and `unit-test-ticket` handles every other test change. Never edit a test from here on.
- **A refactor never changes behaviour.** If a caller would see the difference, it is not a refactor. Leave the code alone and report it as a finding for the user.

**Completion criterion:** every changed non-test file has been read against the whole `docs/pcr/` and `docs/adr/` sets and every applicable entry in `code-standards.md`, every public docstring the diff touched follows the docstring format, and each finding is either fixed or recorded as a deliberate non-fix with a reason.

## 6. Update the docs

1. **`CONTEXT.md`** at the project root, if it exists. Skip if not, and never create one. Revise the Language and Relationships entries where the branch introduced or shifted a domain term.
2. **`README.md`** only if the branch alters something a new contributor needs to run or use the project: a new entry point, a new install or run command, changed configuration. Skip internal-only changes and invent nothing.

Judge both against the whole branch diff, not just your refactor edits.

**Completion criterion:** both files checked, each either edited or recorded unchanged in the report.

## 7. Re-run and commit

Run the tests that cover the files you touched, once, per **Run the covering tests once** in `../helper-skill/test-runs.md`. Leave out the stale tests from step 3, which stay red. On a docs-only refactor, run none. If step 3 ran the whole suite on exit 3, it already spent this station's full run, so this is still the covering run.

- **All green.** Commit the refactor, the docs, and any record together as one commit on the branch, so the refactor stays separately readable from the rest of the branch. Subject: `refactor: #<N> refactor`. An amended ADR adds one line under the body, `Amends ADR-0003: <why, one line>`, since the file carries no history. A found ADR adds `Comment in <file> moved to ADR-NNNN`. When the refactor changed nothing, make no commit. Step 8's note is then the handoff.
- **Back to red.** The break is yours, and code that turned a test red was not a refactor. Fix or revert it, then run only the tests that failed.

**Completion criterion:** covering tests green apart from the stale ones, one `refactor` commit on the branch, pushed, or no change to commit.

## 8. Report

Eight tables, in this order, same shape throughout.

- **Findings only.** No hit, no row. Never narrate what you checked, never wrap a table in prose.
- **Empty collapses.** A table with no rows becomes one line, `**Code smells** none`. Nothing follows it.
- **Cap every cell.** Middle column 6 words, last column 8. No sentences, no trailing periods. Truncate a deep path from the left, `.../handlers/order.ts:17`.

**True-to-spec**

| Behaviour | Test | Problem |
|---|---|---|
| discount shown per line | `test_discount_rate` | asserts total, not rate |
| refunds partial orders | none | uncovered |

**Reconciled**

Every test step 3 found failing. A stale row's Change is always `left red`, so `unit-test-ticket` reads its stale list from these rows.

| Test | Verdict | Change |
|---|---|---|
| `test_discount_flat` | stale, contra `test_discount_rate` | left red |
| `test_tax_rounding` | regression | fixed `src/tax.py:40` |

**Records**

| File | Record | Fix |
|---|---|---|
| `src/order.ts:17` | ADR-0004, no DB in handlers | query moved to `OrderRepository` |
| `src/order.ts:3` | PCR-0002, no ORM imports | rewritten to `db.query` |
| `src/repos/` | none | ADR-0009 written, repositories own SQL |
| `src/sync.ts:31` | fence comment | ADR-0010 found, comment deleted |

**Code smells**

| File | Smell | Fix |
|---|---|---|
| `src/pricing.ts:42` | duplicated code (6.4) | extracted `applyDiscount`, 2 call sites |

**Architecture**

| File | Issue | Fix |
|---|---|---|
| `src/ui/cart.ts:8` | presentation past controller (5.3) | data returned from `CartController` |

**Tests**

Every test change from step 4.

| Test | Rule | Action |
|---|---|---|
| `test_cart_items` | structure-sensitive | rewritten to `total()` |
| `test_apply_rate` | private access | deleted, user approved |

**Found, not fixed**

| File | Issue | Why |
|---|---|---|
| `src/tax.ts:60` | feature envy (6.4) | fix changes behaviour |

**Spec fixes**

| Behaviour | Test | Change |
|---|---|---|
| discount shown per line | `test_discount_rate` | added rate assertion, user approved |

Post the eight tables on the ticket PR as one comment with `gh pr comment <PR> --body-file <file>`, written to a temp file outside the repo. The comment's first line is `## refactor-ticket note`, exactly, so `pr-ticket` reads it as the branch's review note. `pr-ticket` turns each Found, not fixed row into an item for the reviewer. Then close in chat with five lines and one line handing off: ``Next, run `/unit-test-ticket` in a fresh session.`` Nothing follows them except `gloss-me`'s footer. A new term in a table gets its gloss in a `gloss-me` block before that table.

The five lines:

```
Changes  7 across 4 files
Records  ADR-0009 written, ADR-0010 found, ADR-0003 amended
Docs     CONTEXT.md updated, README.md unchanged
Commits  fix b0c1d2e, halt c9d8e7f, refactor a1b2c3d, pushed
Tests    covering tests green, 1 stale left red, 1 regression fixed, 2 changed at module halt
```

**Completion criterion:** one ticket PR comment under the `## refactor-ticket note` heading holding the eight tables, then the five lines and the handoff in chat.

## Code break

A **code-break bounce** sends one test-fold code break back to you. `unit-test-ticket` halted because tests outside its stale list fail, which means the code is wrong, and it never edits code. The orchestrator then starts you with a `## Code break` block naming those tests. This step runs only then, or on a restart whose Resume block names this step. Skip steps 1 to 8 and follow this step alone. A ticket gets one bounce, and your commit here is what marks it spent.

1. **Pin the list.** The **break list** is every test and `check: <name>` line in the `## Code break` block, in its order. On a restart the block is gone, so read the list with `python3 ../helper-skill/ci.py failed HEAD` and leave out the stale tests in your `## refactor-ticket note`. Take the issue number from the branch name, fetch the ticket with `gh issue view <N> --comments`, and read the decisions comment.
2. **Check the handoff.** Follow **Read CI at entry** in `../helper-skill/test-runs.md`, so `origin` has every commit. Then run only the tests on the break list, once. Halt in either of these cases:
   - **Every one passes.** CI disagrees with a local run, and nothing here is yours to fix. Name the tests.
   - **One is stale.** An acceptance test asserts the contrary, so it belongs to `unit-test-ticket`. Name it and the acceptance test.
3. **Fix inside the PR.** The **PR's files** are every file `git diff <base>...HEAD` changes, three-dot, with `<base>` the ticket PR's base branch. Change only non-test files among them. Never edit a test, the acceptance files included. Two fixes are hard stops, so halt with the tests they would fix and the reason:
   - **An interface change.** The fix would rename, reorder, add or drop a parameter of a public entry point, or change what it returns or raises.
   - **Code outside the PR.** The fix would change a file outside the PR's files.

   A `check: <name>` line is fixed when that check's command passes, such as the lint command the project's CI runs.
4. **Run only the break list.** After the last change, run the break list's tests and the commands for its `check:` lines, once. On red, fix and run only what failed. The same test failing with the same evidence two passes running is a hard stop.
5. **Commit.** Stage the files you changed and run `python3 ../helper-skill/commit.py refactor-ticket "code break" "<body>"`. The body names every test the fix turned green. Make exactly one commit, since the orchestrator fails a bounce that makes none. Leave your `## refactor-ticket note` as it is, so `pr-ticket` reports the fix as unreviewed.
6. **Note it.** Follow **Decisions comment** in `../helper-skill/ticket-pr.md` for every decision the fix made, as checkboxes, since every one is code.

**Completion criterion:** every test on the break list green, one `fix: #<N> code break` commit, pushed, or a halt naming the tests and the reason. End with the result block, its Step `Code break`.
