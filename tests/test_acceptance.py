"""Acceptance tests for #145: report unlisted denied tools instead of halting stations.

They run against the orchestrator tests' throwaway world, with its fake `gh`
and `claude`.
"""

import contextlib
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_orchestrator import BRANCH, N, REPORT, World, denial  # noqa: E402

import orchestrator as orc  # noqa: E402
from lib.claude import Claude  # noqa: E402
from lib.harness import RunResult  # noqa: E402
from lib.permissions import guidance  # noqa: E402

WEBFETCH = "WebFetch(https://example.com)"
CURL = "Bash(curl https://example.com)"


def webfetch():
    return denial("WebFetch", url="https://example.com")


def curl():
    return denial("Bash", command="curl https://example.com")


class StationGuidanceTests(unittest.TestCase):
    def test_guidance_names_the_tool_denied_halt(self):
        """The session guidance tells a station to halt with Point `tool denied` when no allowed tool can finish."""
        self.assertIn("tool denied", guidance())

    def test_guidance_says_to_try_another_tool(self):
        """The session guidance tells a station to reach the same end with another tool when a call is denied."""
        self.assertIn("When a call is denied, reach the same end with another tool", guidance())

    def test_the_prompt_says_to_try_another_allowed_tool(self):
        """The station prompt tells a station to reach the same end with another allowed tool when a call is denied."""
        w = World(self)
        w.red_branch()
        w.run()
        for call in w.claude_calls():
            self.assertIn("reach the same end with another allowed tool", call["prompt"])

    def test_the_prompt_no_longer_forbids_working_around_a_denied_call(self):
        """The station prompt no longer tells a station not to work around a denied call."""
        w = World(self)
        w.red_branch()
        w.run()
        for call in w.claude_calls():
            self.assertNotIn("don't work around it", call["prompt"])


class HarnessRunTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()

    def run_station(self, *denials, **action):
        self.w.script("implement-ticket", dict(action, denials=list(denials)))
        return Claude({"budget_usd": 5}).run("sonnet", "implement-ticket")

    def test_run_returns_a_run_result(self):
        """`run` returns a RunResult."""
        self.assertIsInstance(self.run_station(), RunResult)

    def test_an_unlisted_call_does_not_raise(self):
        """A session that asked for an unlisted tool returns its final message instead of raising."""
        self.assertIn("Station   implement-ticket", self.run_station(webfetch()).message)

    def test_the_unlisted_call_is_returned_beside_the_message(self):
        """The unlisted call comes back in `denied`, naming the tool and its target."""
        self.assertEqual(self.run_station(webfetch()).denied, (WEBFETCH,))

    def test_a_repeated_unlisted_call_appears_once(self):
        """The same unlisted call asked twice in one session appears once."""
        self.assertEqual(self.run_station(webfetch(), webfetch()).denied, (WEBFETCH,))

    def test_unlisted_calls_keep_the_order_first_asked(self):
        """Distinct unlisted calls come back in the order the session first asked for them."""
        self.assertEqual(self.run_station(curl(), webfetch(), curl()).denied, (CURL, WEBFETCH))

    def test_a_deny_list_call_is_left_out(self):
        """A call a deny-list rule covers, such as `rm`, never appears in `denied`."""
        self.assertEqual(self.run_station(denial("Bash", command="rm tests/old.py")).denied, ())

    def test_an_allow_list_call_is_left_out(self):
        """A denied call under an allowed folder never appears in `denied`."""
        self.assertEqual(self.run_station(denial("Write", file_path="/tmp/body.md")).denied, ())

    def test_an_unlisted_command_chained_after_a_listed_one_is_returned(self):
        """A Bash chain with one unlisted command appears in `denied`."""
        result = self.run_station(denial("Bash", command="git status && curl https://example.com"))
        self.assertEqual(len(result.denied), 1)

    def test_a_session_without_denials_returns_none(self):
        """A session with no denied calls returns an empty `denied`."""
        self.assertEqual(self.run_station().denied, ())

    def test_an_unlisted_call_in_a_session_without_a_block_is_returned(self):
        """A session that omits its result block still returns its unlisted calls."""
        self.assertEqual(self.run_station(webfetch(), result="none").denied, (WEBFETCH,))


class RunDeniedTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()

    def test_an_unlisted_call_lets_the_route_finish(self):
        """A station with an unlisted denied call that finishes green lets the run end done."""
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        self.assertEqual(self.w.run().status, "done")

    def test_an_unlisted_call_lets_later_stations_start(self):
        """Every station after one with an unlisted denied call still runs."""
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        self.w.run()
        self.assertEqual([s for s, _ in self.w.stations()],
                         ["implement-ticket", "refactor-ticket", "unit-test-ticket", "pr-ticket"])

    def test_the_call_is_recorded_under_its_station(self):
        """The run's Outcome lists the unlisted call under the station that asked for it."""
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        self.assertEqual(self.w.run().denied, {"implement-ticket": (WEBFETCH,)})

    def test_a_deny_list_call_never_reaches_the_outcome(self):
        """A call a deny-list rule covers is left out while an unlisted call beside it is kept."""
        self.w.script("implement-ticket", {"denials": [denial("Bash", command="rm tests/old.py"), webfetch()]})
        self.assertEqual(self.w.run().denied, {"implement-ticket": (WEBFETCH,)})

    def test_stations_appear_in_route_order(self):
        """Stations with unlisted calls appear in the order the route runs them."""
        self.w.script("unit-test-ticket", {"denials": [curl()]})
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        self.assertEqual(list(self.w.run().denied), ["implement-ticket", "unit-test-ticket"])

    def test_a_retried_stations_calls_appear_once(self):
        """The same unlisted call in a failed first attempt and its retry appears once under the station."""
        self.w.script("implement-ticket", {"result": "none", "denials": [webfetch()]},
                      {"denials": [webfetch()]})
        self.assertEqual(self.w.run().denied, {"implement-ticket": (WEBFETCH,)})

    def test_a_failed_first_attempts_calls_survive_the_retry(self):
        """Unlisted calls from a failed first attempt appear beside the retry's own."""
        self.w.script("implement-ticket", {"result": "none", "denials": [webfetch()]},
                      {"denials": [curl()]})
        self.assertEqual(self.w.run().denied, {"implement-ticket": (WEBFETCH, CURL)})

    def test_a_station_failing_twice_keeps_its_calls(self):
        """A station that omits its result block twice ends the run as halt with its unlisted calls listed."""
        self.w.script("implement-ticket", {"result": "none", "denials": [webfetch()]}, {"result": "none"})
        self.assertEqual(self.w.run().denied, {"implement-ticket": (WEBFETCH,)})

    def test_a_later_halt_keeps_earlier_stations_calls(self):
        """A run that halts at a later station still lists the calls of stations before it."""
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        self.w.script("refactor-ticket", {"result": "halt", "commits": [], "step": "5. Records",
                                          "point": "Amend ADR-0001?"})
        self.assertEqual(self.w.run().denied, {"implement-ticket": (WEBFETCH,)})

    def test_a_tool_denied_halt_keeps_its_own_calls(self):
        """A station that halts on `tool denied` lists the call it couldn't work around."""
        self.w.script("implement-ticket", {"result": "halt", "commits": [], "point": "tool denied",
                                           "evidence": "curl https://example.com", "denials": [curl()]})
        self.assertEqual(self.w.run().denied, {"implement-ticket": (CURL,)})

    def test_a_restart_lists_only_its_own_calls(self):
        """A restarted run lists the calls of its own stations, none from the run before it."""
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        self.w.script("refactor-ticket", {"result": "halt", "commits": [], "step": "5. Records",
                                          "point": "Amend ADR-0001?"})
        self.w.script("unit-test-ticket", {"denials": [curl()]})
        halted = self.w.run()
        resumed = self.w.run(resume=orc.Resume(station="refactor-ticket", step=halted.step,
                                               answers=("keep it",), harness=halted.harness,
                                               model=halted.model))
        self.assertEqual(resumed.denied, {"unit-test-ticket": (CURL,)})

    def test_the_call_is_never_posted_to_github(self):
        """The unlisted call reaches the Outcome but no `gh` call carries it."""
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        outcome = self.w.run()
        posted = [c for c in self.w.gh_calls() if any("example.com" in str(arg) for arg in c)]
        self.assertEqual((outcome.denied, posted), ({"implement-ticket": (WEBFETCH,)}, []))


class CommandLineDeniedTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()

    def main(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = orc.main(["run", str(N), BRANCH, "major", "--acceptance", "exit 0"])
        return code, out.getvalue().splitlines()

    def test_a_done_run_prints_a_denied_line(self):
        """A done run prints each unlisted call as a `Denied` line naming its station."""
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        _, lines = self.main()
        self.assertIn(f"Denied    implement-ticket: {WEBFETCH}", lines)

    def test_a_done_run_still_returns_0(self):
        """A done run with unlisted calls still returns 0."""
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        self.assertEqual(self.main()[0], 0)

    def test_each_call_gets_its_own_line(self):
        """Two unlisted calls under one station print as two `Denied` lines, in order."""
        self.w.script("implement-ticket", {"denials": [webfetch(), curl()]})
        _, lines = self.main()
        self.assertEqual([l for l in lines if l.startswith("Denied")],
                         [f"Denied    implement-ticket: {WEBFETCH}", f"Denied    implement-ticket: {CURL}"])

    def test_denied_lines_come_before_the_report(self):
        """`Denied` lines sit among the fields, before pr-ticket's report."""
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        _, lines = self.main()
        denied = lines.index(f"Denied    implement-ticket: {WEBFETCH}")
        self.assertLess(denied, lines.index(REPORT.splitlines()[0]))

    def test_a_halted_run_prints_its_denied_lines(self):
        """A run that halts still prints the `Denied` lines of the stations that ran."""
        self.w.script("implement-ticket", {"denials": [webfetch()]})
        self.w.script("refactor-ticket", {"result": "halt", "commits": [], "point": "Amend ADR-0001?"})
        _, lines = self.main()
        self.assertIn(f"Denied    implement-ticket: {WEBFETCH}", lines)

    def test_no_unlisted_calls_print_no_denied_line(self):
        """A run without unlisted calls prints no `Denied` line."""
        _, lines = self.main()
        self.assertEqual([l for l in lines if l.startswith("Denied")], [])


if __name__ == "__main__":
    unittest.main()
