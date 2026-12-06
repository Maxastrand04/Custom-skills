"""One headless station session: its prompt, the `claude -p` run, and the result block it ends with."""

import json
import os
import re
import subprocess
from pathlib import Path

from lib.permissions import ADDED_DIRS, ALLOWED_TOOLS, DISALLOWED_TOOLS

_BUDGET_USD = "5"
_PROMPT_FILE = Path(__file__).parent.parent / "subagent-prompt.md"
_BLOCK_KEYS = ("Station", "Result", "Step", "Commits", "Point", "Evidence", "Guess", "Options")


def run(model, prompt):
    """One headless station run. Returns its final message, or "" when it crashed or spent its cap."""
    try:
        proc = subprocess.run(
            ["claude", "-p", "--model", model, "--max-budget-usd", _BUDGET_USD,
             *(arg for folder in ADDED_DIRS for arg in ("--add-dir", folder)),
             "--allowedTools", *ALLOWED_TOOLS, "--disallowedTools", *DISALLOWED_TOOLS,
             "--output-format", "json", "--", prompt],
            stdin=subprocess.DEVNULL, capture_output=True, text=True)
        return json.loads(proc.stdout).get("result") or ""
    except (OSError, ValueError, AttributeError):
        return ""


def prompt(station, issue, branch, step, answers):
    """The prompt from subagent-prompt.md, its placeholders filled."""
    _, wrapper, resume = _PROMPT_FILE.read_text().split("\n---\n")
    for key, value in (("<station>", station), ("<N>", str(issue)), ("<branch>", branch),
                       ("<project root>", os.getcwd())):
        wrapper = wrapper.replace(key, value)
    parts = [wrapper.strip(), "Option: orchestrated"]
    if step or answers:
        head, answer = re.search(r"```\n(.*)\n(.*)\n```", resume, re.S).groups()
        parts.append("\n".join([head.replace("<Step>", step),
                                *(answer.replace("<answer>", a) for a in answers)]))
    return "\n\n".join(parts)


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
