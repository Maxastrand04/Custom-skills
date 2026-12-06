"""The orchestrator's `--add-dir` folders reach skills installed as symlinks."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "kanban/tdd-ticket"))

from lib.permissions import added_dirs  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
