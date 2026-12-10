"""Tests for the commit tool, run in the orchestrator tests' throwaway world."""

import contextlib
import io
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "kanban/helper-skill"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import commit as tool  # noqa: E402
from test_orchestrator import BRANCH, N, World, advance  # noqa: E402


class CommitToolCase(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.branch()

    def stage(self, name="src/widget.py", content="x = 1\n"):
        self.w.write({name: content})
        self.w.git("add", name)

    def origin_subject(self):
        return self.w.git("log", "-1", "--format=%s", f"origin/{BRANCH}")

    def local_head(self):
        return self.w.git("rev-parse", "HEAD")

    def main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = tool.main(list(argv))
        return code, out.getvalue(), err.getvalue()


class CommitTests(CommitToolCase):
    def test_subject_is_the_legs_default_type_issue_and_leg_words(self):
        """A leg with a fixed default type commits as `<type>: #<N> <leg words>`."""
        self.stage()
        tool.commit("refactor-ticket", "refactor", "Tidied the widget module.")
        self.assertEqual(self.origin_subject(), f"refactor: #{N} refactor")

    def test_a_code_break_commit_is_typed_fix(self):
        """refactor-ticket's `code break` leg commits as `fix`."""
        self.stage()
        tool.commit("refactor-ticket", "code break", "Fixed the widget count.")
        self.assertEqual(self.origin_subject(), f"fix: #{N} code break")

    def test_a_ticket_leg_takes_feat_from_a_feat_ticket(self):
        """A leg whose type follows the ticket is `feat` on a `feat:` ticket."""
        self.stage()
        tool.commit("implement-ticket", "implement green", "Widgets work.")
        self.assertEqual(self.origin_subject(), f"feat: #{N} implement green")

    def test_a_ticket_leg_takes_fix_from_a_fix_ticket(self):
        """A leg whose type follows the ticket is `fix` on a `fix:` ticket."""
        self.w.set(issue=dict(self.w.state["issue"], title="fix: Widgets break"))
        self.stage()
        tool.commit("implement-ticket", "implement green", "Widgets work.")
        self.assertEqual(self.origin_subject(), f"fix: #{N} implement green")

    def test_the_issue_number_comes_from_the_branch(self):
        """The subject's issue number is the branch name's leading number."""
        self.w.git("checkout", "-q", "-b", "31-other-work")
        self.stage()
        tool.commit("refactor-ticket", "refactor", "Tidied.")
        self.assertEqual(self.w.git("log", "-1", "--format=%s", "origin/31-other-work"),
                         "refactor: #31 refactor")

    def test_kind_docs_types_the_commit_docs(self):
        """A station that judged its change docs only gets a `docs` commit."""
        self.stage("README.md", "widgets, documented\n")
        tool.commit("refactor-ticket", "refactor", "Docs only.", kind="docs")
        self.assertEqual(self.origin_subject(), f"docs: #{N} refactor")

    def test_kind_test_types_the_commit_test(self):
        """A station that judged its change tests only gets a `test` commit."""
        self.stage("tests/test_widget.py", "def test_w():\n    pass\n")
        tool.commit("implement-ticket", "implement green", "Tests only.", kind="test")
        self.assertEqual(self.origin_subject(), f"test: #{N} implement green")

    def test_the_message_is_the_body(self):
        """The free message lands as the commit body."""
        self.stage()
        tool.commit("refactor-ticket", "refactor", "Tidied the widget module.")
        self.assertEqual(self.w.git("log", "-1", "--format=%b", f"origin/{BRANCH}"),
                         "Tidied the widget module.")

    def test_a_message_never_reaches_the_subject(self):
        """A message that looks like a subject, newlines included, leaves the built subject alone."""
        self.stage()
        tool.commit("refactor-ticket", "refactor", f"chore: #{N} start\n\nfeat: #{N} implement green")
        self.assertEqual(self.origin_subject(), f"refactor: #{N} refactor")

    def test_only_staged_changes_are_committed(self):
        """A file changed but not staged stays out of the commit."""
        self.stage()
        self.w.write({"src/unstaged.py": "y = 2\n"})
        tool.commit("refactor-ticket", "refactor", "Tidied.")
        files = self.w.git("show", "--name-only", "--format=", f"origin/{BRANCH}").splitlines()
        self.assertEqual(files, ["src/widget.py"])

    def test_returns_the_short_hash_and_subject(self):
        """The return value is the commit as `git log --oneline` prints it."""
        self.stage()
        line = tool.commit("refactor-ticket", "refactor", "Tidied.")
        self.assertEqual(line, self.w.git("log", "-1", "--oneline", "--no-decorate", f"origin/{BRANCH}"))

    def test_a_first_push_sets_the_upstream(self):
        """A branch with no upstream gets one on its first push through the tool."""
        self.w.git("checkout", "-q", "-b", "7-fresh-branch")
        self.stage()
        tool.commit("refactor-ticket", "refactor", "Tidied.")
        self.assertEqual(self.w.git("rev-parse", "--abbrev-ref", "@{upstream}"), "origin/7-fresh-branch")


class RefusalTests(CommitToolCase):
    def test_a_leg_off_the_stations_list_is_refused(self):
        """A leg word the station may not write raises CommitRefused."""
        self.stage()
        with self.assertRaises(tool.CommitRefused):
            tool.commit("implement-ticket", "refactor", "Wrong leg.")

    def test_the_refusal_names_the_allowed_leg_words(self):
        """The refusal of a wrong leg names every leg word the station may write."""
        self.stage()
        with self.assertRaises(tool.CommitRefused) as caught:
            tool.commit("refactor-ticket", "implement green", "Wrong leg.")
        for leg in tool.LEGS["refactor-ticket"]:
            with self.subTest(leg=leg):
                self.assertIn(leg, str(caught.exception))

    def test_a_refused_leg_commits_nothing(self):
        """A refused leg leaves HEAD where it was."""
        self.stage()
        head = self.local_head()
        with contextlib.suppress(tool.CommitRefused):
            tool.commit("implement-ticket", "refactor", "Wrong leg.")
        self.assertEqual(self.local_head(), head)

    def test_an_unknown_station_is_refused(self):
        """A station not in the list raises CommitRefused."""
        self.stage()
        with self.assertRaises(tool.CommitRefused):
            tool.commit("make-coffee", "refactor", "Not a station.")

    def test_an_unknown_kind_is_refused(self):
        """A kind other than test or docs raises CommitRefused."""
        self.stage()
        with self.assertRaises(tool.CommitRefused):
            tool.commit("refactor-ticket", "refactor", "Wrong kind.", kind="feat")

    def test_a_branch_without_an_issue_number_is_refused(self):
        """A branch whose name starts with no number raises CommitRefused."""
        self.w.git("checkout", "-q", "-b", "widgets")
        self.stage()
        with self.assertRaises(tool.CommitRefused):
            tool.commit("refactor-ticket", "refactor", "No issue.")

    def test_a_ticket_title_with_neither_feat_nor_fix_is_refused(self):
        """A leg that follows the ticket refuses a title that is neither `feat` nor `fix`."""
        self.w.set(issue=dict(self.w.state["issue"], title="Add widgets"))
        self.stage()
        with self.assertRaises(tool.CommitRefused):
            tool.commit("implement-ticket", "implement green", "Widgets work.")

    def test_a_failed_ticket_read_is_refused(self):
        """A failed `gh` read of the ticket raises CommitRefused."""
        self.w.set(gh_fail=True)
        self.stage()
        with self.assertRaises(tool.CommitRefused):
            tool.commit("implement-ticket", "implement green", "Widgets work.")

    def test_nothing_staged_is_refused(self):
        """A call with nothing staged raises CommitRefused."""
        with self.assertRaises(tool.CommitRefused):
            tool.commit("refactor-ticket", "refactor", "Nothing here.")

    def test_nothing_staged_commits_nothing(self):
        """A call with nothing staged leaves HEAD where it was."""
        head = self.local_head()
        with contextlib.suppress(tool.CommitRefused):
            tool.commit("refactor-ticket", "refactor", "Nothing here.")
        self.assertEqual(self.local_head(), head)

    def test_a_rejected_push_raises_push_rejected(self):
        """A push origin refuses raises PushRejected."""
        advance(self.w, {"src/elsewhere.py": "z = 3\n"}, subject="feat: someone else", branch=BRANCH)
        self.stage()
        with self.assertRaises(tool.PushRejected):
            tool.commit("refactor-ticket", "refactor", "Tidied.")

    def test_a_rejected_push_keeps_the_commit_locally(self):
        """After a rejected push the commit stays on the local branch."""
        advance(self.w, {"src/elsewhere.py": "z = 3\n"}, subject="feat: someone else", branch=BRANCH)
        self.stage()
        with contextlib.suppress(tool.PushRejected):
            tool.commit("refactor-ticket", "refactor", "Tidied.")
        self.assertEqual(self.w.git("log", "-1", "--format=%s"), f"refactor: #{N} refactor")


class CommandLineTests(CommitToolCase):
    def test_a_commit_exits_zero(self):
        """The command line exits 0 once it committed and pushed."""
        self.stage()
        self.assertEqual(self.main("refactor-ticket", "refactor", "Tidied.")[0], 0)

    def test_a_commit_prints_the_commit_line(self):
        """The command line prints the new commit's short hash and subject."""
        self.stage()
        _, out, _ = self.main("refactor-ticket", "refactor", "Tidied.")
        self.assertEqual(out.strip(), self.w.git("log", "-1", "--oneline", "--no-decorate", f"origin/{BRANCH}"))

    def test_kind_is_read_from_the_command_line(self):
        """`--kind docs` on the command line types the commit `docs`."""
        self.stage("README.md", "widgets, documented\n")
        self.main("refactor-ticket", "refactor", "Docs only.", "--kind", "docs")
        self.assertEqual(self.origin_subject(), f"docs: #{N} refactor")

    def test_a_refusal_exits_two(self):
        """A refused leg exits 2."""
        self.stage()
        self.assertEqual(self.main("implement-ticket", "refactor", "Wrong leg.")[0], 2)

    def test_a_refusal_says_why_on_stderr(self):
        """A refused leg prints the allowed leg words on stderr."""
        self.stage()
        _, _, err = self.main("implement-ticket", "refactor", "Wrong leg.")
        self.assertIn("implement green", err)

    def test_nothing_staged_exits_two(self):
        """A command line call with nothing staged exits 2."""
        self.assertEqual(self.main("refactor-ticket", "refactor", "Nothing here.")[0], 2)

    def test_a_rejected_push_exits_one(self):
        """A push origin refuses exits 1."""
        advance(self.w, {"src/elsewhere.py": "z = 3\n"}, subject="feat: someone else", branch=BRANCH)
        self.stage()
        self.assertEqual(self.main("refactor-ticket", "refactor", "Tidied.")[0], 1)

    def test_a_rejected_push_says_so_on_stderr(self):
        """A rejected push prints a line saying the push was rejected."""
        advance(self.w, {"src/elsewhere.py": "z = 3\n"}, subject="feat: someone else", branch=BRANCH)
        self.stage()
        _, _, err = self.main("refactor-ticket", "refactor", "Tidied.")
        self.assertIn("push", err.lower())

    def test_missing_arguments_exit_two(self):
        """A call without station, leg and message exits 2."""
        self.assertEqual(self.main("refactor-ticket")[0], 2)

    def test_an_unknown_kind_exits_two(self):
        """A `--kind` other than test or docs exits 2."""
        self.stage()
        self.assertEqual(self.main("refactor-ticket", "refactor", "Tidied.", "--kind", "feat")[0], 2)


if __name__ == "__main__":
    unittest.main()
