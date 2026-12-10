#!/usr/bin/env python3
"""Read a commit's CI results from GitHub. No extra packages. Needs `gh`, signed in.

Run it from inside the repo whose CI it reads, as `python3 <skill dir>/ci.py`.
It reads GitHub through `gh api`, using the commit's check runs, and never
runs a test itself. See ADR-0031.

    ci.py checks <commit> [--poll SECONDS]

Waits, with no time limit, until no check run on <commit> is still queued or
in progress, reading again every SECONDS, 30 by default. Then prints one line
per check run, `<result> <name>`, sorted by name, where <result> is:

    pass     the run concluded `success`
    fail     it concluded `failure`, `timed_out`, `cancelled`,
             `action_required` or `startup_failure`
    skipped  it concluded `skipped` or `neutral`

<commit> is anything `git rev-parse` resolves in the current repo, such as
`HEAD` or a short sha, and the script sends GitHub the full sha.

Exit codes:

    0  every check run passed or was skipped
    1  at least one check run failed
    2  bad arguments, or <commit> doesn't resolve. A message goes to stderr.
    3  the commit has no check runs at all. Prints nothing and returns at
       once, without waiting, since a commit CI never ran on has nothing to
       wait for.
    4  a `gh` call failed. Stderr names the call and gh's first error line.

    ci.py tests <commit> <name>... [--poll SECONDS]

Waits as `checks` does, then reads the job log of every check run on <commit>
and prints one line per <name>, in the order given, `<status> <name>`:

    passed   some log line reports the test passing, and none failing
    failed   some log line reports it failing or erroring
    missing  no log line reports a result for it

A <name> is the test as its runner names it: a function or method name such
as `test_login`, Go's `TestLogin`, or a Jest or Vitest test's title. It may
carry a `<file>::` prefix, as in `tests/test_auth.py::test_login`, which is
dropped before matching. A name that two runs report, such as the same test
in two jobs of a matrix, is failed when any of them failed. The result lines
it reads are those of:

    unittest -v     `test_login (tests.test_auth.AuthTests.test_login) ... ok`,
                    `... FAIL`, `... ERROR`, `... skipped`
    pytest -v       `tests/test_auth.py::test_login PASSED`, `FAILED`, `ERROR`
    go test -v      `--- PASS: TestLogin`, `--- FAIL: TestLogin`
    Jest, Vitest    `✓ logs in`, `✕ logs in`, `× logs in`

A skipped test is missing, since nothing asserted it. A runner not listed
here leaves every name missing.

Exit codes:

    0  it read the logs and printed a line for every name
    2  bad arguments, no <name>, or <commit> doesn't resolve
    3  the commit has no check runs, as for `checks`. Prints nothing.
    4  a `gh` call failed, as for `checks`
"""

import sys


def main(argv=None):
    """Run the command line above on `argv`, `sys.argv[1:]` when None, and return its exit code."""
    raise NotImplementedError


if __name__ == "__main__":
    sys.exit(main())
