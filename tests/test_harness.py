"""Tests for looking a harness up by name."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "kanban/tdd-ticket"))

from lib import harness  # noqa: E402


class GetTests(unittest.TestCase):
    def test_get_returns_the_claude_harness(self):
        """`get("claude", ...)` returns a harness named claude."""
        self.assertEqual(harness.get("claude", {"budget_usd": 5}).name, "claude")

    def test_get_returns_the_agy_harness(self):
        """`get("agy", ...)` returns a harness named agy."""
        self.assertEqual(harness.get("agy", {"time_cap_minutes": 30}).name, "agy")

    def test_get_raises_key_error_for_an_unknown_name(self):
        """`get` raises KeyError for a harness name it has no piece for."""
        with self.assertRaises(KeyError):
            harness.get("opencode", {})

    def test_get_raises_value_error_for_unusable_limits(self):
        """`get` raises ValueError for limits the harness can't use."""
        with self.assertRaises(ValueError):
            harness.get("claude", {})


if __name__ == "__main__":
    unittest.main()
