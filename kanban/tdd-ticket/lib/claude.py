"""The Claude Code harness: one `claude -p` station run.

Its allow and deny lists and extra folders are in `lib/permissions.py`.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shutil
import subprocess

from lib import permissions
from lib.harness import HarnessHalt, RunResult

# The API error status `claude -p` reports for a model it rejects.
_MODEL_NOT_FOUND = 404

# Claude Code allows these in the project without a rule.
_PROJECT_READ_TOOLS = ("Read", "Glob", "Grep")

# Quoted and escaped text is matched first, so only a bare separator is captured.
_SHELL = re.compile(r"""'[^']*'|"(?:\\.|[^"\\])*"|\\.|(&&|\|\||[;|\n]|(?<![<>])&(?![>&]))""")


def _commands(line):
    """The simple commands a shell line chains together."""
    parts, start = [], 0
    for match in _SHELL.finditer(line):
        if match.group(1):
            parts.append(line[start:match.start()])
            start = match.end()
    parts.append(line[start:])
    return [part.strip() for part in parts if part.strip()]


def _covers(body, command):
    if body.endswith(":*"):
        prefix = body.removesuffix(":*")
        return command == prefix or command.startswith(prefix + " ")
    return fnmatch.fnmatchcase(command, body)


def _under(path, folder):
    path, folder = os.path.realpath(path), os.path.realpath(folder)
    return os.path.commonpath([path, folder]) == folder


def _session_tools():
    """The tools a session starts with, comma-joined for `--tools`: every tool
    an allow rule names, then the project read tools."""
    named = (permissions.parse_rule(rule)[0] for rule in permissions.ALLOWED_TOOLS)
    return ",".join(dict.fromkeys((*named, *_PROJECT_READ_TOOLS)))


def _listed(tool, tool_input):
    """True when a rule on the allow or deny list covers this request."""
    bodies = []
    for rule in (*permissions.ALLOWED_TOOLS, *permissions.DISALLOWED_TOOLS):
        name, body = permissions.parse_rule(rule)
        if name != tool:
            continue
        if body is None:
            return True
        bodies.append(body)
    if tool == "Bash":
        return all(any(_covers(body, command) for body in bodies)
                   for command in _commands(tool_input.get("command", "")))
    path = tool_input.get("file_path")
    return bool(path) and any(_under(path, permissions.rule_folder(body)) for body in bodies)


def _asked(denial):
    """One denied request as a line: the tool and what it was pointed at."""
    given = denial.get("tool_input") or {}
    target = next((given[key] for key in ("command", "file_path", "url") if given.get(key)), "")
    tool = denial.get("tool_name", "")
    return f"{tool}({' '.join(str(target).split())})" if target else tool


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
        budget = limits.get("budget_usd") if isinstance(limits, dict) else None
        if isinstance(budget, bool) or not isinstance(budget, (int, float)) or not budget > 0:
            raise ValueError(f"budget_usd must be a number above zero, not {budget!r}")
        self._budget = str(budget)

    def installed(self) -> bool:
        """True when `claude` is on PATH. Runs nothing."""
        return shutil.which("claude") is not None

    def run(self, model: str, prompt: str) -> RunResult:
        """One headless `claude -p` run of `prompt` on `model`, with the
        spending cap, `permissions.ADDED_DIRS` as added folders, and
        `permissions.ALLOWED_TOOLS` and `DISALLOWED_TOOLS` as its lists.
        Nothing asks for approval, so a tool on neither list is denied.

        The session starts with `permissions.guidance()` added to its system
        prompt, read fresh on every call. Its only tools are the built-in
        tools some rule in `ALLOWED_TOOLS` names, plus Read, Glob and Grep,
        which Claude Code allows in the project without a rule. It loads no
        MCP server, so no MCP tool reaches it, whatever the user's or the
        project's settings configure.

        Returns a RunResult. Its `message` is the session's final message,
        or "" when the session crashed or spent its cap. Its `denied` holds
        every distinct request in Claude's `permission_denials` that matches
        no rule in `ALLOWED_TOOLS` or `DISALLOWED_TOOLS`, first asked first,
        as `Tool(target)`. A Bash request counts as unlisted when any command
        it chains matches no rule. A request a rule in `DISALLOWED_TOOLS`
        denied, such as `rm`, is left out, since those rules steer a station
        to the allowed form. `denied` is () when Claude's output can't be
        read.

        Raises HarnessHalt when Claude rejects `model`, its point naming the
        model, its evidence Claude's error line, and its result "".
        """
        guidance = permissions.guidance(
            permissions.ALLOWED_TOOLS, permissions.DISALLOWED_TOOLS, permissions.READ_DIRS
        )
        try:
            proc = subprocess.run(
                ["claude", "-p", "--model", model, "--max-budget-usd", self._budget,
                 "--tools", _session_tools(),"--strict-mcp-config",
                 "--append-system-prompt", guidance,
                 *(arg for folder in permissions.ADDED_DIRS for arg in ("--add-dir", folder)),
                 "--allowedTools", *permissions.ALLOWED_TOOLS,
                 "--disallowedTools", *permissions.DISALLOWED_TOOLS,
                 "--output-format", "json", "--", prompt],
                stdin=subprocess.DEVNULL, capture_output=True, text=True)
            reply = json.loads(proc.stdout)
            result = reply.get("result") or ""
        except (OSError, ValueError, AttributeError):
            return ""
        if reply.get("is_error") and reply.get("api_error_status") == _MODEL_NOT_FOUND:
            raise HarnessHalt(f"Claude rejected the model {model}", " ".join(result.split()))
        unlisted = [_asked(denial) for denial in reply.get("permission_denials") or []
                    if not _listed(denial.get("tool_name", ""), denial.get("tool_input") or {})]
        if unlisted:
            raise HarnessHalt(f"tool denied: {', '.join(dict.fromkeys(unlisted))}", result=result)
        return result
