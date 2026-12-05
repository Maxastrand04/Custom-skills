"""The tdd-ticket orchestrator: a fixed sequence of headless station runs.

`tdd-ticket` runs `gate` before any model work, runs the architect grill with
the user, then runs `run` in the background and relays whatever it ends on.
Nothing here answers a halt. See ADR-0014, ADR-0015 and ADR-0016.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

_GRILLED_ROUTE = [("implement-ticket", "sonnet"), ("refactor-ticket", "opus"),
                  ("unit-test-ticket", "sonnet"), ("pr-ticket", "sonnet")]
_ROUTES = {
    "medium": _GRILLED_ROUTE,
    "major": _GRILLED_ROUTE,
    "minor": [("execute-ticket", "sonnet"), ("review-diff", "opus"), ("pr-ticket", "sonnet")],
}
_RETRY_MODEL = {"sonnet": "opus", "opus": "opus"}
_BUDGET_USD = "5"
# What a headless station may do without asking. Anything else is denied, and the
# station halts naming it. A repo with another test command allows it in its own
# .claude/settings.json, which the session also reads.
_ALLOWED_TOOLS = (
    # Skills and pr-ticket's fresh subagent.
    "Skill", "Agent",
    # Code in the project, and comment bodies written outside it.
    "Edit(./**)", "Write(./**)", "Edit(//tmp/**)", "Write(//tmp/**)",
    # Reading git.
    "Bash(git status:*)", "Bash(git log:*)", "Bash(git diff:*)", "Bash(git show:*)",
    "Bash(git blame:*)", "Bash(git branch:*)", "Bash(git rev-list:*)", "Bash(git rev-parse:*)",
    "Bash(git fetch:*)",
    # Writing git, on the ticket branch.
    "Bash(git add:*)", "Bash(git commit:*)", "Bash(git push:*)", "Bash(git checkout:*)",
    "Bash(git restore:*)", "Bash(git worktree:*)",
    # The ticket and its PR. No `gh api`, no merge, no close.
    "Bash(gh issue view:*)", "Bash(gh issue comment:*)", "Bash(gh pr view:*)",
    "Bash(gh pr list:*)", "Bash(gh pr checks:*)", "Bash(gh pr create:*)",
    "Bash(gh pr comment:*)", "Bash(gh pr edit:*)", "Bash(gh pr ready:*)",
    "Bash(gh pr reopen:*)", "Bash(gh repo view:*)",
    # Common test runners.
    "Bash(python3 -m unittest:*)", "Bash(python3 -m pytest:*)", "Bash(pytest:*)",
    "Bash(uv run pytest:*)", "Bash(npm test:*)", "Bash(npm run test:*)", "Bash(pnpm test:*)",
    "Bash(go test:*)", "Bash(cargo test:*)", "Bash(make test:*)",
)
# Deny wins over allow, so these cut the dangerous forms out of `git push:*` and `git checkout:*`.
_DISALLOWED_TOOLS = ("Bash(git push --force:*)", "Bash(git push -f:*)",
                     "Bash(git push --force-with-lease:*)", "Bash(git push --delete:*)",
                     "AskUserQuestion")
_CI_POLL_SECONDS = 30
_CI_TIMEOUT_SECONDS = 30 * 60
_NO_CHECKS_MESSAGE = "no checks reported"
_USAGE = ("usage: orchestrator.py gate <ticket> [--branch <branch>]\n"
          "       orchestrator.py run <issue> <branch> <level> "
          "[--resume <station> <step> <model>] [--answer <text>]...")
_PROMPT_FILE = Path(__file__).with_name("subagent-prompt.md")
_BLOCK_KEYS = ("Station", "Result", "Step", "Commits", "Point", "Evidence", "Guess", "Options")

# Per station: (leg words it must write, leg words it may write).
_STATION_LEGS = {
    "implement-ticket": ({"implement green"}, {"implement green"}),
    "refactor-ticket": ({"refactor"}, {"refactor", "regression", "spec gap", "module halt"}),
    "unit-test-ticket": ({"tidy and fold"}, {"tidy and fold"}),
    "execute-ticket": ({"red", "green"}, {"start", "red", "green", "refactor"}),
    "review-diff": (set(), {"work before review", "smells and records", "spec drift"}),
}
_RECORD_WRITERS = {"refactor-ticket", "review-diff", "execute-ticket"}
# Leg words on a branch's newest commit, to the phrase and station `gate` reports.
_LEG_LABELS = {
    "architect red": ("red", "architect-ticket"),
    "implement green": ("green", "implement-ticket"),
    "refactor": ("refactor", "refactor-ticket"),
    "regression": ("regression", "refactor-ticket"),
    "spec gap": ("spec gap", "refactor-ticket"),
    "module halt": ("module halt", "refactor-ticket"),
    "tidy and fold": ("tidy and fold", "unit-test-ticket"),
    "red": ("red", "execute-ticket"),
    "green": ("green", "execute-ticket"),
    "work before review": ("work before review", "review-diff"),
    "smells and records": ("smells and records", "review-diff"),
    "spec drift": ("spec drift", "review-diff"),
}


def _git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True)


def _gh(*args):
    return subprocess.run(["gh", *args], capture_output=True, text=True)


def _first_line(text):
    return (text.strip().splitlines() or [""])[0]


def _ticket_number(ticket):
    match = re.fullmatch(r"#?(\d+)", ticket) or re.fullmatch(
        r"https://github\.com/[^/]+/[^/]+/issues/(\d+)/?", ticket)
    if not match:
        raise ValueError(f"not an issue reference: {ticket!r}")
    return int(match.group(1))


def _branch_from_ticket(body, title, number):
    section = re.search(r"^## Branch\s*$(.*?)(?=^## |\Z)", body, re.M | re.S)
    code = section and re.search(r"`([^`]+)`", section.group(1))
    if code:
        return re.sub(r"<[^>]*>", str(number), code.group(1), count=1)
    slug = re.sub(r"[^a-z0-9]+", "-", re.sub(r"^\w+:\s*", "", title).lower()).strip("-")
    return f"{number}-{slug}"


def _block_start(lines):
    starts = [i for i, line in enumerate(lines) if re.match(r"\s*Station\s+\S", line)]
    if not starts or starts[-1] + len(_BLOCK_KEYS) > len(lines):
        return None
    return starts[-1]


def _parse_block(text):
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


def _report_before_block(text):
    lines = text.splitlines()
    start = _block_start(lines)
    return "\n".join(lines if start is None else lines[:start]).strip()


def _is_test_path(path):
    parts = path.split("/")
    if any(p in ("test", "tests", "__tests__") for p in parts[:-1]):
        return True
    return any(fnmatch.fnmatch(parts[-1], pat)
               for pat in ("test_*", "*_test.*", "*.test.*", "*.spec.*"))


def _open_pr(branch):
    proc = _gh("pr", "list", "--head", branch, "--state", "open", "--json", "number,url")
    prs = json.loads(proc.stdout) if proc.returncode == 0 and proc.stdout.strip() else []
    return prs[0] if prs else None


def _default_branch():
    """The repo's default branch name. Raises RuntimeError naming the failed `gh` call."""
    proc = _gh("repo", "view", "--json", "defaultBranchRef")
    if proc.returncode:
        raise RuntimeError(f"gh repo view failed: {_first_line(proc.stderr)}")
    return json.loads(proc.stdout)["defaultBranchRef"]["name"]


def _fetch_head(branch):
    """The commit `origin/<branch>` points at, or the default branch's when the branch
    doesn't exist yet, as on a minor ticket before execute-ticket opens it."""
    _git("fetch", "-q", "origin")
    proc = _git("rev-parse", "--verify", "-q", f"origin/{branch}")
    if proc.returncode == 0:
        return proc.stdout.strip()
    return _git("rev-parse", f"origin/{_default_branch()}").stdout.strip()


def _finished_checks(pr_number):
    """Every CI check on the PR's head commit once none is pending, or [] when it has none.
    Raises RuntimeError naming the failed `gh` call, or when a check is still pending after the timeout."""
    deadline = time.monotonic() + _CI_TIMEOUT_SECONDS
    while True:
        proc = _gh("pr", "checks", str(pr_number), "--json", "name,state,bucket")
        if not proc.stdout.strip():
            if _NO_CHECKS_MESSAGE in proc.stderr:
                return []
            raise RuntimeError(f"gh pr checks failed: {_first_line(proc.stderr)}")
        checks = json.loads(proc.stdout)
        if not any(check["bucket"] == "pending" for check in checks):
            return checks
        if time.monotonic() >= deadline:
            raise RuntimeError(f"CI still pending after {_CI_TIMEOUT_SECONDS // 60} minutes")
        time.sleep(_CI_POLL_SECONDS)


def _session(model, prompt):
    """One headless station run. Returns its final message, or "" when it crashed or spent its cap."""
    try:
        proc = subprocess.run(
            ["claude", "-p", "--model", model, "--max-budget-usd", _BUDGET_USD,
             "--allowedTools", *_ALLOWED_TOOLS, "--disallowedTools", *_DISALLOWED_TOOLS,
             "--output-format", "json"],
            input=prompt, capture_output=True, text=True)
        return json.loads(proc.stdout).get("result") or ""
    except (OSError, ValueError, AttributeError):
        return ""


def _prompt(station, issue, branch, step, answers):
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


def _halt(station, model, point, step="", evidence="", options=""):
    return Outcome(status="halt", station=station, step=step, point=point,
                   evidence=evidence, options=options, model=model)


def _block_halt(station, model, block):
    return _halt(station, model, block["Point"], block["Step"], block["Evidence"], block["Options"])


def _run_command(args):
    try:
        issue = int(args[0])
    except ValueError:
        print(_USAGE, file=sys.stderr)
        return 2
    branch, level = args[1], args[2]
    resume_args, answers = None, []
    i = 3
    while i < len(args):
        if args[i] == "--resume" and resume_args is None and i + 3 < len(args):
            resume_args = args[i + 1:i + 4]
            i += 4
        elif args[i] == "--answer" and i + 1 < len(args):
            answers.append(args[i + 1])
            i += 2
        else:
            print(_USAGE, file=sys.stderr)
            return 2
    if answers and resume_args is None:
        print(_USAGE, file=sys.stderr)
        return 2
    if resume_args and (resume_args[0] not in [station for station, _ in _ROUTES.get(level, [])]
                        or resume_args[2] not in _RETRY_MODEL):
        print(_USAGE, file=sys.stderr)
        return 2
    resume = None
    if resume_args:
        resume = Resume(station=resume_args[0], step=resume_args[1], answers=tuple(answers),
                        model=resume_args[2])
    outcome = run(issue, branch, level, resume)
    rows = [("PR", outcome.pr_url), ("Station", outcome.station), ("Step", outcome.step),
            ("Point", outcome.point), ("Evidence", outcome.evidence),
            ("Options", outcome.options), ("Model", outcome.model)]
    print(f"{'Status':<10}{outcome.status}")
    for name, value in rows:
        if value:
            print(f"{name:<10}{value}")
    if outcome.report:
        print(outcome.report)
    return {"done": 0, "stop": 1, "halt": 3, "not minor": 4}[outcome.status]


@dataclass(frozen=True)
class Gate:
    """What `gate` found about one ticket.

    `stop` is None when the ticket may go ahead. Otherwise it is the one line
    `tdd-ticket` prints before stopping, and `level` and `branch` may be empty.
    """

    issue: int
    level: str  # "minor", "medium" or "major", from the effort: label
    branch: str  # "<N>-<slug>"
    stop: str | None


def gate(ticket: str, branch: str | None = None) -> Gate:
    """Check a ticket from GitHub and git, before any model runs.

    `ticket` is `42`, `#42` or a GitHub issue URL. `branch` is the branch the
    user named, or None to take `<N>-<slug>` from the ticket's `## Branch`
    section, falling back to a slug of the title.

    Reads the issue with `gh`, the branch's ticket PR with `gh`, and the
    branch with `git` against `origin`. Changes nothing anywhere.

    Returns a Gate whose `stop` is one of these lines, checked in this order,
    or None when every check passes:

    - `This ticket is labelled trivial because no test covers it. Run a supervised session instead.`
    - `#<N> has no effort label. Label it per ticket-shapes.md and start again.`
    - `#<N> is a question ticket. Nothing to implement.`
    - `The PR for <branch> merged as #<PR>. More work needs a new ticket and branch.`
    - `#<N>'s branch already reached <leg>. tdd-ticket doesn't resume an interrupted run.`,
      when the branch carries any commit after its `chore: #<N> start`
      commit, with <leg> read from the newest commit's leg words.

    A missing branch, or one holding only its start commit, passes.
    A failed `gh` or `git` call is a stop too, its line naming the command
    and its first line of stderr.

    Raises ValueError when `ticket` is none of the three reference forms.
    """
    number = _ticket_number(ticket)

    def stopped(line):
        return Gate(issue=number, level="", branch="", stop=line)

    proc = _gh("issue", "view", str(number), "--json", "number,title,body,labels")
    if proc.returncode:
        return stopped(f"gh issue view {number} failed: {_first_line(proc.stderr)}")
    issue = json.loads(proc.stdout)
    body, title = issue.get("body") or "", issue.get("title") or ""
    efforts = [label["name"].split(":", 1)[1] for label in issue.get("labels", [])
               if label["name"].startswith("effort:")]
    if "trivial" in efforts:
        return stopped("This ticket is labelled trivial because no test covers it. "
                       "Run a supervised session instead.")
    level = next((e for e in efforts if e in ("minor", "medium", "major")), "")
    if not level:
        return stopped(f"#{number} has no effort label. Label it per ticket-shapes.md and start again.")
    if re.search(r"^## Question\b", body, re.M) and not re.search(r"^## Spec\b", body, re.M):
        return stopped(f"#{number} is a question ticket. Nothing to implement.")

    if branch is None:
        branch = _branch_from_ticket(body, title, number)
    proc = _gh("pr", "list", "--head", branch, "--state", "all", "--json", "number,state,url")
    if proc.returncode:
        return stopped(f"gh pr list failed: {_first_line(proc.stderr)}")
    prs = json.loads(proc.stdout)
    if not any(pr["state"] == "OPEN" for pr in prs):
        for pr in prs:
            if pr["state"] == "MERGED":
                return stopped(f"The PR for {branch} merged as #{pr['number']}. "
                               "More work needs a new ticket and branch.")
        for pr in prs:
            if pr["state"] == "CLOSED":
                return stopped(f"The PR for {branch} was closed as #{pr['number']}. "
                               "Reopen it or start a new ticket branch.")

    proc = _git("fetch", "-q", "origin")
    if proc.returncode:
        return stopped(f"git fetch failed: {_first_line(proc.stderr)}")
    if _git("rev-parse", "--verify", "-q", f"origin/{branch}").returncode:
        return Gate(issue=number, level=level, branch=branch, stop=None)
    proc = _git("log", "--format=%s", f"origin/{branch}")
    if proc.returncode:
        return stopped(f"git log failed: {_first_line(proc.stderr)}")
    subjects = proc.stdout.splitlines()
    start = f"chore: #{number} start"
    if start in subjects and subjects.index(start) > 0:
        match = re.match(rf"\w+: #{number} (.+)$", subjects[0])
        label = _LEG_LABELS.get(match.group(1)) if match else None
        leg = f"{label[0]}, by `{label[1]}`" if label else "an unknown leg"
        return stopped(f"#{number}'s branch already reached {leg}. "
                       "tdd-ticket doesn't resume an interrupted run.")
    return Gate(issue=number, level=level, branch=branch, stop=None)


@dataclass(frozen=True)
class Resume:
    """Where a restarted run picks up, copied from the halt it follows.

    `answers` holds every answer the user gave this station in this ticket's
    run, oldest first. `model` is the model the halt named for the restart.
    """

    station: str
    step: str
    answers: tuple[str, ...]
    model: str


@dataclass(frozen=True)
class Outcome:
    """How a `run` ended.

    `status` is one of:

    - "done": every station passed and pr-ticket reached its report.
      `pr_url` is the ticket PR. `report` is pr-ticket's closing lines,
      `Branch` to `Reviewer`, verbatim, which the wrapper prints as they are.
    - "halt": a station needs the user. `station`, `step`, `point`,
      `evidence` and `options` come from the station's result block, or
      describe the failed validation. `model` is the model a restart runs on.
      The wrapper asks the user, then calls `run` again with a Resume built
      from these fields and the answer.
    - "not minor": `execute-ticket` halted, so the ticket needs a grill.
      `point` and `evidence` come from its result block. Not restartable.
    - "stop": the run can't start. `point` is the one line to print.
      Not restartable.

    Fields that don't apply to a status are empty strings.
    """

    status: str
    pr_url: str = ""
    station: str = ""
    step: str = ""
    point: str = ""
    evidence: str = ""
    options: str = ""
    model: str = ""
    report: str = ""


def run(issue: int, branch: str, level: str, resume: Resume | None = None) -> Outcome:
    """Run every station after the grill for one ticket, in order, headless.

    `level` picks the route, each station on its own model:

    - "medium" and "major": implement-ticket (sonnet), refactor-ticket (opus),
      unit-test-ticket (sonnet), then pr-ticket (sonnet).
    - "minor": execute-ticket (sonnet), review-diff (opus), then pr-ticket
      (sonnet).

    Each station runs as one `claude -p` session on its model, with a spending
    cap, invoking the station through the Skill tool with the line
    `Option: orchestrated`. After each station but pr-ticket, `validate`
    checks the branch. A station that fails validation reruns once, on opus,
    at the step its result block named. A second failure ends the run as a
    "halt" whose `model` is opus.

    A station's own halt is a hard stop and ends the run as a "halt" whose
    `model` is the station's own, except on the minor route, where any
    `execute-ticket` halt ends it as "not minor". A head commit with no CI
    checks ends it as a "halt" without a retry.

    On "medium" and "major", with no `resume`, the run first checks that
    `origin/<branch>` ends in this ticket's `architect red` commit, and ends
    as "stop" before any station when it doesn't.

    With `resume`, the run skips the stations before `resume.station`, starts
    that station at `resume.step` on `resume.model` with every answer in its
    prompt, and carries on with the rest of the route as normal.

    The run posts nothing on GitHub itself and reads no decision note. It
    writes no state file. Never raises for a station's failure; a crash, a
    missing result block or a spent cap is a failed validation.
    """
    if level not in _ROUTES:
        return Outcome(status="stop", point=f"Unknown level {level!r}. Use minor, medium or major.")
    proc = _git("fetch", "-q", "origin")
    if proc.returncode:
        return Outcome(status="stop", point=f"git fetch failed: {_first_line(proc.stderr)}")
    if resume is None and level != "minor":
        head = _git("log", "-1", "--format=%s", f"origin/{branch}").stdout.strip()
        if not re.fullmatch(rf"\w+: #{issue} architect red", head):
            return Outcome(status="stop",
                           point=f"origin/{branch} doesn't end in #{issue}'s architect red commit. "
                                 "Run /architect-ticket first.")

    route = _ROUTES[level]
    first = [station for station, _ in route].index(resume.station) if resume else 0
    for index in range(first, len(route)):
        station, model = route[index]
        resumed = resume is not None and index == first
        step = resume.step if resumed else ""
        answers = resume.answers if resumed else ()
        if resumed:
            model = resume.model
        attempt = 0
        while True:
            attempt += 1
            before = _fetch_head(branch)
            result = _session(model, _prompt(station, issue, branch, step, answers))
            block = _parse_block(result)

            if station == "pr-ticket":
                if block is None:
                    return _halt(station, model, "pr-ticket left no result block")
                if block["Result"] != "green":
                    return _block_halt(station, model, block)
                pr = _open_pr(branch)
                return Outcome(status="done", pr_url=pr["url"] if pr else "",
                               report=_report_before_block(result))

            verdict = validate(station, issue, branch, before, result)
            if block and block["Result"] == "halt" and not verdict.failures:
                if level == "minor" and station == "execute-ticket":
                    return Outcome(status="not minor", point=block["Point"], evidence=block["Evidence"])
                return _block_halt(station, model, block)
            if verdict.no_checks:
                return _halt(station, model, "the ticket PR's head commit has no CI checks")
            if not verdict.failures:
                break
            if attempt == 1:
                step = block["Step"] if block else ""
                model = _RETRY_MODEL[model]
                continue
            return _halt(station, model, f"{station} failed validation twice",
                         step=block["Step"] if block else "", evidence="; ".join(verdict.failures))
    return Outcome(status="stop", point="the route ended without a pr-ticket report")


@dataclass(frozen=True)
class Validation:
    """What `validate` found. The station passed when `failures` is empty and
    `no_checks` is False.

    `failures` holds one line per failed check, in the order checked.
    `no_checks` is True when the head commit has no CI checks at all, which
    `run` ends as a halt rather than a retry.
    """

    failures: tuple[str, ...]
    no_checks: bool


def validate(station: str, issue: int, branch: str, before: str, result: str) -> Validation:
    """Check what one station left behind, from git, GitHub and its result.

    `before` is the commit `origin/<branch>` pointed at when the station
    started. `result` is the session's final message, or "" when it crashed
    or spent its cap.

    Checks, in this order:

    1. **Result block.** `result` ends with the eight-line block from
       `subagent-prompt.md`, its `Station` line names `station`, and its
       `Result` line is `green` or `halt`. A well-formed `halt` block passes
       here and skips every later check, since `run` treats it as a hard stop.
    2. **Commits.** Fetches `origin`. Every commit in `before..origin/<branch>`
       has the subject `<type>: #<issue> <leg words>` with leg words the
       station may write, and the station's required commits are among them:

       - implement-ticket: requires `implement green`.
       - refactor-ticket: requires `refactor`; may also write `regression`,
         `spec gap` and `module halt`.
       - unit-test-ticket: requires `tidy and fold`.
       - execute-ticket: requires `red` and `green`; may also write `start`,
         when it opened the branch, and `refactor`.
       - review-diff: requires none; may write `work before review`,
         `smells and records` and `spec drift`.

       A commit on the local branch but not on `origin` fails this check.
    3. **CI.** Waits for every check on the ticket PR's head commit to finish.
       Any check that ends in anything but success or skipped fails, and so
       does a check still pending after 30 minutes. No
       checks at all sets `no_checks` and adds no failure line.
    4. **Records.** No file under `docs/adr/` or `docs/pcr/` changed in
       `before..origin/<branch>`, except a new ADR carrying `**Status:** found`
       written by refactor-ticket, review-diff or execute-ticket.
    5. **Base tests.** No file deleted in `before..origin/<branch>` that
       exists on the repo's default branch and is a test file: under a
       `test`, `tests` or `__tests__` directory, or named `test_*`, `*_test.*`,
       `*.test.*` or `*.spec.*`. A test removed from inside a file that stays
       is not caught.

    Raises ValueError for a station not listed above.
    """
    if station not in _STATION_LEGS:
        raise ValueError(f"no validation for station {station!r}")
    failures = []
    block = _parse_block(result)
    if block is None:
        failures.append("no result block in the final message")
    elif block["Station"] != station:
        failures.append(f"result block names {block['Station']}, not {station}")
    elif block["Result"] not in ("green", "halt"):
        failures.append(f"result block says {block['Result']!r}, not green or halt")
    elif block["Result"] == "halt":
        return Validation(failures=(), no_checks=False)

    proc = _git("fetch", "-q", "origin")
    if proc.returncode:
        failures.append(f"git fetch failed: {_first_line(proc.stderr)}")
    required, allowed = _STATION_LEGS[station]
    subjects = _git("log", "--reverse", "--format=%s", f"{before}..origin/{branch}").stdout.splitlines()
    legs = set()
    for subject in subjects:
        match = re.fullmatch(rf"\w+: #{issue} (.+)", subject)
        if match and match.group(1) in allowed:
            legs.add(match.group(1))
        else:
            failures.append(f"commit {subject!r} is not one {station} writes")
    failures.extend(f"no commit for {leg!r}" for leg in sorted(required - legs))

    no_checks = False
    pr = _open_pr(branch)
    if pr is None:
        failures.append(f"no open ticket PR for {branch}")
    else:
        try:
            checks = _finished_checks(pr["number"])
        except RuntimeError as error:
            failures.append(str(error))
        else:
            no_checks = not checks
            failures.extend(f"CI check {check['name']} ended {check['state'].lower()}"
                            for check in checks if check["bucket"] not in ("pass", "skipping"))

    changes = _git("diff", "--no-renames", "--name-status", before, f"origin/{branch}").stdout.splitlines()
    deleted = []
    for change in changes:
        status, path = change.split("\t", 1)
        if path.startswith("docs/pcr/"):
            failures.append(f"{path} changed; a PCR belongs to the user")
        elif path.startswith("docs/adr/"):
            found = (status == "A" and station in _RECORD_WRITERS
                     and "**Status:** found" in _git("show", f"origin/{branch}:{path}").stdout)
            if not found:
                failures.append(f"{path} changed without the found status from a record writer")
        if status == "D":
            deleted.append(path)

    try:
        default = _default_branch()
    except RuntimeError as error:
        failures.append(str(error))
    else:
        for path in deleted:
            if _is_test_path(path) and _git("cat-file", "-e", f"origin/{default}:{path}").returncode == 0:
                failures.append(f"deleted base test {path}")

    return Validation(failures=tuple(failures), no_checks=no_checks)


def main(argv: list[str]) -> int:
    """The command line `tdd-ticket` calls, `python3 orchestrator.py ...`.

    Two subcommands:

    - `gate <ticket> [--branch <branch>]` calls `gate`. On a pass it prints
      `<level> <branch>` and returns 0. On a stop it prints the stop line and
      returns 1.
    - `run <issue> <branch> <level> [--resume <station> <step> <model>]
      [--answer <text>]...` calls `run`. Each `--answer` is one earlier answer
      for the resumed station, oldest first, and needs `--resume`.

    `run` prints the Outcome as aligned `Name      value` lines, `Status`
    first, then every non-empty field among `PR`, `Station`, `Step`, `Point`,
    `Evidence`, `Options` and `Model`, then `report` verbatim. It returns
    0 for "done", 1 for "stop", 3 for "halt" and 4 for "not minor".

    Bad arguments, including `--answer` without `--resume`, a `--resume`
    station not on the level's route and a `--resume` model other than
    sonnet or opus, print usage and
    return 2.
    """
    if argv[:1] == ["gate"] and (len(argv) == 2 or (len(argv) == 4 and argv[2] == "--branch")):
        try:
            found = gate(argv[1], argv[3] if len(argv) == 4 else None)
        except ValueError as error:
            print(error, file=sys.stderr)
            return 2
        if found.stop:
            print(found.stop)
            return 1
        print(f"{found.level} {found.branch}")
        return 0
    if argv[:1] == ["run"] and len(argv) >= 4:
        return _run_command(argv[1:])
    print(_USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
