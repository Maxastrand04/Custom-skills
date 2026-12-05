"""The git and gh calls the orchestrator makes against the ticket's GitHub repo."""

import json
import subprocess
import time

CI_POLL_SECONDS = 30
CI_TIMEOUT_SECONDS = 30 * 60
_NO_CHECKS_MESSAGE = "no checks reported"


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True)


def gh(*args):
    return subprocess.run(["gh", *args], capture_output=True, text=True)


def first_line(text):
    """The first line of a failed call's stderr, for an error message."""
    return (text.strip().splitlines() or [""])[0]


def open_pr(branch):
    """The open PR for `branch` as a dict with `number` and `url`, or None."""
    proc = gh("pr", "list", "--head", branch, "--state", "open", "--json", "number,url")
    prs = json.loads(proc.stdout) if proc.returncode == 0 and proc.stdout.strip() else []
    return prs[0] if prs else None


def default_branch():
    """The repo's default branch name. Raises RuntimeError naming the failed `gh` call."""
    proc = gh("repo", "view", "--json", "defaultBranchRef")
    if proc.returncode:
        raise RuntimeError(f"gh repo view failed: {first_line(proc.stderr)}")
    return json.loads(proc.stdout)["defaultBranchRef"]["name"]


def fetch_head(branch):
    """The commit `origin/<branch>` points at, or the default branch's when the branch
    doesn't exist yet, as on a minor ticket before execute-ticket opens it."""
    git("fetch", "-q", "origin")
    proc = git("rev-parse", "--verify", "-q", f"origin/{branch}")
    if proc.returncode == 0:
        return proc.stdout.strip()
    return git("rev-parse", f"origin/{default_branch()}").stdout.strip()


def finished_checks(pr_number):
    """Every CI check on the PR's head commit once none is pending, or [] when it has none.
    Raises RuntimeError naming the failed `gh` call, or when a check is still pending after the timeout."""
    deadline = time.monotonic() + CI_TIMEOUT_SECONDS
    while True:
        proc = gh("pr", "checks", str(pr_number), "--json", "name,state,bucket")
        if not proc.stdout.strip():
            if _NO_CHECKS_MESSAGE in proc.stderr:
                return []
            raise RuntimeError(f"gh pr checks failed: {first_line(proc.stderr)}")
        checks = json.loads(proc.stdout)
        if not any(check["bucket"] == "pending" for check in checks):
            return checks
        if time.monotonic() >= deadline:
            raise RuntimeError(f"CI still pending after {CI_TIMEOUT_SECONDS // 60} minutes")
        time.sleep(CI_POLL_SECONDS)
