"""The Claude Code harness: one `claude -p` station run.

Its allow and deny lists and extra folders are in `lib/permissions.py`.
"""

from __future__ import annotations


class Claude:
    """Runs a station headless in Claude Code, under a spending cap.

    The settings file names it "claude" and gives it the limits block
    `{"budget_usd": <dollars>}`, the cap for one station run. Models are
    whatever `claude --model` takes, such as "sonnet", "opus" or a full
    model ID.
    """

    name = "claude"

    def __init__(self, limits: dict):
        """Raises ValueError naming `budget_usd` when it is missing, is not
        a number, or is not above zero."""
        raise NotImplementedError

    def installed(self) -> bool:
        """True when `claude` is on PATH. Runs nothing."""
        raise NotImplementedError

    def run(self, model: str, prompt: str) -> str:
        """One headless `claude -p` run of `prompt` on `model`, with the
        spending cap, `permissions.ADDED_DIRS` as added folders, and
        `permissions.ALLOWED_TOOLS` and `DISALLOWED_TOOLS` as its lists.
        Nothing asks for approval, so a tool on neither list is denied.

        Returns the session's final message, or "" when the session crashed
        or spent its cap.

        Raises HarnessHalt:

        - when Claude rejects `model`, its point naming the model, its
          evidence Claude's error line, and its result "";
        - after the session ends, when it asked for any tool that matches
          no rule in `ALLOWED_TOOLS` or `DISALLOWED_TOOLS`, its point naming
          every such tool and its result the session's final message. A
          tool denied by a rule in `DISALLOWED_TOOLS`, such as `rm`, is not
          a halt, since those rules steer a station to the allowed form.
        """
        raise NotImplementedError
