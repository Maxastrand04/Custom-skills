"""The agent CLIs a station can run in, by the name the settings file uses.

The orchestrator only ever calls `get` and a harness's `run`, so it never
knows which harness a station is in. Each harness keeps its own allow list,
extra folders and limits beside its code. See ADR-0018.
"""

from __future__ import annotations

from typing import NamedTuple, Protocol


class RunResult(NamedTuple):
    """What one headless station session left: its final message and the
    calls it asked for that the harness's lists don't cover.

    `message` is the session's final message, or "" when the session
    crashed or hit the harness's limit.

    `denied` holds every distinct tool call the session asked for that
    matches no rule on the harness's allow or deny list, in the order first
    asked, each as one line naming the tool and its target, such as
    `WebFetch(https://example.com)` or `Bash(curl https://example.com)`.
    A call a deny rule covers never appears, and neither does a call an
    allow rule covers. It is () when there were none, or when the session
    crashed before reporting what it asked for.
    """

    message: str
    denied: tuple[str, ...] = ()


class HarnessHalt(Exception):
    """A station run the harness itself ended on a hard stop, such as a model
    the CLI rejects. A denied tool call is never one.

    `point` is one line saying what stopped it. `evidence` is what the CLI
    reported, one line, or "". `result` is the session's final message when
    the session ran to its end, so the caller can read its result block; it
    is "" when no session ran, as with a rejected model.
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

    def run(self, model: str, prompt: str) -> RunResult:
        """Start one headless run of `prompt` on `model`, spelled as this
        harness spells it, in the current directory, and wait for it.

        The session starts with guidance the harness builds from its own
        allow and deny lists, naming what the station may run, and sees no
        tool those lists don't allow.

        Returns the session's final message beside every distinct call it
        asked for on neither of the harness's lists, as a RunResult. A
        denied call never ends the run early and never raises.

        Raises HarnessHalt when the CLI rejects `model`.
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
