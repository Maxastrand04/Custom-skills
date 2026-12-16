"""One headless station session: its prompt and the result block it ends with."""

import os
import re
from pathlib import Path

from lib.permissions import INSTALLED_COMMIT_TOOL
from commit import LEGS

_PROMPT_FILE = Path(__file__).parent.parent / "subagent-prompt.md"
_BLOCK_KEYS = ("Station", "Result", "Step", "Commits", "Point", "Evidence", "Guess", "Options")


def prompt(station, issue, branch, step, answers, broken=()):
    """Build the prompt a headless station session starts with, from
    subagent-prompt.md. The orchestrator calls it for every station run.

    Args:
        station: The station's skill name, such as "refactor-ticket".
        issue: The ticket's issue number.
        branch: The ticket branch.
        step: The step a restart or retry continues from, or "" for a fresh start.
        answers: Every answer the user gave this station, oldest first.
        broken: The failing tests and `check: <name>` lines from a test-fold
            code-break halt, in its order, for a bounced refactor-ticket.
            Empty on every other run.

    Returns:
        The prompt text: the station's slash command, `Option: orchestrated`,
        then the Resume block when `step` or `answers` is set, then the Code
        break block when `broken` is set.
    """
    _, wrapper, resume, code_break = _PROMPT_FILE.read_text().split("\n---\n")
    for key, value in (("<station>", station), ("<N>", str(issue)), ("<branch>", branch),
                       ("<project root>", os.getcwd()), ("<commit tool>", INSTALLED_COMMIT_TOOL),
                       ("<legs>", _leg_sentence(station))):
        wrapper = wrapper.replace(key, value)
    parts = [wrapper.strip(), "Option: orchestrated"]
    if step or answers:
        head, answer = re.search(r"```\n(.*)\n(.*)\n```", resume, re.S).groups()
        parts.append("\n".join([head.replace("<Step>", step),
                                *(answer.replace("<answer>", a) for a in answers)]))
    if broken:
        head, item = re.search(r"```\n(.*)\n(.*?)\n```", code_break, re.S).groups()
        parts.append("\n".join([head, *(item.replace("<broken>", b) for b in broken)]))
    return "\n\n".join(parts)


def _leg_sentence(station):
    """The prompt's sentence naming the leg words `station` may commit with."""
    legs = ", ".join(f"`{leg}`" for leg in LEGS.get(station, ()))
    return f"Your leg words are {legs}." if legs else "You have no leg words, so you commit nothing."


def _block_start(lines):
    starts = [i for i, line in enumerate(lines) if re.match(r"\s*Station\s+\S", line)]
    if not starts or starts[-1] + len(_BLOCK_KEYS) > len(lines):
        return None
    return starts[-1]


def parse_block(text):
    """The last result block in `text` as a dict of its eight fields, or None."""
    lines = text.splitlines()
    start = _block_start(lines)
    if start is None:
        return None
    block = {}
    for key, line in zip(_BLOCK_KEYS, lines[start:]):
        match = re.match(rf"\s*{key}\s+(.*?)\s*$", line)
        if not match:
            return None
        block[key] = match.group(1)
    return block


def report_before_block(text):
    """Everything in `text` before its result block, trimmed."""
    lines = text.splitlines()
    start = _block_start(lines)
    return "\n".join(lines if start is None else lines[:start]).strip()
