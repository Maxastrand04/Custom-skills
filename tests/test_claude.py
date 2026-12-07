"""Tests for the Claude Code harness, run against the orchestrator tests' fake `claude`."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_orchestrator import World, denial  # noqa: E402

from lib.claude import Claude  # noqa: E402
from lib.harness import HarnessHalt  # noqa: E402


class LimitsTests(unittest.TestCase):
    def test_claude_without_a_budget_raises(self):
        """The Claude harness refuses a limits block with no budget_usd."""
        with self.assertRaises(ValueError):
            Claude({})

    def test_claude_with_a_negative_budget_raises(self):
        """The Claude harness refuses a budget below zero."""
        with self.assertRaises(ValueError):
            Claude({"budget_usd": -1})

    def test_claude_with_a_text_budget_raises(self):
        """The Claude harness refuses a budget that isn't a number."""
        with self.assertRaises(ValueError):
            Claude({"budget_usd": "five"})

    def test_claude_with_a_true_budget_raises(self):
        """The Claude harness refuses a boolean, although Python counts True as 1."""
        with self.assertRaises(ValueError):
            Claude({"budget_usd": True})


class RunTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()
        self.claude = Claude({"budget_usd": 5})

    def run_station(self, model="sonnet"):
        return self.claude.run(model, "implement-ticket")

    def deny(self, *denials):
        self.w.script("implement-ticket", {"denials": list(denials)})

    def test_claude_is_installed_with_claude_on_path(self):
        """`installed` is True when a `claude` command is on PATH."""
        self.assertTrue(self.claude.installed())

    def test_claude_is_not_installed_without_claude_on_path(self):
        """`installed` is False when no `claude` command is on PATH."""
        self.w.drop_claude()
        self.assertFalse(self.claude.installed())

    def test_claude_returns_the_final_message(self):
        """`run` returns the session's final message."""
        self.assertIn("Station   implement-ticket", self.run_station())

    def test_a_spent_cap_returns_an_empty_message(self):
        """`run` returns "" for a session that spent its cap."""
        self.w.script("implement-ticket", {"result": "cap", "commits": []})
        self.assertEqual(self.run_station(), "")

    def test_a_crash_returns_an_empty_message(self):
        """`run` returns "" for a session that crashed."""
        self.w.script("implement-ticket", {"result": "crash", "commits": []})
        self.assertEqual(self.run_station(), "")

    def test_a_rejected_model_raises_harness_halt(self):
        """`run` raises HarnessHalt for a model Claude rejects."""
        self.w.set(rejected_models=["no-such-model"])
        with self.assertRaises(HarnessHalt):
            self.run_station("no-such-model")

    def test_another_api_error_returns_the_message(self):
        """An API error other than a rejected model is not a halt."""
        self.w.script("implement-ticket", {"api_error_status": 529})
        self.assertIn("Station   implement-ticket", self.run_station())

    def test_an_unlisted_tool_raises_harness_halt(self):
        """`run` raises HarnessHalt after a session that asked for an unlisted tool."""
        self.deny(denial("WebFetch", url="https://example.com"))
        with self.assertRaises(HarnessHalt):
            self.run_station()

    def test_the_denial_halt_carries_the_final_message(self):
        """The denial HarnessHalt carries the session's final message, result block and all."""
        self.w.script("implement-ticket", {"step": "4. Green loop",
                                           "denials": [denial("WebFetch", url="https://example.com")]})
        with self.assertRaises(HarnessHalt) as caught:
            self.run_station()
        self.assertIn("Step      4. Green loop", caught.exception.result)

    def test_the_denial_halt_names_a_repeated_request_once(self):
        """The same denied request twice appears once in the halt's point."""
        self.deny(*[denial("WebFetch", url="https://example.com")] * 2)
        with self.assertRaises(HarnessHalt) as caught:
            self.run_station()
        self.assertEqual(caught.exception.point, "tool denied: WebFetch(https://example.com)")

    def test_an_unlisted_command_chained_after_a_listed_one_halts(self):
        """Every command in a chain needs a rule, not only the first."""
        self.deny(denial("Bash", command="git status && curl https://example.com"))
        with self.assertRaises(HarnessHalt):
            self.run_station()

    def test_a_separator_inside_quotes_does_not_split_the_command(self):
        """A quoted `;` is part of its command, so a listed command stays listed."""
        self.deny(denial("Bash", command='git commit -m "a; b"'))
        self.assertIn("Station", self.run_station())

    def test_a_denied_write_inside_a_listed_folder_does_not_halt(self):
        """A path under a rule's folder counts as listed."""
        self.deny(denial("Write", file_path="/tmp/body.md"))
        self.assertIn("Station", self.run_station())

    def test_a_denied_write_outside_the_listed_folders_halts(self):
        """A path under no rule's folder is unlisted."""
        self.deny(denial("Write", file_path="/etc/hosts"))
        with self.assertRaises(HarnessHalt):
            self.run_station()

    def test_a_tool_listed_by_name_alone_does_not_halt(self):
        """A rule with no brackets covers every request for its tool."""
        self.deny(denial("AskUserQuestion"))
        self.assertIn("Station", self.run_station())


if __name__ == "__main__":
    unittest.main()
