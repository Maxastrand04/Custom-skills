"""Acceptance tests for #125: merge a moved base branch instead of halting.

Each test moves a base branch on `origin` from a second clone, the way a
teammate merging to main would, then runs the orchestrator in the World
from test_orchestrator.
"""

import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_orchestrator import BRANCH, FAIL, N, PASS, PR_URL, World, block, orc  # noqa: E402

MERGE = f"chore: #{N} merge main"
GREEN = f"feat: #{N} implement green"
HAND_MERGE = "Merge main by hand"


def advance(w, files, subject="feat: Add login (#140)", branch="main"):
    """Push one commit to `branch` on origin from a second clone."""
    other = w.dir / "other"
    if not other.exists():
        w.git("clone", "-q", str(w.origin), str(other), cwd=w.dir)
    w.git("fetch", "-q", "origin", cwd=other)
    w.git("checkout", "-q", "-B", branch, f"origin/{branch}", cwd=other)
    for name, content in files.items():
        path = other / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    w.git("add", "-A", cwd=other)
    w.git("commit", "-q", "-m", subject, cwd=other)
    w.git("push", "-q", "origin", f"HEAD:{branch}", cwd=other)
    w.git("fetch", "-q", "origin")
    return w.git("rev-parse", f"origin/{branch}")


def contains(w, commit):
    """True when origin/<BRANCH>'s history holds `commit`."""
    w.git("fetch", "-q", "origin")
    return subprocess.run(["git", "merge-base", "--is-ancestor", commit, f"origin/{BRANCH}"],
                          cwd=w.work).returncode == 0


def subjects(w):
    w.head()
    return w.git("log", "--format=%s", f"origin/{BRANCH}").splitlines()


def checks_read(w):
    return [c for c in w.gh_calls() if c[:2] == ["pr", "checks"]]


def station_model(w, station):
    return w.settings["routes"]["major"][station]["model"]


class CleanMergeRunTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()
        self.base = advance(self.w, {"src/login.py": "login\n"})
        self.outcome = self.w.run()

    def test_the_run_ends_done(self):
        """A base branch that moved before the first station is merged and the run ends done."""
        self.assertEqual((self.outcome.status, contains(self.w, self.base)), ("done", True))

    def test_the_ticket_branch_holds_the_base_commit(self):
        """The base branch's new commit ends up in the ticket branch's history."""
        self.assertTrue(contains(self.w, self.base))

    def test_one_merge_commit_carries_the_chore_subject(self):
        """The base is merged once, with the subject `chore: #<N> merge <base>`."""
        self.assertEqual(subjects(self.w).count(MERGE), 1)

    def test_the_merge_follows_the_first_station(self):
        """The merge commit's first parent is the first station's own commit."""
        log = self.w.git("log", "--format=%s|%P", f"origin/{BRANCH}").splitlines()
        parents = [line.split("|")[1].split() for line in log if line.startswith(MERGE + "|")]
        first = self.w.git("log", "-1", "--format=%s", parents[0][0]) if parents else ""
        self.assertEqual(first, GREEN)

    def test_no_station_is_retried(self):
        """Commits the merge brought in never fail a station, so each runs once."""
        self.assertEqual(([s for s, _ in self.w.stations()], MERGE in subjects(self.w)),
                         (["implement-ticket", "refactor-ticket", "unit-test-ticket", "pr-ticket"], True))


class BaseRecordRunTests(unittest.TestCase):
    def test_a_record_added_on_the_base_does_not_halt_the_run(self):
        """An ADR that landed on the base branch never counts as a station's record change."""
        w = World(self)
        w.red_branch()
        base = advance(w, {"docs/adr/0002-login.md": "# ADR-0002: Login\n"})
        self.assertEqual((w.run().status, contains(w, base)), ("done", True))


class ValidateMergeTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()
        self.before = self.w.head()

    def station(self, subject=GREEN, files=None):
        """The station's own commit, pushed. Returns origin's new head."""
        self.w.commit(subject, files)
        self.w.push()
        return self.w.head()

    def validate(self, station="implement-ticket", acceptance=None):
        return orc.validate(station, N, BRANCH, self.before, block(station), acceptance)

    def test_ci_is_read_on_the_merge_commit(self):
        """A CI failure on the merge commit fails the station."""
        self.w.set(checks={"*": PASS, MERGE: FAIL})
        self.station()
        advance(self.w, {"src/login.py": "login\n"})
        self.assertIn("CI check tests ended failure", self.validate().failures)

    def test_a_merge_commit_without_checks_sets_no_checks(self):
        """A merge commit with no CI checks reports no_checks, as any head commit does."""
        self.w.set(checks={"*": PASS, MERGE: []})
        self.station()
        advance(self.w, {"src/login.py": "login\n"})
        self.assertTrue(self.validate().no_checks)

    def test_acceptance_runs_on_the_merged_code(self):
        """The acceptance command runs on the merge commit, so it sees the base's files."""
        self.station()
        advance(self.w, {"src/login.py": "login\n"})
        self.assertEqual(self.validate(acceptance="test -f src/login.py").failures, ())

    def test_nothing_new_on_the_base_makes_no_commit(self):
        """A base branch with nothing new leaves the ticket branch where the station left it."""
        head = self.station()
        self.validate()
        self.assertEqual(self.w.head(), head)

    def test_nothing_new_on_the_base_passes(self):
        """A base branch with nothing new passes a clean station as before."""
        self.station()
        self.assertEqual(self.validate(), orc.Validation(failures=(), no_checks=False))

    def test_failing_own_checks_merge_nothing(self):
        """A station that fails its own checks gets no merge on its branch."""
        head = self.station("feat: something unrelated")
        advance(self.w, {"src/login.py": "login\n"})
        self.validate()
        self.assertEqual(self.w.head(), head)

    def test_failing_own_checks_read_no_ci(self):
        """A station that fails its own checks never waits on CI."""
        self.station("feat: something unrelated")
        self.validate()
        self.assertEqual(checks_read(self.w), [])

    def test_a_conflict_names_the_base_and_its_commit(self):
        """A conflicting merge is a merge halt naming the base and its short commit."""
        self.station(files={"README.md": "station\n"})
        advance(self.w, {"README.md": "base\n"})
        short = self.w.git("rev-parse", "--short", "origin/main")
        self.assertEqual(self.validate().merge_point,
                         f"the ticket branch conflicts with main at {short}")

    def test_a_conflict_lists_every_conflicting_file(self):
        """A merge halt's evidence lists each conflicting path on its own line."""
        self.station(files={"README.md": "station\n", "src/a.py": "station\n"})
        advance(self.w, {"README.md": "base\n", "src/a.py": "base\n", "src/b.py": "clean\n"})
        self.assertEqual(sorted(self.validate().merge_evidence.splitlines()), ["README.md", "src/a.py"])

    def test_a_conflict_has_no_failure_lines(self):
        """A merge halt carries no failure lines and no no_checks."""
        self.station(files={"README.md": "station\n"})
        advance(self.w, {"README.md": "base\n"})
        v = self.validate()
        self.assertEqual((bool(v.merge_point), v.failures, v.no_checks), (True, (), False))

    def test_a_conflict_leaves_origin_untouched(self):
        """A conflicting merge pushes nothing."""
        head = self.station(files={"README.md": "station\n"})
        advance(self.w, {"README.md": "base\n"})
        v = self.validate()
        self.assertEqual((bool(v.merge_point), self.w.head()), (True, head))

    def test_a_conflict_leaves_the_checkout_at_the_station_head(self):
        """A conflicting merge is aborted, so HEAD stays the station's commit."""
        head = self.station(files={"README.md": "station\n"})
        advance(self.w, {"README.md": "base\n"})
        v = self.validate()
        self.assertEqual((bool(v.merge_point), self.w.git("rev-parse", "HEAD")), (True, head))

    def test_a_conflict_leaves_no_merge_in_progress(self):
        """A conflicting merge is aborted, leaving a clean checkout."""
        self.station(files={"README.md": "station\n"})
        advance(self.w, {"README.md": "base\n"})
        v = self.validate()
        self.assertEqual((bool(v.merge_point), self.w.git("status", "--porcelain")), (True, ""))

    def test_a_conflict_reads_no_ci(self):
        """A merge halt skips the CI check."""
        self.station(files={"README.md": "station\n"})
        advance(self.w, {"README.md": "base\n"})
        self.validate()
        self.assertEqual(checks_read(self.w), [])

    def test_uncommitted_changes_halt_before_a_merge(self):
        """Tracked changes in the checkout are a merge halt when the base moved."""
        self.station()
        advance(self.w, {"src/login.py": "login\n"})
        self.w.write({"README.md": "edited\n"})
        self.assertEqual(self.validate().merge_point, "uncommitted changes in the project root")

    def test_uncommitted_changes_merge_nothing(self):
        """Tracked changes in the checkout leave the ticket branch unmerged."""
        head = self.station()
        advance(self.w, {"src/login.py": "login\n"})
        self.w.write({"README.md": "edited\n"})
        v = self.validate()
        self.assertEqual((v.merge_point, self.w.head()), ("uncommitted changes in the project root", head))

    def test_uncommitted_changes_with_nothing_to_merge_are_no_merge_halt(self):
        """With nothing new on the base, a dirty checkout fails acceptance as before."""
        self.station()
        self.w.write({"README.md": "edited\n"})
        v = self.validate(acceptance="exit 0")
        self.assertEqual((v.merge_point, v.failures), ("", ("uncommitted changes in the project root",)))

    def test_a_checkout_off_origin_halts_before_a_merge(self):
        """A HEAD that isn't origin/<branch> is a merge halt when the base moved."""
        self.station()
        advance(self.w, {"src/login.py": "login\n"})
        self.w.git("checkout", "-q", "--detach", "HEAD~1")
        self.assertEqual(self.validate().merge_point, f"HEAD is not origin/{BRANCH}")

    def test_merges_the_prs_base_branch(self):
        """The base is the ticket PR's base branch, not main."""
        self.w.git("push", "-q", "origin", "main:refs/heads/stack")
        self.w.set(prs={BRANCH: [{"number": 5, "state": "OPEN", "url": PR_URL, "baseRefName": "stack"}]})
        self.station()
        stack = advance(self.w, {"stack.txt": "stack\n"}, subject="feat: Stack", branch="stack")
        self.validate()
        self.assertTrue(contains(self.w, stack))

    def test_leaves_main_out_when_the_pr_targets_another_branch(self):
        """A PR based on another branch never gets main's new commits."""
        self.w.git("push", "-q", "origin", "main:refs/heads/stack")
        self.w.set(prs={BRANCH: [{"number": 5, "state": "OPEN", "url": PR_URL, "baseRefName": "stack"}]})
        self.station()
        main = advance(self.w, {"src/login.py": "login\n"})
        stack = advance(self.w, {"stack.txt": "stack\n"}, subject="feat: Stack", branch="stack")
        self.validate()
        self.assertEqual((contains(self.w, stack), contains(self.w, main)), (True, False))

    def test_the_merge_subject_names_the_prs_base(self):
        """The merge commit's subject names the base it merged."""
        self.w.git("push", "-q", "origin", "main:refs/heads/stack")
        self.w.set(prs={BRANCH: [{"number": 5, "state": "OPEN", "url": PR_URL, "baseRefName": "stack"}]})
        self.station()
        advance(self.w, {"stack.txt": "stack\n"}, subject="feat: Stack", branch="stack")
        self.validate()
        self.assertEqual(subjects(self.w)[0], f"chore: #{N} merge stack")

    def test_merges_the_default_branch_without_an_open_pr(self):
        """With no open ticket PR, the repo's default branch is merged."""
        self.w.set(prs={})
        self.station()
        main = advance(self.w, {"src/login.py": "login\n"})
        self.validate()
        self.assertTrue(contains(self.w, main))

    def test_a_hand_merge_brings_in_no_foreign_subjects(self):
        """Base commits a hand merge brought in are not judged as the station's commits."""
        self.station()
        advance(self.w, {"src/login.py": "login\n"})
        self.w.git("merge", "-q", "-m", HAND_MERGE, "origin/main")
        self.w.push()
        self.assertEqual(self.validate().failures, ())

    def test_a_hand_merge_brings_in_no_record_change(self):
        """A record a hand merge brought in is not the station's record change."""
        self.station()
        advance(self.w, {"docs/adr/0002-login.md": "# ADR-0002: Login\n"})
        self.w.git("merge", "-q", "-m", HAND_MERGE, "origin/main")
        self.w.push()
        self.assertEqual(self.validate().failures, ())

    def test_a_retry_after_a_merge_is_judged_on_its_own_commits(self):
        """A station retried after the orchestrator merged is not failed by the merge."""
        self.w.set(checks={"*": PASS, MERGE: FAIL})
        self.station()
        advance(self.w, {"src/login.py": "login\n"})
        self.validate()
        self.w.git("pull", "-q", "--ff-only", "origin", BRANCH)
        self.station()
        self.assertEqual((MERGE in subjects(self.w), self.validate().failures), (True, ()))

    def test_merge_base_rejects_an_unknown_station(self):
        """merge_base raises ValueError for a station validate has no checks for."""
        with self.assertRaises(ValueError):
            orc.merge_base("pr-ticket", N, BRANCH)


class ConflictRunTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()
        self.w.script("implement-ticket", {"commits": [{"subject": GREEN, "files": {"README.md": "station\n"}}]})
        self.base = advance(self.w, {"README.md": "base\n"})
        self.outcome = self.w.run()

    def test_halts_at_step_merge(self):
        """A conflicting merge ends the run as a halt at the station's step `merge`."""
        self.assertEqual((self.outcome.status, self.outcome.station, self.outcome.step),
                         ("halt", "implement-ticket", "merge"))

    def test_the_point_names_the_base_commit(self):
        """The halt's point names the base branch and its short commit."""
        short = self.w.git("rev-parse", "--short", self.base)
        self.assertEqual(self.outcome.point, f"the ticket branch conflicts with main at {short}")

    def test_the_evidence_lists_the_conflicting_file(self):
        """The halt's evidence is the conflicting path."""
        self.assertEqual(self.outcome.evidence, "README.md")

    def test_is_not_retried(self):
        """A merge halt never reruns the station."""
        self.assertEqual(len(self.w.claude_calls()), 1)

    def test_names_the_stations_harness_and_model(self):
        """A merge halt names the harness and model the station ran on."""
        self.assertEqual((self.outcome.harness, self.outcome.model),
                         ("claude", station_model(self.w, "implement-ticket")))


class ResumeAtMergeTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()
        self.w.commit(GREEN, {"README.md": "station\n"})
        self.w.push()
        advance(self.w, {"README.md": "base\n"})
        # The user resolves the conflict by hand and pushes.
        subprocess.run(["git", "merge", "-q", "origin/main"], cwd=self.w.work, capture_output=True)
        self.w.write({"README.md": "resolved\n"})
        self.w.git("add", "-A")
        self.w.git("commit", "-q", "-m", HAND_MERGE)
        self.w.push()

    def resume(self, model="opus", acceptance=None):
        return orc.run(N, BRANCH, "major",
                       orc.Resume(station="implement-ticket", step="merge", answers=(),
                                  harness="claude", model=model),
                       acceptance, settings=self.w.settings_path)

    def test_ends_done(self):
        """A restart after a resolved conflict carries the rest of the route through to done."""
        outcome = self.resume()
        self.assertEqual((outcome.status, self.w.stations()[0][0]), ("done", "refactor-ticket"))

    def test_starts_no_session_for_the_halted_station(self):
        """A restart at step `merge` never reruns the station that halted."""
        self.resume()
        self.assertNotIn("implement-ticket", [s for s, _ in self.w.stations()])

    def test_carries_on_with_the_next_station(self):
        """A restart at step `merge` runs the rest of the route in order."""
        self.resume()
        self.assertEqual([s for s, _ in self.w.stations()],
                         ["refactor-ticket", "unit-test-ticket", "pr-ticket"])

    def test_failing_ci_halts_at_merge(self):
        """CI failing on the resolution ends the restart as a halt at step `merge`."""
        self.w.set(checks={"*": PASS, HAND_MERGE: FAIL})
        outcome = self.resume()
        self.assertEqual((outcome.status, outcome.station, outcome.step), ("halt", "implement-ticket", "merge"))

    def test_failing_ci_starts_no_session(self):
        """CI failing on the resolution never starts a station."""
        self.w.set(checks={"*": PASS, HAND_MERGE: FAIL})
        self.resume()
        self.assertEqual(self.w.claude_calls(), [])

    def test_failing_ci_halt_names_the_resume_runner(self):
        """A failed restart at step `merge` names the restart's harness and model."""
        self.w.set(checks={"*": PASS, HAND_MERGE: FAIL})
        outcome = self.resume(model="haiku")
        self.assertEqual((outcome.harness, outcome.model), ("claude", "haiku"))

    def test_merges_a_base_that_moved_again(self):
        """A base that moved again since the resolution is merged on restart."""
        main = advance(self.w, {"src/login.py": "login\n"})
        self.resume()
        self.assertTrue(contains(self.w, main))

    def test_a_new_conflict_halts_again_at_merge(self):
        """A base that moved again into a conflict halts the restart at step `merge`."""
        advance(self.w, {"README.md": "base again\n"})
        outcome = self.resume()
        self.assertEqual((outcome.status, outcome.step), ("halt", "merge"))

    def test_an_acceptance_station_is_judged_by_acceptance(self):
        """A restart at implement-ticket's step `merge` runs the acceptance command, not CI."""
        self.w.set(checks={"*": PASS, HAND_MERGE: FAIL})
        outcome = self.resume(acceptance="exit 0")
        self.assertEqual((outcome.status, self.w.stations()[0][0]), ("done", "refactor-ticket"))


if __name__ == "__main__":
    unittest.main()
