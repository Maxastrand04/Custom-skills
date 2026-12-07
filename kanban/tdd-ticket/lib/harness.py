"""The agent CLIs a station can run in, by the name the settings file uses.

The orchestrator only ever calls `get` and a harness's `run`, so it never
knows which harness a station is in. Each harness keeps its own allow list,
extra folders and limits beside its code. See ADR-0018.
"""

from __future__ import annotations

from typing import Protocol


class HarnessHalt(Exception):
    """A station run the harness itself ended on a hard stop, such as a model
    the CLI rejects or a tool outside the harness's lists.

    `point` is one line saying what stopped it. `evidence` is what the CLI
    reported, one line, or "". `result` is the session's final message when
    the session ran to its end, as after a denied tool, so the caller can
    read its result block; it is "" when no session ran, as with a rejected
    model.
    """

    def __init__(self, point: str, evidence: str = "", result: str = ""):
        super().__init__(point)
        self.point = point
        self.evidence = evidence
        self.result = result


class Harness(Protocol):
    """One headless station run's worth of an agent CLI."""

    name: str  # the key the settings file names it by, such as "claude"

    def installed(self) -> bool:
        """True when the harness's command is on PATH. Runs nothing."""
        ...

    def run(self, model: str, prompt: str) -> str:
        """Start one headless run of `prompt` on `model`, spelled as this
        harness spells it, in the current directory, and wait for it.

        The session starts with guidance the harness builds from its own
        allow and deny lists, naming what the station may run, and sees no
        tool those lists don't allow.

        Returns the session's final message, or "" when the session crashed
        or hit the harness's limit.

        Raises HarnessHalt when the CLI rejects `model`, or when the session
        asked for a tool on neither of the harness's lists, naming the tool.
        """
        ...


def get(name: str, limits: dict) -> Harness:
    """The harness the settings file calls `name`, set up with its `limits`
    block from the file, such as `{"budget_usd": 5}` for "claude".

    Raises KeyError when no harness is called `name`, and ValueError naming
    the key when `limits` lacks one the harness needs or holds a value it
    can't use.
    """
    from lib.claude import Claude

    return {Claude.name: Claude}[name](limits)
