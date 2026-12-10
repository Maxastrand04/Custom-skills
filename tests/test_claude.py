"""Tests for the Claude Code harness, run against the orchestrator tests' fake `claude`."""

import os
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_orchestrator import CURL, WEBFETCH, World, curl, denial, webfetch  # noqa: E402

from lib import permissions  # noqa: E402
from lib.claude import Claude  # noqa: E402
from lib.harness import HarnessHalt, RunResult  # noqa: E402
from lib.permissions import guidance  # noqa: E402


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
        return self.claude.run(model, "implement-ticket").message

    def deny(self, *denials):
        self.w.script("implement-ticket", {"denials": list(denials)})

    def unlisted(self):
        return self.claude.run("sonnet", "implement-ticket").denied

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

    def test_run_returns_a_run_result(self):
        """`run` returns a RunResult."""
        self.assertIsInstance(self.claude.run("sonnet", "implement-ticket"), RunResult)

    def test_an_unlisted_call_does_not_raise(self):
        """A session that asked for an unlisted tool returns its final message instead of raising."""
        self.deny(webfetch())
        self.assertIn("Station   implement-ticket", self.run_station())

    def test_the_unlisted_call_is_returned_beside_the_message(self):
        """The unlisted call comes back in `denied`, naming the tool and its target."""
        self.deny(webfetch())
        self.assertEqual(self.unlisted(), (WEBFETCH,))

    def test_a_repeated_unlisted_call_appears_once(self):
        """The same unlisted call asked twice in one session appears once."""
        self.deny(webfetch(), webfetch())
        self.assertEqual(self.unlisted(), (WEBFETCH,))

    def test_unlisted_calls_keep_the_order_first_asked(self):
        """Distinct unlisted calls come back in the order the session first asked for them."""
        self.deny(curl(), webfetch(), curl())
        self.assertEqual(self.unlisted(), (CURL, WEBFETCH))

    def test_a_deny_list_call_is_left_out(self):
        """A call a deny-list rule covers, such as `rm`, never appears in `denied`."""
        self.deny(denial("Bash", command="rm tests/old.py"))
        self.assertEqual(self.unlisted(), ())

    def test_an_unlisted_command_chained_after_a_listed_one_is_returned(self):
        """A Bash chain with one unlisted command appears in `denied`."""
        self.deny(denial("Bash", command="git status && curl https://example.com"))
        self.assertEqual(len(self.unlisted()), 1)

    def test_a_session_without_denials_returns_none(self):
        """A session with no denied calls returns an empty `denied`."""
        self.assertEqual(self.unlisted(), ())

    def test_an_unlisted_call_in_a_session_without_a_block_is_returned(self):
        """A session that omits its result block still returns its unlisted calls."""
        self.w.script("implement-ticket", {"result": "none", "denials": [webfetch()]})
        self.assertEqual(self.unlisted(), (WEBFETCH,))

    def test_the_commit_tool_call_is_listed(self):
        """A station's call to the commit tool by its installed path is covered by the allow list."""
        tool = Path(__file__).resolve().parent.parent / "kanban/helper-skill/commit.py"
        self.deny(denial("Bash", command=f"python3 {tool} refactor-ticket refactor tidy"))
        self.assertEqual(self.unlisted(), ())

    def test_a_plain_git_commit_is_not_an_unlisted_denial(self):
        """A station's plain `git commit` hits its deny rule, so it never shows as an unlisted call."""
        self.deny(denial("Bash", command="git commit -m 'feat: #7 implement green'"))
        self.assertEqual(self.unlisted(), ())

    def test_a_plain_git_push_is_not_an_unlisted_denial(self):
        """A station's plain `git push` hits its deny rule, so it never shows as an unlisted call."""
        self.deny(denial("Bash", command="git push -u origin 7-add-widgets"))
        self.assertEqual(self.unlisted(), ())

    def test_a_separator_inside_quotes_does_not_split_the_command(self):
        """A quoted `;` is part of its command, so a listed command stays listed."""
        self.deny(denial("Bash", command='git commit -m "a; b"'))
        self.assertEqual(self.unlisted(), ())

    def test_a_denied_write_inside_a_listed_folder_does_not_halt(self):
        """A path under a rule's folder counts as listed."""
        self.deny(denial("Write", file_path="/tmp/body.md"))
        self.assertEqual(self.unlisted(), ())

    def test_a_tool_listed_by_name_alone_does_not_halt(self):
        """A rule with no brackets covers every request for its tool."""
        self.deny(denial("AskUserQuestion"))
        self.assertEqual(self.unlisted(), ())

    def test_a_project_glob_is_not_reported_as_denied(self):
        """A Glob search inside the project counts as listed and leaves `denied` empty."""
        self.deny(denial("Glob", pattern="*.py", path="."))
        self.assertEqual(self.unlisted(), ())

    def test_a_project_grep_is_not_reported_as_denied(self):
        """A Grep search inside the project counts as listed and leaves `denied` empty."""
        self.deny(denial("Grep", pattern="def ", path="."))
        self.assertEqual(self.unlisted(), ())

    def test_a_glob_outside_the_project_is_reported_in_denied(self):
        """A Glob on a path outside the project is reported in `denied`, naming the tool and path."""
        self.deny(denial("Glob", pattern="*.conf", path="/etc"))
        self.assertEqual(self.unlisted(), ("Glob(/etc)",))

    def test_a_grep_outside_the_project_is_reported_in_denied(self):
        """A Grep on a path outside the project is reported in `denied`, naming the tool and path."""
        self.deny(denial("Grep", pattern="root", path="/etc"))
        self.assertEqual(self.unlisted(), ("Grep(/etc)",))

    def test_a_secret_folder_call_is_left_out_of_denied(self):
        """A Glob, Grep, or Read on a secret folder is covered by the deny list and left out of `denied`."""
        self.deny(
            denial("Read", file_path=os.path.expanduser("~/.ssh/id_rsa")),
            denial("Glob", path="~/.aws", pattern="*"),
            denial("Grep", path=os.path.expanduser("~/.gnupg"), pattern="key"),
            denial("Read", file_path="~/.config/gh/hosts.yml"),
        )
        self.assertEqual(self.unlisted(), ())

    def test_a_project_env_file_call_is_left_out_of_denied(self):
        """A Glob, Grep, or Read on a `.env` file in the project is covered by the deny list and left out of `denied`."""
        self.deny(
            denial("Read", file_path=".env"),
            denial("Read", file_path="sub/.env.local"),
            denial("Glob", path="sub/.env", pattern="*"),
            denial("Grep", path=".env.production", pattern="SECRET"),
        )
        self.assertEqual(self.unlisted(), ())


class SessionFlagsTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()
        Claude({"budget_usd": 5}).run("sonnet", "implement-ticket")
        self.argv = self.w.claude_calls()[-1]["argv"]

    def tools(self):
        """Every tool named after `--tools`, comma or space separated, or None without the flag."""
        if "--tools" not in self.argv:
            return None
        names = []
        for arg in self.argv[self.argv.index("--tools") + 1:]:
            if arg.startswith("-"):
                break
            names += [n for n in re.split(r"[,\s]+", arg) if n]
        return set(names)

    def test_the_session_gets_the_guidance_in_its_system_prompt(self):
        """`run` adds the harness's guidance to the session's system prompt."""
        self.assertIn("--append-system-prompt", self.argv)
        self.assertEqual(self.argv[self.argv.index("--append-system-prompt") + 1], guidance())

    def test_an_unallowed_tool_is_absent(self):
        """WebFetch, which no allow rule covers, is not among the session's tools."""
        self.assertNotIn("WebFetch", self.tools() or {"WebFetch"})

    def test_a_tool_only_a_deny_rule_names_is_absent(self):
        """AskUserQuestion, which only a deny rule names, is not among the session's tools."""
        self.assertNotIn("AskUserQuestion", self.tools() or {"AskUserQuestion"})

    def test_every_tool_an_allow_rule_names_is_present(self):
        """Every tool some allow rule names is among the session's tools."""
        tools = self.tools() or set()
        for name in {rule.partition("(")[0] for rule in permissions.ALLOWED_TOOLS}:
            with self.subTest(tool=name):
                self.assertIn(name, tools)

    def test_the_read_only_project_tools_are_present(self):
        """Read, Glob and Grep stay, since Claude Code allows them in the project without a rule."""
        tools = self.tools() or set()
        for name in ("Read", "Glob", "Grep"):
            with self.subTest(tool=name):
                self.assertIn(name, tools)

    def flag_values(self, flag):
        """Every argument following `flag` up to the next flag."""
        if flag not in self.argv:
            return []
        values = []
        for arg in self.argv[self.argv.index(flag) + 1:]:
            if arg.startswith("-"):
                break
            values.append(arg)
        return values

    def test_the_session_ignores_configured_mcp_servers(self):
        """`run` starts the session with `--strict-mcp-config`, so the user's MCP servers stay out."""
        self.assertIn("--strict-mcp-config", self.argv)

    def test_glob_and_grep_project_rules_are_passed_in_allowed_tools(self):
        """The harness passes project-scoped Glob and Grep rules to Claude via `--allowedTools`."""
        allowed = self.flag_values("--allowedTools")
        self.assertIn("Glob(./**)", allowed)
        self.assertIn("Grep(./**)", allowed)
        self.assertNotIn("Glob", allowed)
        self.assertNotIn("Grep", allowed)

    def test_secret_location_deny_rules_are_passed_in_disallowed_tools(self):
        """The harness passes the secret-location deny rules to Claude via `--disallowedTools`."""
        disallowed = self.flag_values("--disallowedTools")
        for rule in ("Read(~/.ssh/**)", "Glob(~/.aws/**)", "Grep(~/.gnupg/**)",
                     "Read(~/.config/gh/**)", "Read(./.env)", "Glob(./**/.env)", "Grep(./**/.env.*)"):
            with self.subTest(rule=rule):
                self.assertIn(rule, disallowed)


if __name__ == "__main__":
    unittest.main()
