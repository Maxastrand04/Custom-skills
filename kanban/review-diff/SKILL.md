---
name: review-diff
description: Reviews any branch's committed diff against its ticket, the code smells, and the project's records, fixes what it finds, and leaves a review note on the ticket PR. Runs before pr-ticket on branches refactor-ticket never saw.
disable-model-invocation: true
---

# review-diff

The review for a branch however it was built: by hand, in an ordinary session, or by any station that skipped the TDD cycle. There may be no acceptance file and no test suite. You check the committed diff true-to-spec against the ticket, clean it against the code smells and the project's records, and leave a **review note** that `pr-ticket` reads.

**A smell or record fix never changes behaviour.** Before any such edit, ask whether a caller would see a difference. If one would, it is not a cleanup. A drift fix is the one edit here that changes behaviour, and it changes it only toward the ticket, with the user's approval. Wherever a step names no stop for the user, decide and act.

**Orchestrated runs.** With the line `Option: orchestrated`, follow **Decisions comment** in `../helper-skill/ticket-pr.md`, and read the decisions comment before step 3. An override that changes behaviour lands with the drift fixes, and any other override lands with step 5's fixes. These stops change:

- **Step 2, untracked files.** Leave every one out of the commit and note them, since an unattended commit could sweep in a secret.
- **Step 3, drift verdicts.** Judge each finding yourself. A finding you'd call intentional changes the Spec, which is a hard stop. Every other finding is unintentional, so note it and fix it in step 6.
- **Step 5, records.** Loading `amend-pcr`, amending an ADR and writing a new ADR are hard stops. A found ADR is not.
- **Step 8.** Commit the drift fixes without waiting, and note them.

Red CI at entry still halts in step 2, since a branch that starts red is a check that the station can start at all, not a decision. No station runs after you, so write every decision as a checkbox. Write your fold before step 9's review note. Without the line, run exactly as written.

`review-note.md` resolves from this skill's directory, and so do `../helper-skill/test-runs.md`, `../helper-skill/ci.py`, `../refactor-ticket/code-standards.md`, `../unit-test-ticket/test-standards.md`, `../architect-ticket/docstring-format.md` and `../helper-skill/RECORD-FORMAT.md`. Never read a same-named file from the repo.

Word every question and report per the `gloss-me` skill.

**Commits.** Make every commit with the commit tool, never with `git commit`. Stage the files, then run `python3 ../helper-skill/commit.py review-diff "<leg>" "<body>"`, where `<leg>` is `work before review`, `smells and records` or `spec drift`. The tool writes the subject and pushes. The subjects named below show each leg's default type. Add `--kind test` or `--kind docs` when the staged change is only tests or only docs. A non-zero exit is a halt.

## 1. Pin the work

The user starts you with a ticket number. Without one, take it from the branch name, and if the name carries none, ask. Fetch the ticket with `gh issue view <N> --comments`, read as the current Spec in `../helper-skill/ticket-pr.md`. The base is `main` unless the user names another. Then open or reuse the branch's **ticket PR** per the same file. On a branch built in an ordinary session, this is usually where the ticket PR opens.

Find the runner command. You run only covering tests, per `../helper-skill/test-runs.md`, but the command is how you run them. A repo with no suite is normal here. Record that and carry on, since every fix still happens.

**Completion criterion:** ticket fetched, base known, ticket PR open, suite command found or recorded as none.

## 2. Commit what's loose and read CI

The review reads committed work only, so the tree has to be clean first.

- **Untracked files.** List them and ask the user, file by file, include or leave. Wait for every answer.
- **Dirty tracked files**, plus every untracked file the user included, go in one commit: `<type>: #<N> work before review`, where `<type>` is the ticket title's type, `feat` or `fix`. Leave files the user left alone, and name them in the note so `pr-ticket`'s clean-tree check doesn't surprise anyone.

`HEAD` after this step is the **pre-review commit**. Keep its short hash for the note, since `git diff <pre-review>..HEAD` is everything the review changed.

The diff is `git diff <base>...HEAD`, three-dot, against the merge-base. If it is empty, stop and say so. The **review scope** is every non-test file the diff changes.

Then push any unpushed commits with `git push`, and read CI per **Read CI at entry** in `../helper-skill/test-runs.md`: run `python3 ../helper-skill/ci.py checks HEAD` and wait, with no time limit, for it to return. Run no tests to learn where the branch stands. Keep the result for the note.

- **Exit 0.** The branch starts green. Carry on.
- **Exit 1.** Halt, naming every failing check the script printed. This departs from `test-runs.md`, which carries on. A review judges its fixes by the tests they break, and on a red branch it can't tell its own breakage from what it was handed.
- **Exit 3.** CI ran nothing on this commit. Follow `test-runs.md` for when to read once more, then carry on. Step 7 may run the whole suite instead of the covering tests.
- **Exit 2 or 4.** Halt and report the script's stderr. Never treat it as green.

**Completion criterion:** tree clean apart from files the user chose to leave, pre-review commit recorded and pushed, diff non-empty, CI at entry green or without checks.

## 3. True-to-spec

**Make no edits in this step.** Work through the ticket's Spec one line at a time. A **drift finding** is a Spec line the diff doesn't meet, or something the diff does that the ticket never asked for.

- **Interface lines.** Each must match a piece the diff adds or alters. A missing or extra piece is a finding.
- **Behaviour lines.** Find the tests that cover the line and check they assert it, not something weaker. Where no test reaches it, read the code against the line directly.
- **Scope creep.** Check everything the diff adds against Out of scope and against the Spec as a whole. Work nobody asked for is a finding.

Don't run the suite here. You are reading for true-to-spec, not for a pass.

Zero findings means go to step 5. Otherwise print the findings as one table, `Spec line | Diff | Problem`, with no cell over 8 words, and ask the user, finding by finding, whether each is **intentional** or **unintentional**. Wait for every answer.

**Completion criterion:** every Spec line accounted for, and every finding has the user's verdict.

## 4. Amend for intentional drift

An intentional finding means the diff is right and the Spec line is not, so it is a spec change. For each one, propose an amendment per `../helper-skill/ticket-pr.md`: the Spec line, the change that matches what the diff does, and the reason. Ask the user for the reason when they haven't given one. Post each approved note on the issue and the ticket PR, and keep the PR comment's URL for the review note. A refused amendment turns the finding unintentional, so step 6 fixes it.

No intentional finding means no amendment.

## 5. Smells and records

Edit the code directly. Read every file in the review scope against three tiers, read per `../helper-skill/RECORD-FORMAT.md`:

1. **PCRs in `docs/pcr/`.** A breach is a hard violation. Fix the code and cite `PCR-NNNN`. You never write, amend, or retire a PCR outside `amend-pcr`. When a PCR blocks a fix, leave the code and load `amend-pcr`. If the user approves an amendment, make the fix under the new wording. If not, put the item in Found, not fixed with `PCR stands` as the reason.
2. **ADRs in `docs/adr/`.** A breach is a hard violation too. Fix it and cite `ADR-NNNN`. Nothing pre-selects them, so take the whole set and judge which the changed files fall under. Read each one's **Decision** for what's required and its **Consequence** for what a breach looks like in a diff.
   - **When an ADR blocks a fix**, propose an amendment: show the user the rewritten Decision, Reason and Consequence, with your reason, and wait. On yes, amend it per the format file and make the fix. On no, the item goes in Found, not fixed.
   - **Write a new ADR when the diff introduces a shape neighbouring code will copy** and no record names it, such as a new layer, a new kind of module, or a dependency direction the first of its kind establishes. Run it through the ADR tests in the format file. Most reviews write none.
   - **Write a found ADR for every fence comment** the comment smell in `code-standards.md` moves out of the code, per the format file. Delete the comment in the same commit.
   - If the diff itself adds a file under `docs/adr/` or `docs/pcr/`, it belongs to whoever wrote it, and you leave it alone.
   - If neither directory exists, this step runs on the baseline alone.
3. **The baseline in `../refactor-ticket/code-standards.md`** applies everywhere no record covers. Apply its gates yourself.

Then bring every public docstring the diff touched up to `../architect-ticket/docstring-format.md`. Leave the docstrings the diff didn't touch alone.

**Run no tests between fixes.** Step 7 runs them once, after the last fix. With no suite, make each fix anyway and list it in the note for the user to check.

When every finding is fixed or recorded, commit the fixes and any record together as `refactor: #<N> smells and records`. An amended ADR adds `Amends ADR-NNNN: <why, one line>` to the body. A found ADR adds `Comment in <file> moved to ADR-NNNN`. No fixes means no commit.

**Completion criterion:** every file in the review scope read against the whole `docs/pcr/` and `docs/adr/` sets and every applicable baseline entry, every public docstring the diff touched in the docstring format, each finding fixed or in Found, not fixed, at most one commit.

## 6. Fix unintentional drift

For each unintentional finding, change the code toward the ticket: build what's missing, correct what's wrong, remove what nobody asked for. Run no tests between fixes.

**Leave every drift fix uncommitted.** These are the only behaviour changes the review makes, so the user reads them before they land.

**Completion criterion:** every unintentional finding fixed in the working tree, or none to fix.

## 7. Run the covering tests

The review's changes are `git diff <pre-review>` plus any untracked file it created. Judge them per `../helper-skill/test-runs.md`:

- **No changes, or docs-only.** Run no tests. Go to step 8.
- **CI had no checks at entry.** Run the whole suite once. It replaces the covering run.
- **Otherwise.** Run the tests that cover the files the review touched, once.

With no suite, run nothing and go to step 8.

Trace each failing test to the fix whose files it covers, and judge it against `../unit-test-ticket/test-standards.md`:

- **A smell or record fix, structure-sensitive test.** The test knew how the code was built, so the fix was right. Rewrite the test through the public interface and keep the row for Reconciled tests.
- **A smell or record fix, any other test.** The fix changed behaviour, so it was not a cleanup. Undo it, and put the item in Found, not fixed with the failing test as the reason.
- **A drift fix.** The test asserted the old behaviour. Adapt it to the fixed behaviour and keep the row for Reconciled tests.

Then run only the tests that failed, and repeat until they pass. Commit the repairs to smell and record fixes as `refactor: #<N> smells and records`, adding each file by path. A repair in a file a drift fix also touched stays in the working tree, and step 8 names it to the user. Repairs to drift fixes stay uncommitted with them.

**Completion criterion:** the covering run, or the one whole-suite run, green after its reruns, or no run because the change is docs-only or the repo has no suite.

## 8. Approve the drift fixes

No drift fix in the working tree means go to step 9.

Tell the user the drift fixes are in the working tree, name the files with `git diff --stat`, and ask them to review with `git diff`. Don't paste the diff into chat. Wait.

- **Approved.** Commit as `fix: #<N> spec drift`.
- **Changes asked for.** Make them, run only the tests covering the files those changes touched, and ask again.
- **A fix rejected.** Revert it with its adapted tests, and put the finding in Found, not fixed with `user rejected fix`.

**Completion criterion:** the user approved, and the drift fixes are one commit.

## 9. Leave the note

Write the note per `review-note.md`, and check it against `unslop`. The note carries no gloss blocks, since its reader isn't you.

The commit tool pushed every commit it made. When `origin` still lacks commits made by hand before the review, run `git push`. Then post the note on the ticket PR with `gh pr comment <PR> --body-file <note>`.

Never close the issue. Merging the branch closes it.

## 10. Report

Five lines, then one line handing off. Don't repeat the note's tables in chat. The link is the record.

```
Note     <URL of the note>
Drift    3 found, 1 amended, 2 fixed
Fixes    5 smells, 1 record breach, 1 found not fixed
Records  ADR-0009 written, ADR-0003 amended
Commits  wip b0c1d2e, review a1b2c3d, drift c9d8e7f
```

Then ``Next, run `/pr-ticket`.`` Nothing follows except `gloss-me`'s footer.
