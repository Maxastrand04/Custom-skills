"""Acceptance tests for #112: stations run through a harness chosen in settings.

They reuse `test_orchestrator`'s throwaway world, with its fake `claude`
taught two more answers real `claude -p --output-format json` gives: a
rejected model, and a session that lists `permission_denials`.
"""

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_orchestrator import BRANCH, FAKE_CLAUDE, N, World  # noqa: E402

import orchestrator as orc  # noqa: E402
from lib import harness  # noqa: E402
from lib.claude import Claude  # noqa: E402
from lib.harness import HarnessHalt  # noqa: E402
from lib.settings import SETTINGS_PATH, SettingsError, load  # noqa: E402

GRILLED = ["implement-ticket", "refactor-ticket", "unit-test-ticket", "pr-ticket"]
MINOR = ["execute-ticket", "review-diff", "pr-ticket"]

# Real `claude -p` prints this, with is_error true and exit 1, for a model it rejects.
_REJECT = '''
if model in w.get("rejected_models", []):
    print(json.dumps({"type": "result", "subtype": "success", "is_error": True,
                      "api_error_status": 404, "permission_denials": [],
                      "result": f"There's an issue with the selected model ({model}). "
                                "It may not exist or you may not have access to it."}))
    sys.exit(1)
'''
_ANCHOR = 'n = w["issue"]["number"]'
FAKE_CLAUDE_HARNESS = FAKE_CLAUDE.replace(_ANCHOR, _REJECT + _ANCHOR, 1).replace(
    '"is_error": False, "result": body}',
    '"is_error": False, "result": body, "permission_denials": action.get("denials", [])}', 1)
assert FAKE_CLAUDE_HARNESS.count("rejected_models") == 1
assert FAKE_CLAUDE_HARNESS.count('action.get("denials", [])') == 1


def denial(tool, **tool_input):
    """One entry of `permission_denials` as real `claude -p` prints it."""
    return {"tool_name": tool, "tool_use_id": "toolu_1", "tool_input": tool_input}


class HarnessWorld(World):
    """The orchestrator's test world, its fake `claude` able to reject a model
    and report denied tools, plus a settings file of its own."""

    def __init__(self, test):
        super().__init__(test)
        self.bin = self.dir / "bin"
        (self.bin / "claude").write_text(f"#!{sys.executable}\n{FAKE_CLAUDE_HARNESS}")
        self.settings_path = self.dir / "settings.json"
        self.settings = json.loads(SETTINGS_PATH.read_text())
        self.save_settings()

    def save_settings(self):
        self.settings_path.write_text(json.dumps(self.settings, indent=2))

    def entry(self, level, station, **changes):
        self.settings["routes"][level][station].update(changes)
        self.save_settings()

    def drop_claude(self):
        """Leave no `claude` on PATH, the fake removed and the real one out of reach."""
        (self.bin / "claude").unlink()
        os.environ["PATH"] = os.pathsep.join([str(self.bin), "/usr/bin", "/bin"])


def run(w, level="major", resume=None):
    return orc.run(N, BRANCH, level, resume, settings=w.settings_path)


class MissingSettingsTests(unittest.TestCase):
    def setUp(self):
        self.w = HarnessWorld(self)
        self.w.red_branch()
        self.w.settings_path.unlink()

    def test_a_missing_file_stops_the_run(self):
        """A missing settings file ends the run as stop."""
        self.assertEqual(run(self.w).status, "stop")

    def test_a_missing_file_starts_no_station(self):
        """A missing settings file stops the run before any station starts."""
        run(self.w)
        self.assertEqual(self.w.claude_calls(), [])

    def test_the_stop_names_the_file(self):
        """The stop for a missing settings file names the file's path."""
        self.assertIn(str(self.w.settings_path), run(self.w).point)


class SettingsCheckTests(unittest.TestCase):
    def setUp(self):
        self.w = HarnessWorld(self)
        self.w.red_branch()

    def test_invalid_json_stops_the_run(self):
        """A settings file that isn't valid JSON ends the run as stop."""
        self.w.settings_path.write_text("{not json")
        self.assertEqual(run(self.w).status, "stop")

    def test_a_station_without_an_entry_stops_the_run(self):
        """A station on the route with no entry ends the run as stop."""
        del self.w.settings["routes"]["major"]["refactor-ticket"]
        self.w.save_settings()
        self.assertEqual(run(self.w).status, "stop")

    def test_a_station_without_an_entry_starts_no_station(self):
        """A missing entry stops the run before its first station, even one that has an entry."""
        del self.w.settings["routes"]["major"]["pr-ticket"]
        self.w.save_settings()
        run(self.w)
        self.assertEqual(self.w.claude_calls(), [])

    def test_the_stop_names_the_missing_station(self):
        """The stop for a missing entry names the station."""
        del self.w.settings["routes"]["major"]["refactor-ticket"]
        self.w.save_settings()
        self.assertIn("refactor-ticket", run(self.w).point)

    def test_a_level_missing_from_the_file_stops_the_run(self):
        """A level with no block under routes ends the run as stop."""
        del self.w.settings["routes"]["major"]
        self.w.save_settings()
        self.assertEqual(run(self.w).status, "stop")

    def test_an_entry_missing_its_rerun_model_names_the_key(self):
        """An entry without one of its four keys stops naming that key."""
        del self.w.settings["routes"]["major"]["implement-ticket"]["rerun_model"]
        self.w.save_settings()
        self.assertIn("rerun_model", run(self.w).point)

    def test_an_empty_model_stops_the_run(self):
        """An entry whose model is an empty string ends the run as stop."""
        self.w.entry("major", "implement-ticket", model="")
        self.assertEqual(run(self.w).status, "stop")

    def test_an_unknown_harness_names_it(self):
        """An entry naming a harness the orchestrator has no piece for stops naming it."""
        self.w.entry("major", "implement-ticket", harness="opencode")
        self.assertIn("opencode", run(self.w).point)

    def test_an_unknown_harness_starts_no_station(self):
        """An unknown harness stops the run before any station starts."""
        self.w.entry("major", "unit-test-ticket", harness="opencode")
        run(self.w)
        self.assertEqual(self.w.claude_calls(), [])

    def test_an_unknown_rerun_harness_stops_the_run(self):
        """An unknown rerun harness is checked too, before any station."""
        self.w.entry("major", "implement-ticket", rerun_harness="opencode")
        self.assertEqual(run(self.w).status, "stop")

    def test_a_harness_not_installed_stops_the_run(self):
        """A named harness whose command isn't on PATH ends the run as stop."""
        self.w.drop_claude()
        self.assertEqual(run(self.w).status, "stop")

    def test_a_harness_not_installed_is_named(self):
        """The stop for an uninstalled harness names the harness."""
        self.w.drop_claude()
        self.assertIn("claude", run(self.w).point)

    def test_a_harness_without_limits_stops_the_run(self):
        """A named harness with no block under harnesses ends the run as stop."""
        del self.w.settings["harnesses"]["claude"]
        self.w.save_settings()
        self.assertEqual(run(self.w).status, "stop")

    def test_a_zero_budget_stops_the_run(self):
        """A Claude spending cap of zero ends the run as stop."""
        self.w.settings["harnesses"]["claude"]["budget_usd"] = 0
        self.w.save_settings()
        self.assertEqual(run(self.w).status, "stop")

    def test_another_levels_broken_entry_does_not_stop_the_run(self):
        """Only the run's own level is checked, so a broken minor entry lets major run from the file."""
        self.w.entry("minor", "review-diff", harness="opencode")
        self.w.entry("major", "implement-ticket", model="haiku")
        run(self.w)
        self.assertEqual(self.w.stations()[:1], [("implement-ticket", "haiku")])


class LoadTests(unittest.TestCase):
    def setUp(self):
        self.w = HarnessWorld(self)

    def test_load_returns_every_station_on_the_route(self):
        """`load` returns a setting for exactly the stations on the route."""
        self.assertEqual(set(load("major", GRILLED, self.w.settings_path).stations), set(GRILLED))

    def test_load_ignores_stations_off_the_route(self):
        """An extra station in the file is not returned."""
        self.w.settings["routes"]["major"]["someday-ticket"] = dict(self.w.settings["routes"]["major"]["pr-ticket"])
        self.w.save_settings()
        self.assertNotIn("someday-ticket", load("major", GRILLED, self.w.settings_path).stations)

    def test_load_returns_the_harness_limits(self):
        """`load` returns each named harness's limits block as the file holds it."""
        self.assertEqual(load("major", GRILLED, self.w.settings_path).limits, {"claude": {"budget_usd": 5}})

    def test_load_raises_settings_error_for_a_missing_file(self):
        """`load` raises SettingsError for a file that doesn't exist."""
        with self.assertRaises(SettingsError):
            load("major", GRILLED, self.w.dir / "nowhere.json")


class ShippedSettingsTests(unittest.TestCase):
    """The shipped file holds today's flow."""

    def setUp(self):
        HarnessWorld(self)

    def test_grilled_routes_keep_todays_models(self):
        """Medium and major run implement on sonnet, refactor on opus, unit-test and pr on sonnet."""
        for level in ("medium", "major"):
            stations = load(level, GRILLED).stations
            self.assertEqual([stations[s].model for s in GRILLED], ["sonnet", "opus", "sonnet", "sonnet"])

    def test_minor_route_keeps_todays_models(self):
        """Minor runs execute on sonnet, review on opus, pr on sonnet."""
        stations = load("minor", MINOR).stations
        self.assertEqual([stations[s].model for s in MINOR], ["sonnet", "opus", "sonnet"])

    def test_every_station_reruns_on_claude_opus(self):
        """Every shipped entry reruns in Claude on opus."""
        for level, route in (("minor", MINOR), ("medium", GRILLED), ("major", GRILLED)):
            for setting in load(level, route).stations.values():
                self.assertEqual((setting.rerun_harness, setting.rerun_model), ("claude", "opus"))

    def test_every_station_runs_in_claude(self):
        """Every shipped entry names the Claude harness."""
        for level, route in (("minor", MINOR), ("medium", GRILLED), ("major", GRILLED)):
            self.assertEqual({s.harness for s in load(level, route).stations.values()}, {"claude"})

    def test_the_claude_cap_is_five_dollars(self):
        """The shipped Claude spending cap is $5 per station run."""
        self.assertEqual(load("major", GRILLED).limits["claude"], {"budget_usd": 5})

    def test_the_file_is_in_two_space_json_layout(self):
        """The shipped file reads back byte for byte as two-space JSON, so a pane save is a small diff."""
        text = SETTINGS_PATH.read_text()
        self.assertEqual(text.rstrip("\n"), json.dumps(json.loads(text), indent=2))


class HarnessPieceTests(unittest.TestCase):
    def setUp(self):
        HarnessWorld(self)

    def test_get_returns_the_claude_harness(self):
        """`get("claude", ...)` returns a harness named claude."""
        self.assertEqual(harness.get("claude", {"budget_usd": 5}).name, "claude")

    def test_get_raises_key_error_for_an_unknown_name(self):
        """`get` raises KeyError for a harness name it has no piece for."""
        with self.assertRaises(KeyError):
            harness.get("opencode", {})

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

    def test_claude_is_installed_with_claude_on_path(self):
        """`installed` is True when a `claude` command is on PATH."""
        self.assertTrue(Claude({"budget_usd": 5}).installed())

    def test_claude_returns_the_final_message(self):
        """`run` returns the session's final message."""
        self.assertIn("Station   implement-ticket", Claude({"budget_usd": 5}).run("sonnet", "implement-ticket"))


class StationSettingTests(unittest.TestCase):
    def setUp(self):
        self.w = HarnessWorld(self)
        self.w.red_branch()

    def test_a_station_runs_on_the_model_its_entry_names(self):
        """A station runs on the model in its settings entry."""
        self.w.entry("major", "refactor-ticket", model="haiku")
        run(self.w)
        self.assertIn(("refactor-ticket", "haiku"), self.w.stations())

    def test_a_model_reaches_claude_as_written(self):
        """A full model ID reaches `claude --model` unchanged."""
        self.w.entry("major", "implement-ticket", model="claude-sonnet-5-5")
        run(self.w)
        self.assertEqual(self.w.stations()[0], ("implement-ticket", "claude-sonnet-5-5"))

    def test_the_cap_comes_from_the_settings_file(self):
        """The Claude cap in the file reaches `--max-budget-usd`."""
        self.w.settings["harnesses"]["claude"]["budget_usd"] = 7
        self.w.save_settings()
        run(self.w)
        argv = self.w.claude_calls()[0]["argv"]
        self.assertEqual(float(argv[argv.index("--max-budget-usd") + 1]), 7)


class MinorSettingTests(unittest.TestCase):
    def setUp(self):
        self.w = HarnessWorld(self)
        self.w.branch()

    def test_a_minor_station_reads_the_minor_entry(self):
        """A station on two routes runs on the entry for the run's level."""
        self.w.entry("minor", "pr-ticket", model="haiku")
        run(self.w, level="minor")
        self.assertIn(("pr-ticket", "haiku"), self.w.stations())


class RerunSettingTests(unittest.TestCase):
    def setUp(self):
        self.w = HarnessWorld(self)
        self.w.red_branch()

    def test_a_failed_station_reruns_on_its_rerun_model(self):
        """A station that fails validation reruns on the rerun model its entry names."""
        self.w.entry("major", "implement-ticket", rerun_model="haiku")
        self.w.script("implement-ticket", {"result": "none"})
        run(self.w)
        self.assertEqual(self.w.stations()[1], ("implement-ticket", "haiku"))

    def test_a_second_failure_names_the_rerun_model(self):
        """The halt after two failures names the rerun model as the restart model."""
        self.w.entry("major", "implement-ticket", rerun_model="haiku")
        self.w.script("implement-ticket", {"result": "none"}, {"result": "none"})
        self.assertEqual(run(self.w).model, "haiku")

    def test_a_second_failure_names_the_rerun_harness(self):
        """The halt after two failures names the rerun harness."""
        self.w.script("implement-ticket", {"result": "none"}, {"result": "none"})
        self.assertEqual(run(self.w).harness, "claude")


class HaltHarnessTests(unittest.TestCase):
    def setUp(self):
        self.w = HarnessWorld(self)
        self.w.red_branch()
        self.w.script("implement-ticket", {"result": "halt", "commits": [], "step": "4. Green loop",
                                           "point": "the stub can't express it"})

    def test_a_station_halt_names_its_harness(self):
        """A station's own halt names the harness it ran in."""
        self.assertEqual(run(self.w).harness, "claude")

    def test_a_station_halt_names_its_model(self):
        """A station's own halt names the model from its settings entry."""
        self.w.entry("major", "implement-ticket", model="haiku")
        self.assertEqual(run(self.w).model, "haiku")

    def test_the_command_line_prints_the_harness(self):
        """A halted run prints a `Harness` line."""
        out = _main("run", "7", BRANCH, "major", "--acceptance", "exit 0")[1]
        self.assertIn("Harness   claude", out.splitlines())


class RejectedModelTests(unittest.TestCase):
    def setUp(self):
        self.w = HarnessWorld(self)
        self.w.red_branch()
        self.w.entry("major", "implement-ticket", model="no-such-model")
        self.w.set(rejected_models=["no-such-model"])

    def test_a_rejected_model_ends_the_run_as_halt(self):
        """A model Claude rejects ends the run as halt."""
        self.assertEqual(run(self.w).status, "halt")

    def test_a_rejected_model_is_not_rerun(self):
        """A rejected model halts without a rerun on the rerun model."""
        run(self.w)
        self.assertEqual(len(self.w.claude_calls()), 1)

    def test_the_halt_names_the_station(self):
        """The rejected-model halt names the station."""
        self.assertEqual(run(self.w).station, "implement-ticket")

    def test_the_halt_names_the_model(self):
        """The rejected-model halt names the rejected model for the restart."""
        self.assertEqual(run(self.w).model, "no-such-model")

    def test_the_halt_names_the_harness(self):
        """The rejected-model halt names the harness."""
        self.assertEqual(run(self.w).harness, "claude")

    def test_the_point_names_the_model(self):
        """The rejected-model halt's point names the model."""
        self.assertIn("no-such-model", run(self.w).point)

    def test_claude_run_raises_harness_halt(self):
        """`Claude.run` raises HarnessHalt for a model Claude rejects."""
        with self.assertRaises(HarnessHalt):
            Claude({"budget_usd": 5}).run("no-such-model", "implement-ticket")


class DeniedToolTests(unittest.TestCase):
    def setUp(self):
        self.w = HarnessWorld(self)
        self.w.red_branch()

    def unlisted(self, step="Report"):
        self.w.script("implement-ticket", {"step": step,
                                           "denials": [denial("WebFetch", url="https://example.com")]})

    def test_an_unlisted_tool_ends_the_run_as_halt(self):
        """A station that asked for a tool on neither list ends the run as halt."""
        self.unlisted()
        self.assertEqual(run(self.w).status, "halt")

    def test_an_unlisted_tool_halts_even_after_a_green_run(self):
        """The denial halts the run although the station ended green, so no later station starts."""
        self.unlisted()
        run(self.w)
        self.assertEqual([s for s, _ in self.w.stations()], ["implement-ticket"])

    def test_the_point_names_the_tool(self):
        """The denial halt's point names the denied tool."""
        self.unlisted()
        self.assertIn("WebFetch", run(self.w).point)

    def test_the_halt_takes_the_step_from_the_result_block(self):
        """The denial halt's step is the one the station's result block named."""
        self.unlisted(step="4. Green loop")
        self.assertEqual(run(self.w).step, "4. Green loop")

    def test_the_halt_names_harness_and_model(self):
        """The denial halt names the harness and model the station ran on."""
        self.unlisted()
        outcome = run(self.w)
        self.assertEqual((outcome.harness, outcome.model), ("claude", "sonnet"))

    def test_an_unlisted_bash_command_ends_the_run_as_halt(self):
        """A Bash command matching no rule on either list halts the run."""
        self.w.script("implement-ticket", {"denials": [denial("Bash", command="curl https://example.com")]})
        self.assertEqual(run(self.w).status, "halt")

    def test_a_denied_rm_does_not_halt(self):
        """A tool denied by a deny-list rule, such as `rm`, lets the run carry on."""
        self.w.script("implement-ticket", {"denials": [denial("Bash", command="rm tests/old.py")]})
        self.assertEqual(run(self.w).status, "done")

    def test_a_denied_force_push_does_not_halt(self):
        """A force push, denied by its deny-list rule, lets the run carry on."""
        self.w.script("implement-ticket", {"denials": [denial("Bash", command="git push --force origin HEAD")]})
        self.assertEqual(run(self.w).status, "done")

    def test_claude_run_raises_harness_halt_for_an_unlisted_tool(self):
        """`Claude.run` raises HarnessHalt after a session that asked for an unlisted tool."""
        self.unlisted()
        with self.assertRaises(HarnessHalt):
            Claude({"budget_usd": 5}).run("sonnet", "implement-ticket")

    def test_the_denial_halt_carries_the_final_message(self):
        """`Claude.run`'s denial HarnessHalt carries the session's final message, result block and all."""
        self.unlisted(step="4. Green loop")
        with self.assertRaises(HarnessHalt) as caught:
            Claude({"budget_usd": 5}).run("sonnet", "implement-ticket")
        self.assertIn("Step      4. Green loop", caught.exception.result)


class SpentCapTests(unittest.TestCase):
    def setUp(self):
        self.w = HarnessWorld(self)
        self.w.red_branch()

    def test_a_spent_cap_returns_an_empty_message(self):
        """`Claude.run` returns "" for a session that spent its cap."""
        self.w.script("implement-ticket", {"result": "cap", "commits": []})
        self.assertEqual(Claude({"budget_usd": 5}).run("sonnet", "implement-ticket"), "")


class ResumeHarnessTests(unittest.TestCase):
    def setUp(self):
        self.w = HarnessWorld(self)
        self.w.red_branch()
        self.w.commit(f"feat: #{N} implement green")
        self.w.push()

    def resume(self, harness_name="claude", model="haiku"):
        return run(self.w, resume=orc.Resume(station="refactor-ticket", step="5. Records",
                                             answers=("keep it",), harness=harness_name, model=model))

    def test_the_resumed_station_runs_on_the_halts_model(self):
        """A restart runs the station on the model it names, not the one in the file."""
        self.resume()
        self.assertEqual(self.w.stations()[0], ("refactor-ticket", "haiku"))

    def test_later_stations_read_the_file(self):
        """Stations after the resumed one run on their settings entries."""
        self.w.entry("major", "unit-test-ticket", model="claude-haiku-5-5")
        self.resume()
        self.assertEqual(self.w.stations()[1], ("unit-test-ticket", "claude-haiku-5-5"))

    def test_a_failed_resumed_station_reruns_on_its_rerun_model(self):
        """A resumed station that fails validation reruns on its entry's rerun model."""
        self.w.entry("major", "refactor-ticket", rerun_model="claude-opus-5-5")
        self.w.script("refactor-ticket", {"result": "none"})
        self.resume()
        self.assertEqual(self.w.stations()[1], ("refactor-ticket", "claude-opus-5-5"))

    def test_an_unknown_resume_harness_stops_the_run(self):
        """A restart naming a harness with no piece ends the run as stop."""
        self.assertEqual(self.resume(harness_name="opencode").status, "stop")

    def test_an_unknown_resume_harness_starts_no_station(self):
        """A restart naming a harness with no piece starts no station."""
        self.resume(harness_name="opencode")
        self.assertEqual(self.w.claude_calls(), [])

    def test_a_resume_still_checks_the_file(self):
        """A restart with a broken settings file ends as stop before any station."""
        del self.w.settings["routes"]["major"]["pr-ticket"]
        self.w.save_settings()
        self.assertEqual((self.resume().status, self.w.claude_calls()), ("stop", []))


def _main(*argv):
    import contextlib
    import io
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = orc.main(list(argv))
    return code, out.getvalue()


class CommandLineResumeTests(unittest.TestCase):
    def setUp(self):
        self.w = HarnessWorld(self)
        self.w.red_branch()
        self.w.commit(f"feat: #{N} implement green")
        self.w.push()

    def test_resume_takes_harness_and_model(self):
        """`--resume <station> <step> <harness> <model>` restarts the station on that model."""
        _main("run", "7", BRANCH, "major", "--acceptance", "exit 0", "--resume", "refactor-ticket", "5. Records", "claude", "haiku")
        self.assertEqual(self.w.stations()[:1], [("refactor-ticket", "haiku")])

    def test_resume_takes_a_model_with_spaces(self):
        """A model name with spaces passes through as one argument."""
        _main("run", "7", BRANCH, "major", "--acceptance", "exit 0", "--resume", "refactor-ticket", "5. Records", "claude", "Some Model (High)")
        self.assertEqual(self.w.stations()[:1], [("refactor-ticket", "Some Model (High)")])

    def test_the_old_three_value_resume_returns_2(self):
        """The old `--resume <station> <step> <model>` form returns 2 and starts nothing."""
        code, _ = _main("run", "7", BRANCH, "major", "--acceptance", "exit 0", "--resume", "refactor-ticket", "5. Records", "opus")
        self.assertEqual((code, self.w.claude_calls()), (2, []))

    def test_an_unknown_resume_harness_returns_1(self):
        """A `--resume` harness with no piece ends as stop, exit 1."""
        code, _ = _main("run", "7", BRANCH, "major", "--acceptance", "exit 0", "--resume", "refactor-ticket", "5. Records", "opencode", "x")
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
