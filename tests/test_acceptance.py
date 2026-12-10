"""Acceptance tests for #157: the orchestrator sends a test-fold code break back to refactor once."""

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "kanban/tdd-ticket"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import orchestrator as orc  # noqa: E402
from lib import session  # noqa: E402
from test_orchestrator import BRANCH, N, World, advance, block  # noqa: E402

FOLD_STEP = "1. Pin the work and check the handoff"
BROKEN = ("tests/test_widgets.py::test_count", "check: lint")
CODE_BREAK = {"result": "halt", "commits": [], "step": FOLD_STEP,
              "point": "code break", "evidence": ", ".join(BROKEN)}
FIX = {"commits": [{"subject": f"fix: #{N} code break"}], "step": "Code break"}
NO_FIX = {"commits": [], "step": "Code break"}


def bounce_world(test, refactor=(FIX,), fold=(CODE_BREAK,)):
    """A red branch whose test-fold station is scripted to halt on a code break."""
    w = World(test)
    w.red_branch()
    w.script("refactor-ticket", {}, *refactor)
    w.script("unit-test-ticket", *fold)
    return w


def calls(w, station):
    return [c for c in w.claude_calls() if c["station"] == station]


def nth(w, station, index):
    """The station's call at `index`, or an empty call when it never ran that often."""
    found = calls(w, station)
    return found[index] if index < len(found) else {"prompt": "", "model": ""}


class BounceRouteTests(unittest.TestCase):
    def setUp(self):
        self.w = bounce_world(self)
        self.outcome = self.w.run()

    def test_a_code_break_reruns_refactor_then_test_fold(self):
        """A test-fold code break runs refactor again, then test-fold again, then the rest of the route."""
        self.assertEqual([s for s, _ in self.w.stations()],
                         ["implement-ticket", "refactor-ticket", "unit-test-ticket",
                          "refactor-ticket", "unit-test-ticket", "pr-ticket"])

    def test_a_fixed_bounce_ends_done(self):
        """A route whose bounce fixes the break ends done."""
        self.assertEqual(self.outcome.status, "done")

    def test_the_bounce_prompt_carries_a_code_break_block(self):
        """The bounced refactor's prompt carries a Code break block."""
        self.assertIn("## Code break", nth(self.w, "refactor-ticket", 1)["prompt"])

    def test_the_bounce_prompt_names_every_failing_test(self):
        """The bounced refactor's prompt names every test and check test-fold reported."""
        prompt = nth(self.w, "refactor-ticket", 1)["prompt"]
        self.assertEqual([b for b in BROKEN if b not in prompt], [])

    def test_test_fold_reruns_from_the_top(self):
        """Test-fold's rerun after a bounce starts with no Resume block."""
        prompt = nth(self.w, "unit-test-ticket", 1)["prompt"]
        self.assertEqual((bool(prompt), "## Resume" in prompt), (True, False))


class BounceModelTests(unittest.TestCase):
    def test_the_bounce_runs_on_refactors_settings_model(self):
        """The bounced refactor runs on refactor-ticket's settings model."""
        w = bounce_world(self)
        w.entry("major", "refactor-ticket", model="refactor-model")
        w.run()
        self.assertEqual(nth(w, "refactor-ticket", 1)["model"], "refactor-model")

    def test_a_bounce_without_its_commit_reruns_on_the_rerun_model(self):
        """A bounce that makes no code break commit fails validation and reruns on the rerun model."""
        w = bounce_world(self, refactor=(NO_FIX, NO_FIX))
        w.entry("major", "refactor-ticket", rerun_model="rerun-model")
        w.run()
        self.assertEqual(nth(w, "refactor-ticket", 2)["model"], "rerun-model")


class BounceWithoutFixTests(unittest.TestCase):
    def setUp(self):
        self.w = bounce_world(self, refactor=(NO_FIX, NO_FIX))
        self.outcome = self.w.run()

    def test_ends_as_a_refactor_halt(self):
        """A bounce that twice makes no code break commit ends the run as a halt at refactor-ticket."""
        self.assertEqual((self.outcome.status, self.outcome.station), ("halt", "refactor-ticket"))

    def test_the_route_stops_at_the_bounce(self):
        """After a bounce that fixed nothing, the route stops at refactor without running test-fold again."""
        self.assertEqual([s for s, _ in self.w.stations()],
                         ["implement-ticket", "refactor-ticket", "unit-test-ticket",
                          "refactor-ticket", "refactor-ticket"])


class BounceEscalationTests(unittest.TestCase):
    def setUp(self):
        self.w = bounce_world(self, refactor=({
            "result": "halt", "commits": [], "step": "Code break",
            "point": "the fix needs an interface change", "evidence": "count() would take a limit"},))
        self.outcome = self.w.run()

    def test_a_bounce_halt_names_refactor(self):
        """A bounced refactor that halts ends the run as a halt at refactor-ticket."""
        self.assertEqual((self.outcome.status, self.outcome.station), ("halt", "refactor-ticket"))

    def test_a_bounce_halt_carries_its_point(self):
        """The halt carries the bounced refactor's own point."""
        self.assertEqual(self.outcome.point, "the fix needs an interface change")


class SecondCodeBreakTests(unittest.TestCase):
    def setUp(self):
        self.w = bounce_world(self, fold=(CODE_BREAK, CODE_BREAK))
        self.outcome = self.w.run()

    def test_bounces_only_once(self):
        """A second code break in the same run starts refactor no third time."""
        self.assertEqual(len(calls(self.w, "refactor-ticket")), 2)

    def test_goes_to_the_user(self):
        """The code break from test-fold's rerun ends the run as test-fold's halt."""
        self.assertEqual((len(calls(self.w, "unit-test-ticket")), self.outcome.station),
                         (2, "unit-test-ticket"))


def resume_fold(w):
    return w.run(resume=orc.Resume(station="unit-test-ticket", step=FOLD_STEP, answers=("go on",),
                                   harness="claude", model="opus"))


class BranchMarkerTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()
        self.w.commit(f"feat: #{N} implement green")
        self.w.commit(f"refactor: #{N} refactor")

    def test_a_marker_on_the_branch_spends_the_bounce(self):
        """A restart whose branch already holds a code break commit sends a code break to the user."""
        self.w.commit(f"fix: #{N} code break")
        self.w.push()
        self.w.script("unit-test-ticket", CODE_BREAK)
        outcome = resume_fold(self.w)
        self.assertEqual((outcome.station, calls(self.w, "refactor-ticket")), ("unit-test-ticket", []))

    def test_a_marker_from_the_base_branch_spends_nothing(self):
        """A code break commit a base merge brought in leaves the bounce unspent."""
        self.w.push()
        advance(self.w, {"base.txt": "base\n"}, subject=f"fix: #{N} code break")
        subprocess.run(["git", "merge", "-q", "--no-edit", "origin/main"], cwd=self.w.work,
                       check=True, capture_output=True)
        self.w.push()
        self.w.script("unit-test-ticket", CODE_BREAK)
        self.w.script("refactor-ticket", FIX)
        resume_fold(self.w)
        self.assertEqual(len(calls(self.w, "refactor-ticket")), 1)

    def test_a_restart_at_the_code_break_step_needs_the_marker(self):
        """A refactor restarted at its Code break step fails validation without a code break commit."""
        self.w.push()
        self.w.script("refactor-ticket", NO_FIX, NO_FIX)
        outcome = self.w.run(resume=orc.Resume(station="refactor-ticket", step="Code break",
                                               answers=("keep count() as it is",),
                                               harness="claude", model="opus"))
        self.assertEqual((outcome.status, outcome.station), ("halt", "refactor-ticket"))


class OtherFoldHaltTests(unittest.TestCase):
    def test_another_point_goes_to_the_user(self):
        """A test-fold halt with any other Point ends the run as test-fold's halt, with no bounce."""
        w = bounce_world(self, fold=(dict(CODE_BREAK, point="the acceptance file is missing"),))
        outcome = w.run()
        self.assertEqual((len(calls(w, "refactor-ticket")), outcome.status, outcome.station),
                         (1, "halt", "unit-test-ticket"))


class PromptTests(unittest.TestCase):
    def prompt(self, step="", answers=()):
        return session.prompt("refactor-ticket", N, BRANCH, step, answers, BROKEN)

    def test_names_every_broken_test(self):
        """A prompt with broken tests names each one."""
        prompt = self.prompt()
        self.assertEqual([b for b in BROKEN if b not in prompt], [])

    def test_opens_a_code_break_block(self):
        """A prompt with broken tests carries a Code break block."""
        self.assertIn("## Code break", self.prompt())

    def test_puts_the_block_after_a_resume_block(self):
        """The Code break block comes after the Resume block."""
        prompt = self.prompt(step="Code break", answers=("keep it",))
        self.assertLess(prompt.index("## Resume"), prompt.index("## Code break"))


class ValidateBounceTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()
        self.w.commit(f"feat: #{N} implement green")
        self.w.push()
        self.before = self.w.head()

    def validate(self, station="refactor-ticket", *subjects):
        for subject in subjects:
            self.w.commit(subject)
        self.w.push()
        return orc.validate(station, N, BRANCH, self.before, block(station), bounce=True)

    def test_a_bounce_without_the_marker_fails(self):
        """A bounce with no code break commit fails validation."""
        self.assertIn("no commit for 'code break'", self.validate().failures)

    def test_a_bounce_with_the_marker_passes(self):
        """A bounce with its code break commit passes validation."""
        self.assertEqual(self.validate("refactor-ticket", f"fix: #{N} code break").failures, ())

    def test_a_bounce_for_another_station_raises(self):
        """A bounce for any station but refactor-ticket is a ValueError."""
        with self.assertRaises(ValueError):
            self.validate("unit-test-ticket", f"test: #{N} tidy and fold")


if __name__ == "__main__":
    unittest.main()
