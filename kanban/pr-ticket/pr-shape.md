# PR shape

Shared contract. The title, the three sections of a PR body, and the layout of `For the reviewer`, for a reviewer who hasn't read the ticket or the commits. `pr-ticket` writes them, and other skills may borrow them. The header line and which items go in `For the reviewer` come from the writing skill's own `SKILL.md`, so they aren't here.

## Title

```text
<type>: <id> <short title>
```

Copy the ticket title, which is already in this shape. The id is the `(N.M)` an epic task carries, and a standalone ticket has none. The ticket `feat: (3.2) Add OAuth login` opens the PR `feat: (3.2) Add OAuth login`.

- The type is `feat` or `fix`, as the ticket says.
- Add `!` after the type for a breaking change, as in `feat!:` or `fix!:`. That is the one edit the title gets.

The prefix follows Conventional Commits. A PR merges into main as one squash commit whose subject is the PR title, and release tooling reads the type from that subject to pick the next version. `fix` raises the patch number, `feat` the minor, and `!` the major.

Write Merge danger first, because the breaking call reads its Blast radius lines.

### Breaking change

A change is breaking when code outside this repo, calling its public interface, stops working or behaves differently after the merge. The public interface is whatever outside code reaches, such as a published API, a library's exported names, a CLI's flags and output, or a file format another program reads. Both kinds of Blast radius line count when the thing changed is public.

Internal changes never count, however large. A renamed private function or a reshaped module isn't breaking, and a repo that publishes nothing has no breaking changes. When you can't tell whether a name is public, mark it breaking and name it in Blast radius. A wrong `!` costs a major bump. A missing one ships a break as a minor update.

## Body

```markdown
## Summary

<one or two lines, what changed and why, in the ticket's words>

<diagram, diff sketch, or tree>

## Evidence

<details><summary><passed> of <count> tests pass in CI</summary>

**Before** `<red sha>`, CI failed these.
**After** `<HEAD sha>`, CI ran them. <the checks, such as 3 checks green>

- <behaviour, in the ticket's words> `<test file>::<test name>` <passed or failed>

</details>

## Merge danger

### Door
**`<One-way or Two-way>`**. <optional, one line on why>

### Blast radius (Hyrum's law)
**`<one word>`**.

<details><summary>Signature and behaviour, <count> lines</summary>

- Signature: <changed public signature>. <who breaks>
- Behaviour: <observable change behind an unchanged signature>. <who relied on it>

</details>

### Untested behaviour (Beyoncé rule)
<count> untested.

<details><summary>Which ones</summary>

- <behaviour the diff adds or changes>. No test asserts it.

</details>
```

Summary and Door show open, because a reviewer needs both before the diff. Door's call and Blast radius's word are bold code, as in **`Two-way`** or **`users`**, with the asterisks outside the backticks. Backticks outside the asterisks show the asterisks as text. Evidence, the Blast radius lines and the Untested behaviour lines sit in folds, which are `<details>` blocks GitHub shows closed with only the `<summary>` label visible. Leave a blank line after the `<summary>` line and before `</details>`, or GitHub won't render the markdown inside. A fold only hides lines. Write every line it holds as you would without it.

An empty Blast radius or Untested behaviour section is the one line `none` with no fold. An Evidence `none, ...` line shows open with no fold.

Skip preambles and keep prose short. Use the project's terms as `CONTEXT.md` defines them, when the file exists. A reviewer reads the body cold, so never coin a term the code or `CONTEXT.md` doesn't use.

## Summary

Lead with one or two lines of prose, then pick the smallest view that makes the change clear. One view is the usual answer and three is the most. Put each view next to the line it supports. Show only the calls, files, props, states and boundaries the reviewer needs. Leave docstrings out of code blocks.

### Feature work gets a sequence diagram

A ticket that adds user-visible behaviour or a new entry point gets a Mermaid `sequenceDiagram`, showing the new path through the components it crosses. Draw the path a user's action takes, not every call in the diff. Skip the diagram only when the feature lives inside one component and crosses no boundary, and then use one of the other views.

Refactors, bug fixes and test-only changes get a diagram only when the change alters which components call each other, or in what order.

```mermaid
sequenceDiagram
    participant User
    participant UI
    participant Daemon
    User->>UI: choose command
    UI->>Daemon: send expanded prompt
    Daemon-->>UI: stream result
```

GitHub draws a `mermaid` code fence as a diagram, but its Mermaid version trails the current one, and a diagram it can't parse shows as an error box. Stay inside this syntax:

- `participant` and `actor`, with plain one-word names. Never name one `end`.
- `->>` for a call, `-->>` for a reply, `-x` for a failure.
- `alt` / `else` / `end`, `opt` / `end`, `loop` / `end`.
- `Note over A,B: text`.
- No semicolons or `#` in message text. Both break the parser.

### Other views

Logic or an algorithm, as pseudocode:

```text
on(save)
  if content is unchanged
    return cached result
  write new content
  return fresh result
```

Runtime control flow, as a call tree:

```text
submitForm
  createSession
    persistPrompt
    launchAgent
  navigateToSession
```

UI structure, as a component tree with the state and module boundaries that matter:

```text
<SessionPage> (apps/example/src/routes/session.tsx)
  useSessionEvents()
  <SessionToolbar>
    <RunSkillButton> (packages/ui)
```

File responsibility or a broad refactor, as a shallow file tree:

```text
src/
├── commands/       # parses user actions
├── sessions/       # owns session state
└── transport/      # sends API requests
```

### Diff sketches

Use a `diff` fence when the point is what changed and the surrounding shape already exists. Match the sketch to the view it changes.

A component change:

```diff
 <SessionPage>
   useSessionEvents()
   <SessionToolbar>
+    <RunSkillButton />
   <SessionTimeline>
+    <SkillResultCard />
```

Show a whole code block instead when most of it is new, when cutting context would hide ownership or order, or when the reviewer needs the target shape to copy:

```ts
function expandSkill(command: string): string {
  const skillName = command.slice(1);
  return `use the ${skillName} skill`;
}
```

## Evidence

The tests are the evidence, and CI is the only source of their results. The writer runs none.

1. **List the branch's tests.** Every test `git diff <base>...HEAD` adds or changes, by its file and name at `HEAD`.
2. **Read each one at `HEAD`.** `ci.py tests HEAD <name>...` marks each `passed`, `failed` or `missing`. A `missing` test gets no Evidence line. It goes under Untested behaviour in Merge danger, ending `Not in the CI log.`
3. **Find the red commit.** Walk `git log <base>..HEAD --reverse` for the first commit where some of those tests exist but the code they call doesn't do what they assert yet, such as tests committed ahead of their implementation. When no commit fits, there is none.
4. **Read them there.** `ci.py tests <red sha> <name>...`. The Before line stays only when CI marks at least one listed test `failed` there. A test renamed or moved since then is matched under its old name.

Then write Evidence by what you found:

- **Tests CI reported.** One line per `passed` or `failed` test, as the template shows. `<count>` is the number of lines, `<passed>` how many passed.
- **No Before.** With no red commit, no CI run on it, or no listed test failing there, drop the Before line.
- **Nothing reported.** With no check runs at `HEAD`, or every test `missing`, Evidence is the one line `none, CI reported no test results`, with no fold.
- **No tests on the branch.** Evidence is the one line `none, no tests added or changed`, with no fold.

Each line is the behaviour in the ticket's words, then the test's file and name, then its CI status. Never claim a test passed or failed without a CI result that says so.

## Merge danger

Three parts, each under its own `###` heading exactly as named below, law names included, so a reviewer can spot each one. A part with nothing to flag says `none` rather than being left out, so the reviewer knows the check ran. You flag and never fix. A missing test or a risky change goes in the body, not into a commit.

### Door

A two-way door can be walked back by reverting the merge. A one-way door can't: a data migration, a deleted column, a published API or file format, a message sent to users. Say which in bold code, and for a one-way door, name what can't be undone.

### Blast radius (Hyrum's law)

One word for who a bad merge affects, such as `local`, `callers` or `users`, shown open in bold code. Then one line per thing a caller could notice, in two kinds, inside the fold:

- **Signature.** A public name, parameter, return type or thrown error changed. Name who calls it and breaks.
- **Behaviour.** The signature stayed the same, but something a caller can observe changed: the order of a returned list, an error message's text, a default value, timing, a file or output format, stored data. These are the ones a reviewer can't spot from the signatures, so look hardest for them.

Think past the diff to what reads its output, such as a config another repo reads or layout on small screens. Code outside the ticket's scope that the change breaks goes here, and never in `For the reviewer`.

### Untested behaviour (Beyoncé rule)

List every behaviour the diff adds or changes that no test asserts, one line each.

- **Scope is the diff.** Only code the diff touches. Old gaps elsewhere aren't this PR's to flag.
- **Read, don't run.** For each changed path, such as a branch, an error case or a new return value, find a test that asserts it. Executing the line isn't enough. A test has to check the result. No coverage tool runs.

A ticket Behaviour line no test asserts gets a line here too, as does each test Evidence marked `missing`. Beyond those, what turns up is usually an extra error path, a guard, or old behaviour the diff changed that never had a test.

## For the reviewer

Sort each item into one of three colour groups. When an item could go in two, pick the higher one, red over yellow over green.

- **Red, bugs found.** The code is wrong or unproven, such as a test CI failed, or a commit no CI ran on.
- **Yellow, possible issues.** Something may be wrong and needs the reviewer's call, such as undefined behaviour, design worsened for testability, or a fix a record blocked.
- **Green, notes.** Nothing to act on, such as an amendment note the user approved or a record the branch wrote.

```markdown
## For the reviewer

> [!CAUTION]
> **Bugs found**
> - [ ] <item>

> [!WARNING]
> **Possible issues**
> - [ ] <item>

> [!TIP]
> <details><summary><count> notes</summary>
>
> - <item>
>
> </details>
```

Each group is a GitHub alert, a blockquote opened by `[!CAUTION]`, `[!WARNING]` or `[!TIP]`, which GitHub draws as a red, yellow or green box. Keep a blank line between them, or GitHub merges them into one. Red and yellow show open, and each of their items is a checkbox, `- [ ]` when first written, that the reviewer ticks on GitHub once it's dealt with. Green notes stay plain bullets. Green holds a fold labelled with its count, and every line of the fold, blank ones included, starts with `>`. Leave out a group with no items, and leave out the whole section when no group has any.
