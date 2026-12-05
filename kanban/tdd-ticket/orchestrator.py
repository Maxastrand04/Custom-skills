"""The tdd-ticket orchestrator: a fixed sequence of headless station runs.

`tdd-ticket` runs `gate` before any model work, runs the architect grill with
the user, then runs `run` in the background and relays whatever it ends on.
Nothing here answers a halt. See ADR-0014, ADR-0015 and ADR-0016.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Gate:
    """What `gate` found about one ticket.

    `stop` is None when the ticket may go ahead. Otherwise it is the one line
    `tdd-ticket` prints before stopping, and `level` and `branch` may be empty.
    """

    issue: int
    level: str  # "minor", "medium" or "major", from the effort: label
    branch: str  # "<N>-<slug>"
    stop: str | None


def gate(ticket: str, branch: str | None = None) -> Gate:
    """Check a ticket from GitHub and git, before any model runs.

    `ticket` is `42`, `#42` or a GitHub issue URL. `branch` is the branch the
    user named, or None to take `<N>-<slug>` from the ticket's `## Branch`
    section, falling back to a slug of the title.

    Reads the issue with `gh`, the branch's ticket PR with `gh`, and the
    branch with `git` against `origin`. Changes nothing anywhere.

    Returns a Gate whose `stop` is one of these lines, checked in this order,
    or None when every check passes:

    - `This ticket is labelled trivial because no test covers it. Run a supervised session instead.`
    - `#<N> has no effort label. Label it per ticket-shapes.md and start again.`
    - `#<N> is a question ticket. Nothing to implement.`
    - `The PR for <branch> merged as #<PR>. More work needs a new ticket and branch.`
    - `#<N>'s branch already reached <leg>. tdd-ticket doesn't resume an interrupted run.`,
      when the branch carries any commit after its `chore: #<N> start`
      commit, with <leg> read from the newest commit's leg words.

    A missing branch, or one holding only its start commit, passes.
    A failed `gh` or `git` call is a stop too, its line naming the command
    and its first line of stderr.

    Raises ValueError when `ticket` is none of the three reference forms.
    """
    raise NotImplementedError


@dataclass(frozen=True)
class Resume:
    """Where a restarted run picks up, copied from the halt it follows.

    `answers` holds every answer the user gave this station in this ticket's
    run, oldest first. `model` is the model the halt named for the restart.
    """

    station: str
    step: str
    answers: tuple[str, ...]
    model: str


@dataclass(frozen=True)
class Outcome:
    """How a `run` ended.

    `status` is one of:

    - "done": every station passed and pr-ticket reached its report.
      `pr_url` is the ticket PR. `report` is pr-ticket's closing lines,
      `Branch` to `Reviewer`, verbatim, which the wrapper prints as they are.
    - "halt": a station needs the user. `station`, `step`, `point`,
      `evidence` and `options` come from the station's result block, or
      describe the failed validation. `model` is the model a restart runs on.
      The wrapper asks the user, then calls `run` again with a Resume built
      from these fields and the answer.
    - "not minor": `execute-ticket` halted, so the ticket needs a grill.
      `point` and `evidence` come from its result block. Not restartable.
    - "stop": the run can't start. `point` is the one line to print.
      Not restartable.

    Fields that don't apply to a status are empty strings.
    """

    status: str
    pr_url: str = ""
    station: str = ""
    step: str = ""
    point: str = ""
    evidence: str = ""
    options: str = ""
    model: str = ""
    report: str = ""


def run(issue: int, branch: str, level: str, resume: Resume | None = None) -> Outcome:
    """Run every station after the grill for one ticket, in order, headless.

    `level` picks the route, each station on its own model:

    - "medium" and "major": implement-ticket (sonnet), refactor-ticket (opus),
      unit-test-ticket (sonnet), then pr-ticket (sonnet).
    - "minor": execute-ticket (sonnet), review-diff (opus), then pr-ticket
      (sonnet).

    Each station runs as one `claude -p` session on its model, with a spending
    cap, invoking the station through the Skill tool with the line
    `Option: orchestrated`. After each station but pr-ticket, `validate`
    checks the branch. A station that fails validation reruns once, on opus,
    at the step its result block named. A second failure ends the run as a
    "halt" whose `model` is opus.

    A station's own halt is a hard stop and ends the run as a "halt" whose
    `model` is the station's own, except on the minor route, where any
    `execute-ticket` halt ends it as "not minor". A head commit with no CI
    checks ends it as a "halt" without a retry.

    On "medium" and "major", with no `resume`, the run first checks that
    `origin/<branch>` ends in this ticket's `architect red` commit, and ends
    as "stop" before any station when it doesn't.

    With `resume`, the run skips the stations before `resume.station`, starts
    that station at `resume.step` on `resume.model` with every answer in its
    prompt, and carries on with the rest of the route as normal.

    The run posts nothing on GitHub itself and reads no decision note. It
    writes no state file. Never raises for a station's failure; a crash, a
    missing result block or a spent cap is a failed validation.
    """
    raise NotImplementedError


@dataclass(frozen=True)
class Validation:
    """What `validate` found. The station passed when `failures` is empty and
    `no_checks` is False.

    `failures` holds one line per failed check, in the order checked.
    `no_checks` is True when the head commit has no CI checks at all, which
    `run` ends as a halt rather than a retry.
    """

    failures: tuple[str, ...]
    no_checks: bool


def validate(station: str, issue: int, branch: str, before: str, result: str) -> Validation:
    """Check what one station left behind, from git, GitHub and its result.

    `before` is the commit `origin/<branch>` pointed at when the station
    started. `result` is the session's final message, or "" when it crashed
    or spent its cap.

    Checks, in this order:

    1. **Result block.** `result` ends with the eight-line block from
       `subagent-prompt.md`, its `Station` line names `station`, and its
       `Result` line is `green` or `halt`. A well-formed `halt` block passes
       here and skips every later check, since `run` treats it as a hard stop.
    2. **Commits.** Fetches `origin`. Every commit in `before..origin/<branch>`
       has the subject `<type>: #<issue> <leg words>` with leg words the
       station may write, and the station's required commits are among them:

       - implement-ticket: requires `implement green`.
       - refactor-ticket: requires `refactor`; may also write `regression`,
         `spec gap` and `module halt`.
       - unit-test-ticket: requires `tidy and fold`.
       - execute-ticket: requires `red` and `green`; may also write `refactor`.
       - review-diff: requires none; may write `work before review`,
         `smells and records` and `spec drift`.

       A commit on the local branch but not on `origin` fails this check.
    3. **CI.** Waits for every check on the ticket PR's head commit to finish.
       Any check that ends in anything but success or skipped fails. No
       checks at all sets `no_checks` and adds no failure line.
    4. **Records.** No file under `docs/adr/` or `docs/pcr/` changed in
       `before..origin/<branch>`, except a new ADR carrying `**Status:** found`
       written by refactor-ticket, review-diff or execute-ticket.
    5. **Base tests.** No file deleted in `before..origin/<branch>` that
       exists on the repo's default branch and is a test file: under a
       `test`, `tests` or `__tests__` directory, or named `test_*`, `*_test.*`,
       `*.test.*` or `*.spec.*`. A test removed from inside a file that stays
       is not caught.

    Raises ValueError for a station not listed above.
    """
    raise NotImplementedError


def main(argv: list[str]) -> int:
    """The command line `tdd-ticket` calls, `python3 orchestrator.py ...`.

    Two subcommands:

    - `gate <ticket> [--branch <branch>]` calls `gate`. On a pass it prints
      `<level> <branch>` and returns 0. On a stop it prints the stop line and
      returns 1.
    - `run <issue> <branch> <level> [--resume <station> <step> <model>]
      [--answer <text>]...` calls `run`. Each `--answer` is one earlier answer
      for the resumed station, oldest first, and needs `--resume`.

    `run` prints the Outcome as aligned `Name      value` lines, `Status`
    first, then every non-empty field among `PR`, `Station`, `Step`, `Point`,
    `Evidence`, `Options` and `Model`, then `report` verbatim. It returns
    0 for "done", 1 for "stop", 3 for "halt" and 4 for "not minor".

    Bad arguments, including `--answer` without `--resume`, print usage and
    return 2.
    """
    raise NotImplementedError


if __name__ == "__main__":
    import sys

    sys.exit(main(sys.argv[1:]))
