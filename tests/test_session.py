"""Tests for the prompt the orchestrator hands each station session."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "kanban/tdd-ticket"))

from lib import session  # noqa: E402
from commit import LEGS  # noqa: E402


BROKEN = ("tests/test_widgets.py::test_count", "check: lint")


class PromptTests(unittest.TestCase):
    def prompt(self, station, step="", answers=(), broken=()):
        return session.prompt(station, 7, "7-add-widgets", step, answers, broken)

    def test_names_every_broken_test(self):
        """A prompt with broken tests names each one."""
        prompt = self.prompt("refactor-ticket", broken=BROKEN)
        self.assertEqual([b for b in BROKEN if b not in prompt], [])

    def test_opens_a_code_break_block(self):
        """A prompt with broken tests carries a Code break block."""
        self.assertIn("## Code break", self.prompt("refactor-ticket", broken=BROKEN))

    def test_a_prompt_without_broken_tests_has_no_code_break_block(self):
        """A prompt with no broken tests carries no Code break block."""
        self.assertNotIn("## Code break", self.prompt("refactor-ticket"))

    def test_puts_the_block_after_a_resume_block(self):
        """The Code break block comes after the Resume block."""
        prompt = self.prompt("refactor-ticket", step="Code break", answers=("keep it",), broken=BROKEN)
        self.assertLess(prompt.index("## Resume"), prompt.index("## Code break"))

    def test_the_prompt_names_the_commit_tool(self):
        """Every station's prompt names the commit tool."""
        for station in LEGS:
            with self.subTest(station=station):
                self.assertIn("commit.py", self.prompt(station))

    def test_the_prompt_names_the_commit_tool_through_the_skills_folder(self):
        """Every station's prompt names the commit tool through `~/.claude/skills`."""
        for station in LEGS:
            with self.subTest(station=station):
                self.assertIn("python3 ~/.claude/skills/helper-skill/commit.py", self.prompt(station))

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
