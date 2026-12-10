---
name: pr-ticket
description: Takes a finished, pushed branch, rewrites its PR into a body a reviewer can read cold, written from the diff and commits, and marks it ready unless the reviewer has items to tackle first. Use whenever a branch is ready for review, or you are about to open or finish a PR for one. Runs in a fresh subagent.
context: fork
agent: general-purpose
model: sonnet
---

# pr-ticket

You run in a fresh context. Whoever started you may know things about this branch, but you don't, and that is on purpose. Everything you write comes from the issue, the PR comments, the commits and the diff. Any arguments you were given name the issue number, the branch or the base.

The branch is finished, committed and pushed. You never run `git push`. You rewrite its **ticket PR** from scratch, and mark it ready for review when nothing in it needs tackling first. The body is for a reviewer who never read the ticket or the commits. They should see what changed, why the tests prove it, and what a bad merge would break, before they open the diff.

**You never edit code or tests.** A problem you find goes in `For the reviewer`, not into a commit.

**You never run tests or a coverage tool**, neither in this checkout nor in a temporary one. Every test result comes from CI, read with `ci.py`. This departs from `test-runs.md` at every step that runs tests, so you take only its Docs-only and code-markdown override sections.

`pr-shape.md`, `ticket-pr.md`, `test-runs.md` and `ci.py` sit beside this `SKILL.md`. Read and run them from this skill's directory, never from the repo. You never amend the Spec, so from `ticket-pr.md` you only need Open or reuse it, Where notes go and Current Spec.

**You never stop to ask.** Where a step or `ticket-pr.md` would ask the user something, take the way forward the step names, write the PR anyway, and put the open question in `For the reviewer` as a yellow item. The reviewer tackles it on GitHub. The only halts are Pushed and Committed in step 1, and a PR that already merged per `ticket-pr.md`.

## 1. Pin the work and check the handoff

Take the issue number from the arguments, or else from the branch name, which carries it. Use the current branch unless the arguments name one. Fetch the ticket with `gh issue view <number> --comments`, read as the current Spec in `ticket-pr.md`. With no number anywhere, carry on as No ticket below says.

The base is `main` unless the arguments name another.

Before anything else on the branch, check **Pushed**. Run `git fetch origin`, then `git rev-list --count origin/<branch>..HEAD`. Anything but `0`, a missing `origin/<branch>` included, is a halt: say which commits `origin` lacks and push nothing.

Open or reuse the ticket PR per `ticket-pr.md`, skipping its `git push` since `origin` already has every commit, and note whether it is a draft and keep its current body with `gh pr view <PR> --json isDraft,body`. A red or yellow item ticked there, `- [x] <item>`, stays ticked in step 3 if it comes back with the same text. When only a closed PR exists, leave it closed. Open a new draft and add a yellow item linking the closed one.

**No ticket.** Write the PR from the diff and the commits alone. The Summary and every behaviour come from the code, in its own words, and the title follows `pr-shape.md` with a type and short title taken from what the diff does. Leave out the `Closes #<N>` line, and skip every `ticket-pr.md` step that needs the issue number. Add a yellow item: `No ticket linked, so nothing checked this branch against a spec.`

Halt unless **Committed** holds: `git status --porcelain` is empty. Never commit someone else's leftovers to make it so.

Every station pushes its own commits, so CI is already running on `HEAD` while you read and write.

## 2. Read the branch

- **The ticket**, for the why and its words.
- **The commits.** `git log <base>..HEAD --format='%h %s%n%b'`. A commit body that records a decision, such as an `Amends ADR-` line, says what was settled.
- **The diff.** `git diff <base>...HEAD`, read in full, so the Summary describes the code and not the commit messages.
- **The tests.** List every test the diff adds or changes, and find the red commit, as `pr-shape.md`'s Evidence says. Then compare every test file the diff adds or moves with where and how the repo's other tests live. A test file off the project's convention, such as a per-ticket acceptance file left beside the module tests, is a yellow reviewer item.
- **The review note.** A comment on the issue or the ticket PR whose first line is a review station's heading, `## <skill name> note`, or a GitHub review on the PR. Read them with `gh issue view <N> --json comments`, `gh pr view <PR> --json comments,reviews`. Take the newest. Then list the commits made after its `createdAt` with `git log <base>..HEAD --format='%h %cI %s'`. Compare them as times, not strings, since git prints a local offset and GitHub prints UTC. The **skip list** is the types `test`, `docs` and `chore`, with or without a scope, as in `test:` or `docs(readme):`. A later commit whose subject opens with a skip-list type leaves the note current, since it changes no code behaviour. Any other later commit, typed or not, means the note no longer covers `HEAD`.
- **Reviewer items.** Every `For the reviewer` line in the issue and ticket PR comments, plus one yellow item per row in the note's `Found, not fixed` table. Add one line per amendment note, naming the Spec lines it changed and linking the note. The decisions comment and older `## <station> decisions` comments make no items, and decisions never keep the PR a draft (ADR-0019). An item about code outside the ticket's scope that the change breaks moves to Blast radius instead.

## 3. Write the body

Title per `pr-shape.md`, such as `feat: (3.2) Add OAuth login`.

```markdown
> *Written by AI from the branch's commits and diff. Review the diff before merging.*

Closes #<N>

## Summary
...

## Evidence
...

## Merge danger
...

## For the reviewer
...
```

Write Summary, Merge danger and `For the reviewer` per `pr-shape.md` while CI runs. Evidence and the items CI decides come in step 4. Copy each reviewer item from its comment so it reads on its own, and sort it into its colour group. Write each red and yellow item as an unticked checkbox, `- [ ] <item>`, unless the current body you kept in step 1 has the same text ticked, which keeps its `- [x]`. An item whose text changed comes back unticked, and an item this run doesn't produce drops out, ticked or not.

Every body says where the review stands, in `For the reviewer`:

- **A note that covers `HEAD`.** A green item linking it. When skip-list commits came after it, add a green item: `Commits after the review note left it current: <short sha> <subject>, ...`.
- **A note older than a commit off the skip list.** A yellow item: `The review note at <link> predates <short sha>, so the later commits went unreviewed.`, naming the oldest such commit.
- **No note.** A yellow item: `No review note on this branch.`

**Don't wait for approval.** The user reads the body on the PR, and the PR is the review.

## 4. Read CI

From the repo, run `python3 <skill dir>/ci.py checks HEAD`. It waits until CI finishes, and you set it no time limit. Run it in the background, or run it again if your shell tool's own limit stops it. On exit 3 right after the last push, when the repo has CI workflows that run on this branch, wait a minute and run it once more, since a run takes a moment to appear.

Then write Evidence as `pr-shape.md` says, with `ci.py tests` on `HEAD` and on the red commit. Add what CI decides to the body:

- **Green, exit 0.** No item.
- **Red, exit 1.** A red item per failing check, `CI check <name> failed.`, and per `failed` test, `<test file>::<test name> failed in CI.`
- **No checks, exit 3.** Judge the whole `git diff <base>...HEAD` by `test-runs.md`'s Docs-only and code-markdown override. A docs-only change gets no item. Anything else gets the red item `No CI ran on <HEAD sha>.`
- **Unreadable, exit 2 or 4, from `checks` or `tests` on `HEAD`.** The red item `CI couldn't be read: <the script's error>.`

On the red commit, any exit but 0 drops the Before line and adds no item.

## 5. Rewrite and mark ready

Replace the ticket PR's title and description:

```
gh pr edit <PR> --title "<PR title>" --body-file <file>
```

Then CI and the unticked red and yellow items in `For the reviewer` decide the PR's state. A ticked item counts as dealt with, except that ticking never clears CI: a failed, missing or unreadable run keeps the PR a draft. A docs-only change with no checks counts as green.

- **CI green and no unticked red or yellow item.** Mark a draft ready with `gh pr ready <PR>`.
- **Anything else.** The PR stays a draft. If it was already marked ready, turn it back with `gh pr ready <PR> --undo`. The user deals with each item and ticks its box on GitHub, then marks the PR ready or reruns `pr-ticket`. Ticking a box runs nothing.

Write the body to a temp file outside the repo, so nothing stray lands in the working tree. Never close the issue. `Closes #<N>` closes it on merge, and merging is the user's call.

## 6. Report

Close with these lines and nothing after them. The CI line reads `green, <count> checks`, `red, <count> failing`, `none, docs-only`, `none` or `unreadable`. The PR line adds `, marked ready`, or `, draft, <count> items to tackle` when unticked red or yellow items kept it a draft. The Review line reads `current`, `stale` or `none`.

```
Branch    42-fix-expired-session, pushed
CI        green, 3 checks
Title     feat: (3.2) Add OAuth login
PR        https://github.com/owner/repo/pull/57
Review    none
Reviewer  2 items
```
