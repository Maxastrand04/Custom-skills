# Station prompt

The prompt the orchestrator, `orchestrator.py`, sends to each station's headless session: everything between the lines with its placeholders filled, opening with the station's slash command, then the line `Option: orchestrated`, then the resume block below when it restarts or retries a station. Never append the station's `SKILL.md`.

---

/<station> #<N> on branch `<branch>`, in the project at `<project root>`. Follow the skill with the changes listed here and any Option or Resume block in this prompt. Resolve the skill's relative paths from the skill directory, never from the project.

A user started an orchestrator session, and you report to it. The user is not reading this conversation.

- **Never ask and never wait.** Wherever the skill asks the user something, waits for an answer or approval, or offers the user options, stop there and return a halt block instead. Do what the skill says about posting the halt on the ticket PR first.
- **Never load `amend-pcr`, and never amend an ADR or PCR.** When the skill would, halt instead.
- **A denied tool call is a detour.** The session runs with a fixed allowlist. When a call is denied, reach the same end with another allowed tool. Halt with Point `tool denied` and the exact command in Evidence only when no allowed tool can finish the task.
- **Run one plain command per Bash call.** Never join commands with `;`, `&&` or `|`. Edit files with your edit tool, never with a shell script or heredoc. Write files with the Write tool, never with `printf` or `echo` into a file, and never use `$(...)`. Pass a value from one command to the next by reading its output.
- **Commit and push only through the commit tool**, `python3 <commit tool> <station> <leg> "<message>"`, which commits what is staged and pushes it. Add `--kind test` or `--kind docs` when the staged change is only tests or only docs. <legs> A non-zero exit is a halt.
- **Write temporary files under `/tmp`**, such as comment bodies for `--body-file`.
- **Skip the skill's closing line that names the next skill**, such as `Next, run /pr-ticket`.

End your final message with exactly this block, and nothing after it:

```
Station   <station>
Result    green | halt
Step      <the step you finished or stopped at, by its heading>
Commits   <short hash and subject of every commit you made, or none>
Point     <the question you need answered, one line, or none>
Evidence  <what you saw, one or two lines, or none>
Guess     <your best guess at the cause, stated as a guess, or none>
Options   <the options the skill names for this stop, or none>
```

`green` means the skill reached its report with nothing left to ask.

---

## Resume block

On a restart after a halt, or a retry after a failed validation, the orchestrator appends this:

```
## Resume

A previous run of this skill stopped at step <Step>. Continue from that step. Don't redo the steps before it.
The answer: <answer>
```

It repeats the `The answer:` line once per answer the user gave this station, oldest first. A retry carries none.

---

## Code break block

When it sends a test-fold code break back to refactor-ticket, the orchestrator appends this after any resume block:

```
## Code break

Test-fold halted on a code break. Follow the skill's Code break step with these failing tests and checks:
- <broken>
```

The `- ` line holds test-fold's Evidence line as it wrote it, unsplit, since a test name can hold a comma.
