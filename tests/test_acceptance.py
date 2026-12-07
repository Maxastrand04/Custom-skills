"""Acceptance tests for #121: each station is told which tools it may use, and sees no other."""

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_orchestrator import World  # noqa: E402

from lib import permissions  # noqa: E402
from lib.claude import Claude  # noqa: E402
from lib.permissions import guidance  # noqa: E402


def _bash_prefixes(rules):
    return [rule[len("Bash("):-len(":*)")] for rule in rules
            if rule.startswith("Bash(") and rule.endswith(":*)")]


class GuidanceTests(unittest.TestCase):
    def test_names_a_tool_allowed_by_name_alone(self):
        """A tool an allow rule names without brackets appears in the guidance."""
        self.assertIn("Skill", guidance(("Skill",), {}))

    def test_names_a_bash_prefix_as_the_command_a_station_types(self):
        """A `Bash(<prefix>:*)` rule appears as the bare command."""
        self.assertIn("frobnicate --now", guidance(("Bash(frobnicate --now:*)",), {}))

    def test_drops_the_rule_syntax_from_a_bash_prefix(self):
        """The guidance names the command, not the `:*` rule spelling."""
        self.assertNotIn("frobnicate --now:*", guidance(("Bash(frobnicate --now:*)",), {}))

    def test_names_a_file_a_read_rule_allows(self):
        """A path-scoped Read rule's file appears in the guidance."""
        self.assertIn("~/.claude/glossary.md", guidance(("Read(~/.claude/glossary.md)",), {}))

    def test_names_an_absolute_write_folder(self):
        """A `//` Write rule appears as its absolute folder."""
        self.assertIn("/var/scratch", guidance(("Write(//var/scratch/**)",), {}))

    def test_drops_the_double_slash_from_an_absolute_folder(self):
        """The guidance never spells an absolute folder with the rule's leading `//`."""
        self.assertNotIn("//var/scratch", guidance(("Write(//var/scratch/**)",), {}))

    def test_names_the_tool_of_a_project_write_rule(self):
        """An Edit rule on the project names Edit as a tool the station may use."""
        self.assertIn("Edit", guidance(("Edit(./**)",), {}))

    def test_names_a_deny_rule(self):
        """A denied command appears in the guidance."""
        self.assertIn("zap", guidance((), {"Bash(zap:*)": "`unzap`"}))

    def test_names_a_deny_rules_allowed_form(self):
        """The allowed form beside a deny rule appears in the guidance."""
        self.assertIn("unzap", guidance((), {"Bash(zap:*)": "`unzap`"}))

    def test_a_deny_rule_without_an_allowed_form_raises(self):
        """An empty allowed form raises ValueError, so no deny rule ships without one."""
        with self.assertRaises(ValueError):
            guidance((), {"Bash(zap:*)": ""})

    def test_says_to_run_from_the_project_root(self):
        """The project-root rule appears even with empty lists."""
        self.assertIn("project root", guidance((), {}))

    def test_says_never_to_cd(self):
        """The no-`cd` rule appears even with empty lists."""
        self.assertRegex(guidance((), {}), r"\bcd\b")

    def test_says_to_read_files_with_the_file_tools(self):
        """The file-tools rule names Read even with empty lists."""
        self.assertIn("Read", guidance((), {}))

    def test_lists_only_the_rules_it_is_given(self):
        """With empty lists, no command from the harness's own lists appears."""
        self.assertNotIn("git push", guidance((), {}))

    def test_a_removed_rule_leaves_the_guidance(self):
        """A rule taken out of the allow list no longer appears."""
        allowed = tuple(r for r in permissions.ALLOWED_TOOLS if r != "Bash(git blame:*)")
        self.assertNotIn("git blame", guidance(allowed, permissions.DISALLOWED_TOOLS))

    def test_names_every_allowed_bash_prefix(self):
        """The default guidance names every Bash prefix the allow list holds."""
        text = guidance()
        for prefix in _bash_prefixes(permissions.ALLOWED_TOOLS):
            with self.subTest(prefix=prefix):
                self.assertIn(prefix, text)

    def test_names_every_deny_rules_allowed_form(self):
        """The default guidance carries the allowed form of every deny rule."""
        text = guidance()
        for rule, instead in permissions.DISALLOWED_TOOLS.items():
            with self.subTest(rule=rule):
                self.assertIn(instead, text)

    def test_redirects_rm_to_git_rm(self):
        """The default guidance tells a station to delete with `git rm`."""
        self.assertIn("git rm", guidance())


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.w.red_branch()
        Claude({"budget_usd": 5}).run("sonnet", "implement-ticket")
        self.argv = self.w.claude_calls()[-1]["argv"]

    def flag(self, name):
        return self.argv[self.argv.index(name) + 1] if name in self.argv else None

    def tools(self):
        """Every tool named after `--tools`, comma or space separated."""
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
        self.assertEqual(self.flag("--append-system-prompt"), guidance())

    def test_the_session_limits_its_built_in_tools(self):
        """`run` names the session's built-in tools rather than taking the default set."""
        self.assertIsNotNone(self.tools())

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

    def test_the_session_ignores_configured_mcp_servers(self):
        """`run` starts the session with `--strict-mcp-config`, so the user's MCP servers stay out."""
        self.assertIn("--strict-mcp-config", self.argv)


if __name__ == "__main__":
    unittest.main()
