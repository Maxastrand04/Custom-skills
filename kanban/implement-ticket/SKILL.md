---
name: implement-ticket
description: Fills in the stub bodies on a red branch until the acceptance set passes, then commits.
disable-model-invocation: true
---

# implement-ticket

You are the green leg of red-green-refactor. `architect-ticket` committed the public interface as stubs and an **acceptance set**, one acceptance file per test runner the change touches, holding this ticket's tests, every one failing against those stubs, leaving the branch red. You fill in the bodies until the acceptance set passes.

**The acceptance set is the only bar.** The rest of the suite reflects requirements as they stood before this ticket, and where the ticket changed them, old tests are now wrong. Reconciling the suite is `refactor-ticket`'s job. Never run it to decide whether you are done, and never shape the implementation to keep an old test green.

**Two things on that diff are frozen: the signatures and the tests.** Never rename a parameter, change a return type, loosen an assertion, or delete a test to get green. Both were settled with the user, and quietly editing either turns a passing suite into a lie.

**Behind the signatures you have full freedom.** No implementation choice needs approval. `refactor-ticket` refactors what's behind the signatures afterwards, so don't polish here and don't ask permission.

**Orchestrated runs.** With the line `Option: orchestrated`, follow **Decisions comment** in `../helper-skill/ticket-pr.md`. Of the loop exits, a wrong contract, no progress and a blocking record stay halts, since each is a hard stop. The other two become decisions:

- **A test is wrong.** Change it, as long as it still follows the Spec and the public interface after the change, and note it. A test the Spec itself makes wrong is a hard stop.
- **You are weighing a decision.** Settle it in code and note it.

`refactor-ticket` reads your decisions next, so write every decision as a plain bullet. Without the line, run exactly as written.

---

## Pin the work

1. **The branch.** Take the current branch, or the one the user names. Its name carries the issue number, as in `42-oauth-admin-login`. If the branch name has no number, ask which issue this implements before reading anything.
2. **The ticket.** `gh issue view <number> --comments`. Read Goal, Out of scope, and the current Spec per `../helper-skill/ticket-pr.md`. It tells you whether a green test actually shipped the feature.
3. **The diff.** `git diff main...HEAD`, three-dot, against the merge-base. Substitute the base the user names if it isn't `main`.
4. **The ticket PR.** Open or reuse it per `../helper-skill/ticket-pr.md`.

Confirm the branch, issue, and ticket PR with the user in one line before writing code.

### Precondition

The diff must carry both interface stubs and at least one acceptance file. If it carries one without the other, or is empty, halt:

> This branch isn't red. `implement-ticket` starts from a committed interface plus a failing acceptance set. Run `/architect-ticket <issue>` first.

Then run the acceptance set, once, and confirm every file in it fails. A branch that is already green has nothing to implement, and a test that **errors** rather than fails points at a missing dependency the architect should have caught. Either way, stop and say what you saw.

---

## Read the diff as the spec

Read it once, in full, before writing anything. Three things come out of it, and nothing else should:

- **The stubs.** Every signature, and the docstring for what each entry point is for. You owe the signatures and the tests. Docstring prose binds nothing, so a promise only the docstring makes is not work you owe.
- **The tests.** Each test's name and docstring is one acceptance criterion. The assertions are the exact bar.
- **The surrounding code.** Read the region you're about to change, not the whole file.

**Point, don't paste.** Never paste the stubs, the tests, or the ticket body back into your own response. You already read them.

---

## The green loop

1. **Implement.** Fill in the stub bodies, plus whatever private code they need.
2. **Run the acceptance set.**
3. **Read every failure before fixing any of them.** Fixing one at a time invites a fix that breaks a sibling.
4. **Repeat until green.**

**Report each pass in one line**, naming the files touched, as in "pass 3: 2 of 6 still red", so a loop that isn't converging shows itself.

**Completion criterion:** every test in the acceptance set passes, and no signature or assertion on the diff was edited.

### Loop exits

These stop the loop and go to the user, because none is yours to fix. An orchestrated run decides two of them, per **Orchestrated runs** above:

- **The contract is wrong.** A signature can't express the behaviour, or two parts of it contradict each other. Say which stub and why. Do not fix it in code.
- **A test is wrong.** It asserts something the ticket never asked for, or contradicts the docstring it sits under. Say which test and quote the conflict. Do not weaken it.
- **No progress.** The same test fails with the same evidence two passes running. A third would spin.
- **A record blocks the implementation.** The contract was architected against `docs/pcr/` and `docs/adr/`, so a PCR or ADR that the only workable implementation would breach means the contract has a gap. Name the record and what it blocks. Do not code around it, and never edit one; this skill writes no records.
- **You are weighing a decision.** A module boundary, a dependency direction, a data owner, anything a future reader could undo by accident. Those were the architect's to settle, and one left open is a contract gap. Name it. Do not settle it in code.

On any exit, describe the failure in plain English: which test, the evidence, and your best guess at the cause, stated as a guess. Then ask what should happen next and offer the real options: a hint from them, a contract amendment back through `/architect-ticket`, loading `amend-pcr` when a PCR is the block, or stopping here. Post the same description on the ticket PR with `gh pr comment <PR> --body-file <file>`, so the next session finds it, in this shape:

```md
Exit at pass <n>, <passing> of <total> acceptance tests passing in <every acceptance file, comma-separated>

- `<red test>`: <evidence>. Guess: <cause>.

<the exit, one line, when it names a stub, test, record or decision>

<details><summary><passing> passing</summary>

- `<test name>` green

</details>
```

A fold is a `<details>` block GitHub shows closed, with only its `<summary>` label visible. Keep the blank line after the `<summary>` line and before `</details>`, or GitHub won't render the list inside. Every red test stays outside the fold, one line each. With no test passing yet, leave the fold out. Write the file outside the repo.

---

## Finalization

Bookkeeping, once the acceptance set is green. It runs no tests. In order:

1. **Commit and push** on the branch, as a separate commit from the architect's. Stage the files, then run the commit tool, resolved from this skill's directory:

   ```
   python3 ../helper-skill/commit.py implement-ticket "implement green" "Green.
   Issue: #<N>"
   ```

   The tool writes the subject, `<type>: #<N> implement green`, and pushes. `<type>` is the ticket title's type, `feat` or `fix`. Add `--kind test` or `--kind docs` when the staged change is only tests or only docs. Never run `git commit` or `git push` here. A non-zero exit is a halt.

2. **Comment on the ticket PR** with `gh pr comment <PR> --body-file <file>`, the file written outside the repo. The first line matches the architect's red comment. Don't close the issue.

   ```md
   Green at <short hash>, <count> acceptance tests passing in <every acceptance file, comma-separated>

   <details><summary>Per-test lines</summary>

   - `<test name>` green

   </details>
   ```

   The fold follows the same rules as the exit comment's.

## Report

Close with these lines, then the two notes below and nothing else:

```
Tests     tests/test_acceptance.py, 6 green
Files     src/auth/oauth.py, src/auth/session.py
PR        commented #57
Commit    d4e5f6a, pushed
```

Then say `/refactor-ticket` reconciles the suite and refactors, and `/unit-test-ticket` folds the acceptance set in after it. Merging the branch closes the issue.
