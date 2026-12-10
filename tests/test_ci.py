"""Tests for `kanban/pr-ticket/ci.py`, which reads a commit's CI.

Every test runs the script as a caller would, `python3 ci.py ...`, from a
throwaway git repo, with a fake `gh` first on PATH. The fake reads the JSON
file named by FAKE_CI and answers two `gh api` paths:

- `.../commits/<full sha>/check-runs` prints `{"total_count", "check_runs"}`.
  The world's `snapshots` for that sha are returned one per call, the last one
  repeating, so a test can show checks still running and then finished. With a
  `page_size`, `--paginate` prints one such object per page, back to back, and
  a call without it gets the first page only. A `reply` is printed instead.
- `.../actions/jobs/<id>/logs` prints that job's log text. Like real `gh`, it
  refuses a log holding an escape sequence unless `--allow-escape-sequences`
  is passed.

Any other call, an unknown sha's logs, or a world with `fail` set, exits 1 with
an HTTP error on stderr, or with nothing on stderr when the world is `silent`.
The fake ignores `-X GET` and headers, and rejects `--jq` and `-q`, since it
can't run jq.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CI = ROOT / "kanban" / "pr-ticket" / "ci.py"

FAKE_GH = textwrap.dedent(r'''
    #!/usr/bin/env python3
    import json, os, re, sys
    path = os.environ["FAKE_CI"]
    world = json.load(open(path))
    argv = sys.argv[1:]
    def save():
        json.dump(world, open(path, "w"))
    def die(message):
        save()
        sys.stderr.write(message + "\n")
        sys.exit(1)
    if world.get("silent"):
        sys.exit(1)
    if world.get("fail"):
        die("HTTP 502: Bad Gateway")
    if "--jq" in argv or "-q" in argv:
        die("fake gh: --jq unsupported")
    if not argv or argv[0] != "api":
        die("fake gh: unsupported %r" % argv)
    target = " ".join(argv)
    runs = re.search(r"commits/([0-9a-f]{40})/check-runs", target)
    logs = re.search(r"actions/jobs/(\d+)/logs", target)
    if runs:
        sha = runs.group(1)
        if "reply" in world:
            save()
            sys.stdout.write(world["reply"])
            sys.exit(0)
        snapshots = world["snapshots"].get(sha, [[]])
        seen = world.setdefault("reads", {}).get(sha, 0)
        world["reads"][sha] = seen + 1
        snapshot = snapshots[min(seen, len(snapshots) - 1)]
        save()
        size = world.get("page_size") or len(snapshot) or 1
        pages = [snapshot[i:i + size] for i in range(0, len(snapshot), size)] or [[]]
        if "--paginate" not in argv:
            pages = pages[:1]
        for page in pages:
            print(json.dumps({"total_count": len(snapshot), "check_runs": page}))
    elif logs:
        job = logs.group(1)
        if job not in world.get("logs", {}):
            die("HTTP 404: Not Found")
        if "\x1b" in world["logs"][job] and "--allow-escape-sequences" not in argv:
            die("the response contains terminal escape sequences; "
                "pass --allow-escape-sequences to output it anyway")
        save()
        sys.stdout.write(world["logs"][job])
    else:
        die("fake gh: unsupported %r" % argv)
''').lstrip()

STAMP = "2026-12-10T10:00:00.0000000Z "


def run(name, conclusion="success", status="completed", job=1, app=None):
    """A check run as GitHub's check-runs endpoint returns it."""
    result = {"id": job, "name": name, "status": status,
              "conclusion": conclusion if status == "completed" else None}
    if app:
        result["app"] = {"slug": app}
    return result


def log(*lines):
    """A job log, every line carrying the timestamp GitHub Actions prefixes."""
    return "".join(STAMP + line + "\n" for line in lines)


class CIWorld(unittest.TestCase):
    """A git repo with one commit as the current directory, and the fake `gh`."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.repo = base / "repo"
        self.repo.mkdir()
        git = ["git", "-C", str(self.repo)]
        subprocess.run([*git, "init", "-q"], check=True)
        (self.repo / "a.txt").write_text("a\n")
        subprocess.run([*git, "add", "a.txt"], check=True)
        subprocess.run([*git, "-c", "user.name=t", "-c", "user.email=t@t",
                        "commit", "-q", "-m", "one"], check=True)
        self.sha = subprocess.run([*git, "rev-parse", "HEAD"], check=True,
                                  capture_output=True, text=True).stdout.strip()
        bin_dir = base / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(0o755)
        self.world_path = base / "world.json"
        self.world({})
        self.env = dict(os.environ, FAKE_CI=str(self.world_path),
                        PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    def world(self, snapshots, logs=None, **options):
        """Set the fake's check-run snapshots per sha, job logs by id, and other options."""
        self.world_path.write_text(json.dumps(
            {"snapshots": snapshots, "logs": {str(k): v for k, v in (logs or {}).items()},
             **options}))

    def checks(self, runs, **options):
        """Give HEAD one finished snapshot of `runs`."""
        self.world({self.sha: [runs]}, **options)

    def ci(self, *args, timeout=20):
        return subprocess.run([sys.executable, str(CI), *args], cwd=self.repo, env=self.env,
                              capture_output=True, text=True, timeout=timeout)

    def lines(self, proc):
        return proc.stdout.splitlines()


class ChecksTests(CIWorld):
    def test_all_passing_runs_exit_zero(self):
        """Every check run concluding success exits 0."""
        self.checks([run("lint"), run("test", job=2)])
        self.assertEqual(self.ci("checks", self.sha, "--poll", "0").returncode, 0)

    def test_prints_one_line_per_run_sorted_by_name(self):
        """Each check run prints as `<result> <name>`, sorted by name."""
        self.checks([run("unit tests", job=1), run("build", job=2)])
        self.assertEqual(self.lines(self.ci("checks", self.sha, "--poll", "0")),
                         ["pass build", "pass unit tests"])

    def test_a_failed_run_exits_one(self):
        """One check run concluding failure exits 1, after printing every run."""
        self.checks([run("lint"), run("test", "failure", job=2)])
        proc = self.ci("checks", self.sha, "--poll", "0")
        self.assertEqual((proc.returncode, self.lines(proc)), (1, ["pass lint", "fail test"]))

    def test_a_failed_run_prints_fail(self):
        """A check run concluding failure prints as `fail <name>`."""
        self.checks([run("test", "failure")])
        self.assertIn("fail test", self.lines(self.ci("checks", self.sha, "--poll", "0")))

    def test_every_failing_conclusion_reads_fail(self):
        """timed_out, cancelled, action_required and startup_failure each read as fail."""
        for conclusion in ("timed_out", "cancelled", "action_required", "startup_failure"):
            with self.subTest(conclusion=conclusion):
                self.checks([run("test", conclusion)])
                proc = self.ci("checks", self.sha, "--poll", "0")
                self.assertEqual((proc.returncode, self.lines(proc)), (1, ["fail test"]))

    def test_skipped_and_neutral_runs_read_skipped(self):
        """skipped and neutral each print as `skipped <name>`."""
        for conclusion in ("skipped", "neutral"):
            with self.subTest(conclusion=conclusion):
                self.checks([run("deploy", conclusion)])
                self.assertEqual(self.lines(self.ci("checks", self.sha, "--poll", "0")),
                                 ["skipped deploy"])

    def test_skipped_runs_beside_passing_ones_exit_zero(self):
        """Skipped check runs don't fail an otherwise passing commit."""
        self.checks([run("test"), run("deploy", "skipped", job=2)])
        self.assertEqual(self.ci("checks", self.sha, "--poll", "0").returncode, 0)

    def test_reads_every_page_of_check_runs(self):
        """Check runs spread over several pages are all printed."""
        self.checks([run("lint"), run("test", job=2)], page_size=1)
        self.assertEqual(self.lines(self.ci("checks", self.sha, "--poll", "0")),
                         ["pass lint", "pass test"])

    def test_no_check_runs_exits_three_printing_nothing(self):
        """A commit with no check runs exits 3 and prints nothing on stdout."""
        self.checks([])
        proc = self.ci("checks", self.sha, "--poll", "0")
        self.assertEqual((proc.returncode, proc.stdout), (3, ""))

    def test_no_check_runs_returns_without_waiting(self):
        """A commit with no check runs returns at once, even with a long poll."""
        self.checks([])
        start = time.monotonic()
        self.ci("checks", self.sha, "--poll", "30", timeout=25)
        self.assertLess(time.monotonic() - start, 10)

    def test_waits_while_a_run_is_in_progress(self):
        """A run still in progress is read again until it finishes, and its result printed."""
        self.world({self.sha: [[run("test", status="in_progress")],
                               [run("test", status="in_progress")],
                               [run("test", "failure")]]})
        proc = self.ci("checks", self.sha, "--poll", "0")
        self.assertEqual((proc.returncode, self.lines(proc)), (1, ["fail test"]))

    def test_waits_while_a_run_is_queued(self):
        """A queued run is waited on like one in progress."""
        self.world({self.sha: [[run("test", status="queued")], [run("test")]]})
        proc = self.ci("checks", self.sha, "--poll", "0")
        self.assertEqual((proc.returncode, self.lines(proc)), (0, ["pass test"]))

    def test_waits_for_every_run_not_just_the_first(self):
        """One finished run doesn't end the wait while another is still running."""
        self.world({self.sha: [[run("lint"), run("test", status="in_progress", job=2)],
                               [run("lint"), run("test", "failure", job=2)]]})
        proc = self.ci("checks", self.sha, "--poll", "0")
        self.assertEqual((proc.returncode, self.lines(proc)), (1, ["pass lint", "fail test"]))

    def test_resolves_head_to_the_full_sha(self):
        """`HEAD` resolves through git and reads the full sha's check runs."""
        self.checks([run("test")])
        self.assertEqual(self.lines(self.ci("checks", "HEAD", "--poll", "0")), ["pass test"])

    def test_resolves_a_short_sha(self):
        """A short sha resolves to the full one."""
        self.checks([run("test")])
        self.assertEqual(self.lines(self.ci("checks", self.sha[:7], "--poll", "0")), ["pass test"])

    def test_an_unknown_commit_exits_two(self):
        """A commit git can't resolve exits 2."""
        self.assertEqual(self.ci("checks", "no-such-ref", "--poll", "0").returncode, 2)

    def test_an_unknown_commit_explains_on_stderr(self):
        """A commit git can't resolve is named in the stderr message."""
        self.assertIn("no-such-ref", self.ci("checks", "no-such-ref", "--poll", "0").stderr)

    def test_no_subcommand_exits_two(self):
        """Running with no subcommand exits 2."""
        self.assertEqual(self.ci().returncode, 2)

    def test_a_negative_poll_exits_two(self):
        """`--poll` below zero is a bad argument."""
        self.checks([run("test")])
        self.assertEqual(self.ci("checks", self.sha, "--poll", "-1").returncode, 2)

    def test_a_poll_that_is_no_number_exits_two(self):
        """`--poll` given a word is a bad argument."""
        self.checks([run("test")])
        self.assertEqual(self.ci("checks", self.sha, "--poll", "soon").returncode, 2)

    def test_a_failed_gh_call_exits_four(self):
        """A `gh` call that fails exits 4."""
        self.world({}, fail=True)
        self.assertEqual(self.ci("checks", self.sha, "--poll", "0").returncode, 4)

    def test_a_failed_gh_call_names_gh(self):
        """A failed `gh` call's stderr names the call."""
        self.world({}, fail=True)
        self.assertIn("gh api", self.ci("checks", self.sha, "--poll", "0").stderr)

    def test_a_failed_gh_call_carries_its_error(self):
        """A failed `gh` call's stderr carries gh's first error line."""
        self.world({}, fail=True)
        self.assertIn("HTTP 502: Bad Gateway", self.ci("checks", self.sha, "--poll", "0").stderr)

    def test_a_silent_gh_failure_names_its_exit_code(self):
        """A `gh` that fails without a message is reported by its exit code."""
        self.world({}, silent=True)
        self.assertIn("failed: exit 1", self.ci("checks", self.sha, "--poll", "0").stderr)

    def test_a_missing_gh_exits_four(self):
        """With no `gh` on PATH the read fails with exit 4."""
        only_git = Path(self.tmp.name) / "only-git"
        only_git.mkdir()
        (only_git / "git").symlink_to(shutil.which("git"))
        self.env["PATH"] = str(only_git)
        self.assertEqual(self.ci("checks", self.sha, "--poll", "0").returncode, 4)

    def test_an_unreadable_reply_exits_four(self):
        """A `gh` reply that isn't the expected JSON exits 4."""
        self.world({}, reply="<html>")
        self.assertEqual(self.ci("checks", self.sha, "--poll", "0").returncode, 4)


class TestsTests(CIWorld):
    def logged(self, *lines, runs=None):
        """Give HEAD one finished check run, job 1, whose log holds `lines`."""
        self.world({self.sha: [runs or [run("test")]]}, logs={1: log(*lines)})

    def statuses(self, *names):
        return self.lines(self.ci("tests", self.sha, *names, "--poll", "0"))

    def test_unittest_ok_reads_passed(self):
        """A unittest -v `... ok` line marks the test passed."""
        self.logged("test_login (tests.test_auth.AuthTests.test_login) ... ok")
        self.assertEqual(self.statuses("test_login"), ["passed test_login"])

    def test_unittest_fail_reads_failed(self):
        """A unittest -v `... FAIL` line marks the test failed."""
        self.logged("test_login (tests.test_auth.AuthTests.test_login) ... FAIL")
        self.assertEqual(self.statuses("test_login"), ["failed test_login"])

    def test_unittest_error_reads_failed(self):
        """A unittest -v `... ERROR` line marks the test failed."""
        self.logged("test_login (tests.test_auth.AuthTests.test_login) ... ERROR")
        self.assertEqual(self.statuses("test_login"), ["failed test_login"])

    def test_unittest_skipped_reads_missing(self):
        """A skipped unittest test is missing, since nothing asserted it."""
        self.logged("test_login (tests.test_auth.AuthTests.test_login) ... skipped 'later'")
        self.assertEqual(self.statuses("test_login"), ["missing test_login"])

    def test_a_documented_unittest_test_reads_its_result(self):
        """unittest -v puts a documented test's result on the line under its id."""
        self.logged("test_login (tests.test_auth.AuthTests.test_login)",
                    "A user can log in. ... ok")
        self.assertEqual(self.statuses("test_login"), ["passed test_login"])

    def test_unittest_failure_summary_reads_failed(self):
        """A unittest `FAIL:` summary line marks the test failed."""
        self.logged("FAIL: test_login (tests.test_auth.AuthTests.test_login)")
        self.assertEqual(self.statuses("test_login"), ["failed test_login"])

    def test_a_failed_subtest_reads_failed(self):
        """A `FAIL:` summary naming a subtest marks its test failed."""
        self.logged("FAIL: test_login (tests.test_auth.AuthTests.test_login) (user='a')")
        self.assertEqual(self.statuses("test_login"), ["failed test_login"])

    def test_pytest_passed_reads_passed(self):
        """A pytest -v `PASSED` line marks the test passed."""
        self.logged("tests/test_auth.py::test_login PASSED                    [ 50%]")
        self.assertEqual(self.statuses("test_login"), ["passed test_login"])

    def test_pytest_failed_reads_failed(self):
        """A pytest -v `FAILED` line marks the test failed."""
        self.logged("tests/test_auth.py::test_login FAILED                    [ 50%]")
        self.assertEqual(self.statuses("test_login"), ["failed test_login"])

    def test_pytest_error_reads_failed(self):
        """A pytest -v `ERROR` line marks the test failed."""
        self.logged("tests/test_auth.py::test_login ERROR                     [ 50%]")
        self.assertEqual(self.statuses("test_login"), ["failed test_login"])

    def test_pytest_skipped_reads_missing(self):
        """A skipped pytest test is missing, since nothing asserted it."""
        self.logged("tests/test_auth.py::test_login SKIPPED                   [ 50%]")
        self.assertEqual(self.statuses("test_login"), ["missing test_login"])

    def test_a_parametrized_pytest_case_reads_its_result(self):
        """A pytest case's `[...]` suffix is no part of the test's name."""
        self.logged("tests/test_auth.py::test_login[admin] PASSED             [ 50%]")
        self.assertEqual(self.statuses("test_login"), ["passed test_login"])

    def test_pytest_xdist_line_reads_its_result(self):
        """pytest-xdist puts the worker and the result before the test."""
        self.logged("[gw0] [ 50%] PASSED tests/test_auth.py::test_login")
        self.assertEqual(self.statuses("test_login"), ["passed test_login"])

    def test_pytest_short_summary_reads_failed(self):
        """pytest's short summary `FAILED <test> - <reason>` marks the test failed."""
        self.logged("FAILED tests/test_auth.py::test_login - assert 1 == 2")
        self.assertEqual(self.statuses("test_login"), ["failed test_login"])

    def test_go_pass_reads_passed(self):
        """A go test -v `--- PASS:` line marks the test passed."""
        self.logged("--- PASS: TestLogin (0.00s)")
        self.assertEqual(self.statuses("TestLogin"), ["passed TestLogin"])

    def test_go_fail_reads_failed(self):
        """A go test -v `--- FAIL:` line marks the test failed."""
        self.logged("--- FAIL: TestLogin (0.01s)")
        self.assertEqual(self.statuses("TestLogin"), ["failed TestLogin"])

    def test_jest_tick_reads_passed(self):
        """A Jest or Vitest `✓` line marks the titled test passed."""
        self.logged("    ✓ logs in (3 ms)")
        self.assertEqual(self.statuses("logs in"), ["passed logs in"])

    def test_heavy_tick_reads_passed(self):
        """A `✔` line marks the titled test passed, as `✓` does."""
        self.logged("    ✔ logs in (3 ms)")
        self.assertEqual(self.statuses("logs in"), ["passed logs in"])

    def test_jest_cross_reads_failed(self):
        """A Jest `✕` line marks the titled test failed."""
        self.logged("    ✕ logs in (3 ms)")
        self.assertEqual(self.statuses("logs in"), ["failed logs in"])

    def test_vitest_cross_reads_failed(self):
        """A Vitest `×` line marks the titled test failed."""
        self.logged("   × logs in 3ms")
        self.assertEqual(self.statuses("logs in"), ["failed logs in"])

    def test_vitest_suite_path_is_no_part_of_the_title(self):
        """A `<suite> > ` path before the title is skipped over."""
        self.logged("   ✓ auth > logs in 3ms")
        self.assertEqual(self.statuses("logs in"), ["passed logs in"])

    def test_color_codes_are_ignored(self):
        """A result line wrapped in terminal color codes still reads."""
        self.logged("    \x1b[32m✓\x1b[39m logs in (3 ms)")
        self.assertEqual(self.statuses("logs in"), ["passed logs in"])

    def test_a_name_with_no_result_line_reads_missing(self):
        """A test no log line reports a result for is missing."""
        self.logged("test_other (tests.test_auth.AuthTests.test_other) ... ok")
        self.assertEqual(self.statuses("test_login"), ["missing test_login"])

    def test_a_name_mentioned_without_a_result_reads_missing(self):
        """A log line naming the test without a runner's result word doesn't count."""
        self.logged("collecting test_login from tests/test_auth.py")
        self.assertEqual(self.statuses("test_login"), ["missing test_login"])

    def test_a_longer_name_lends_no_result_to_its_prefix(self):
        """`test_login_fails` passing says nothing about `test_login`."""
        self.logged("test_login_fails (tests.test_auth.AuthTests.test_login_fails) ... ok")
        self.assertEqual(self.statuses("test_login"), ["missing test_login"])

    def test_the_file_prefix_is_dropped(self):
        """A `<file>::` prefix is dropped before matching, and kept in the printed line."""
        self.logged("test_login (tests.test_auth.AuthTests.test_login) ... ok")
        self.assertEqual(self.statuses("tests/test_auth.py::test_login"),
                         ["passed tests/test_auth.py::test_login"])

    def test_a_class_between_file_and_name_is_dropped(self):
        """A `<file>::<class>::` prefix is dropped before matching."""
        self.logged("test_login (tests.test_auth.AuthTests.test_login) ... ok")
        self.assertEqual(self.statuses("tests/test_auth.py::AuthTests::test_login"),
                         ["passed tests/test_auth.py::AuthTests::test_login"])

    def test_lines_follow_the_order_names_were_given(self):
        """One line per name, in the order given."""
        self.logged("test_a (t.T.test_a) ... ok", "test_b (t.T.test_b) ... FAIL")
        self.assertEqual(self.statuses("test_b", "test_c", "test_a"),
                         ["failed test_b", "missing test_c", "passed test_a"])

    def test_a_failure_in_any_job_wins(self):
        """A test passing in one job and failing in another is failed."""
        self.world({self.sha: [[run("py3.11", job=1), run("py3.12", "failure", job=2)]]},
                   logs={1: log("test_login (t.T.test_login) ... ok"),
                         2: log("test_login (t.T.test_login) ... FAIL")})
        self.assertEqual(self.statuses("test_login"), ["failed test_login"])

    def test_reads_every_jobs_log(self):
        """A test reported only in the second job's log is found."""
        self.world({self.sha: [[run("lint", job=1), run("test", job=2)]]},
                   logs={1: log("All checks passed"), 2: log("test_login (t.T.test_login) ... ok")})
        self.assertEqual(self.statuses("test_login"), ["passed test_login"])

    def test_a_skipped_run_has_no_log_to_read(self):
        """A skipped check run's log is never asked for."""
        self.logged("test_login (t.T.test_login) ... ok",
                    runs=[run("test"), run("deploy", "skipped", job=2)])
        self.assertEqual(self.statuses("test_login"), ["passed test_login"])

    def test_a_cancelled_run_has_no_log_to_read(self):
        """A cancelled check run's log is never asked for, since one cancelled before it started has none."""
        self.logged("test_login (t.T.test_login) ... ok",
                    runs=[run("test"), run("publish", "cancelled", job=2)])
        self.assertEqual(self.statuses("test_login"), ["passed test_login"])

    def test_another_apps_run_has_no_log_to_read(self):
        """A check run from an app other than GitHub Actions has no log asked for."""
        self.logged("test_login (t.T.test_login) ... ok",
                    runs=[run("test"), run("coverage", job=2, app="codecov")])
        self.assertEqual(self.statuses("test_login"), ["passed test_login"])

    def test_waits_for_runs_to_finish_before_reading_logs(self):
        """A run still in progress is waited on, then its finished log is read."""
        self.world({self.sha: [[run("test", status="in_progress")], [run("test")]]},
                   logs={1: log("test_login (t.T.test_login) ... ok")})
        self.assertEqual(self.statuses("test_login"), ["passed test_login"])

    def test_a_failed_test_still_exits_zero(self):
        """Reading a failed test is a successful read, so the exit code is 0."""
        self.logged("test_login (t.T.test_login) ... FAIL")
        self.assertEqual(self.ci("tests", self.sha, "test_login", "--poll", "0").returncode, 0)

    def test_no_check_runs_exits_three_printing_nothing(self):
        """A commit with no check runs exits 3 and prints no test lines, as for `checks`."""
        self.world({self.sha: [[]]})
        proc = self.ci("tests", self.sha, "test_login", "--poll", "0")
        self.assertEqual((proc.returncode, proc.stdout), (3, ""))

    def test_no_names_exits_two(self):
        """`tests` with a commit but no name exits 2."""
        self.logged("test_login (t.T.test_login) ... ok")
        self.assertEqual(self.ci("tests", self.sha, "--poll", "0").returncode, 2)

    def test_an_unknown_commit_exits_two(self):
        """A commit git can't resolve exits 2."""
        self.assertEqual(self.ci("tests", "no-such-ref", "test_login", "--poll", "0").returncode, 2)

    def test_a_failed_gh_call_exits_four(self):
        """A `gh` call that fails exits 4."""
        self.world({}, fail=True)
        self.assertEqual(self.ci("tests", self.sha, "test_login", "--poll", "0").returncode, 4)

    def test_a_missing_job_log_exits_four(self):
        """A job log `gh` can't fetch exits 4."""
        self.world({self.sha: [[run("test", job=9)]]}, logs={})
        self.assertEqual(self.ci("tests", self.sha, "test_login", "--poll", "0").returncode, 4)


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

    def test_a_unittest_id_without_its_method_gains_it(self):
        """unittest before Python 3.11 names only the class in brackets, and the method is added."""
        self.logged("test_login (tests.test_auth.AuthTests) ... FAIL")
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

    def test_a_unittest_error_summary_is_listed(self):
        """A unittest `ERROR:` summary line lists the test."""
        self.logged("ERROR: test_login (tests.test_auth.AuthTests.test_login)")
        self.assertEqual(self.listed(), ["tests.test_auth.AuthTests.test_login"])

    def test_a_failed_subtest_lists_its_test(self):
        """A `FAIL:` summary naming a subtest lists the test, without the subtest's parameters."""
        self.logged("FAIL: test_login (tests.test_auth.AuthTests.test_login) (user='a')")
        self.assertEqual(self.listed(), ["tests.test_auth.AuthTests.test_login"])

    def test_a_failed_subtest_with_a_message_lists_its_test(self):
        """A subtest's `[message]` is left off the listed test."""
        self.logged("FAIL: test_login (tests.test_auth.AuthTests.test_login) [admin] (user='a')")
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

    def test_a_pytest_collection_error_lists_its_check(self):
        """A file pytest can't collect names no test, so its failing check is listed instead."""
        self.logged("ERROR tests/test_auth.py - ImportError: no module")
        self.assertEqual(self.listed(), ["check: test"])

    def test_a_failing_go_test_is_listed(self):
        """A go test -v `--- FAIL:` line lists the test by name."""
        self.logged("--- FAIL: TestLogin (0.00s)")
        self.assertEqual(self.listed(), ["TestLogin"])

    def test_a_failed_go_subtest_lists_its_parent_test(self):
        """A go `<test>/<subtest>` failure lists the test."""
        self.logged("    --- FAIL: TestLogin/admin (0.00s)")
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

    def test_a_failing_check_that_names_no_test_is_listed_as_a_check(self):
        """A failing lint job whose log names no failed test is listed by its check name, exiting 1."""
        self.logged("src/a.py:3:1: F401 'os' imported but unused", runs=[run("lint", "failure")])
        proc = self.failed()
        self.assertEqual((proc.returncode, self.lines(proc)), (1, ["check: lint"]))

    def test_a_check_naming_no_test_is_listed_after_another_checks_tests(self):
        """A failing check that names no test is listed after the tests other checks name."""
        self.world({self.sha: [[run("test", "failure", job=1), run("lint", "failure", job=2)]]},
                   logs={1: log("test_a (t.T.test_a) ... FAIL"),
                         2: log("src/a.py:3:1: F401 'os' imported but unused")})
        self.assertEqual(self.listed(), ["t.T.test_a", "check: lint"])

    def test_a_skipped_run_has_no_log_to_read(self):
        """A skipped check run's log is never asked for."""
        self.logged("test_a (t.T.test_a) ... FAIL",
                    runs=[run("test", "failure"), run("deploy", "skipped", job=2)])
        self.assertEqual(self.listed(), ["t.T.test_a"])

    def test_a_cancelled_run_has_no_log_to_read(self):
        """A cancelled check run's log is never asked for."""
        self.logged("test_a (t.T.test_a) ... FAIL",
                    runs=[run("test", "failure"), run("publish", "cancelled", job=2)])
        self.assertEqual(self.listed(), ["t.T.test_a", "check: publish"])

    def test_another_apps_run_has_no_log_to_read(self):
        """A check run from an app other than GitHub Actions has no log asked for."""
        self.logged("test_a (t.T.test_a) ... FAIL",
                    runs=[run("test", "failure"), run("coverage", "failure", job=2, app="codecov")])
        self.assertEqual(self.listed(), ["t.T.test_a", "check: coverage"])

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
