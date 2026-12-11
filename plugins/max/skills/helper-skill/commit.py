"""Shared contract. The one way a station commits and pushes on a ticket branch.

Kanban skills run it as `python3 ../helper-skill/commit.py`, resolved from their
own skill directory, and the tdd-ticket orchestrator imports `LEGS` from it.
It only enforces the subject's format. The station decides what to stage, which
leg it is, and what kind of change it made, and the tool trusts it.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys

_USAGE = "usage: commit.py <station> <leg> <message> [--kind test|docs]"
_KINDS = ("test", "docs")

# The type a leg's commit takes from the ticket title, `feat` or `fix`.
TICKET = "ticket"

# Per station, every leg word it may commit with, to that leg's default type.
LEGS: dict[str, dict[str, str]] = {
    "architect-ticket": {"architect red": TICKET},
    "implement-ticket": {"implement green": TICKET},
    "refactor-ticket": {"refactor": "refactor", "regression": "fix", "spec gap": "fix",
                        "module halt": "test", "code break": "fix"},
    "unit-test-ticket": {"tidy and fold": "test"},
    "execute-ticket": {"red": "test", "green": TICKET, "refactor": "refactor"},
    "review-diff": {"work before review": TICKET, "smells and records": "refactor",
                    "spec drift": "fix"},
}


class CommitRefused(Exception):
    """The tool committed nothing, and the message says why."""


class PushRejected(Exception):
    """The commit exists locally, but origin refused the push."""


def commit(station: str, leg: str, message: str, kind: str | None = None) -> str:
    """Commit what is staged on the current ticket branch with the subject
    `<type>: #<N> <leg>`, then push it, setting the upstream on a first push.
    Call it in place of `git commit` and `git push`.

    Args:
        station: The station's skill name, such as `refactor-ticket`.
        leg: One of the station's leg words in `LEGS`, such as `refactor`.
        message: Free text for the commit body. It never reaches the subject.
        kind: `test` or `docs` when the station judges the staged change
            only tests or only docs, which overrides the leg's default type.
            None keeps the default.

    Returns:
        The new commit's short hash and subject, as `git log --oneline` prints them.

    Raises:
        CommitRefused: The leg is not on the station's list, naming the
            allowed leg words, or nothing is staged.
        PushRejected: Origin refused the push. The commit stays local.
    """
    legs = LEGS.get(station)
    if legs is None:
        raise CommitRefused(f"unknown station {station!r}; stations: {', '.join(LEGS)}")
    if leg not in legs:
        raise CommitRefused(f"{station} may not write {leg!r}; allowed leg words: {', '.join(legs)}")
    if kind is not None and kind not in _KINDS:
        raise CommitRefused(f"kind must be test or docs, not {kind!r}")
    branch = _output("git", "rev-parse", "--abbrev-ref", "HEAD")
    number = re.match(r"\d+", branch)
    if not number:
        raise CommitRefused(f"branch {branch!r} doesn't start with an issue number")
    staged = _run("git", "diff", "--cached", "--quiet")
    if staged.returncode == 0:
        raise CommitRefused("nothing is staged")

    issue = number.group()
    commit_type = kind or legs[leg]
    if commit_type == TICKET:
        commit_type = _ticket_type(issue)
    _output("git", "commit", "-q", "-m", f"{commit_type}: #{issue} {leg}", "-m", message)

    pushed = _run("git", "push", "-q", "-u", "origin", branch)
    if pushed.returncode:
        raise PushRejected(f"push rejected, the commit stays local: {pushed.stderr.strip()}")
    return _output("git", "log", "-1", "--oneline", "--no-decorate")


def _run(*command):
    return subprocess.run(command, capture_output=True, text=True)


def _output(*command):
    """`command`'s trimmed stdout. Raises CommitRefused when it fails."""
    proc = _run(*command)
    if proc.returncode:
        raise CommitRefused(f"{' '.join(command[:3])} failed: {proc.stderr.strip()}")
    return proc.stdout.strip()


def _ticket_type(issue):
    """`feat` or `fix`, from the ticket title."""
    title = json.loads(_output("gh", "issue", "view", issue, "--json", "title"))["title"]
    match = re.match(r"(feat|fix)\b", title)
    if not match:
        raise CommitRefused(f"#{issue}'s title starts with neither feat nor fix: {title!r}")
    return match.group(1)


def main(argv: list[str]) -> int:
    """The command line a station runs:
    `commit.py <station> <leg> <message> [--kind test|docs]`.
    Prints the commit line on success and the reason on stderr otherwise.

    Args:
        argv: The arguments after the script name.

    Returns:
        0 when committed and pushed, 1 when the push was rejected, and 2 when
        the commit was refused or the arguments don't fit the usage line.
    """
    kind = None
    if len(argv) == 5 and argv[3] == "--kind" and argv[4] in _KINDS:
        kind = argv[4]
    elif len(argv) != 3:
        print(_USAGE, file=sys.stderr)
        return 2
    try:
        print(commit(*argv[:3], kind=kind))
    except CommitRefused as error:
        print(error, file=sys.stderr)
        return 2
    except PushRejected as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
