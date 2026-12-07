"""Acceptance tests for #133: ticket setup creates the decisions comment.

They run in the same throwaway world as `test_orchestrator.py`, with a fake
`gh` that also remembers what setup writes:

- `pr create` needs `--head`, fails when `origin` has no such branch or the
  branch holds no commit past its base, and otherwise records an open PR,
  with its title, base, body, draft flag and the commit `origin/<head>`
  pointed at, and prints its URL.
- `pr comment <target>` and `issue comment <N>` take `--body` or
  `--body-file` and append to the PR's or the issue's `comments`.
- `pr view <target> --json comments` and `issue view <N> --json comments`
  answer with those comments. `gh api` stays unsupported.
- A command whose first two words are listed in `fail_on` exits 1 with
  `HTTP 422: Validation Failed`.
"""

import contextlib
import io
import json
import sys
import unittest

from test_orchestrator import BRANCH, FAKE_GH, N, PR_URL, World, orc

EXTRA_GH = r'''
def body_arg():
    if "--body-file" in argv:
        return open(flag("--body-file")).read()
    return flag("--body") or ""

def save():
    json.dump(w, open(path, "w"))

if " ".join(argv[:2]) in w.get("fail_on", []):
    sys.stderr.write("HTTP 422: Validation Failed\n")
    sys.exit(1)

if argv[:2] == ["pr", "create"]:
    head = flag("--head")
    if head is None:
        sys.stderr.write("could not determine the current branch\n")
        sys.exit(1)
    base = flag("--base") or "main"
    tip = subprocess.run(["git", "--git-dir", w["origin"], "rev-parse", "--verify", "-q",
                          "refs/heads/" + head], capture_output=True, text=True).stdout.strip()
    ahead = subprocess.run(["git", "--git-dir", w["origin"], "rev-list", "--count",
                            base + ".." + head], capture_output=True, text=True).stdout.strip()
    if not tip or ahead in ("", "0"):
        sys.stderr.write("pull request create failed: No commits between %s and %s\n" % (base, head))
        sys.exit(1)
    pr = {"number": 5, "state": "OPEN", "url": "https://github.com/o/r/pull/5",
          "isDraft": "--draft" in argv, "title": flag("--title"), "baseRefName": base,
          "body": body_arg(), "created_at_head": tip, "comments": []}
    w["prs"].setdefault(head, []).append(pr)
    save()
    print(pr["url"])
    sys.exit(0)

if argv[:2] == ["pr", "comment"]:
    branch = branch_of(argv[2] if len(argv) > 2 and not argv[2].startswith("-") else None)
    prs = [p for p in w["prs"].get(branch, []) if p["state"] == "OPEN"]
    if not prs:
        sys.stderr.write("no pull requests found for branch %r\n" % branch)
        sys.exit(1)
    prs[0].setdefault("comments", []).append({"id": "c%d" % len(prs[0]["comments"]), "body": body_arg()})
    save()
    print(prs[0]["url"] + "#issuecomment-1")
    sys.exit(0)

if argv[:2] == ["issue", "comment"]:
    w["issue"].setdefault("comments", []).append({"body": body_arg()})
    save()
    print("https://github.com/o/r/issues/%d#issuecomment-1" % w["issue"]["number"])
    sys.exit(0)

'''

DECISIONS_WITH_TICKS = """## Decisions

<details><summary>implement-ticket</summary>

- [x] Kept retries at 3, because the API rate-limits.

</details>
"""


class SetupWorld(World):
    """A fresh ticket: no branch, no PR, no issue comments, and a fake `gh`
    that remembers PRs and comments."""

    def __init__(self, test):
        super().__init__(test)
        source = FAKE_GH.replace("head2 = argv[:2]\n", EXTRA_GH + "head2 = argv[:2]\n", 1)
        gh = self.bin / "gh"
        gh.write_text(f"#!{sys.executable}\n{source}")
        self.set(prs={}, issue=dict(self.state["issue"], comments=[]))

    def load(self):
        self.state = json.loads(self.file.read_text())
        return self.state

    def prs(self):
        return self.load()["prs"].get(BRANCH, [])

    def pr(self):
        return self.prs()[0]

    def pr_comments(self):
        return [c["body"] for c in self.pr().get("comments", [])]

    def issue_comments(self):
        return [c["body"] for c in self.load()["issue"].get("comments", [])]

    def origin_log(self, *fmt):
        return self.git("--git-dir", str(self.origin), "log", *fmt, BRANCH, cwd=self.dir).splitlines()

    def origin_has_branch(self):
        out = self.git("--git-dir", str(self.origin), "branch", "--list", BRANCH, cwd=self.dir)
        return bool(out)

    def gh_writes(self, *heads):
        return [c for c in self.gh_calls() if " ".join(c[:2]) in heads]

    def checkout_from_origin(self):
        """The branch checked out the way a station would, from origin."""
        self.git("fetch", "-q", "origin")
        self.git("checkout", "-q", BRANCH)


class SetupBranchTests(unittest.TestCase):
    def setUp(self):
        self.w = SetupWorld(self)

    def test_returns_none_on_a_fresh_ticket(self):
        """Setup on a fresh ticket reports success with None."""
        self.assertIsNone(orc.setup(N, BRANCH))

    def test_pushes_the_branch_to_origin(self):
        """Setup creates the ticket branch on origin."""
        orc.setup(N, BRANCH)
        self.assertTrue(self.w.origin_has_branch())

    def test_branch_holds_only_the_start_commit(self):
        """The new branch carries exactly one commit, `chore: #<N> start`, past the default branch."""
        orc.setup(N, BRANCH)
        subjects = self.w.git("--git-dir", str(self.w.origin), "log", "--format=%s",
                              f"main..{BRANCH}", cwd=self.w.dir).splitlines()
        self.assertEqual(subjects, [f"chore: #{N} start"])

    def test_start_commit_is_empty(self):
        """The start commit changes no file."""
        orc.setup(N, BRANCH)
        tree = self.w.git("--git-dir", str(self.w.origin), "rev-parse", f"{BRANCH}^{{tree}}", cwd=self.w.dir)
        base = self.w.git("--git-dir", str(self.w.origin), "rev-parse", "main^{tree}", cwd=self.w.dir)
        self.assertEqual(tree, base)

    def test_start_commit_sits_on_the_default_branch(self):
        """The start commit's parent is the default branch's tip."""
        orc.setup(N, BRANCH)
        parent = self.w.git("--git-dir", str(self.w.origin), "rev-parse", f"{BRANCH}^", cwd=self.w.dir)
        main = self.w.git("--git-dir", str(self.w.origin), "rev-parse", "main", cwd=self.w.dir)
        self.assertEqual(parent, main)

    def test_start_commit_body_names_the_issue(self):
        """The start commit's body carries `Issue: #<N>`."""
        orc.setup(N, BRANCH)
        self.assertIn(f"Issue: #{N}", self.w.origin_log("-1", "--format=%b"))

    def test_leaves_the_local_branch_alone(self):
        """Setup leaves the user's checkout on the branch it was on."""
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.git("rev-parse", "--abbrev-ref", "HEAD"), "main")

    def test_creates_no_local_ticket_branch(self):
        """Setup creates no local branch for the ticket."""
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.git("branch", "--list", BRANCH), "")

    def test_leaves_the_working_tree_alone(self):
        """Setup leaves a dirty working tree exactly as it found it."""
        (self.w.work / "README.md").write_text("half-edited\n")
        orc.setup(N, BRANCH)
        self.assertEqual((self.w.work / "README.md").read_text(), "half-edited\n")

    def test_starts_no_station(self):
        """Setup never starts a model session."""
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.claude_calls(), [])


class SetupPrTests(unittest.TestCase):
    def setUp(self):
        self.w = SetupWorld(self)
        orc.setup(N, BRANCH)

    def test_opens_one_pr(self):
        """Setup opens exactly one PR for the branch."""
        self.assertEqual(len(self.w.prs()), 1)

    def test_pr_is_a_draft(self):
        """The ticket PR opens as a draft."""
        self.assertTrue(self.w.pr()["isDraft"])

    def test_pr_targets_the_default_branch(self):
        """The ticket PR's base is the default branch."""
        self.assertEqual(self.w.pr()["baseRefName"], "main")

    def test_pr_takes_the_issue_title(self):
        """The ticket PR carries the issue's title."""
        self.assertEqual(self.w.pr()["title"], "feat: Add widgets")

    def test_pr_body_closes_the_issue(self):
        """The ticket PR's body carries `Closes #<N>`."""
        self.assertIn(f"Closes #{N}", self.w.pr()["body"])

    def test_pr_body_is_the_draft_body(self):
        """The ticket PR's body opens with the draft note from ticket-pr.md."""
        self.assertTrue(self.w.pr()["body"].startswith("> *Draft. Development history for this ticket"))

    def test_issue_links_the_ticket_pr(self):
        """The issue gets one `Ticket PR: <URL>` comment."""
        self.assertEqual(self.w.issue_comments(), [f"Ticket PR: {PR_URL}"])


class DecisionsCommentTests(unittest.TestCase):
    def setUp(self):
        self.w = SetupWorld(self)
        orc.setup(N, BRANCH)

    def test_pr_carries_the_decisions_comment(self):
        """The ticket PR carries a comment whose body is exactly `## Decisions`."""
        self.assertIn("## Decisions", self.w.pr_comments())

    def test_decisions_comment_is_header_only(self):
        """The decisions comment holds only its heading, with no folds."""
        decisions = [b for b in self.w.pr_comments() if b.startswith("## Decisions")]
        self.assertEqual([b.strip() for b in decisions], ["## Decisions"])

    def test_pr_carries_one_comment(self):
        """On a fresh ticket the decisions comment is the PR's only comment."""
        self.assertEqual(len(self.w.pr_comments()), 1)


class OrderTests(unittest.TestCase):
    def setUp(self):
        self.w = SetupWorld(self)
        orc.setup(N, BRANCH)

    def test_start_commit_lands_before_the_pr(self):
        """origin's branch already held the start commit when the PR was created."""
        start = self.w.git("--git-dir", str(self.w.origin), "rev-parse", BRANCH, cwd=self.w.dir)
        self.assertEqual(self.w.pr()["created_at_head"], start)

    def test_decisions_comment_follows_the_pr(self):
        """The decisions comment is posted after the PR is created."""
        heads = [" ".join(c[:2]) for c in self.w.gh_writes("pr create", "pr comment")]
        self.assertEqual(heads, ["pr create", "pr comment"])


class RetryTests(unittest.TestCase):
    def setUp(self):
        self.w = SetupWorld(self)

    def test_second_setup_returns_none(self):
        """Setup on an already set-up ticket reports success."""
        orc.setup(N, BRANCH)
        self.assertIsNone(orc.setup(N, BRANCH))

    def test_retry_adds_no_start_commit(self):
        """A second setup leaves the branch's single start commit as it was."""
        orc.setup(N, BRANCH)
        before = self.w.origin_log("--format=%H")
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.origin_log("--format=%H"), before)

    def test_retry_opens_no_second_pr(self):
        """A second setup creates no second PR."""
        orc.setup(N, BRANCH)
        orc.setup(N, BRANCH)
        self.assertEqual(len(self.w.gh_writes("pr create")), 1)

    def test_retry_posts_no_second_decisions_comment(self):
        """A second setup leaves exactly one decisions comment."""
        orc.setup(N, BRANCH)
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.pr_comments(), ["## Decisions"])

    def test_retry_posts_no_second_link(self):
        """A second setup leaves exactly one `Ticket PR:` comment on the issue."""
        orc.setup(N, BRANCH)
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.issue_comments(), [f"Ticket PR: {PR_URL}"])

    def test_retry_keeps_recorded_decisions_and_ticks(self):
        """A decisions comment with folds and ticks survives a retry unchanged."""
        orc.setup(N, BRANCH)
        state = self.w.load()
        state["prs"][BRANCH][0]["comments"][0]["body"] = DECISIONS_WITH_TICKS
        self.w.set(prs=state["prs"])
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.pr_comments(), [DECISIONS_WITH_TICKS])

    def test_reuses_a_pushed_start_commit_when_the_pr_failed(self):
        """After the PR step failed, a retry opens the PR on the start commit already pushed."""
        self.w.set(fail_on=["pr create"])
        orc.setup(N, BRANCH)
        pushed = self.w.origin_log("--format=%H")
        self.w.set(fail_on=[])
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.origin_log("--format=%H"), pushed)

    def test_finishes_the_pr_after_an_earlier_failure(self):
        """After the PR step failed, a retry opens the PR."""
        self.w.set(fail_on=["pr create"])
        orc.setup(N, BRANCH)
        self.w.set(fail_on=[])
        orc.setup(N, BRANCH)
        self.assertEqual(len(self.w.prs()), 1)

    def test_posts_the_decisions_comment_after_an_earlier_failure(self):
        """After the decisions comment failed, a retry posts exactly one."""
        self.w.set(fail_on=["pr comment"])
        orc.setup(N, BRANCH)
        self.w.set(fail_on=[])
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.pr_comments(), ["## Decisions"])

    def test_counts_a_decisions_comment_by_its_first_line(self):
        """A comment a station posted, first line `## Decisions`, counts as the decisions comment."""
        self.w.set(fail_on=["pr comment"])
        orc.setup(N, BRANCH)
        state = self.w.load()
        state["prs"][BRANCH][0]["comments"] = [{"id": "c0", "body": DECISIONS_WITH_TICKS}]
        self.w.set(prs=state["prs"], fail_on=[])
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.pr_comments(), [DECISIONS_WITH_TICKS])

    def test_reuses_an_open_pr_opened_by_hand(self):
        """An open PR made outside setup is reused, not duplicated."""
        self.w.branch()
        self.w.git("checkout", "-q", "main")
        self.w.set(prs={BRANCH: [{"number": 5, "state": "OPEN", "url": PR_URL, "comments": []}]})
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.gh_writes("pr create"), [])

    def test_gate_passes_after_setup(self):
        """A set-up ticket still passes the gate, so a rerun of tdd-ticket gets to setup again."""
        orc.setup(N, BRANCH)
        self.assertIsNone(orc.gate(str(N)).stop)


class FailureTests(unittest.TestCase):
    def setUp(self):
        self.w = SetupWorld(self)

    def test_names_the_failed_gh_command(self):
        """A failed `gh pr create` returns a line naming that command."""
        self.w.set(fail_on=["pr create"])
        self.assertTrue(orc.setup(N, BRANCH).startswith("gh pr create failed:"))

    def test_carries_the_error(self):
        """The failure line carries the first line of the command's stderr."""
        self.w.set(fail_on=["pr create"])
        self.assertIn("HTTP 422: Validation Failed", orc.setup(N, BRANCH))

    def test_failure_is_one_line(self):
        """The failure line is a single line."""
        self.w.set(fail_on=["pr create"])
        self.assertNotIn("\n", orc.setup(N, BRANCH).strip())

    def test_does_nothing_after_the_failure(self):
        """A failed PR step posts no decisions comment and no issue link."""
        self.w.set(fail_on=["pr create"])
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.gh_writes("pr comment", "issue comment"), [])

    def test_names_a_failed_comment(self):
        """A failed decisions comment returns a line naming `gh pr comment`."""
        self.w.set(fail_on=["pr comment"])
        self.assertTrue(orc.setup(N, BRANCH).startswith("gh pr comment failed:"))

    def test_reports_a_failed_push(self):
        """An unreachable origin returns a line carrying git's error."""
        self.w.git("remote", "set-url", "origin", str(self.w.dir / "missing.git"))
        self.assertIn("does not appear to be a git repository", orc.setup(N, BRANCH))

    def test_failed_push_opens_no_pr(self):
        """An unreachable origin stops setup before any PR is created."""
        self.w.git("remote", "set-url", "origin", str(self.w.dir / "missing.git"))
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.gh_writes("pr create"), [])

    def test_failure_starts_no_station(self):
        """A failed setup starts no model session."""
        self.w.set(fail_on=["pr create"])
        orc.setup(N, BRANCH)
        self.assertEqual(self.w.claude_calls(), [])


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.w = SetupWorld(self)
        orc.setup(N, BRANCH)
        self.w.checkout_from_origin()

    def test_minor_route_runs_on_a_set_up_branch(self):
        """The minor route reaches done on a branch setup opened."""
        self.assertEqual(self.w.run("minor").status, "done")

    def test_major_route_runs_on_a_set_up_branch(self):
        """The major route reaches done once the architect commit sits on a set-up branch."""
        self.w.commit(f"feat: #{N} architect red", {"tests/test_widgets.py": "def test_a():\n    pass\n"})
        self.w.push()
        self.assertEqual(self.w.run("major").status, "done")

    def test_run_leaves_the_decisions_comment_header_only(self):
        """A run whose stations record nothing leaves the decisions comment header-only."""
        self.w.run("minor")
        self.assertEqual(self.w.pr_comments(), ["## Decisions"])


class CommandLineTests(unittest.TestCase):
    def setUp(self):
        self.w = SetupWorld(self)

    def main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = orc.main(list(argv))
        return code, out.getvalue()

    def test_setup_returns_0_on_success(self):
        """`setup <issue> <branch>` returns 0 when setup succeeds."""
        self.assertEqual(self.main("setup", str(N), BRANCH)[0], 0)

    def test_setup_prints_nothing_on_success(self):
        """A successful `setup` prints nothing, on an exit of 0."""
        self.assertEqual(self.main("setup", str(N), BRANCH), (0, ""))

    def test_setup_returns_1_on_failure(self):
        """`setup` returns 1 when setup fails."""
        self.w.set(fail_on=["pr create"])
        self.assertEqual(self.main("setup", str(N), BRANCH)[0], 1)

    def test_setup_prints_the_failure_line(self):
        """A failed `setup` prints the line setup returned."""
        self.w.set(fail_on=["pr create"])
        self.assertTrue(self.main("setup", str(N), BRANCH)[1].startswith("gh pr create failed:"))


if __name__ == "__main__":
    unittest.main()
