"""Tests for the prompt the orchestrator hands each station session."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "kanban/tdd-ticket"))

from lib import session  # noqa: E402
from commit import LEGS  # noqa: E402


class PromptTests(unittest.TestCase):
    def prompt(self, station):
        return session.prompt(station, 7, "7-add-widgets", "", [])

    def test_the_prompt_names_the_commit_tool(self):
        """Every station's prompt names the commit tool."""
        for station in LEGS:
            with self.subTest(station=station):
                self.assertIn("commit.py", self.prompt(station))

    def test_the_prompt_names_the_stations_leg_words(self):
        """A station's prompt names every leg word on its list."""
        for station, legs in LEGS.items():
            for leg in legs:
                with self.subTest(station=station, leg=leg):
                    self.assertIn(f"`{leg}`", self.prompt(station))

    def test_a_station_without_leg_words_is_told_it_commits_nothing(self):
        """A station with no leg words is told it commits nothing."""
        self.assertIn("you commit nothing", self.prompt("pr-ticket"))


if __name__ == "__main__":
    unittest.main()
