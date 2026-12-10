"""Shared contract. The one way a station commits and pushes on a ticket branch.

Kanban skills run it as `python3 ../helper-skill/commit.py`, resolved from their
own skill directory, and the tdd-ticket orchestrator imports `LEGS` from it.
It only enforces the subject's format. The station decides what to stage, which
leg it is, and what kind of change it made, and the tool trusts it.
"""

from __future__ import annotations

# The type a leg's commit takes from the ticket title, `feat` or `fix`.
TICKET = "ticket"

# Per station, every leg word it may commit with, to that leg's default type.
LEGS: dict[str, dict[str, str]] = {
    "architect-ticket": {"architect red": TICKET},
    "implement-ticket": {"implement green": TICKET},
    "refactor-ticket": {"refactor": "refactor", "regression": "fix", "spec gap": "fix",
                        "module halt": "test"},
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
    raise NotImplementedError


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
    raise NotImplementedError


if __name__ == "__main__":
    import sys

    sys.exit(main(sys.argv[1:]))
