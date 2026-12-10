"""The tdd-ticket orchestrator: a fixed sequence of headless station runs.

`tdd-ticket` runs `gate` before any model work, then `setup`, runs the architect
grill with the user, then runs `run` in the background and relays whatever it ends on.
Nothing here answers a halt. See ADR-0014, ADR-0015 and ADR-0016.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import NamedTuple

from lib import github, harness, pane, session
from commit import LEGS  # on the path once `lib` is imported
from lib.harness import HarnessHalt
from lib.settings import SETTINGS_PATH, SettingsError, load

_GRILLED_ROUTE = ["implement-ticket", "refactor-ticket", "unit-test-ticket", "pr-ticket"]
_ROUTES = {
    "medium": _GRILLED_ROUTE,
    "major": _GRILLED_ROUTE,
    "minor": ["execute-ticket", "review-diff", "pr-ticket"],
}
# The ticket PR's draft body and decisions comment, as `ticket-pr.md` words them.
_DRAFT_NOTE = ("> *Draft. Development history for this ticket collects in the comments below. "
               "The description is rewritten when the branch is ready.*")
_DECISIONS_HEADING = "## Decisions"
_USAGE = ("usage: orchestrator.py gate <ticket> [--branch <branch>]\n"
          "       orchestrator.py setup <issue> <branch>\n"
          "       orchestrator.py run <issue> <branch> <level> [--acceptance <command>] "
          "[--resume <station> <step> <harness> <model>] [--answer <text>]...")

# How long validate lets an acceptance command run before killing it.
ACCEPTANCE_TIMEOUT_SECONDS = 30 * 60
# How long, and how often, an UNKNOWN mergeable state is read again.
MERGEABLE_TIMEOUT_SECONDS = 60
MERGEABLE_POLL_SECONDS = 10
_MERGE_TREE_CONFLICT_EXIT = 1
# What `git merge-base --is-ancestor` exits with when the commit is not one.
_NOT_ANCESTOR_EXIT = 1
# The step of every merge halt, so no station may use it. See ADR-0025.
_MERGE_STEP = "merge"
# The Point of a test-fold halt that bounces, and the refactor step and leg words it bounces to.
_CODE_BREAK_POINT = "code break"
_CODE_BREAK_STEP = "Code break"
_CODE_BREAK_LEG = "code break"
# The width `run` pads each printed field name to, so the values line up.
_NAME_WIDTH = 10
# How long, and how often, a just-pushed merge commit without checks is read again.
MERGE_CHECKS_TIMEOUT_SECONDS = 60
MERGE_CHECKS_POLL_SECONDS = 10

# The leg words each validated station must write. It may write any on its list.
_REQUIRED_LEGS = {
    "implement-ticket": {"implement green"},
    "refactor-ticket": set(),
    "unit-test-ticket": {"tidy and fold"},
    "execute-ticket": {"red", "green"},
    "review-diff": set(),
}
_RECORD_WRITERS = {"refactor-ticket", "review-diff", "execute-ticket"}
_ACCEPTANCE_STATIONS = {"implement-ticket", "refactor-ticket"}
# Leg words `gate` reports under a shorter phrase.
_LEG_PHRASES = {"architect red": "red", "implement green": "green"}
# Leg words on a branch's newest commit, to the phrase and station `gate` reports.
# Reversed, so a leg two stations share goes to the one listed first.
_LEG_LABELS = {leg: (_LEG_PHRASES.get(leg, leg), station)
               for station, legs in reversed(LEGS.items()) for leg in legs}


def _require_validated(station):
    """Raises ValueError when `validate` has no checks for `station`."""
    if station not in _REQUIRED_LEGS:
        raise ValueError(f"no validation for station {station!r}")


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


def _is_test_path(path):
    parts = path.split("/")
    if any(p in ("test", "tests", "__tests__") for p in parts[:-1]):
        return True
    return any(fnmatch.fnmatch(parts[-1], pat)
               for pat in ("test_*", "*_test.*", "*.test.*", "*.spec.*"))


class _Runner(NamedTuple):
    """The harness and model a station runs on."""

    harness: str
    model: str


def _halt(station, runner, point, step="", evidence="", options=""):
    """A halted Outcome. `runner` is the _Runner a restart runs on."""
    return Outcome(status="halt", station=station, step=step, point=point,
                   evidence=evidence, options=options, harness=runner.harness, model=runner.model)


def _restart_block(name, limits, settings):
    """The limits block of a restart's harness `name`: its entry in `limits`
    when the route names it, else its block in the `settings` file, or {}."""
    if name in limits:
        return limits[name]
    return json.loads(settings.read_text())["harnesses"].get(name, {})


def _block_halt(station, runner, block):
    return _halt(station, runner, block["Point"], block["Step"], block["Evidence"], block["Options"])


def _is_not_minor_halt(level, station, block):
    """True when a minor-route execute-ticket halt means the ticket needs a grill."""
    return level == "minor" and station == "execute-ticket" and block["Point"] != "tool denied"


def _broken_tests(block):
    """A code-break halt's Evidence as one item, or () when it names nothing.
    Never split, since a test name can hold a comma."""
    evidence = block["Evidence"].strip()
    return (evidence,) if evidence not in ("", "none") else ()


def _bounce_spent(issue, branch):
    """True when the branch already holds its code break commit, or when that
    can't be read, so the halt goes to the user. See ADR-0034."""
    try:
        github.fetch_head(branch)
        base = _base_branch(branch)
    except RuntimeError:
        return True
    proc = github.git("log", "--first-parent", "--no-merges", "--format=%s",
                      f"origin/{base}..origin/{branch}")
    marker = rf"\w+: #{issue} {_CODE_BREAK_LEG}"
    return proc.returncode != 0 or any(re.fullmatch(marker, s) for s in proc.stdout.splitlines())


def _pane_route(level):
    """The route at `level` as the ticket pane shows it: architect-ticket, which ran in the grill, first on medium and major."""
    route = _ROUTES[level]
    return route if level == "minor" else ["architect-ticket", *route]


def _checkout_problems(branch):
    """What keeps the current checkout from standing in for `origin/<branch>`."""
    problems = []
    if github.git("status", "--porcelain", "--untracked-files=no").stdout.strip():
        problems.append("uncommitted changes in the project root")
    head = github.git("rev-parse", "HEAD").stdout.strip()
    if head != github.git("rev-parse", f"origin/{branch}").stdout.strip():
        problems.append(f"HEAD is not origin/{branch}")
    return problems


def _acceptance_failures(branch, command):
    failures = _checkout_problems(branch)
    if failures:
        return failures
    code = _exit_code_within(command, ACCEPTANCE_TIMEOUT_SECONDS)
    if code is None:
        return [f"acceptance command still running after {ACCEPTANCE_TIMEOUT_SECONDS // 60} minutes"]
    return [f"acceptance command exited {code}"] if code else []


def _exit_code_within(command, seconds):
    """`command`'s exit code, run through the shell with its output discarded.

    None when it runs past `seconds`, after killing the shell and every
    process it started.
    """
    proc = subprocess.Popen(command, shell=True, start_new_session=True,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        return proc.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        return None


def _ci_check(branch):
    """The CI check's (failure lines, whether the head commit has no checks)."""
    pr = github.open_pr(branch)
    if pr is None:
        return [f"no open ticket PR for {branch}"], False
    try:
        checks = github.finished_checks(pr["number"])
    except RuntimeError as error:
        return [str(error)], False
    return [f"CI check {check['name']} ended {check['state'].lower()}"
            for check in checks if check["bucket"] not in ("pass", "skipping")], not checks


# shortcut: GitHub could still report the old head's checks right after the push,
# compare the PR's head commit if that ever happens.
def _merged_ci_check(branch):
    """`_ci_check` on a just-pushed merge, giving GitHub time to register its checks."""
    deadline = time.monotonic() + MERGE_CHECKS_TIMEOUT_SECONDS
    while True:
        failures, no_checks = _ci_check(branch)
        if not no_checks or time.monotonic() >= deadline:
            return failures, no_checks
        time.sleep(MERGE_CHECKS_POLL_SECONDS)


def _base_branch(branch):
    """The open ticket PR's base, else the default branch (ADR-0026).
    Raises RuntimeError naming the failed `gh` call."""
    proc = github.gh("pr", "list", "--head", branch, "--state", "open", "--json", "baseRefName")
    if proc.returncode:
        raise RuntimeError(f"gh pr list failed: {github.first_line(proc.stderr)}")
    prs = json.loads(proc.stdout)
    return prs[0]["baseRefName"] if prs else github.default_branch()


def _merge(issue, branch, base):
    """Merge `origin/<base>`, which `origin/<branch>` lacks, and push it.

    Returns the Validation that ends the check, or None when the push succeeded.
    """
    def halted(point, evidence=""):
        return Validation(failures=(), no_checks=False, merge_point=point, merge_evidence=evidence)

    problems = _checkout_problems(branch)
    if problems:
        return halted(problems[0])
    proc = github.git("merge", "--no-ff", "-m", f"chore: #{issue} merge {base}", f"origin/{base}")
    if proc.returncode:
        paths = github.git("diff", "--name-only", "--diff-filter=U").stdout.strip()
        github.git("merge", "--abort")
        if not paths:
            return halted(f"git merge of {base} failed", github.first_line(proc.stderr))
        commit = github.git("rev-parse", "--short", f"origin/{base}").stdout.strip()
        return halted(f"the ticket branch conflicts with {base} at {commit}", paths)
    proc = github.git("push", "-q", "origin", f"HEAD:refs/heads/{branch}")
    if proc.returncode:
        return _failed(f"git push failed: {github.first_line(proc.stderr)}")
    return None


def _failed(line):
    """A Validation failed by `line` alone."""
    return Validation(failures=(line,), no_checks=False)


def _station_changes(commits):
    """{path: status} across the station's own commits, netted per path."""
    log = github.git("log", "--reverse", "--first-parent", "--no-merges", "--no-renames",
                     "--name-status", "--format=", commits).stdout
    changes = {}
    for line in filter(None, log.splitlines()):
        status, path = line.split("\t", 1)
        earlier = changes.get(path)
        if earlier == "A" and status == "D":
            del changes[path]
        elif earlier != "A":
            changes[path] = "M" if earlier == "D" and status == "A" else status
    return changes


def _conflicting_base(branch):
    """The base branch the ticket PR conflicts with, or None when it doesn't.

    GitHub answers UNKNOWN while it is still computing, so that is read again
    for up to MERGEABLE_TIMEOUT_SECONDS.
    """
    deadline = time.monotonic() + MERGEABLE_TIMEOUT_SECONDS
    while True:
        proc = github.gh("pr", "view", branch, "--json", "baseRefName,mergeable")
        if proc.returncode:
            return None
        pr = json.loads(proc.stdout)
        state = pr.get("mergeable")
        if state != "UNKNOWN" or time.monotonic() >= deadline:
            return pr["baseRefName"] if state == "CONFLICTING" else None
        time.sleep(MERGEABLE_POLL_SECONDS)


def _conflicting_files(base, branch):
    """Conflicting paths between origin's base and branch, or empty evidence on failure."""
    if github.git("fetch", "origin", base).returncode:
        return ""
    merge = github.git("merge-tree", "--write-tree", "--name-only", "--no-messages",
                       f"origin/{base}", branch)
    if merge.returncode != _MERGE_TREE_CONFLICT_EXIT:
        return ""
    return "\n".join(merge.stdout.splitlines()[1:])


def _no_checks_halt(station, runner, branch, step=""):
    base = _conflicting_base(branch)
    if base:
        return _halt(station, runner, f"the ticket PR conflicts with {base}", step=step,
                     evidence=_conflicting_files(base, branch))
    return _halt(station, runner, "the ticket PR's head commit has no CI checks", step=step)


def _merge_halt(station, runner, verdict):
    """The halt at step `merge` for a verdict carrying a merge halt. See ADR-0025."""
    return _halt(station, runner, verdict.merge_point, step=_MERGE_STEP,
                 evidence=verdict.merge_evidence)


def _resume_at_merge(station, runner, issue, branch, acceptance):
    """None when the branch passes without a session, else the halt. See ADR-0025."""
    verdict = merge_base(station, issue, branch, acceptance)
    if verdict.merge_point:
        return _merge_halt(station, runner, verdict)
    if verdict.no_checks:
        return _no_checks_halt(station, runner, branch, step=_MERGE_STEP)
    if verdict.failures:
        return _halt(station, runner, f"{station} failed validation after the merge",
                     step=_MERGE_STEP, evidence="; ".join(verdict.failures))
    return None


def _checked(tool, *args):
    """The stdout of `github.git` or `github.gh`. Raises RuntimeError naming the failed command."""
    proc = tool(*args)
    if proc.returncode:
        command = f"gh {args[0]} {args[1]}" if tool is github.gh else f"git {args[0]}"
        raise RuntimeError(f"{command} failed: {github.first_line(proc.stderr)}")
    return proc.stdout


def _usage():
    print(_USAGE, file=sys.stderr)
    return 2


def _run_command(args):
    try:
        issue = int(args[0])
    except ValueError:
        return _usage()
    branch, level = args[1], args[2]
    resume_args, answers, acceptance = None, [], None
    i = 3
    while i < len(args):
        if args[i] == "--resume" and resume_args is None and i + 4 < len(args):
            resume_args = args[i + 1:i + 5]
            i += 5
        elif args[i] == "--answer" and i + 1 < len(args):
            answers.append(args[i + 1])
            i += 2
        elif args[i] == "--acceptance" and acceptance is None and i + 1 < len(args):
            acceptance = args[i + 1]
            i += 2
        else:
            return _usage()
    if ((level == "minor" and acceptance is not None)
            or (level in ("medium", "major") and not (acceptance and acceptance.strip()))
            or (answers and resume_args is None)):
        return _usage()
    resume = None
    if resume_args:
        station, step, resume_harness, model = resume_args
        if station not in _ROUTES.get(level, []) or not resume_harness or not model:
            return _usage()
        resume = Resume(station=station, step=step, answers=tuple(answers),
                        harness=resume_harness, model=model)
    outcome = run(issue, branch, level, resume, acceptance)
    rows = [("PR", outcome.pr_url), ("Station", outcome.station), ("Step", outcome.step),
            ("Point", outcome.point), ("Evidence", outcome.evidence),
            ("Options", outcome.options), ("Harness", outcome.harness), ("Model", outcome.model)]
    print(f"{'Status':<{_NAME_WIDTH}}{outcome.status}")
    for name, value in rows:
        if value:
            print(f"{name:<{_NAME_WIDTH}}{value}")
    for station, calls in outcome.denied.items():
        for call in calls:
            print(f"{'Denied':<{_NAME_WIDTH}}{station}: {call}")
    if outcome.report:
        print(outcome.report)
    return {"done": 0, "stop": 1, "halt": 3, "not minor": 4}[outcome.status]


@dataclass(frozen=True)
class Gate:
    """What `gate` found about one ticket, and whether it may go ahead."""

    issue: int
    level: str  # "minor", "medium" or "major", from the effort: label
    branch: str  # "<N>-<slug>"
    # None when the ticket may go ahead. Otherwise the one line `tdd-ticket`
    # prints before stopping, and `level` and `branch` may be empty.
    stop: str | None


def gate(ticket: str, branch: str | None = None) -> Gate:
    """Check a ticket from GitHub and git before any model runs, so a ticket
    that can't go ahead stops at no cost. Changes nothing anywhere.

    Args:
        ticket: `42`, `#42` or a GitHub issue URL.
        branch: The branch the user named, or None to take it from the
            ticket's `## Branch` section, else from a slug of its title.

    Returns:
        A Gate with the level and branch, its `stop` the line to print when
        the ticket can't go ahead.

    Raises:
        ValueError: `ticket` is none of the three reference forms.
    """
    number = _ticket_number(ticket)

    def stopped(line):
        return Gate(issue=number, level="", branch="", stop=line)

    proc = github.gh("issue", "view", str(number), "--json", "number,title,body,labels")
    if proc.returncode:
        return stopped(f"gh issue view {number} failed: {github.first_line(proc.stderr)}")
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
    proc = github.gh("pr", "list", "--head", branch, "--state", "all", "--json", "number,state,url")
    if proc.returncode:
        return stopped(f"gh pr list failed: {github.first_line(proc.stderr)}")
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

    proc = github.git("fetch", "-q", "origin")
    if proc.returncode:
        return stopped(f"git fetch failed: {github.first_line(proc.stderr)}")
    if github.git("rev-parse", "--verify", "-q", f"origin/{branch}").returncode:
        return Gate(issue=number, level=level, branch=branch, stop=None)
    proc = github.git("log", "--format=%s", f"origin/{branch}")
    if proc.returncode:
        return stopped(f"git log failed: {github.first_line(proc.stderr)}")
    subjects = proc.stdout.splitlines()
    start = f"chore: #{number} start"
    if start in subjects and subjects.index(start) > 0:
        match = re.match(rf"\w+: #{number} (.+)$", subjects[0])
        label = _LEG_LABELS.get(match.group(1)) if match else None
        leg = f"{label[0]}, by `{label[1]}`" if label else "an unknown leg"
        return stopped(f"#{number}'s branch already reached {leg}. "
                       "tdd-ticket doesn't resume an interrupted run.")
    return Gate(issue=number, level=level, branch=branch, stop=None)


def setup(issue: int, branch: str) -> str | None:
    """Open a ticket's branch, start commit, ticket PR and decisions comment
    on GitHub before any station runs. Reuses every piece that exists, so a
    retry duplicates nothing. Never touches the local checkout. See ADR-0023.

    Args:
        issue: The ticket's issue number, from `gate`.
        branch: The ticket branch, from `gate`.

    Returns:
        None when every piece is in place, else one line naming the failed
        command and the first line of its stderr.
    """
    try:
        _set_up(issue, branch)
    except RuntimeError as error:
        return str(error)
    return None


def _set_up(issue, branch):
    """`setup`'s steps. Raises RuntimeError with the line `setup` returns."""
    default = github.default_branch()
    _push_start_commit(issue, branch, default)
    ticket = json.loads(_checked(github.gh, "issue", "view", str(issue), "--json", "title,comments"))
    url = _open_ticket_pr(issue, branch, default, ticket["title"])

    link = f"Ticket PR: {url}"
    if not any(c["body"].strip() == link for c in ticket["comments"]):
        _checked(github.gh, "issue", "comment", str(issue), "--body", link)

    comments = json.loads(_checked(github.gh, "pr", "view", url, "--json", "comments"))["comments"]
    if not any(c["body"].splitlines()[:1] == [_DECISIONS_HEADING] for c in comments):
        _checked(github.gh, "pr", "comment", url, "--body", _DECISIONS_HEADING)


def _push_start_commit(issue, branch, default):
    """Give `origin/<branch>` its empty `chore: #<issue> start` commit, unless it holds one.

    Fetches origin with pruning first, so a branch deleted on origin counts
    as missing and the commit lands on `origin/<default>`. Never touches the
    local checkout. Raises RuntimeError naming the failed command.
    """
    _checked(github.git, "fetch", "-q", "--prune", "origin")
    exists = not github.git("rev-parse", "--verify", "-q", f"origin/{branch}").returncode
    parent = f"origin/{branch}" if exists else f"origin/{default}"
    start = f"chore: #{issue} start"
    if start in _checked(github.git, "log", "--format=%s", f"origin/{default}..{parent}").splitlines():
        return
    commit = _checked(github.git, "commit-tree", f"{parent}^{{tree}}", "-p", parent,
                      "-m", start, "-m", f"Issue: #{issue}").strip()
    _checked(github.git, "push", "-q", "origin", f"{commit}:refs/heads/{branch}")


def _open_ticket_pr(issue, branch, default, title):
    """The URL of `<branch>`'s open PR, opening a draft ticket PR titled `title` when none is.

    Raises RuntimeError naming the failed command.
    """
    prs = json.loads(_checked(github.gh, "pr", "list", "--head", branch,
                              "--state", "open", "--json", "number,url"))
    if prs:
        return prs[0]["url"]
    return _checked(github.gh, "pr", "create", "--draft", "--head", branch, "--base", default,
                    "--title", title,
                    "--body", f"{_DRAFT_NOTE}\n\nCloses #{issue}\n").strip().splitlines()[-1]


@dataclass(frozen=True)
class Resume:
    """Where a restarted run picks up, copied from the halt it follows."""

    station: str
    step: str
    answers: tuple[str, ...]  # every answer the user gave this station, oldest first
    # The harness and model the halt named, used for this station whatever
    # the settings file now says.
    harness: str  # a harness name, such as "claude"
    model: str  # spelled the way `harness` spells it


@dataclass(frozen=True)
class Outcome:
    """How a `run` ended, holding what `tdd-ticket` prints, and on a halt
    what it needs to restart the run. Fields that don't apply to a status are
    empty strings."""

    # "done": pr-ticket reached its report. "halt": a station needs the user,
    # and a restart can follow. "not minor": execute-ticket found the ticket
    # needs a grill. "stop": the run couldn't start. Neither of the last two
    # can be restarted.
    status: str
    pr_url: str = ""  # the ticket PR, on "done"
    # On "halt", from the station's result block or the failed check. On
    # "stop" and "not minor", `point` is the line to print.
    station: str = ""
    step: str = ""
    point: str = ""
    evidence: str = ""
    options: str = ""
    harness: str = ""  # what a restart after a "halt" runs on
    model: str = ""
    report: str = ""  # pr-ticket's closing lines, `Branch` to `Reviewer`, on "done"
    # On every status, per station in route order, each call neither of its
    # harness's lists covered, once, first asked first. Nothing else keeps them.
    denied: dict[str, tuple[str, ...]] = field(default_factory=dict)


def run(issue: int, branch: str, level: str, resume: Resume | None = None,
        acceptance: str | None = None, settings: Path = SETTINGS_PATH) -> Outcome:
    """Run every station after the grill for one ticket in route order, each
    in a headless session, and validate each. Ends on pr-ticket's report, a
    halt for the user, or a stop. Pushes base merges and sends progress to
    the ticket pane. See ADR-0015 and ADR-0034.

    Args:
        issue: The ticket's issue number.
        branch: The ticket branch.
        level: "minor", "medium" or "major", which picks the route.
        resume: Where a restart after a halt picks up, or None for a fresh run.
        acceptance: The command proven red on the architect commit, on
            "medium" and "major". None on "minor".
        settings: The settings file naming each station's harness and models.

    Returns:
        The Outcome the run ended on.
    """
    denied: dict[str, tuple[str, ...]] = {}
    outcome = _run(issue, branch, level, resume, acceptance, settings, denied)
    return replace(outcome, denied=denied)


def _run(issue, branch, level, resume, acceptance, settings, denied):
    """The body of `run`. Adds each station's unlisted calls to `denied` as
    they come in, so every way out of the route keeps them."""
    if level not in _ROUTES:
        return Outcome(status="stop", point=f"Unknown level {level!r}. Use minor, medium or major.")
    route = _ROUTES[level]
    try:
        config = load(level, route, settings)
    except SettingsError as error:
        return Outcome(status="stop", point=str(error))
    limits = dict(config.limits)
    if resume:
        limits[resume.harness] = _restart_block(resume.harness, limits, settings)
        try:
            installed = harness.get(resume.harness, limits[resume.harness]).installed()
        except KeyError:
            return Outcome(status="stop", point=f"Unknown harness {resume.harness!r}.")
        except ValueError as error:
            return Outcome(status="stop", point=f"{settings}: harness {resume.harness}: {error}")
        if not installed:
            return Outcome(status="stop", point=f"The harness {resume.harness} is not installed.")
    proc = github.git("fetch", "-q", "origin")
    if proc.returncode:
        return Outcome(status="stop", point=f"git fetch failed: {github.first_line(proc.stderr)}")
    if resume is None and level == "minor":
        if github.git("rev-parse", "--verify", "-q", f"origin/{branch}").returncode:
            error = setup(issue, branch)
            if error:
                return Outcome(status="stop", point=error)
    elif resume is None:
        head = github.git("log", "-1", "--format=%s", f"origin/{branch}").stdout.strip()
        if not re.fullmatch(rf"\w+: #{issue} architect red", head):
            return Outcome(status="stop",
                           point=f"origin/{branch} doesn't end in #{issue}'s architect red commit. "
                                 "Run /architect-ticket first.")

    pane_route = _pane_route(level)
    offset = len(pane_route) - len(route)
    at = 0

    def ended(outcome):
        pane.send(pane_route, at, "halted")
        return outcome

    pending = list(route[route.index(resume.station) if resume else 0:])
    resumed_next = resume is not None
    broken = ()  # set between a code-break halt and the refactor run it bounces to
    while pending:
        station = pending.pop(0)
        at = route.index(station) + offset
        pane.send(pane_route, at)
        setting = config.stations[station]
        runner = _Runner(setting.harness, setting.model)
        resumed, resumed_next = resumed_next, False
        step = resume.step if resumed else ""
        sent, broken = broken, ()
        bounce = bool(sent) or (station == "refactor-ticket" and step == _CODE_BREAK_STEP)
        # Where a halt restarts a bounce whose session named no step.
        unnamed_step = _CODE_BREAK_STEP if bounce else ""
        answers = resume.answers if resumed else ()
        if resumed:
            runner = _Runner(resume.harness, resume.model)
        if step == _MERGE_STEP:
            halted = _resume_at_merge(station, runner, issue, branch, acceptance)
            if halted:
                return ended(halted)
            continue
        try:
            before = github.fetch_head(branch)
        except RuntimeError as error:
            return ended(Outcome(status="stop", point=str(error)))
        attempt = 0
        while True:
            attempt += 1
            try:
                ran = harness.get(runner.harness, limits[runner.harness]).run(
                    runner.model, session.prompt(station, issue, branch, step, answers, sent))
                result = ran.message
                if ran.denied:
                    denied[station] = tuple(dict.fromkeys((*denied.get(station, ()), *ran.denied)))
            except HarnessHalt as halt:
                return ended(_halt(station, runner, halt.point, step=step or unnamed_step,
                                   evidence=halt.evidence))
            block = session.parse_block(result)

            if station == "pr-ticket":
                if block is None:
                    return ended(_halt(station, runner, "pr-ticket left no result block"))
                if block["Result"] != "green":
                    return ended(_block_halt(station, runner, block))
                pane.send(pane_route, len(pane_route))
                pr = github.open_pr(branch)
                return Outcome(status="done", pr_url=pr["url"] if pr else "",
                               report=session.report_before_block(result))

            verdict = validate(station, issue, branch, before, result, acceptance, bounce)
            if block and block["Result"] == "halt" and not verdict.failures:
                if station == "unit-test-ticket" and block["Point"] == _CODE_BREAK_POINT:
                    failing = _broken_tests(block)
                    if failing and not _bounce_spent(issue, branch):
                        broken = failing
                        pending[:0] = ["refactor-ticket", station]
                        break
                if _is_not_minor_halt(level, station, block):
                    return ended(Outcome(status="not minor", point=block["Point"], evidence=block["Evidence"]))
                return ended(_block_halt(station, runner, block))
            if verdict.merge_point:
                return ended(_merge_halt(station, runner, verdict))
            if verdict.no_checks:
                return ended(_no_checks_halt(station, runner, branch, step=unnamed_step))
            if not verdict.failures:
                break
            if attempt == 1:
                # A restarted bounce has no test list in its prompt, so it keeps its step.
                step = block["Step"] if block else ("" if sent else unnamed_step)
                runner = _Runner(setting.rerun_harness, setting.rerun_model)
                continue
            return ended(_halt(station, runner, f"{station} failed validation twice",
                               step=block["Step"] if block else unnamed_step,
                               evidence="; ".join(verdict.failures)))
    return Outcome(status="stop", point="the route ended without a pr-ticket report")


@dataclass(frozen=True)
class Validation:
    """What `validate` or `merge_base` found. The station passed when
    `failures` is empty, `no_checks` is False and `merge_point` is ""."""

    failures: tuple[str, ...]  # one line per failed check, in the order checked
    no_checks: bool  # the head commit has no CI checks, a halt rather than a retry
    merge_point: str = ""  # a merge halt's point, a halt at step `merge`, or ""
    merge_evidence: str = ""


def validate(station: str, issue: int, branch: str, before: str, result: str,
             acceptance: str | None = None, bounce: bool = False) -> Validation:
    """Check what one station left behind, from git, GitHub and its result
    block, and merge the base branch in once its own checks pass. `run`
    calls it after every station but pr-ticket. See ADR-0016 and ADR-0024.

    Args:
        station: The station that just ran.
        issue: The ticket's issue number.
        branch: The ticket branch.
        before: The commit `origin/<branch>` pointed at when the station started.
        result: The session's final message, or "" when it crashed or spent its cap.
        acceptance: The command that judges implement-ticket and
            refactor-ticket in place of CI, or None.
        bounce: True when refactor-ticket runs a code-break bounce, which
            then needs a `code break` commit. See ADR-0034.

    Returns:
        A Validation holding every failed check, a merge halt, or a head
        commit with no checks.

    Raises:
        ValueError: `station` has no checks, or `bounce` is set for a
            station other than refactor-ticket.
    """
    if bounce and station != "refactor-ticket":
        raise ValueError(f"only refactor-ticket bounces, not {station!r}")
    _require_validated(station)
    failures = []
    block = session.parse_block(result)
    if block is None:
        failures.append("no result block in the final message")
    elif block["Station"] != station:
        failures.append(f"result block names {block['Station']}, not {station}")
    elif block["Result"] not in ("green", "halt"):
        failures.append(f"result block says {block['Result']!r}, not green or halt")
    elif block["Result"] == "halt":
        return Validation(failures=(), no_checks=False)

    proc = github.git("fetch", "-q", "origin")
    if proc.returncode:
        failures.append(f"git fetch failed: {github.first_line(proc.stderr)}")
    required, allowed = _REQUIRED_LEGS[station], LEGS[station]
    if bounce:
        required = required | {_CODE_BREAK_LEG}
    commits = f"{before}..origin/{branch}"
    subjects = github.git("log", "--reverse", "--first-parent", "--no-merges", "--format=%s",
                          commits).stdout.splitlines()
    legs = set()
    for subject in subjects:
        match = re.fullmatch(rf"\w+: #{issue} (.+)", subject)
        if match and match.group(1) in allowed:
            legs.add(match.group(1))
        else:
            failures.append(f"commit {subject!r} is not one {station} writes")
    failures.extend(f"no commit for {leg!r}" for leg in sorted(required - legs))

    deleted = []
    for path, status in _station_changes(commits).items():
        if path.startswith("docs/pcr/"):
            failures.append(f"{path} changed; a PCR belongs to the user")
        elif path.startswith("docs/adr/"):
            found = (status == "A" and station in _RECORD_WRITERS
                     and "**Status:** found" in github.git("show", f"origin/{branch}:{path}").stdout)
            if not found:
                failures.append(f"{path} changed without the found status from a record writer")
        if status == "D":
            deleted.append(path)

    try:
        default = github.default_branch()
    except RuntimeError as error:
        failures.append(str(error))
    else:
        for path in deleted:
            if _is_test_path(path) and github.git("cat-file", "-e", f"origin/{default}:{path}").returncode == 0:
                failures.append(f"deleted base test {path}")

    if failures:
        return Validation(failures=tuple(failures), no_checks=False)
    return merge_base(station, issue, branch, acceptance)


def merge_base(station: str, issue: int, branch: str, acceptance: str | None = None) -> Validation:
    """Merge the ticket PR's base branch into `origin/<branch>` when it has
    moved, push it, then judge the result by the acceptance command or CI.
    `validate` calls it once a station passes its own checks, and `run` on a
    restart at step `merge`. See ADR-0025 to ADR-0027.

    Args:
        station: The station being judged.
        issue: The ticket's issue number, for the merge commit's subject.
        branch: The ticket branch.
        acceptance: The command that judges implement-ticket and
            refactor-ticket in place of CI, or None.

    Returns:
        A Validation holding every failed check, a merge halt, or a head
        commit with no checks.

    Raises:
        ValueError: `station` has no checks.
    """
    _require_validated(station)

    proc = github.git("fetch", "-q", "origin")
    if proc.returncode:
        return _failed(f"git fetch failed: {github.first_line(proc.stderr)}")
    try:
        base = _base_branch(branch)
    except RuntimeError as error:
        return _failed(str(error))
    behind = github.git("merge-base", "--is-ancestor", f"origin/{base}", f"origin/{branch}")
    if behind.returncode not in (0, _NOT_ANCESTOR_EXIT):
        return _failed(f"git merge-base failed: {github.first_line(behind.stderr)}")
    merged = behind.returncode == _NOT_ANCESTOR_EXIT
    if merged:
        ended = _merge(issue, branch, base)
        if ended:
            return ended

    if acceptance and acceptance.strip() and station in _ACCEPTANCE_STATIONS:
        return Validation(failures=tuple(_acceptance_failures(branch, acceptance)), no_checks=False)
    failures, no_checks = (_merged_ci_check if merged else _ci_check)(branch)
    return Validation(failures=tuple(failures), no_checks=no_checks)


def main(argv: list[str]) -> int:
    """The command line `tdd-ticket` calls, with the subcommands `gate`,
    `setup` and `run`. Prints what the wrapper relays.

    Args:
        argv: The arguments after `orchestrator.py`, the subcommand first.

    Returns:
        The exit code: 0 for a pass or "done", 1 for a gate stop, a failed
        setup or a "stop", 2 for bad arguments, 3 for "halt" and 4 for
        "not minor".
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
    if argv[:1] == ["setup"] and len(argv) == 3 and argv[1].isdecimal():
        failure = setup(int(argv[1]), argv[2])
        if failure:
            print(failure)
            return 1
        return 0
    if argv[:1] == ["run"] and len(argv) >= 4:
        return _run_command(argv[1:])
    return _usage()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
