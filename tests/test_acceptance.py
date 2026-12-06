"""Acceptance tests for #109: implement-ticket and refactor-ticket validate
against the acceptance command instead of the ticket PR's full CI run.

Reuses the throwaway world from test_orchestrator: a bare origin, a working
clone as the current directory, and fake `gh` and `claude` first on PATH.
Acceptance commands are plain shell, and any file they write goes outside
the clone so the working tree stays clean.
"""

import contextlib
import io
import unittest
from unittest import mock

from test_orchestrator import BRANCH, FAIL, N, PASS, World, block, orc

GREEN = f"feat: #{N} implement green"
REFACTOR = f"refactor: #{N} refactor"
FOLD = f"test: #{N} tidy and fold"


class CommandLineAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)

    def main(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return orc.main(list(argv))

    def test_major_without_acceptance_returns_2_and_starts_nothing(self):
        """A major run without `--acceptance` returns 2 and starts no station."""
        self.w.red_branch()
        self.assertEqual((self.main("run", "7", BRANCH, "major"), self.w.claude_calls()), (2, []))

    def test_medium_without_acceptance_returns_2(self):
        """A medium run without `--acceptance` returns 2."""
        self.w.red_branch()
        self.assertEqual(self.main("run", "7", BRANCH, "medium"), 2)

    def test_missing_acceptance_prints_usage(self):
        """A major run without `--acceptance` prints usage to stderr."""
        self.w.red_branch()
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            orc.main(["run", "7", BRANCH, "major"])
        self.assertIn("--acceptance <command>", err.getvalue())

    def test_empty_acceptance_returns_2(self):
        """An empty `--acceptance` command returns 2."""
        self.w.red_branch()
        self.assertEqual(self.main("run", "7", BRANCH, "major", "--acceptance", ""), 2)

    def test_minor_with_acceptance_returns_2_and_starts_nothing(self):
        """A minor run given `--acceptance` returns 2 and starts no station."""
        self.w.branch()
        code = self.main("run", "7", BRANCH, "minor", "--acceptance", "exit 0")
        self.assertEqual((code, self.w.claude_calls()), (2, []))

    def test_repeated_acceptance_returns_2(self):
        """`--acceptance` given twice returns 2."""
        self.w.red_branch()
        self.assertEqual(self.main("run", "7", BRANCH, "major",
                                   "--acceptance", "exit 0", "--acceptance", "exit 0"), 2)

    def test_major_with_acceptance_runs_to_done(self):
        """A major run with a passing `--acceptance` command returns 0."""
        self.w.red_branch()
        self.assertEqual(self.main("run", "7", BRANCH, "major", "--acceptance", "exit 0"), 0)

    def test_acceptance_reaches_validation(self):
        """The `--acceptance` command judges implement-ticket, so a failing one halts the run."""
        self.w.red_branch()
        self.assertEqual(self.main("run", "7", BRANCH, "major", "--acceptance", "exit 1"), 3)

    def test_acceptance_may_follow_resume(self):
        """`--acceptance` after `--resume` and `--answer` is accepted."""
        self.w.red_branch()
        self.w.commit(GREEN)
        self.w.push()
        code = self.main("run", "7", BRANCH, "major", "--resume", "refactor-ticket", "5. Records", "opus",
                         "--answer", "keep it", "--acceptance", "exit 0")
        self.assertEqual(code, 0)


class RunAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()

    def count(self, station):
        return [s for s, _ in self.w.stations()].count(station)

    def test_implement_passes_on_acceptance_despite_failing_ci(self):
        """implement-ticket passes when the acceptance command passes, even with CI failing on stale tests."""
        self.w.set(checks={"*": PASS, GREEN: FAIL})
        orc.run(N, BRANCH, "major", acceptance="exit 0")
        self.assertEqual(self.count("implement-ticket"), 1)

    def test_refactor_passes_on_acceptance_despite_failing_ci(self):
        """refactor-ticket passes when the acceptance command passes, even with CI failing."""
        self.w.set(checks={"*": PASS, REFACTOR: FAIL})
        orc.run(N, BRANCH, "major", acceptance="exit 0")
        self.assertEqual(self.count("refactor-ticket"), 1)

    def test_stale_suite_run_ends_done(self):
        """A run whose CI fails until unit-test-ticket's commit ends done."""
        self.w.set(checks={"*": PASS, GREEN: FAIL, REFACTOR: FAIL})
        self.assertEqual(orc.run(N, BRANCH, "major", acceptance="exit 0").status, "done")

    def test_no_checks_does_not_halt_implement(self):
        """A head commit with no checks doesn't halt implement-ticket when it has an acceptance command."""
        self.w.set(checks={"*": PASS, GREEN: []})
        self.assertEqual(orc.run(N, BRANCH, "major", acceptance="exit 0").status, "done")

    def test_failing_acceptance_retries_on_opus(self):
        """A failing acceptance command reruns implement-ticket once on opus."""
        orc.run(N, BRANCH, "major", acceptance="exit 1")
        self.assertEqual(self.w.stations()[:2], [("implement-ticket", "sonnet"), ("implement-ticket", "opus")])

    def test_failing_acceptance_twice_names_the_exit_code(self):
        """Two failing acceptance runs halt with evidence naming the exit code."""
        outcome = orc.run(N, BRANCH, "major", acceptance="exit 5")
        self.assertIn("acceptance command exited 5", outcome.evidence)

    def test_unit_test_ticket_still_reads_ci(self):
        """unit-test-ticket is judged by CI, so failing checks on its commit fail it."""
        self.w.set(checks={"*": PASS, FOLD: FAIL})
        orc.run(N, BRANCH, "major", acceptance="exit 0")
        self.assertEqual(self.count("unit-test-ticket"), 2)

    def test_unit_test_ticket_still_halts_on_no_checks(self):
        """unit-test-ticket's head commit with no checks still halts the run."""
        self.w.set(checks={"*": PASS, FOLD: []})
        outcome = orc.run(N, BRANCH, "major", acceptance="exit 0")
        self.assertEqual((outcome.status, outcome.station), ("halt", "unit-test-ticket"))

    def test_resumed_run_uses_acceptance(self):
        """A resumed run judges the resumed station by the acceptance command."""
        self.w.commit(GREEN)
        self.w.push()
        outcome = orc.run(N, BRANCH, "major", orc.Resume(
            station="refactor-ticket", step="5. Records", answers=("keep it",), model="opus"),
            acceptance="exit 1")
        self.assertEqual((outcome.status, outcome.station), ("halt", "refactor-ticket"))


class MinorRouteTests(unittest.TestCase):
    def test_execute_ticket_still_reads_ci(self):
        """On the minor route, failing CI on execute-ticket's commit still fails it."""
        w = World(self)
        w.branch()
        w.set(checks={"*": PASS, f"feat: #{N} green": FAIL})
        orc.run(N, BRANCH, "minor")
        self.assertEqual([s for s, _ in w.stations()].count("execute-ticket"), 2)


class ValidateAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()
        self.before = self.w.head()
        self.marker = self.w.dir / "ran.txt"

    def check(self, station, acceptance, subject=GREEN, push=True):
        self.w.commit(subject)
        if push:
            self.w.push()
        return orc.validate(station, N, BRANCH, self.before, block(station), acceptance)

    def test_implement_passes_with_failing_ci(self):
        """implement-ticket with a passing command passes while CI fails."""
        self.w.set(checks={"*": FAIL})
        self.assertEqual(self.check("implement-ticket", "exit 0"), orc.Validation(failures=(), no_checks=False))

    def test_refactor_passes_with_failing_ci(self):
        """refactor-ticket with a passing command passes while CI fails."""
        self.w.set(checks={"*": FAIL})
        self.assertEqual(self.check("refactor-ticket", "exit 0", REFACTOR).failures, ())

    def test_no_checks_stays_false(self):
        """A head commit with no checks leaves no_checks False for an acceptance-judged station."""
        self.w.set(checks={"*": []})
        self.assertFalse(self.check("implement-ticket", "exit 0").no_checks)

    def test_nonzero_exit_fails_with_its_code(self):
        """A non-zero exit fails with a line naming the exit code."""
        self.assertEqual(self.check("implement-ticket", "exit 3").failures, ("acceptance command exited 3",))

    def test_runs_in_the_project_root(self):
        """The command runs in the current directory, the project root."""
        self.check("implement-ticket", f"pwd -P > '{self.marker}'")
        ran_in = self.marker.read_text().strip() if self.marker.exists() else None
        self.assertEqual(ran_in, str(self.w.work.resolve()))

    def test_runs_through_the_shell(self):
        """The command is a shell line, so `&&` chains work."""
        self.assertEqual(self.check("implement-ticket", "true && exit 4").failures,
                         ("acceptance command exited 4",))

    def test_dirty_tree_fails(self):
        """A tracked file changed in the project root fails the acceptance check."""
        self.w.commit(GREEN)
        self.w.push()
        self.w.write({"README.md": "changed\n"})
        failures = orc.validate("implement-ticket", N, BRANCH, self.before, block("implement-ticket"), "exit 0")
        self.assertEqual(failures.failures, ("uncommitted changes in the project root",))

    def test_dirty_tree_skips_the_command(self):
        """A dirty project root fails without running the command."""
        self.w.commit(GREEN)
        self.w.push()
        self.w.write({"README.md": "changed\n"})
        orc.validate("implement-ticket", N, BRANCH, self.before, block("implement-ticket"),
                     f"touch '{self.marker}'")
        self.assertFalse(self.marker.exists())

    def test_untracked_file_does_not_fail(self):
        """An untracked file in the project root doesn't count as a change."""
        self.w.commit(GREEN)
        self.w.push()
        self.w.write({".pytest_cache/leftover": "x\n"})
        failures = orc.validate("implement-ticket", N, BRANCH, self.before, block("implement-ticket"), "exit 0")
        self.assertEqual(failures.failures, ())

    def test_head_behind_origin_fails(self):
        """A HEAD that differs from origin/<branch> fails the acceptance check."""
        self.w.commit(GREEN)
        self.w.push()
        self.w.git("checkout", "-q", "--detach", "HEAD~1")
        failures = orc.validate("implement-ticket", N, BRANCH, self.before, block("implement-ticket"), "exit 0")
        self.assertIn(f"HEAD is not origin/{BRANCH}", failures.failures)

    def test_head_mismatch_skips_the_command(self):
        """A HEAD that differs from origin/<branch> fails without running the command."""
        self.w.commit(GREEN)
        self.w.push()
        self.w.git("checkout", "-q", "--detach", "HEAD~1")
        orc.validate("implement-ticket", N, BRANCH, self.before, block("implement-ticket"),
                     f"touch '{self.marker}'")
        self.assertFalse(self.marker.exists())

    def test_command_past_the_timeout_fails(self):
        """A command still running after ACCEPTANCE_TIMEOUT_SECONDS fails."""
        with mock.patch.object(orc, "ACCEPTANCE_TIMEOUT_SECONDS", 1):
            failures = self.check("implement-ticket", "sleep 10").failures
        self.assertEqual(len(failures), 1)
        self.assertTrue(failures[0].startswith("acceptance command still running after"))

    def test_unit_test_ticket_reads_ci_with_acceptance(self):
        """unit-test-ticket reads CI even when given an acceptance command."""
        self.w.set(checks={"*": FAIL})
        self.assertEqual(self.check("unit-test-ticket", "exit 0", FOLD).failures,
                         ("CI check tests ended failure",))

    def test_implement_without_acceptance_reads_ci(self):
        """implement-ticket with no acceptance command still reads CI."""
        self.w.set(checks={"*": FAIL})
        self.assertEqual(self.check("implement-ticket", None).failures, ("CI check tests ended failure",))


if __name__ == "__main__":
    unittest.main()
