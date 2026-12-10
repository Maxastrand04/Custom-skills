"""Acceptance tests for #154: `kanban/pr-ticket/ci.py` reads a commit's CI.

Every test runs the script as a station would, `python3 ci.py ...`, from a
throwaway git repo, with a fake `gh` first on PATH. The fake reads the JSON
file named by FAKE_CI and answers two `gh api` paths:

- `.../commits/<full sha>/check-runs` prints `{"total_count", "check_runs"}`.
  The world's `snapshots` for that sha are returned one per call, the last one
  repeating, so a test can show checks still running and then finished.
- `.../actions/jobs/<id>/logs` prints that job's log text.

Any other call, an unknown sha's logs, or a world with `fail` set, exits 1 with
an HTTP error on stderr. The fake ignores `--paginate`, `-X GET` and headers,
and rejects `--jq` and `-q`, since it can't run jq. Every call is logged to the
world's `calls`.
"""

import json
import os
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
    world.setdefault("calls", []).append(argv)
    def save():
        json.dump(world, open(path, "w"))
    def die(message):
        save()
        sys.stderr.write(message + "\n")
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
        snapshots = world["snapshots"].get(sha, [[]])
        seen = world.setdefault("reads", {}).get(sha, 0)
        world["reads"][sha] = seen + 1
        snapshot = snapshots[min(seen, len(snapshots) - 1)]
        save()
        print(json.dumps({"total_count": len(snapshot), "check_runs": snapshot}))
    elif logs:
        job = logs.group(1)
        if job not in world.get("logs", {}):
            die("HTTP 404: Not Found")
        save()
        sys.stdout.write(world["logs"][job])
    else:
        die("fake gh: unsupported %r" % argv)
''').lstrip()

STAMP = "2026-12-10T10:00:00.0000000Z "


def run(name, conclusion="success", status="completed", job=1):
    """A check run as GitHub's check-runs endpoint returns it."""
    return {"id": job, "name": name, "status": status,
            "conclusion": conclusion if status == "completed" else None}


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

    def world(self, snapshots, logs=None, fail=False):
        """Set the fake's check-run snapshots per sha, job logs by id, and failure."""
        self.world_path.write_text(json.dumps(
            {"snapshots": snapshots, "logs": {str(k): v for k, v in (logs or {}).items()},
             "fail": fail}))

    def checks(self, runs):
        """Give HEAD one finished snapshot of `runs`."""
        self.world({self.sha: [runs]})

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

    def test_no_check_runs_exits_three_printing_nothing(self):
        """A commit with no check runs exits 3 and prints nothing on stdout."""
        self.checks([])
        proc = self.ci("checks", self.sha, "--poll", "0")
        self.assertEqual((proc.returncode, proc.stdout), (3, ""))

    def test_no_check_runs_returns_without_waiting(self):
        """A commit with no check runs returns at once, even with a long poll."""
        self.checks([])
        start = time.monotonic()
        proc = self.ci("checks", self.sha, "--poll", "30", timeout=25)
        self.assertEqual(proc.returncode, 3)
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

    def test_a_failed_gh_call_exits_four(self):
        """A `gh` call that fails exits 4."""
        self.world({}, fail=True)
        self.assertEqual(self.ci("checks", self.sha, "--poll", "0").returncode, 4)

    def test_a_failed_gh_call_names_gh_and_its_error(self):
        """A failed `gh` call's stderr names gh and carries gh's first error line."""
        self.world({}, fail=True)
        stderr = self.ci("checks", self.sha, "--poll", "0").stderr
        self.assertIn("gh", stderr)
        self.assertIn("HTTP 502: Bad Gateway", stderr)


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

    def test_jest_cross_reads_failed(self):
        """A Jest `✕` line marks the titled test failed."""
        self.logged("    ✕ logs in (3 ms)")
        self.assertEqual(self.statuses("logs in"), ["failed logs in"])

    def test_vitest_cross_reads_failed(self):
        """A Vitest `×` line marks the titled test failed."""
        self.logged("   × logs in 3ms")
        self.assertEqual(self.statuses("logs in"), ["failed logs in"])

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


if __name__ == "__main__":
    unittest.main()
