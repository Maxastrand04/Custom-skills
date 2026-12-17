"""The station session's `--add-dir` folders and the guidance built from its allow and deny lists."""

import os
import sys
import tempfile
import unittest
from fnmatch import fnmatchcase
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

    def test_names_the_tree_listing_command(self):
        """A station session's guidance names `git ls-tree` among the commands it may run."""
        self.assertIn("- `git ls-tree`", guidance())

    def test_says_never_to_use_gits_directory_flag(self):
        """A station session's guidance tells it never to use `git -C`."""
        self.assertIn("Never point git at a folder with `-C`", guidance())

    def test_says_never_to_run_an_inline_script(self):
        """A station session's guidance tells it never to run an inline script through the shell."""
        self.assertIn("Never pass an inline script to an interpreter through the shell", guidance())

    def test_says_to_edit_files_with_the_edit_tool(self):
        """A station session's guidance tells it to edit files with the edit tool."""
        self.assertIn("edit files with the Edit tool", guidance())

    def test_names_the_tool_denied_halt(self):
        """The session guidance tells a station to halt with Point `tool denied` when no allowed tool can finish."""
        self.assertIn("tool denied", guidance())

    def test_says_to_try_another_tool_when_a_call_is_denied(self):
        """The session guidance tells a station to reach the same end with another tool when a call is denied."""
        self.assertIn("When a call is denied, reach the same end with another tool", guidance())

    def section(self, heading):
        return guidance().split(f"{heading}\n", 1)[1].split("\n\n", 1)[0]

    def test_names_glob_among_tools_it_may_use(self):
        """A station session's guidance names Glob under the tools it may use."""
        self.assertIn("Glob", self.section("Tools you may use:"))

    def test_names_grep_among_tools_it_may_use(self):
        """A station session's guidance names Grep under the tools it may use."""
        self.assertIn("Grep", self.section("Tools you may use:"))

    def test_leaves_glob_out_of_the_writable_folders(self):
        """A station session's guidance doesn't name Glob under writable folders."""
        self.assertNotIn("Glob", self.section("Folders you may change:"))

    def test_leaves_grep_out_of_the_writable_folders(self):
        """A station session's guidance doesn't name Grep under writable folders."""
        self.assertNotIn("Grep", self.section("Folders you may change:"))

    def test_names_glob_as_the_way_to_find_files(self):
        """A station session's guidance names Glob for finding files."""
        self.assertIn("find files with Glob", guidance())

    def test_names_grep_as_the_way_to_search_text(self):
        """A station session's guidance names Grep for searching text."""
        self.assertIn("search text with Grep", guidance())

    def test_says_to_run_skill_scripts_through_the_skills_folder(self):
        """A station session's guidance tells it to run a skill's script through `~/.claude/skills`."""
        self.assertIn("python3 ~/.claude/skills/<skill>/<script>", guidance((), {}, ()))

    def test_says_never_to_run_a_script_through_a_linked_folder(self):
        """A station session's guidance tells it never to run a script through the folder a skill links to."""
        self.assertIn("never through the folder a skill links to", guidance((), {}, ()))

    def test_names_the_installed_commit_tool_in_place_of_plain_commit_and_push(self):
        """The guidance's `git commit` and `git push` lines name the commit tool through `~/.claude/skills`."""
        for command in ("git commit", "git push"):
            with self.subTest(command=command):
                self.assertIn("python3 ~/.claude/skills/helper-skill/commit.py", self.line_for(command))

    def line_for(self, command):
        lines = [line for line in guidance().splitlines() if line.startswith(f"- `{command}`: use")]
        self.assertEqual(len(lines), 1, f"no deny line for {command}")
        return lines[0]

    def test_plain_git_commit_is_denied_naming_the_tool(self):
        """The guidance lists `git commit` as denied, with the commit tool to use instead."""
        self.assertIn("commit.py", self.line_for("git commit"))

    def test_plain_git_push_is_denied_naming_the_tool(self):
        """The guidance lists `git push` as denied, with the commit tool to use instead."""
        self.assertIn("commit.py", self.line_for("git push"))

    def test_the_commit_tool_is_an_allowed_command(self):
        """The guidance names the commit tool among the Bash commands a station may run."""
        allowed = guidance().split("Bash commands you may run")[1].split("\n\n")[0]
        self.assertIn("commit.py", allowed)

    def test_says_secret_locations_are_off_limits(self):
        """A station session's guidance says secret locations are off limits."""
        self.assertIn("off limits", guidance())

    def test_names_every_secret_location(self):
        """A station session's guidance names each secret location."""
        text = guidance()
        for location in ("~/.ssh", "~/.aws", "~/.gnupg", "~/.config/gh", ".env"):
            with self.subTest(location=location):
                self.assertIn(location, text)


class SearchAndSecretRuleTests(unittest.TestCase):
    def test_glob_is_allowed_in_the_project(self):
        """The stations' allow list includes Glob limited to the project folder."""
        self.assertIn("Glob(./**)", permissions.ALLOWED_TOOLS)

    def test_glob_is_not_allowed_everywhere(self):
        """The stations' allow list never includes Glob without a folder."""
        self.assertNotIn("Glob", permissions.ALLOWED_TOOLS)

    def test_grep_is_allowed_in_the_project(self):
        """The stations' allow list includes Grep limited to the project folder."""
        self.assertIn("Grep(./**)", permissions.ALLOWED_TOOLS)

    def test_grep_is_not_allowed_everywhere(self):
        """The stations' allow list never includes Grep without a folder."""
        self.assertNotIn("Grep", permissions.ALLOWED_TOOLS)

    def test_secret_folders_are_denied_for_every_search_and_read_tool(self):
        """The stations' deny list blocks Read, Glob, and Grep on `~/.ssh`, `~/.aws`, `~/.gnupg`, and `~/.config/gh`."""
        for tool in ("Read", "Glob", "Grep"):
            for folder in ("~/.ssh/**", "~/.aws/**", "~/.gnupg/**", "~/.config/gh/**"):
                with self.subTest(tool=tool, folder=folder):
                    self.assertIn(f"{tool}({folder})", permissions.DISALLOWED_TOOLS)

    def test_env_files_in_the_project_are_denied_for_every_search_and_read_tool(self):
        """The stations' deny list blocks Read, Glob, and Grep on `.env` files anywhere in the project."""
        for tool in ("Read", "Glob", "Grep"):
            for pattern in ("./.env", "./.env.*", "./**/.env", "./**/.env.*"):
                with self.subTest(tool=tool, pattern=pattern):
                    self.assertIn(f"{tool}({pattern})", permissions.DISALLOWED_TOOLS)


def allowed_without_asking(command):
    """Whether any Bash allow rule covers `command`."""
    bodies = (body.removesuffix(":*") for name, body in map(permissions.parse_rule, permissions.ALLOWED_TOOLS)
              if name == "Bash")
    return any(fnmatchcase(command, body) or fnmatchcase(command, f"{body} *") for body in bodies)


class AllowedCommandTests(unittest.TestCase):
    def test_a_station_may_list_the_files_in_a_tree(self):
        """The allow list covers `git ls-tree` run from the project root."""
        self.assertTrue(allowed_without_asking("git ls-tree -r --name-only HEAD"))

    def test_gits_directory_flag_stays_denied(self):
        """No allow rule covers a git command with `-C`, so it still halts."""
        for command in ("git -C sub status", "git -C sub ls-tree HEAD"):
            with self.subTest(command=command):
                self.assertFalse(allowed_without_asking(command))

    def test_a_station_may_read_one_comment_by_its_id(self):
        """The allow list covers reading a single issue comment, such as the decisions comment."""
        self.assertTrue(allowed_without_asking("gh api -X GET repos/o/r/issues/comments/42 --jq .body"))

    def test_a_station_may_run_the_commit_tool_through_the_skills_folder(self):
        """The allow list covers the commit tool named by `~` and by the expanded home folder."""
        installed = "~/.claude/skills/helper-skill/commit.py"
        for path in (installed, os.path.expanduser(installed)):
            with self.subTest(path=path):
                self.assertTrue(allowed_without_asking(f"python3 {path} refactor-ticket refactor tidy"))

    def test_no_rule_allows_a_script_at_its_real_repo_path(self):
        """No allow rule covers a skill's script named by its folder in the repo."""
        for script in ("helper-skill/commit.py", "helper-skill/ci.py", "pr-ticket/ci.py"):
            with self.subTest(script=script):
                self.assertFalse(allowed_without_asking(f"python3 {ROOT / 'kanban' / script} HEAD"))

    def test_an_inline_script_stays_denied(self):
        """No allow rule covers an interpreter running an inline or piped script, so it still halts."""
        for command in ("python3 -c 'print(1)'", "python3 - <<'EOF'", "python3", "node -e '1'",
                        "bash -c ls", "sh -c ls"):
            with self.subTest(command=command):
                self.assertFalse(allowed_without_asking(command))


if __name__ == "__main__":
    unittest.main()
