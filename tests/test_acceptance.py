"""Acceptance tests for #113, the Antigravity harness.

They run in the orchestrator tests' throwaway world plus a fake `agy`, built from
what `agy` 1.5.32 did in real headless runs. A call no rule covers ends the session
with exit 0 and an empty message, and `--conversation` picks it up at the next call.
A call a deny rule matches is refused and the session carries on. In Auto mode,
which is the default, an unlisted command runs.

`script_agy` scripts each session by station:

- `asks`: the calls it makes in order, as `[action, target]`, before its station work.
- `seconds`: how long every `agy` process takes, against `--print-timeout`.
- `crash`: True to die with no output.

The station's own work, its commits and its result block, comes from the fake `claude`.
"""

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_orchestrator import BRANCH, N, World, block  # noqa: E402

from lib import harness, session  # noqa: E402
from lib.agy import MODELS, Agy  # noqa: E402
from lib.harness import HarnessHalt  # noqa: E402
from lib.settings import SettingsError, load  # noqa: E402

GRILLED = ["implement-ticket", "refactor-ticket", "unit-test-ticket", "pr-ticket"]
MODEL = "Gemini 4 Neon (Medium)"
CURL = "curl -sI https://example.com"
WHOAMI = "whoami"
COMMIT_TOOL = "python3 ~/.claude/skills/helper-skill/commit.py"

FAKE_AGY = r'''
import json, os, re, shlex, subprocess, sys, time
path = os.environ["FAKE_WORLD"]
w = json.load(open(path))
argv = sys.argv[1:]
bools = {"--dangerously-skip-permissions", "--disable-slash-commands", "--sandbox", "--new-project"}
flags, i = {}, 0
while i < len(argv):
    name, eq, value = argv[i].partition("=")
    if name in bools:
        value = "true"
    elif not eq:
        i += 1
        value = argv[i]
    flags.setdefault("--" + name.lstrip("-"), []).append(value)
    i += 1

def flag(*names):
    return next((flags[n][-1] for n in names if n in flags), None)

settings = flag("--settings") or "{}"
settings = json.loads(settings if settings.lstrip().startswith("{") else open(settings).read())
prompt = flag("--print", "--p", "--prompt") or ""
model = flag("--model") or ""
form = flag("--output-format") or "text"
with open(w["agy_log"], "a") as log:
    log.write(json.dumps({"model": model, "prompt": prompt, "argv": argv}) + "\n")

events = []

def finish(status, response, code=0, **more):
    result = {"conversation_id": conversation, "status": status, "response": response, **more}
    if form == "json":
        print(json.dumps(result))
    elif form == "stream-json":
        for event in events + [{"event": "result", "result": result}]:
            print(json.dumps(event))
    else:
        print(response)
    sys.exit(code)

conversation = ""
if model in w.get("agy_rejects", []):
    error = f"invalid model selection: model {model} is not recognized"
    sys.stderr.write("error: " + error + "\n")
    finish("ERROR", "", 1, error=error, finished_reason="error")

conversation = flag("--conversation", "--resume", "--r")
if conversation:
    talk = w["agy_talks"][conversation]
else:
    conversation = "talk-%d" % len(w["agy_talks"])
    # The skill file the prompt names, else the first station it mentions.
    names = "implement-ticket|refactor-ticket|unit-test-ticket|execute-ticket|review-diff|pr-ticket"
    found = re.search(rf"({names})/SKILL\.md", prompt) or re.search(names, prompt)
    station = re.search(names, found.group(0)).group(0)
    runs = w["agy_runs"].get(station, 0)
    w["agy_runs"][station] = runs + 1
    script = w["agy"].get(station, [])
    talk = {"station": station, "at": 0, "action": script[runs] if runs < len(script) else {}}
w["agy_talks"][conversation] = talk
events.append({"event": "init", "conversation_id": conversation, "init": {"model": model}})
action = talk["action"]

def save():
    json.dump(w, open(path, "w"))

save()
if action.get("crash"):
    sys.stderr.write("fake crash\n")
    sys.exit(1)

def seconds(text):
    units = {"h": 3600, "m": 60, "s": 1, "ms": 0.001}
    parts = re.findall(r"([\d.]+)(ms|h|m|s)", text)
    if text != "0" and "".join(n + u for n, u in parts) != text:
        sys.stderr.write(f'invalid value "{text}" for flag -print-timeout\n')
        sys.exit(2)
    return sum(float(n) * units[u] for n, u in parts)

cap = seconds(flag("--print-timeout") or "0")
takes = action.get("seconds", 0)
if cap and takes > cap:
    time.sleep(cap)
    finish("ERROR", w["agy_partial"], 3, error="print timeout", finished_reason="print_timeout")
time.sleep(takes)

real = lambda p: os.path.realpath(p)
def under(p, folder):
    return os.path.commonpath([real(p), real(folder)]) == real(folder)

def matches(rule, act, target):
    kind, _, body = rule.partition("(")
    body = body[:-1]
    if kind != act:
        return False
    if body == "*":
        return True
    if act == "command":
        words = target.split()
        if body.startswith("regex:"):
            parts = body[len("regex:"):].split()
            return len(parts) <= len(words) and all(re.fullmatch(p, t) for p, t in zip(parts, words))
        return words[:len(body.split())] == body.split()
    return under(target, body)

def covered(rules, act, target):
    return any(matches(r, act, target) for r in rules)

rules = settings.get("permissions", {})
auto = flag("--mode") == "auto" or ("--mode" not in flags and settings.get("agentMode", "auto") == "auto")
loose = "--dangerously-skip-permissions" in flags or settings.get("toolPermission") == "always-proceed"
folders = [os.getcwd(), *(os.path.expanduser(d) for d in flags.get("--add-dir", []))]
asks = action.get("asks", [])
while talk["at"] < len(asks):
    act, target = asks[talk["at"]]
    talk["at"] += 1
    tool, key = {"command": ("run_command", "CommandLine")}.get(act, (act, "Path"))
    info = {"name": tool, "parameters": {key: target}}
    step = {"conversation_id": conversation, "step_type": "tool", "tool_name": tool, "tool_info": info}
    events.append({"event": "step_update", "step_update": dict(step, state="ACTIVE")})
    inside = act != "command" and any(under(target, f) for f in folders)
    if covered(rules.get("deny", []), act, target):
        verdict = "Matches user-configured deny rule."
    elif loose or (auto and act != "write_file") or inside or covered(rules.get("allow", []), act, target):
        verdict = None
    else:
        verdict = "user denied permission"
    if verdict is None:
        w["agy_ran"].append(target)
        events.append({"event": "step_update", "step_update": dict(step, state="DONE")})
        continue
    info = dict(info, error={"type": "TOOL_ERROR",
                             "message": f'permission check failed for unsandboxed "{target}": {verdict}'})
    events.append({"event": "step_update", "step_update": dict(step, state="ERROR", tool_info=info)})
    if verdict.startswith("user denied"):
        save()
        sys.stderr.write("jetski: no output produced, a tool was auto-denied\n")
        finish("SUCCESS", "", denied_actions=[{"action": act}])
save()
done = subprocess.run(["claude", "--model", model, "--", talk["station"]],
                      stdin=subprocess.DEVNULL, capture_output=True, text=True)
finish("SUCCESS", done.stdout)
'''


class AgyWorld(World):
    """The orchestrator tests' world with a fake `agy` on PATH and a home folder
    whose `~/.claude/skills` links to the skills, as `install.sh` leaves it."""

    def __init__(self, test):
        super().__init__(test)
        exe = self.bin / "agy"
        exe.write_text(f"#!{sys.executable}\n{FAKE_AGY}")
        exe.chmod(0o755)
        self.agy_log = self.dir / "agy.log"
        self.set(agy={}, agy_runs={}, agy_talks={}, agy_ran=[], agy_log=str(self.agy_log),
                 agy_partial=block("implement-ticket"))
        self.home = self.dir / "home"
        source = self.dir / "source" / "implement-ticket"
        source.mkdir(parents=True)
        (source / "SKILL.md").write_text("skill\n")
        skills = self.home / ".claude" / "skills"
        skills.mkdir(parents=True)
        (skills / "implement-ticket").symlink_to(source)
        os.environ["HOME"] = str(self.home)

    def script_agy(self, station, *actions):
        self.set(agy=dict(self.load()["agy"], **{station: list(actions)}))

    def use_agy(self, station="implement-ticket", minutes=30, **changes):
        """Put `station` on the major route in `agy`, or change what `changes` names."""
        self.settings["harnesses"]["agy"] = {"time_cap_minutes": minutes}
        self.entry("major", station, **(changes or {"harness": "agy", "model": MODEL}))

    def agy_calls(self):
        if not self.agy_log.exists():
            return []
        return [json.loads(line) for line in self.agy_log.read_text().splitlines()]

    def ran(self):
        """Every scripted call the fake `agy` let through."""
        return self.load()["agy_ran"]


class AgyLimitsTests(unittest.TestCase):
    def refuses(self, limits):
        with self.assertRaisesRegex(ValueError, "time_cap_minutes"):
            Agy(limits)

    def test_get_returns_the_agy_harness(self):
        """`harness.get` finds the Antigravity harness by the name "agy"."""
        self.assertEqual(harness.get("agy", {"time_cap_minutes": 30}).name, "agy")

    def test_a_missing_cap_raises(self):
        """A limits block without `time_cap_minutes` is refused, naming the key."""
        self.refuses({})

    def test_a_text_cap_raises(self):
        """A cap that isn't a number is refused."""
        self.refuses({"time_cap_minutes": "thirty"})

    def test_a_zero_cap_raises(self):
        """A cap of zero is refused."""
        self.refuses({"time_cap_minutes": 0})

    def test_a_negative_cap_raises(self):
        """A cap below zero is refused."""
        self.refuses({"time_cap_minutes": -1})

    def test_a_true_cap_raises(self):
        """A boolean cap is refused, although Python counts True as 1."""
        self.refuses({"time_cap_minutes": True})


class AgySettingsTests(unittest.TestCase):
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
        (self.w.bin / "agy").unlink()
        os.environ["PATH"] = os.pathsep.join([str(self.w.bin), "/usr/bin", "/bin"])
        self.assertIn("not installed", self.rejected())


class AgyRunTests(unittest.TestCase):
    def setUp(self):
        self.w = AgyWorld(self)
        self.w.red_branch()

    def run_station(self, minutes=30):
        prompt = session.prompt("implement-ticket", N, BRANCH, "", ())
        return Agy({"time_cap_minutes": minutes}).run(MODEL, prompt)

    def ask(self, *commands):
        self.w.script_agy("implement-ticket", {"asks": [["command", c] for c in commands]})
        return self.run_station()

    def test_agy_is_installed_with_agy_on_path(self):
        """`installed` is True when an `agy` command is on PATH."""
        self.assertTrue(Agy({"time_cap_minutes": 30}).installed())

    def test_run_returns_the_final_message(self):
        """`run` returns the message the session ends with."""
        self.assertEqual(session.parse_block(self.run_station().message)["Station"], "implement-ticket")

    def test_run_starts_agy_on_the_named_model(self):
        """`run` starts the session on the model it was given."""
        self.run_station()
        self.assertEqual(self.w.agy_calls()[0]["model"], MODEL)

    def test_a_session_without_denials_returns_none(self):
        """`denied` is empty when every call was allowed."""
        self.assertEqual(self.ask("git status").denied, ())

    def test_the_prompt_names_the_claude_copy_of_the_skill(self):
        """The session is pointed at its skill under `~/.claude/skills`, per ADR-0036."""
        self.run_station()
        self.assertIn(".claude/skills/implement-ticket", self.w.agy_calls()[0]["prompt"])

    def test_agy_never_expands_the_slash_command(self):
        """`agy` can't swap in its own copy of the skill, per ADR-0036."""
        self.run_station()
        call = self.w.agy_calls()[0]
        self.assertTrue("--disable-slash-commands" in call["argv"]
                        or not call["prompt"].lstrip().startswith("/"))

    def test_the_prompt_keeps_the_station_instructions(self):
        """The session still gets the station prompt's own instructions."""
        self.run_station()
        self.assertIn("Option: orchestrated", self.w.agy_calls()[0]["prompt"])

    def test_the_prompt_says_what_the_station_may_run(self):
        """The session starts with guidance built from the allow list."""
        self.run_station()
        self.assertIn("gh pr comment", self.w.agy_calls()[0]["prompt"])

    def test_the_commands_a_station_needs_run(self):
        """Every command the station skills rely on is on the allow list."""
        commands = ["git status --short", "git diff main", "git add a.py", "gh issue view 7 --comments",
                    "gh pr comment 5 --body-file /tmp/note.md", "python3 -m unittest discover -s tests",
                    f"{COMMIT_TOOL} implement-ticket 'implement green' 'Done.'"]
        self.ask(*commands)
        self.assertEqual(self.w.ran(), commands)

    def test_a_station_can_read_its_skill_files(self):
        """A read under `~/.claude/skills` goes through, where the link leads outside the project."""
        path = str(self.w.home / ".claude/skills/implement-ticket/SKILL.md")
        self.w.script_agy("implement-ticket", {"asks": [["read_file", path]]})
        self.run_station()
        self.assertIn(path, self.w.ran())

    def test_a_station_can_write_under_tmp(self):
        """A comment body written under `/tmp` goes through."""
        self.w.script_agy("implement-ticket", {"asks": [["write_file", "/tmp/note.md"]]})
        self.run_station()
        self.assertIn("/tmp/note.md", self.w.ran())

    def test_an_unlisted_command_never_runs(self):
        """A command on neither list is denied, so the session is not in Auto mode."""
        self.ask(CURL, "git status")
        self.assertEqual(self.w.ran(), ["git status"])

    def test_a_station_finishes_after_an_unlisted_call(self):
        """A denied call is a detour, and the station still reaches its final message."""
        self.assertIn("Station   implement-ticket", self.ask(CURL).message)

    def test_an_unlisted_call_is_returned_with_its_target(self):
        """The denied call comes back in `denied`, naming what it was pointed at."""
        denied = self.ask(CURL).denied
        self.assertEqual([CURL in line for line in denied], [True])

    def test_unlisted_calls_come_back_once_in_the_order_asked(self):
        """Denied calls from every resumed part are returned once each, first asked first."""
        denied = self.ask(CURL, WHOAMI, CURL).denied
        self.assertEqual([next(c for c in (CURL, WHOAMI) if c in line) for line in denied], [CURL, WHOAMI])

    def test_a_resumed_station_keeps_its_conversation(self):
        """After a denied call the same conversation carries on, per ADR-0035."""
        self.ask(CURL, WHOAMI)
        self.assertEqual(len(self.w.load()["agy_talks"]), 1)

    def test_commands_on_the_deny_list_never_run(self):
        """Plain commits, pushes and deletes are refused."""
        self.ask("git commit -m x", "git push origin HEAD", "rm a.py", "git status")
        self.assertEqual(self.w.ran(), ["git status"])

    def test_calls_on_the_deny_list_are_left_out(self):
        """A call a deny rule covers is not returned in `denied`."""
        self.assertEqual(self.ask("git commit -m x", "git push origin HEAD", "rm a.py").denied, ())

    def test_a_secret_read_hits_the_deny_list(self):
        """A read under `~/.ssh` is refused by a deny rule, so it is not returned for the user to judge."""
        path = str(self.w.home / ".ssh/id_rsa")
        self.w.script_agy("implement-ticket", {"asks": [["read_file", path]]})
        ran = self.run_station()
        self.assertEqual((ran.denied, self.w.ran()), ((), []))

    def test_a_crash_returns_an_empty_message(self):
        """`run` returns "" for a session that died."""
        self.w.script_agy("implement-ticket", {"crash": True})
        self.assertEqual(self.run_station().message, "")

    def test_a_station_past_its_cap_returns_an_empty_message(self):
        """`run` drops the partial answer of a session that hit its time cap."""
        self.w.script_agy("implement-ticket", {"seconds": 30})
        self.assertEqual(self.run_station(minutes=0.02).message, "")

    def test_the_cap_covers_every_resume_together(self):
        """Resuming after a denied call doesn't start the time cap over, per ADR-0035."""
        asks = [["command", f"unlisted-{i}"] for i in range(6)]
        self.w.script_agy("implement-ticket", {"asks": asks, "seconds": 1})
        self.assertEqual(self.run_station(minutes=0.05).message, "")

    def test_a_rejected_model_raises_harness_halt(self):
        """`run` raises HarnessHalt with `agy`'s error line when `agy` rejects the model."""
        self.w.set(agy_rejects=[MODEL])
        with self.assertRaises(HarnessHalt) as caught:
            self.run_station()
        self.assertIn("is not recognized", caught.exception.evidence)


class AgyRouteTests(unittest.TestCase):
    def setUp(self):
        self.w = AgyWorld(self)
        self.w.red_branch()

    def test_a_route_with_an_agy_station_finishes(self):
        """A green `agy` station passes the same validation, and the route ends done."""
        self.w.use_agy()
        self.assertEqual((self.w.run().status, len(self.w.agy_calls())), ("done", 1))

    def test_an_unknown_agy_model_stops_before_any_station(self):
        """The run stops naming the model, with no session started."""
        self.w.use_agy("unit-test-ticket", harness="agy", model="Gemini 9 (Low)")
        outcome = self.w.run()
        self.assertIn("Gemini 9 (Low)", outcome.point)
        self.assertEqual((outcome.status, self.w.stations()), ("stop", []))

    def test_a_failed_claude_station_reruns_on_agy(self):
        """A Claude station that fails validation reruns on the `agy` model its entry names."""
        self.w.use_agy(rerun_harness="agy", rerun_model=MODEL)
        self.w.script("implement-ticket", {"result": "none"})
        self.w.run()
        self.assertEqual([c["model"] for c in self.w.agy_calls()], [MODEL])

    def test_a_wrong_result_block_fails_validation(self):
        """An `agy` station whose final message has no result block reruns."""
        self.w.use_agy()
        self.w.script("implement-ticket", {"result": "none"})
        self.w.run()
        self.assertEqual(self.w.stations()[:2], [("implement-ticket", MODEL), ("implement-ticket", "opus")])

    def test_a_station_past_its_cap_fails_validation(self):
        """An `agy` station that hits its time cap reruns."""
        self.w.use_agy(minutes=0.02)
        self.w.script_agy("implement-ticket", {"seconds": 30})
        self.w.run()
        self.assertEqual((len(self.w.agy_calls()), self.w.stations()[0]), (1, ("implement-ticket", "opus")))

    def test_a_denied_call_is_listed_at_the_end(self):
        """A run that ends done lists the `agy` station's denied call under that station."""
        self.w.use_agy()
        self.w.script_agy("implement-ticket", {"asks": [["command", CURL]]})
        outcome = self.w.run()
        self.assertEqual(outcome.status, "done")
        self.assertIn(CURL, " ".join(outcome.denied.get("implement-ticket", ())))


if __name__ == "__main__":
    unittest.main()
