# Ticket PR

Shared contract. Every ticket branch has one **ticket PR**, a draft pull request opened when the branch is created and kept through review. The ticket holds the spec. The ticket PR holds everything that happens to the branch after that: progress, review notes, findings, handoffs. `pr-ticket` rewrites its description and marks it ready at the end.

## Open or reuse it

Every skill that works on a ticket branch runs this once the branch is checked out and before it changes anything else. A skill that creates the branch runs it straight after `git checkout -b`.

```
gh pr list --head <branch> --state all --json number,state,url
```

- **An open PR.** That is the ticket PR. Reuse it.
- **A merged PR, none open.** Halt: `The PR for <branch> merged as #<PR>. More work needs a new ticket and branch.`
- **A closed PR, none open or merged.** Ask the user whether to reopen it with `gh pr reopen <PR>` or start fresh with a new draft below. Wait for the answer.
- **No PR.** Open one:

  1. If `git rev-list --count <base>..HEAD` is `0`, GitHub refuses a PR, so make an empty start commit: `git commit --allow-empty -m "chore: #<N> start" -m "Issue: #<N>"`.
  2. `git push -u origin <branch>`.
  3. `gh pr create --draft --base <base> --title "<ticket title>" --body-file <file>`, with the body below, written to a temp file outside the repo.
  4. Link the ticket back: `gh issue comment <N> --body "Ticket PR: <PR URL>"`.

```md
> *Draft. Development history for this ticket collects in the comments below. The description is rewritten when the branch is ready.*

Closes #<N>
```

If any of these commands fails, halt with its error and change nothing more. Nothing develops on a branch without a ticket PR.

**Completion criterion:** the PR number of one open ticket PR, and the issue carries a `Ticket PR:` comment linking it.

## Where notes go

Post every progress note, review note, finding, `For the reviewer` item and handoff on the ticket PR with `gh pr comment <PR> --body-file <file>`. The issue gets only the `Ticket PR:` link and amendment notes.

Branches started before this contract keep their earlier notes on the issue. When reading history, read both: `gh issue view <N> --comments` and `gh pr view <PR> --comments`.

## Decisions comment

A station started with the line `Option: orchestrated` halts only on a hard stop. At every other point where it would ask the user or wait, it decides, writes the decision in the decisions comment, and carries on. Without that line, nothing in this section applies.

**Hard stops.** The station halts here exactly as it would without the option:

- a change to the Spec, or to a public interface already settled on the branch
- adding or amending an ADR or PCR. A found ADR is not a hard stop.
- deleting a test that exists on the base branch
- getting stuck on the same point twice in one run, such as the same test failing with the same evidence two passes running

Reversing something the user settled in the grill is a hard stop too. It always lands in the stubs, the acceptance tests or the records, so the stops above already catch it. A check that the station can start at all, such as a missing handoff, is no decision and still halts.

**The decisions comment.** Every decision lives in one comment on the ticket PR, never in the PR body or a station's report (ADR-0019). Its first line is `## Decisions`, exactly, and it holds one fold per station:

```md
## Decisions

<details><summary><earlier station></summary>

- Kept retries at 3, because the API rate-limits.
- [ ] Was: Cached the token per request. Now: Cached it per session, because a request refetched it 40 times.

</details>
<details><summary><your station></summary>

- [ ] Split `parse` from `load`, because the CLI reads stdin without a file.

</details>
```

Each line is one sentence of at most 20 words, the decision first, then `because` and the reason. An override line, in step 3's shape, keeps `<old decision>` and `<new decision>` to a short clause each and runs at most 30 words. When a line won't fit, drop what the diff already shows, such as file paths and how the code does it, and keep what was chosen and why. Never split it into two lines. Write a plain bullet when a later station can still change the decision, and a checkbox, `- [ ]`, when none can. The station's own instructions say which of its decisions those are. The user ticks the checkboxes on GitHub or in the ticket pane.

Find the comment with `gh api -X GET repos/{owner}/{repo}/issues/<PR>/comments --paginate --jq '.[] | select(.body | startswith("## Decisions")) | {id, body}'`. Older comments headed `## <station> decisions` are not it, so leave them alone.

1. **Read it first.** Before its first edit, the station reads the decisions comment.
2. **Keep what you agree with.** Write nothing about it.
3. **Override what you don't.** Change the code, then rewrite that line in place, in the earlier station's fold, as an unticked checkbox: `- [ ] Was: <old decision>. Now: <new decision>, because <why>.` This resets a ticked line too. An override is a decision, so it can't cross a hard stop. A decision outside what the station may edit, such as code for a station that edits only tests, stays as it is.
4. **Add your fold.** Put it after the last fold, or replace your own fold if a retry of this station left one.
5. **Re-read right before writing.** Fetch the comment again and apply steps 3 and 4 to that copy, so every tick made since step 1 stays ticked. Then save it with `gh api -X PATCH repos/{owner}/{repo}/issues/comments/<id> -F body=@<file>`, from a temp file outside the repo. With no comment yet, post one with `gh pr comment <PR> --body-file <file>`.

A station that decided and overrode nothing writes nothing, and creates no comment. Its report comment never lists decisions.

## Current Spec

The ticket's Spec, plus every amendment note on the issue, applied in the order they were posted. A note is any comment whose first line is a heading reading `Spec amendment`, at any level. Notes in older looks count the same as notes in the current look. Read the Spec this way wherever a skill says "the ticket", never the body alone.

## Amendments

The ticket body never changes. When a Spec line has to:

1. Propose it to the user: the line as written, the change, and the reason. Wait.
2. On approval, post the same amendment note on the issue and on the ticket PR, then continue.
3. On refusal, the Spec line stands.

Fill in the template below. One note changes lines in one section.

- `**Why**:` is one sentence.
- The fold label names the section, `Interface`, `Behaviour` or `Out of scope`, and the change, `added`, `removed` or `rewritten`. A note that mixes kinds of change is `rewritten`.
- The diff has one block per changed line. A block's first line is the position, `@@ <section> <n> @@`. `n` counts the lines of that section from 1, top to bottom, so Behaviour's edge-case bullets carry on from its last numbered step. Every block in a note counts against the current Spec before that note, and no two blocks share a position. For an added line, `n` is where the new line goes.
- Under its position, a block has the Spec line verbatim as a `-` row and the approved line verbatim as a `+` row. An added line has only a `+` row, and a removed line only a `-` row.
- Nothing else goes outside the fold.

````md
### Spec amendment

**Why**: <one sentence>

<details><summary><section>: <added, removed or rewritten></summary>

```diff
@@ <section> <n> @@
- <the Spec line, verbatim>
+ <the approved line, verbatim>
```
</details>
````

Post the first line as `### Spec amendment`, exactly, and never at another level.

To read a note with `@@` lines, take each block's section and `n`, the old line from its `-` row, and the new line from its `+` row, each minus its `- ` or `+ ` prefix. Apply the blocks from the highest `n` to the lowest, so each position still points at the line it named:

- **Both rows.** Replace line `n` of that section with the new line.
- **Only a `-` row.** Remove line `n`.
- **Only a `+` row.** Insert the new line at position `n`, moving the line there and every one after it down by one.

This covers every note with `@@` lines, whatever its heading level or fold label.

A note without `@@` lines is an older look, first line `# Spec amendment` or `## Spec amendment`. It carries no position, so find the line it changes by its text: the `-` row under **Full lines** in the first, the `Original:` line in the second. Skip caret rows, which start with two spaces. An added line in either has no old line, so put it at the end of the section its heading or `Change:` line names.
