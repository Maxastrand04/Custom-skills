"""Acceptance tests for #138: the orchestrator sends station state to the ticket pane.

`send` is tested on its own against a temporary mailbox. `run` is tested in
test_orchestrator's throwaway world, with the fake `claude` wrapped so each
station start copies the mailbox as it stands then. That copy is what the
pane would read at that moment.
"""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_orchestrator as t  # noqa: E402
from test_orchestrator import BRANCH, N, World, orc  # noqa: E402
from lib import pane  # noqa: E402

MEDIUM = ["architect-ticket", "implement-ticket", "refactor-ticket", "unit-test-ticket", "pr-ticket"]
MINOR = ["execute-ticket", "review-diff", "pr-ticket"]

SNAPSHOT = r'''
import json, os, sys
inbox = os.environ.get("TICKET_PANE_INBOX")
text = open(inbox).read() if inbox and os.path.exists(inbox) else None
with open(os.environ["PANE_SNAPSHOTS"], "a") as log:
    log.write(json.dumps(text) + "\n")
real = os.environ["REAL_FAKE_CLAUDE"]
os.execv(sys.executable, [sys.executable, real, *sys.argv[1:]])
'''


def states(update):
    return [(s["name"], s["state"]) for s in update["stations"]]


def expected(route, at, state="running"):
    return [(name, "done" if i < at else state if i == at else "not started") for i, name in enumerate(route)]


class Mailbox:
    """A temporary mailbox named by TICKET_PANE_INBOX for one test."""

    def __init__(self, test):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / "inbox.json"
        old = os.environ.get(pane.INBOX_ENV)
        os.environ[pane.INBOX_ENV] = str(self.path)

        def restore():
            if old is None:
                os.environ.pop(pane.INBOX_ENV, None)
            else:
                os.environ[pane.INBOX_ENV] = old
        test.addCleanup(restore)

    def read(self):
        return json.loads(self.path.read_text()) if self.path.exists() else None


class SendTests(unittest.TestCase):
    def setUp(self):
        self.box = Mailbox(self)

    def test_marks_stations_before_the_current_one_done(self):
        """Every station before `at` is done."""
        pane.send(MEDIUM, 2)
        self.assertEqual(states(self.box.read())[:2], [("architect-ticket", "done"), ("implement-ticket", "done")])

    def test_marks_the_current_station_running(self):
        """The station at `at` is running by default."""
        pane.send(MEDIUM, 2)
        self.assertEqual(states(self.box.read())[2], ("refactor-ticket", "running"))

    def test_marks_stations_after_the_current_one_not_started(self):
        """Every station after `at` is not started."""
        pane.send(MEDIUM, 2)
        self.assertEqual(states(self.box.read())[3:],
                         [("unit-test-ticket", "not started"), ("pr-ticket", "not started")])

    def test_lists_every_station_in_route_order(self):
        """The update lists the whole route, in order."""
        pane.send(MINOR, 0)
        self.assertEqual([s["name"] for s in self.box.read()["stations"]], MINOR)

    def test_marks_the_current_station_halted_when_told(self):
        """A `halted` state marks the station at `at` halted."""
        pane.send(MEDIUM, 1, "halted")
        self.assertEqual(states(self.box.read()), expected(MEDIUM, 1, "halted"))

    def test_marks_every_station_done_past_the_end(self):
        """An `at` of the route's length marks every station done."""
        pane.send(MEDIUM, len(MEDIUM))
        self.assertEqual(states(self.box.read()), [(name, "done") for name in MEDIUM])

    def test_gives_the_running_station_its_start_time_in_milliseconds(self):
        """The running station carries `since`, the call's time in epoch milliseconds."""
        before = time.time() * 1000
        pane.send(MEDIUM, 1)
        after = time.time() * 1000
        since = self.box.read()["stations"][1]["since"]
        self.assertTrue(before - 1 <= since <= after + 1, since)

    def test_gives_no_start_time_to_a_station_that_is_not_running(self):
        """Only the running station carries `since`."""
        pane.send(MEDIUM, 1)
        others = [s for s in self.box.read()["stations"] if s["state"] != "running"]
        self.assertEqual([s for s in others if "since" in s], [])

    def test_gives_no_start_time_to_a_halted_station(self):
        """A halted station carries no `since`."""
        pane.send(MEDIUM, 1, "halted")
        self.assertNotIn("since", self.box.read()["stations"][1])

    def test_replaces_the_earlier_update(self):
        """A second send leaves only the second update in the mailbox."""
        pane.send(MEDIUM, 1)
        pane.send(MEDIUM, 3)
        self.assertEqual(states(self.box.read()), expected(MEDIUM, 3))

    def test_does_nothing_when_the_variable_is_unset(self):
        """With TICKET_PANE_INBOX unset it returns without writing."""
        del os.environ[pane.INBOX_ENV]
        pane.send(MEDIUM, 1)
        self.assertEqual(list(self.box.dir.iterdir()), [])

    def test_does_nothing_when_the_variable_is_empty(self):
        """With TICKET_PANE_INBOX empty it returns without raising."""
        os.environ[pane.INBOX_ENV] = ""
        self.assertIsNone(pane.send(MEDIUM, 1))

    def test_swallows_a_failed_write(self):
        """A mailbox in a folder that doesn't exist raises nothing."""
        os.environ[pane.INBOX_ENV] = str(self.box.dir / "gone" / "inbox.json")
        self.assertIsNone(pane.send(MEDIUM, 1))


class RunUpdateTests(unittest.TestCase):
    """What the pane would read at each station start, and after the run."""

    def setUp(self):
        self.w = World(self)
        self.box = Mailbox(self)
        real = self.w.bin / "fake-claude.py"
        (self.w.bin / "claude").rename(real)
        wrapper = self.w.bin / "claude"
        wrapper.write_text(f"#!{sys.executable}\n{SNAPSHOT}")
        wrapper.chmod(0o755)
        self.log = self.w.dir / "snapshots.log"
        os.environ["PANE_SNAPSHOTS"] = str(self.log)
        os.environ["REAL_FAKE_CLAUDE"] = str(real)

    def snapshots(self):
        """The mailbox at each station session's start, oldest first, parsed; None where it was empty."""
        lines = self.log.read_text().splitlines() if self.log.exists() else []
        return [json.loads(text) if text else None for text in map(json.loads, lines)]

    def test_the_first_update_on_major_shows_architect_done_and_implement_running(self):
        """When implement-ticket starts on major, the pane holds architect done and implement running."""
        self.w.red_branch()
        self.w.run()
        self.assertEqual(states(self.snapshots()[0]), expected(MEDIUM, 1))

    def test_the_first_update_on_medium_shows_architect_done_and_implement_running(self):
        """Medium sends the same first update as major."""
        self.w.red_branch()
        self.w.run("medium")
        self.assertEqual(states(self.snapshots()[0]), expected(MEDIUM, 1))

    def test_the_first_update_on_minor_shows_execute_running(self):
        """When execute-ticket starts on minor, it is the first station and running."""
        self.w.script("execute-ticket", {"branch": BRANCH})
        self.w.run("minor")
        self.assertEqual(states(self.snapshots()[0]), expected(MINOR, 0))

    def test_the_running_station_starts_its_timer_during_the_run(self):
        """The first running station's start time falls inside the run."""
        self.w.red_branch()
        before = time.time() * 1000
        self.w.run()
        after = time.time() * 1000
        since = self.snapshots()[0]["stations"][1]["since"]
        self.assertTrue(before - 1 <= since <= after + 1, since)

    def test_an_accepted_station_shows_done_and_the_next_running(self):
        """When refactor-ticket starts, implement-ticket is done and refactor running."""
        self.w.red_branch()
        self.w.run()
        self.assertEqual(states(self.snapshots()[1]), expected(MEDIUM, 2))

    def test_the_next_station_gets_a_new_start_time(self):
        """Each accepted station's successor starts its own timer, no earlier than the last one's."""
        self.w.red_branch()
        self.w.run()
        first, second = self.snapshots()[:2]
        self.assertGreaterEqual(second["stations"][2]["since"], first["stations"][1]["since"])

    def test_every_station_on_the_route_gets_its_running_update(self):
        """Each station session starts with that station running."""
        self.w.red_branch()
        self.w.run()
        running = [next(s["name"] for s in snap["stations"] if s["state"] == "running") for snap in self.snapshots()]
        self.assertEqual(running, MEDIUM[1:])

    def test_a_finished_run_leaves_every_station_done(self):
        """After pr-ticket reports, the last update has every station done."""
        self.w.red_branch()
        self.assertEqual(self.w.run().status, "done")
        self.assertEqual(states(self.box.read()), [(name, "done") for name in MEDIUM])

    def test_a_station_halt_leaves_that_station_halted(self):
        """A station's own halt leaves it halted in the last update."""
        self.w.red_branch()
        self.w.script("implement-ticket", {"result": "halt", "commits": []})
        self.assertEqual(self.w.run().status, "halt")
        self.assertEqual(states(self.box.read()), expected(MEDIUM, 1, "halted"))

    def test_a_halted_station_carries_no_start_time(self):
        """The halted station in the last update has no `since`."""
        self.w.red_branch()
        self.w.script("implement-ticket", {"result": "halt", "commits": []})
        self.w.run()
        self.assertNotIn("since", self.box.read()["stations"][1])

    def test_a_second_failed_validation_leaves_the_station_halted(self):
        """A station that fails validation twice is halted in the last update."""
        self.w.red_branch()
        self.w.script("implement-ticket", {"result": "none"}, {"result": "none"})
        self.assertEqual(self.w.run().status, "halt")
        self.assertEqual(states(self.box.read()), expected(MEDIUM, 1, "halted"))

    def test_not_minor_leaves_execute_halted(self):
        """An execute-ticket halt that ends the run as not minor leaves it halted."""
        self.w.branch()
        self.w.script("execute-ticket", {"result": "halt", "commits": [], "point": "needs an ADR"})
        self.assertEqual(self.w.run("minor").status, "not minor")
        self.assertEqual(states(self.box.read()), expected(MINOR, 0, "halted"))

    def test_a_resumed_run_shows_earlier_stations_done_and_the_resumed_one_running(self):
        """A restart at refactor-ticket first sends architect and implement done, refactor running."""
        self.w.red_branch()
        self.w.commit(f"feat: #{N} implement green")
        self.w.push()
        self.w.run(resume=orc.Resume(station="refactor-ticket", step="5. Records", answers=("keep it",),
                                     harness="claude", model="opus"))
        self.assertEqual(states(self.snapshots()[0]), expected(MEDIUM, 2))

    def test_a_resumed_run_gives_the_resumed_station_a_new_start_time(self):
        """The resumed station's start time falls inside the restarted run."""
        self.w.red_branch()
        self.w.commit(f"feat: #{N} implement green")
        self.w.push()
        before = time.time() * 1000
        self.w.run(resume=orc.Resume(station="refactor-ticket", step="5. Records", answers=(),
                                     harness="claude", model="opus"))
        since = self.snapshots()[0]["stations"][2]["since"]
        self.assertGreaterEqual(since, before - 1)


    def test_a_rerun_keeps_the_station_start_time(self):
        """A rerun after a failed validation sends nothing, so the running station keeps its start time."""
        self.w.red_branch()
        self.w.script("implement-ticket", {"result": "none"}, {})
        self.w.run()
        first, rerun = self.snapshots()[:2]
        self.assertEqual(rerun["stations"][1]["since"], first["stations"][1]["since"])

    def halted_then(self):
        """A run that halts at implement-ticket, leaving its update in the mailbox."""
        self.w.red_branch()
        self.w.script("implement-ticket", {"result": "halt", "commits": []})
        self.w.run()
        return self.box.read()

    def test_a_stop_before_the_first_station_leaves_the_last_update(self):
        """A restart that stops on an unknown harness sends nothing over the earlier halt."""
        self.halted_then()
        self.w.run(resume=orc.Resume(station="implement-ticket", step="4. Green loop", answers=(),
                                     harness="nope", model="opus"))
        self.assertEqual(states(self.box.read()), expected(MEDIUM, 1, "halted"))

    def test_a_settings_stop_leaves_the_last_update(self):
        """A run that stops on a broken settings file sends nothing over the earlier halt."""
        self.halted_then()
        self.w.settings_path.write_text("{")
        self.assertEqual(self.w.run().status, "stop")
        self.assertEqual(states(self.box.read()), expected(MEDIUM, 1, "halted"))


del t

if __name__ == "__main__":
    unittest.main()
