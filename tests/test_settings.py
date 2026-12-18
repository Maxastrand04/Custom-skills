"""Tests for reading the orchestrator's settings file, and for the shipped file."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_agy import MODEL, AgyWorld  # noqa: E402
from test_orchestrator import World  # noqa: E402

from lib.agy import MODELS  # noqa: E402
from lib.settings import SETTINGS_PATH, SettingsError, load  # noqa: E402

GRILLED = ["implement-ticket", "refactor-ticket", "unit-test-ticket", "pr-ticket"]
MINOR = ["execute-ticket", "review-diff", "pr-ticket"]
ROUTES = (("minor", MINOR), ("medium", GRILLED), ("major", GRILLED))


class LoadTests(unittest.TestCase):
    def setUp(self):
        # The world puts a fake `claude` on PATH, which `load` requires.
        self.w = World(self)

    def load(self):
        return load("major", GRILLED, self.w.settings_path)

    def test_load_returns_every_station_on_the_route(self):
        """`load` returns a setting for exactly the stations on the route."""
        self.assertEqual(set(self.load().stations), set(GRILLED))

    def test_load_ignores_stations_off_the_route(self):
        """An extra station in the file is not returned."""
        major = self.w.settings["routes"]["major"]
        major["someday-ticket"] = dict(major["pr-ticket"])
        self.w.save_settings()
        self.assertNotIn("someday-ticket", self.load().stations)

    def test_load_returns_the_harness_limits(self):
        """`load` returns each named harness's limits block as the file holds it."""
        self.assertEqual(self.load().limits, {"claude": {"budget_usd": 5}})

    def test_load_raises_settings_error_for_a_missing_file(self):
        """`load` raises SettingsError for a file that doesn't exist."""
        with self.assertRaises(SettingsError):
            load("major", GRILLED, self.w.dir / "nowhere.json")

    def test_load_raises_settings_error_for_a_model_that_is_not_a_string(self):
        """A number where a model name belongs is refused."""
        self.w.entry("major", "pr-ticket", model=5)
        with self.assertRaises(SettingsError):
            self.load()

    def test_load_raises_settings_error_for_a_file_that_is_not_an_object(self):
        """Valid JSON of the wrong shape raises SettingsError, not a crash."""
        self.w.settings_path.write_text("[]")
        with self.assertRaises(SettingsError):
            self.load()


class LoadAgyTests(unittest.TestCase):
    def setUp(self):
        self.w = AgyWorld(self)

    def load(self):
        return load("major", GRILLED, self.w.settings_path)

    def test_a_station_can_name_agy(self):
        """`load` returns a station set to an `agy` model."""
        self.w.use_agy()
        setting = self.load().stations["implement-ticket"]
        self.assertEqual((setting.harness, setting.model), ("agy", MODEL))

    def test_a_rerun_can_name_agy(self):
        """`load` returns a station whose rerun is an `agy` model."""
        self.w.use_agy(rerun_harness="agy", rerun_model=MODEL)
        setting = self.load().stations["implement-ticket"]
        self.assertEqual((setting.rerun_harness, setting.rerun_model), ("agy", MODEL))

    def test_load_returns_the_time_cap(self):
        """`load` returns the `agy` block beside Claude's spending cap."""
        self.w.use_agy(minutes=45)
        self.assertEqual(self.load().limits["agy"], {"time_cap_minutes": 45})

    def test_every_listed_model_is_accepted(self):
        """`load` takes every model in `MODELS`."""
        for model in MODELS:
            with self.subTest(model):
                self.w.use_agy(harness="agy", model=model)
                self.assertEqual(self.load().stations["implement-ticket"].model, model)

    def rejected(self):
        with self.assertRaises(SettingsError) as caught:
            self.load()
        return str(caught.exception)

    def test_an_unlisted_model_is_rejected_by_name(self):
        """An `agy` model missing from `MODELS` raises SettingsError naming level, station and model."""
        self.w.use_agy(harness="agy", model="Gemini 9 (Low)")
        self.assertRegex(self.rejected(), r"major implement-ticket.*Gemini 9 \(Low\)")

    def test_an_unlisted_rerun_model_is_rejected_by_name(self):
        """An `agy` rerun model missing from `MODELS` raises SettingsError naming level, station and model."""
        self.w.use_agy(rerun_harness="agy", rerun_model="Gemini 9 (Low)")
        self.assertRegex(self.rejected(), r"major implement-ticket.*Gemini 9 \(Low\)")

    def test_a_missing_agy_is_rejected(self):
        """A station naming `agy` raises SettingsError when the command is not installed."""
        self.w.use_agy()
        self.w.drop_agy()
        self.assertIn("not installed", self.rejected())


class ShippedSettingsTests(unittest.TestCase):
    def setUp(self):
        World(self)

    def test_the_shipped_grilled_routes_name_their_models(self):
        """Medium and major run implement on sonnet, refactor on opus, unit-test and pr on sonnet."""
        for level in ("medium", "major"):
            with self.subTest(level):
                stations = load(level, GRILLED).stations
                self.assertEqual([stations[s].model for s in GRILLED], ["sonnet", "opus", "sonnet", "sonnet"])

    def test_the_shipped_minor_route_names_its_models(self):
        """Minor runs execute on sonnet, review on opus, pr on sonnet."""
        stations = load("minor", MINOR).stations
        self.assertEqual([stations[s].model for s in MINOR], ["sonnet", "opus", "sonnet"])

    def test_every_shipped_station_reruns_on_claude_opus(self):
        """Every shipped entry reruns in Claude on opus."""
        for level, route in ROUTES:
            for station, setting in load(level, route).stations.items():
                with self.subTest(f"{level} {station}"):
                    self.assertEqual((setting.rerun_harness, setting.rerun_model), ("claude", "opus"))

    def test_every_shipped_station_runs_in_claude(self):
        """Every shipped entry names the Claude harness."""
        for level, route in ROUTES:
            with self.subTest(level):
                self.assertEqual({s.harness for s in load(level, route).stations.values()}, {"claude"})

    def test_the_shipped_claude_cap_is_five_dollars(self):
        """The shipped Claude spending cap is $5 per station run."""
        self.assertEqual(load("major", GRILLED).limits["claude"], {"budget_usd": 5})

    def test_the_shipped_file_is_in_two_space_json_layout(self):
        """The shipped file reads back byte for byte as two-space JSON, so a program's save is a small diff."""
        text = SETTINGS_PATH.read_text()
        self.assertEqual(text.rstrip("\n"), json.dumps(json.loads(text), indent=2))


if __name__ == "__main__":
    unittest.main()
