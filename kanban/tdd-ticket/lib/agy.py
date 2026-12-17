"""The Antigravity harness: one headless `agy -p` station run."""

from __future__ import annotations

from lib.harness import RunResult

# The models a station may name, copied by hand from `agy models` on 1.5.32.
MODELS = (
    "Gemini 4 Neon (Low)",
    "Gemini 4 Neon (Medium)",
    "Gemini 4 Neon (High)",
    "Gemini 4 Neon (XHigh)",
    "Gemini 4 Carbon (Low)",
    "Gemini 4 Carbon (Medium)",
    "Gemini 4 Carbon (High)",
    "Gemini 4 Hydrogen (Low)",
    "Gemini 4 Hydrogen (Medium)",
    "Gemini 4 Hydrogen (High)",
    "Gemini 4 Hydrogen (XHigh)",
    "Orchestrator (Neon)",
    "Orchestrator (Carbon)",
    "Claude Opus 5.5 (Low)",
    "Claude Opus 5.5 (Medium)",
    "Claude Opus 5.5 (High)",
    "Claude Sonnet 5.5 (Low)",
    "Claude Sonnet 5.5 (Medium)",
    "Claude Sonnet 5.5 (High)",
)


class Agy:
    """Runs a station headless in Antigravity, under a time cap. The settings
    file names it "agy", and a station's model is one of `MODELS`."""

    name = "agy"

    def __init__(self, limits: dict):
        """Set the harness up from its block in the settings file. `harness.get`
        calls it for every station that names "agy".

        Args:
            limits: The block `{"time_cap_minutes": <minutes>}`, the longest
                one station run may take. A whole or decimal number.

        Returns:
            None.

        Raises:
            ValueError: `time_cap_minutes` is missing, is not a number, or is
                not above zero. The message names the key.
        """
        raise NotImplementedError

    def installed(self) -> bool:
        """Say whether `agy` is on PATH. The settings check calls it before
        the first station. Runs nothing.

        Returns:
            True when the command is there.
        """
        raise NotImplementedError

    def run(self, model: str, prompt: str) -> RunResult:
        """Run one station headless in `agy`, in the current directory, and wait
        for it. The orchestrator calls it on the station's turn. The session
        edits, commits and pushes as the station's skill says, under this
        harness's own allow and deny lists.

        Args:
            model: One of `MODELS`.
            prompt: The station prompt, as `session.prompt` builds it.

        Returns:
            The session's final message beside every distinct call it asked for
            on neither list, first asked first. The message is "" when the
            session crashed or hit its time cap.

        Raises:
            HarnessHalt: `agy` rejected `model`. Its evidence is the error line
                `agy` printed.
        """
        raise NotImplementedError
