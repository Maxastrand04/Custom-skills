---
name: tdd-ticket
description: Runs a medium, major or minor ticket's whole route from one session. You settle the design once, then review the PR. Takes the ticket reference as its argument. Claude Code only.
disable-model-invocation: true
---

# tdd-ticket

A thin wrapper around the **orchestrator**, `orchestrator.py` beside this file. You gate the ticket, set up its branch and ticket PR, run the architect grill with the user on `medium` and `major`, then start the orchestrator. It runs every later station in a headless session on a fixed model, validates each, and ends on a PR, a stop or a halt. You relay where it ends. You answer no halt yourself; the user does. See ADR-0004, ADR-0014, ADR-0015 and ADR-0016.

Run the orchestrator from the project root as `python3 <this skill's directory>/orchestrator.py`, quoting every argument. Never read a station's `SKILL.md`, and never search the repo for this skill's files.

---

## 1. Gate

Resolve the ticket from the invocation argument: `42`, `#42`, or a GitHub issue URL. No argument means ask which issue, and stop until told.

Run `orchestrator.py gate <ticket>`, adding `--branch <branch>` when the user named one. It reads GitHub and git and runs no model.

- **Exit 1.** Print the one line it printed and stop. Do nothing else.
- **Exit 2.** The reference is malformed. Say so and stop.
- **Exit 0.** It printed `<level> <branch>`. Keep both, and set the ticket up.

Run `orchestrator.py setup <N> <branch>` on every level. It opens the branch on `origin` with its start commit, the ticket PR and the decisions comment, reusing whatever already exists. See ADR-0023.

- **Exit 0.** `medium` or `major` go to step 2, `minor` to step 4.
- **Anything else.** Print its output and stop. Start no station. Running this skill again finishes the setup.

## 2. Architect with the user (medium, major)

Check out the branch with `git checkout <branch>`, never `-b`, since `setup` already opened it on `origin`. Surface unrelated uncommitted changes before switching.

Invoke `architect-ticket` through the Skill tool with the ticket reference and the branch name, in this chat, with the user. Stop at its Confirm step and skip its line pointing at `/implement-ticket`.

It ends with its `architect red` commit pushed. A grill that ends without one, because the user stopped it or it halted, ends here too. Never start the orchestrator without a pushed architect commit.

## 3. Prove the acceptance command (medium, major)

Pick one shell command that runs only the acceptance set, every acceptance file the architect commit added, one per test runner. Run each file with its own runner, the way the project's CI or README runs tests. A runner that can't run a single file, such as `claude plugin test`, runs its whole suite. Run it once from the project root, with the architect commit checked out.

It is **proven** when it exits non-zero and its output names every file in the acceptance set. Exit 0 means it ran none of the red tests. Output missing a file's name means that file never ran, or the command failed for another reason, such as a typo or a missing runner. Either way, pick again. After two commands that aren't proven, show the user both commands and their last lines of output, and stop until they give you one. Never start the orchestrator without a proven command. See ADR-0016.

## 4. Run the orchestrator

Run `orchestrator.py run <N> <branch> <level> --acceptance "<command>"` on `medium` and `major`, or `orchestrator.py run <N> <branch> minor` on `minor`, with the Bash tool and `run_in_background: true`, since a route takes a long time. When it exits, it has printed aligned `Name  value` lines, `Status` first. Act on its exit code, then relay its `Denied` lines:

- **0, done.** Print the `PR` line, then every line after the fields, verbatim. Those are `pr-ticket`'s report. Stop.
- **1, stop.** Print its `Point` line and stop.
- **3, halt.** Escalate, below.
- **4, not minor.** `execute-ticket` found the ticket isn't `minor`. Find the ticket PR with `gh pr list --head <branch> --json number`, and post one comment on it with `gh pr comment <PR> --body-file <file>`:

  ```md
  **Not minor.** <the check that failed, from Point, one line>. The real level is `effort:<level>`, because <why, from Evidence, one line>.
  ```

  Name no skill in it. Tell the user the same in chat and stop.
- **Anything else.** Print its output and stop.

**Denied calls.** Each `Denied    <station>: <call>` line names a tool call a station asked for that neither the allow list nor the deny list covers. Whatever the exit code, print every such line in chat, each followed by a one-line verdict of `allow`, `deny` or `skip` and the reason. Edit no allow or deny list, write them to no file, and post them on no PR. With no `Denied` line, print nothing extra.

## Escalation

Ask the user in this chat. Never post an escalation as a PR comment, and never send the user to a new session. Give the `Station`, `Step`, `Point`, `Evidence`, `Options`, `Harness` and `Model` lines as the orchestrator printed them, and wait.

If the user says stop, stop. Otherwise restart the orchestrator at that station and step, and act on its exit code as in step 4:

```
orchestrator.py run <N> <branch> <level> [--acceptance "<command>"] --resume <Station> <Step> <Harness> <Model> --answer <first> --answer <second> ...
```

Pass the same `--acceptance` command as the first run on `medium` and `major`, and one `--answer` for every answer the user gave this station in this run, oldest first. Nothing else remembers them, since the orchestrator keeps no state between runs. See ADR-0015.
