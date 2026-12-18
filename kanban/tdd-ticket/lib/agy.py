"""The Antigravity harness: one headless `agy -p` station run."""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import time
from typing import NamedTuple

from lib import permissions
from lib.harness import HarnessHalt, RunResult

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

_SKILLS = permissions.SKILLS_DIR
_COMMIT_TOOL = permissions.INSTALLED_COMMIT_TOOL
_SCRIPTS = (_COMMIT_TOOL, f"{_SKILLS}/pr-ticket/ci.py", f"{_SKILLS}/helper-skill/ci.py")

# The commands a station may run, as the inside of agy's `command(...)` rule:
# leading words, or after `regex:` one pattern per word.
_COMMANDS = (
    "git status", "git log", "git diff", "git show", "git blame", "git branch",
    "git rev-list", "git rev-parse", "git fetch", "git ls-tree",
    "git add", "git checkout", "git restore", "git worktree", "git mv", "git rm",
    "gh issue view", "gh issue comment", "gh pr view", "gh pr list", "gh pr checks",
    "gh pr create", "gh pr comment", "gh pr edit", "gh pr ready", "gh pr reopen", "gh repo view",
    r"regex:gh api repos/[^/]+/[^/]+/issues/[^/]+/comments.*",
    r"regex:gh api -X GET repos/[^/]+/[^/]+/issues/[^/]+/comments.*",
    r"regex:gh api -X (GET|PATCH) repos/[^/]+/[^/]+/issues/comments/[^/]+",
    "python3 -m unittest", "python3 -m pytest", "pytest", "uv run pytest", "npm test",
    "npm run test", "pnpm test", "go test", "cargo test", "make test", "node --test",
    "npm run typecheck", "claude plugin test",
)

# Each denied command, with what a station does instead. A deny rule wins.
_USE_THE_TOOL = f"the commit tool, `python3 {_COMMIT_TOOL}`, which commits and pushes"
_DENIED_COMMANDS = {
    "git commit": _USE_THE_TOOL,
    "git push": _USE_THE_TOOL,
    "rm": "`git rm`",
}
_SECRET_FOLDERS = ("~/.ssh", "~/.aws", "~/.gnupg", "~/.config/gh")

# Resolved against the project and the home folder at run time.
_READABLE = (".", "/tmp", _SKILLS, "~/.claude/glossary.md")
_WRITABLE = (".", "/tmp")

# agy's own message for a call no rule covers. A deny rule's differs.
_UNLISTED = "user denied permission"
_REJECTED = "invalid model selection"
# How long past its own `--print-timeout` a process may take to exit.
_GRACE_SECONDS = 60


def _expand(path):
    return os.path.abspath(os.path.expanduser(path))


def _secret_paths():
    """The secret folders, and the project's `.env` files by name, since nobody
    has checked whether agy's path rules take a wildcard."""
    found = [os.path.join(root, name)
             for root, dirs, files in os.walk(os.getcwd())
             for name in (*dirs, *files) if name == ".env" or name.startswith(".env.")]
    return [*map(_expand, _SECRET_FOLDERS), _expand(".env"), *found]


def _outside_project(folders):
    """The `folders` a session could write to only because `agy` lets it write
    to every added folder."""
    project = os.path.realpath(".")
    return [folder for folder in folders
            if os.path.commonpath([project, folder]) not in (project, folder)]


def _settings(skill_folders):
    """The settings one session starts with, its allow and deny lists included."""
    commands = [*_COMMANDS,
                *(f"python3 {path}" for script in _SCRIPTS
                  for path in (script, os.path.expanduser(script)))]
    reads = [*map(_expand, _READABLE), *skill_folders]
    allow = [*(f"command({command})" for command in commands),
             *(f"read_file({path})" for path in reads),
             *(f"write_file({_expand(path)})" for path in _WRITABLE)]
    deny = [*(f"command({command})" for command in _DENIED_COMMANDS),
            *(f"read_file({path})" for path in _secret_paths()),
            *(f"write_file({path})" for path in _outside_project(skill_folders))]
    return {"toolPermission": "request-review", "permissions": {"allow": allow, "deny": deny}}


def _guidance():
    """The text telling a session what its lists allow."""
    scripts = [f"python3 {script}" for script in _SCRIPTS]
    plain = [c.removeprefix("regex:") for c in (*_COMMANDS, *scripts)]
    return "\n".join([
        "Nobody can approve a request in this session. Use only what is listed here.",
        "Run every command from the project root, one command per call.",
        "When a call is denied, reach the same end with another tool on these lists.",
        "", "Commands you may run, with any arguments after them:",
        *(f"- `{command}`" for command in plain),
        "", f"You may read the project, /tmp and {_SKILLS}. You may change the project and /tmp.",
        "", "Denied, each with what to use instead:",
        *(f"- `{command}`: use {instead}" for command, instead in _DENIED_COMMANDS.items()),
        "- secret locations and `.env` files: use nothing",
    ])


def _station_prompt(prompt):
    """`prompt` under the session's guidance and the path of its skill file,
    which `agy` must read in place of expanding the slash command (ADR-0036)."""
    parts = [_guidance()]
    station = re.search(r"^/([\w-]+)", prompt, re.M)
    if station:
        folder = f"{_SKILLS}/{station.group(1)}"
        parts.append(f"Your skill is `{folder}/SKILL.md`. Read that file and follow it. "
                     f"Its relative paths start from `{folder}`. Don't use another copy of the skill.")
    return "\n\n".join([*parts, prompt])


def _events(output):
    """The JSON objects in `stream-json` output, one per line."""
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


def _one_line(text):
    return " ".join(str(text).split())


def _unlisted_call(event):
    """The line naming the call on neither list that `event` reports, or None."""
    step = event.get("step_update") or {}
    info = step.get("tool_info") or {}
    if step.get("state") != "ERROR" or _UNLISTED not in (info.get("error") or {}).get("message", ""):
        return None
    given = info.get("parameters") or {}
    target = given.get("CommandLine") or given.get("Path") or next(iter(given.values()), "")
    return f"{info.get('name', '')}({_one_line(target)})"


class _Part(NamedTuple):
    """What one `agy` process left of a station run. A resumed run has several."""

    message: str = ""
    error: str = ""
    unlisted: tuple[str, ...] = ()
    conversation: str = ""

    def ended_early(self):
        """True when an unlisted call ended the session, so it can be resumed
        (ADR-0035). An empty message without such a call is a crash."""
        return bool(not self.message and self.unlisted and self.conversation)


def _read_part(proc):
    """The `_Part` a finished process printed, its message and conversation
    left empty when the process failed."""
    events = list(_events(proc.stdout))
    result = next((e["result"] for e in reversed(events) if e.get("result")), {})
    error = str(result.get("error") or "")
    unlisted = tuple(call for call in map(_unlisted_call, events) if call)
    if proc.returncode or result.get("status") != "SUCCESS":
        return _Part(error=error, unlisted=unlisted)
    return _Part(result.get("response") or "", error, unlisted, result.get("conversation_id") or "")


def _run_part(command, text, seconds):
    """Run one `agy` process on `text`, capped at `seconds`. One that can't
    start or never exits leaves an empty `_Part`."""
    try:
        proc = subprocess.run(
            [*command, "--print-timeout", f"{max(1, int(seconds * 1000))}ms", "--print", text],
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            timeout=seconds + _GRACE_SECONDS)
    except (OSError, ValueError, subprocess.SubprocessError):
        return _Part()
    return _read_part(proc)


def _command(model):
    """The `agy` command line every process of one station run shares."""
    skill_folders = [os.path.realpath(os.path.expanduser(folder))
                     for folder in permissions.added_dirs()]
    command = ["agy", "--model", model, "--mode", "accept-edits",
               "--disable-slash-commands", "--output-format", "stream-json",
               "--settings", json.dumps(_settings(skill_folders))]
    for folder in (*skill_folders, "/tmp"):
        command += ["--add-dir", folder]
    return command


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
        cap = limits.get("time_cap_minutes") if isinstance(limits, dict) else None
        if isinstance(cap, bool) or not isinstance(cap, (int, float)) or not 0 < cap < math.inf:
            raise ValueError(f"time_cap_minutes must be a number above zero, not {cap!r}")
        self._seconds = cap * 60

    def installed(self) -> bool:
        """Say whether `agy` is on PATH. The settings check calls it before
        the first station. Runs nothing.

        Returns:
            True when the command is there.
        """
        return shutil.which("agy") is not None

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
        command = _command(model)
        deadline = time.monotonic() + self._seconds
        denied = {}
        text, resume = _station_prompt(prompt), []
        while (left := deadline - time.monotonic()) > 0:
            part = _run_part([*command, *resume], text, left)
            if _REJECTED in part.error:
                raise HarnessHalt(f"agy rejected the model {model}", _one_line(part.error))
            denied.update(dict.fromkeys(part.unlisted))
            if part.message:
                return RunResult(part.message, tuple(denied))
            if not part.ended_early():
                break
            resume = ["--conversation", part.conversation]
            text = (f"The call {part.unlisted[-1]} was denied. Don't ask for it again. Reach the same "
                    "end with a tool on your lists and finish the station.")
        return RunResult("", tuple(denied))
