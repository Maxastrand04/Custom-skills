"""Acceptance tests for #156: `ci.py failed <commit>` lists every failing test.

The tests reuse `test_ci.py`'s throwaway repo and fake `gh`, and run the
script as a station would, `python3 ci.py failed ...`.
"""

import unittest

from test_ci import CIWorld, log, run


class FailedTests(CIWorld):
    def logged(self, *lines, runs=None):
        """Give HEAD one finished check run, job 1, whose log holds `lines`."""
        self.world({self.sha: [runs or [run("test", "failure")]]}, logs={1: log(*lines)})

    def failed(self):
        return self.ci("failed", self.sha, "--poll", "0")

    def listed(self):
        return self.lines(self.failed())

    def test_a_failing_unittest_test_is_listed_by_its_dotted_id(self):
        """A unittest -v `... FAIL` line lists the test by its dotted id."""
        self.logged("test_login (tests.test_auth.AuthTests.test_login) ... FAIL")
        self.assertEqual(self.listed(), ["tests.test_auth.AuthTests.test_login"])

    def test_an_erroring_unittest_test_is_listed(self):
        """A unittest -v `... ERROR` line lists the test."""
        self.logged("test_login (tests.test_auth.AuthTests.test_login) ... ERROR")
        self.assertEqual(self.listed(), ["tests.test_auth.AuthTests.test_login"])

    def test_a_documented_unittest_failure_is_listed(self):
        """A documented test whose result sits on the line under its id is listed."""
        self.logged("test_login (tests.test_auth.AuthTests.test_login)",
                    "A user can log in. ... FAIL")
        self.assertEqual(self.listed(), ["tests.test_auth.AuthTests.test_login"])

    def test_a_unittest_failure_summary_is_listed(self):
        """A unittest `FAIL:` summary line lists the test."""
        self.logged("FAIL: test_login (tests.test_auth.AuthTests.test_login)")
        self.assertEqual(self.listed(), ["tests.test_auth.AuthTests.test_login"])

    def test_a_failed_subtest_lists_its_test(self):
        """A `FAIL:` summary naming a subtest lists the test, without the subtest's parameters."""
        self.logged("FAIL: test_login (tests.test_auth.AuthTests.test_login) (user='a')")
        self.assertEqual(self.listed(), ["tests.test_auth.AuthTests.test_login"])

    def test_a_failing_pytest_test_is_listed_by_its_node_id(self):
        """A pytest -v `FAILED` line lists the test as `<file>::<name>`."""
        self.logged("tests/test_auth.py::test_login FAILED                     [ 50%]")
        self.assertEqual(self.listed(), ["tests/test_auth.py::test_login"])

    def test_an_erroring_pytest_test_is_listed(self):
        """A pytest -v `ERROR` line lists the test."""
        self.logged("tests/test_auth.py::test_login ERROR")
        self.assertEqual(self.listed(), ["tests/test_auth.py::test_login"])

    def test_a_pytest_class_stays_in_the_node_id(self):
        """A pytest test inside a class keeps its class in the listed node id."""
        self.logged("tests/test_auth.py::AuthTests::test_login FAILED")
        self.assertEqual(self.listed(), ["tests/test_auth.py::AuthTests::test_login"])

    def test_a_parametrized_pytest_case_lists_its_test_once(self):
        """Two failing cases of one parametrized test list the test once, without parameters."""
        self.logged("tests/test_auth.py::test_login[a] FAILED",
                    "tests/test_auth.py::test_login[b] FAILED")
        self.assertEqual(self.listed(), ["tests/test_auth.py::test_login"])

    def test_a_pytest_short_summary_failure_is_listed(self):
        """A pytest short-summary `FAILED <id> - <reason>` line lists the test."""
        self.logged("FAILED tests/test_auth.py::test_login - AssertionError: no")
        self.assertEqual(self.listed(), ["tests/test_auth.py::test_login"])

    def test_a_pytest_xdist_failure_is_listed(self):
        """A pytest-xdist `[gw0] [ 50%] FAILED <id>` line lists the test."""
        self.logged("[gw0] [ 50%] FAILED tests/test_auth.py::test_login")
        self.assertEqual(self.listed(), ["tests/test_auth.py::test_login"])

    def test_a_failing_go_test_is_listed(self):
        """A go test -v `--- FAIL:` line lists the test by name."""
        self.logged("--- FAIL: TestLogin (0.00s)")
        self.assertEqual(self.listed(), ["TestLogin"])

    def test_a_failing_jest_test_is_listed_by_its_title(self):
        """A Jest `✕` line lists the test by its title, without its timing."""
        self.logged("    ✕ logs in (5 ms)")
        self.assertEqual(self.listed(), ["logs in"])

    def test_a_failing_vitest_test_is_listed_without_its_suite_path(self):
        """A Vitest `×` line lists the test by its title, without the suite path before it."""
        self.logged(" × auth > logs in 3ms")
        self.assertEqual(self.listed(), ["logs in"])

    def test_passing_tests_are_not_listed(self):
        """Tests the log reports passing are left out."""
        self.logged("test_a (t.T.test_a) ... ok", "test_b (t.T.test_b) ... FAIL",
                    "tests/test_c.py::test_c PASSED", "--- PASS: TestD (0.00s)", "  ✓ e works")
        self.assertEqual(self.listed(), ["t.T.test_b"])

    def test_skipped_tests_are_not_listed(self):
        """A skipped test is left out, since it neither passed nor failed."""
        self.logged("test_a (t.T.test_a) ... skipped 'later'", "tests/test_b.py::test_b SKIPPED",
                    "test_c (t.T.test_c) ... FAIL")
        self.assertEqual(self.listed(), ["t.T.test_c"])

    def test_lines_are_sorted(self):
        """Failing tests are listed in sorted order, not log order."""
        self.logged("test_b (t.T.test_b) ... FAIL", "test_a (t.T.test_a) ... FAIL")
        self.assertEqual(self.listed(), ["t.T.test_a", "t.T.test_b"])

    def test_a_test_reported_twice_is_listed_once(self):
        """A test both a result line and a summary line report failing is listed once."""
        self.logged("test_a (t.T.test_a) ... FAIL", "FAIL: test_a (t.T.test_a)")
        self.assertEqual(self.listed(), ["t.T.test_a"])

    def test_a_test_failing_in_two_jobs_is_listed_once(self):
        """A test two matrix jobs both report failing is listed once."""
        self.world({self.sha: [[run("py3.11", "failure", job=1), run("py3.12", "failure", job=2)]]},
                   logs={1: log("test_a (t.T.test_a) ... FAIL"), 2: log("test_a (t.T.test_a) ... FAIL")})
        self.assertEqual(self.listed(), ["t.T.test_a"])

    def test_reads_every_jobs_log(self):
        """Failures from every job's log are listed together."""
        self.world({self.sha: [[run("py", "failure", job=1), run("go", "failure", job=2)]]},
                   logs={1: log("test_a (t.T.test_a) ... FAIL"), 2: log("--- FAIL: TestB (0.01s)")})
        self.assertEqual(self.listed(), ["TestB", "t.T.test_a"])

    def test_color_codes_are_ignored(self):
        """Escape sequences a runner colours its output with don't hide a failure."""
        self.logged("tests/test_auth.py::test_login \x1b[31mFAILED\x1b[0m")
        self.assertEqual(self.listed(), ["tests/test_auth.py::test_login"])

    def test_a_failure_exits_one_after_listing_it(self):
        """At least one failing test exits 1, after listing every one."""
        self.logged("test_a (t.T.test_a) ... FAIL")
        proc = self.failed()
        self.assertEqual((proc.returncode, self.lines(proc)), (1, ["t.T.test_a"]))

    def test_no_failing_test_exits_zero_printing_nothing(self):
        """Logs that report only passing tests exit 0 and print nothing."""
        self.logged("test_a (t.T.test_a) ... ok", runs=[run("test")])
        proc = self.failed()
        self.assertEqual((proc.returncode, proc.stdout), (0, ""))

    def test_a_failing_check_that_names_no_test_exits_zero(self):
        """A failing lint job whose log names no failed test adds no line and exits 0."""
        self.logged("src/a.py:3:1: F401 'os' imported but unused", runs=[run("lint", "failure")])
        proc = self.failed()
        self.assertEqual((proc.returncode, proc.stdout), (0, ""))

    def test_a_skipped_run_has_no_log_to_read(self):
        """A skipped check run's log is never asked for."""
        self.logged("test_a (t.T.test_a) ... FAIL",
                    runs=[run("test", "failure"), run("deploy", "skipped", job=2)])
        self.assertEqual(self.listed(), ["t.T.test_a"])

    def test_a_cancelled_run_has_no_log_to_read(self):
        """A cancelled check run's log is never asked for."""
        self.logged("test_a (t.T.test_a) ... FAIL",
                    runs=[run("test", "failure"), run("publish", "cancelled", job=2)])
        self.assertEqual(self.listed(), ["t.T.test_a"])

    def test_another_apps_run_has_no_log_to_read(self):
        """A check run from an app other than GitHub Actions has no log asked for."""
        self.logged("test_a (t.T.test_a) ... FAIL",
                    runs=[run("test", "failure"), run("coverage", "failure", job=2, app="codecov")])
        self.assertEqual(self.listed(), ["t.T.test_a"])

    def test_waits_for_runs_to_finish_before_reading_logs(self):
        """A run still in progress is waited on, then its finished log is read."""
        self.world({self.sha: [[run("test", status="in_progress")], [run("test", "failure")]]},
                   logs={1: log("test_a (t.T.test_a) ... FAIL")})
        self.assertEqual(self.listed(), ["t.T.test_a"])

    def test_resolves_head(self):
        """`HEAD` resolves through git to the commit whose logs are read."""
        self.logged("test_a (t.T.test_a) ... FAIL")
        self.assertEqual(self.lines(self.ci("failed", "HEAD", "--poll", "0")), ["t.T.test_a"])

    def test_no_check_runs_exits_three_printing_nothing(self):
        """A commit with no check runs exits 3 and prints nothing, as for `checks`."""
        self.world({self.sha: [[]]})
        proc = self.failed()
        self.assertEqual((proc.returncode, proc.stdout), (3, ""))

    def test_an_unknown_commit_exits_two(self):
        """A commit git can't resolve exits 2."""
        self.assertEqual(self.ci("failed", "no-such-ref", "--poll", "0").returncode, 2)

    def test_an_unknown_commit_explains_on_stderr(self):
        """A commit git can't resolve is named in the stderr message."""
        self.assertIn("no-such-ref", self.ci("failed", "no-such-ref", "--poll", "0").stderr)

    def test_a_failed_gh_call_exits_four(self):
        """A `gh` call that fails exits 4."""
        self.world({}, fail=True)
        self.assertEqual(self.failed().returncode, 4)

    def test_a_missing_job_log_exits_four(self):
        """A job log `gh` can't fetch exits 4."""
        self.world({self.sha: [[run("test", "failure", job=9)]]}, logs={})
        self.assertEqual(self.failed().returncode, 4)


if __name__ == "__main__":
    unittest.main()
