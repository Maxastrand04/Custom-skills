"""Tests for the ticket pane's mailbox, `lib.pane.send`.

Every test points TICKET_PANE_INBOX at a temporary file and reads back what
`send` wrote there.
"""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "kanban/tdd-ticket"))

from lib import pane  # noqa: E402

MEDIUM = ["architect-ticket", "implement-ticket", "refactor-ticket", "unit-test-ticket", "pr-ticket"]
MINOR = ["execute-ticket", "review-diff", "pr-ticket"]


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


if __name__ == "__main__":
    unittest.main()
