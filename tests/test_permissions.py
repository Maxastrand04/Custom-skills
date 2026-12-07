"""The station session's `--add-dir` folders and the guidance built from its allow and deny lists."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "kanban/tdd-ticket"))

from lib import permissions  # noqa: E402
from lib.permissions import added_dirs, guidance  # noqa: E402


class AddedDirsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name))
        self.skills = self.root / "skills"
        self.skills.mkdir()

    def test_adds_the_real_folder_of_a_linked_skill(self):
        target = self.root / "repo" / "kanban" / "helper-skill"
        target.mkdir(parents=True)
        (self.skills / "helper-skill").symlink_to(target)
        self.assertIn(str(target), added_dirs(str(self.skills)))

    def test_adds_nothing_for_a_skill_that_is_a_plain_folder(self):
        (self.skills / "local-skill").mkdir()
        self.assertEqual(added_dirs(str(self.skills)), (str(self.skills),))

    def test_keeps_the_skills_folder_first(self):
        self.assertEqual(added_dirs(str(self.skills))[0], str(self.skills))

    def test_a_missing_skills_folder_adds_only_itself(self):
        missing = str(self.root / "nowhere")
        self.assertEqual(added_dirs(missing), (missing,))


class GuidanceTests(unittest.TestCase):
    def test_names_a_tool_allowed_by_name_alone(self):
        self.assertIn("Skill", guidance(("Skill",), {}))

    def test_names_a_bash_prefix_as_the_command_a_station_types(self):
        self.assertIn("frobnicate --now", guidance(("Bash(frobnicate --now:*)",), {}))

    def test_drops_the_rule_syntax_from_a_bash_prefix(self):
        self.assertNotIn("frobnicate --now:*", guidance(("Bash(frobnicate --now:*)",), {}))

    def test_names_a_command_two_rules_share_once(self):
        text = guidance(("Bash(frobnicate:*)", "Bash(frobnicate:*)"), {})
        self.assertEqual(text.count("frobnicate"), 1)

    def test_names_the_project_as_readable(self):
        self.assertIn("- the project", guidance((), {}, ()))

    def test_names_an_added_readable_folder(self):
        self.assertIn("- /var/data", guidance((), {}, ("/var/data",)))

    def test_lists_only_the_added_folders_it_is_given(self):
        self.assertNotIn("/tmp", guidance((), {}, ()))

    def test_names_a_file_a_read_rule_allows(self):
        self.assertIn("~/.claude/glossary.md", guidance(("Read(~/.claude/glossary.md)",), {}))

    def test_names_an_absolute_write_folder(self):
        self.assertIn("/var/scratch", guidance(("Write(//var/scratch/**)",), {}))

    def test_drops_the_double_slash_from_an_absolute_folder(self):
        self.assertNotIn("//var/scratch", guidance(("Write(//var/scratch/**)",), {}))

    def test_names_the_tool_of_a_project_write_rule(self):
        self.assertIn("Edit", guidance(("Edit(./**)",), {}))

    def test_calls_the_dot_folder_the_project(self):
        self.assertIn("- the project, with Edit", guidance(("Edit(./**)",), {}))

    def test_names_a_deny_rule(self):
        self.assertIn("zap", guidance((), {"Bash(zap:*)": "`other`"}))

    def test_names_a_deny_rule_that_is_a_tool_name_alone(self):
        self.assertIn("Zap", guidance((), {"Zap": "`other`"}))

    def test_names_a_deny_rules_allowed_form(self):
        self.assertIn("unzap", guidance((), {"Bash(zap:*)": "`unzap`"}))

    def test_a_deny_rule_without_an_allowed_form_raises(self):
        with self.assertRaises(ValueError):
            guidance((), {"Bash(zap:*)": ""})

    def test_says_to_run_from_the_project_root(self):
        self.assertIn("project root", guidance((), {}))

    def test_says_never_to_cd(self):
        self.assertRegex(guidance((), {}), r"\bcd\b")

    def test_says_to_read_files_with_the_file_tools(self):
        self.assertIn("Read", guidance((), {}))

    def test_lists_only_the_rules_it_is_given(self):
        self.assertNotIn("git push", guidance((), {}))

    def test_a_removed_rule_leaves_the_guidance(self):
        allowed = tuple(r for r in permissions.ALLOWED_TOOLS if r != "Bash(git blame:*)")
        self.assertNotIn("git blame", guidance(allowed, permissions.DISALLOWED_TOOLS))

    def test_names_every_read_dir(self):
        text = guidance()
        for folder in permissions.READ_DIRS:
            with self.subTest(folder=folder):
                self.assertIn(f"- {folder}", text)

    def test_added_dirs_includes_every_read_dir(self):
        for folder in permissions.READ_DIRS:
            with self.subTest(folder=folder):
                self.assertIn(folder, permissions.ADDED_DIRS)

    def test_names_every_allowed_bash_prefix(self):
        text = guidance()
        for rule in permissions.ALLOWED_TOOLS:
            if rule.startswith("Bash(") and rule.endswith(":*)"):
                with self.subTest(rule=rule):
                    self.assertIn(rule[len("Bash("):-len(":*)")], text)

    def test_names_every_deny_rules_allowed_form(self):
        text = guidance()
        for rule, instead in permissions.DISALLOWED_TOOLS.items():
            with self.subTest(rule=rule):
                self.assertIn(instead, text)

    def test_redirects_rm_to_git_rm(self):
        self.assertIn("`rm`: use `git rm`", guidance())


if __name__ == "__main__":
    unittest.main()
