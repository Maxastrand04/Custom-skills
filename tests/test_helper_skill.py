import importlib.util
import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("sync_helper_skill", ROOT / "scripts/sync-helper-skill.py")
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)

BASE = ("grill-docs", "new-ticket", "pr-ticket", "map-epic", "amend-pcr")


class SyncTests(unittest.TestCase):
    """The sync script run against a throwaway original and helper directory."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        original = Path(tmp.name) / "original.md"
        original.write_text("new\n")
        helper = Path(tmp.name) / "helper"
        helper.mkdir()
        self.copy = helper / "a.md"
        for name, value in (("HELPER", helper), ("ORIGINALS", {"a.md": original})):
            patcher = mock.patch.object(sync, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def main(self, *args):
        with mock.patch("sys.argv", ["sync-helper-skill.py", *args]), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            sync.main()

    def test_a_missing_copy_is_stale(self):
        self.assertEqual(sync.stale_copies(), ["a.md"])

    def test_a_differing_copy_is_stale(self):
        self.copy.write_text("old\n")
        self.assertEqual(sync.stale_copies(), ["a.md"])

    def test_sync_refreshes_a_stale_copy(self):
        self.copy.write_text("old\n")
        self.main()
        self.assertEqual(self.copy.read_text(), "new\n")

    def test_check_exits_one_on_a_stale_copy(self):
        with self.assertRaises(SystemExit) as raised:
            self.main("--check")
        self.assertEqual(raised.exception.code, 1)

    def test_check_writes_nothing(self):
        with self.assertRaises(SystemExit):
            self.main("--check")
        self.assertFalse(self.copy.exists())


class HelperSkillTests(unittest.TestCase):
    def test_every_copy_matches_its_original(self):
        self.assertEqual(sync.stale_copies(), [])

    def test_no_kanban_skill_reads_a_base_file_by_path(self):
        for skill in sorted((ROOT / "kanban").iterdir()):
            if skill.name in BASE or skill.name == "helper-skill" or not skill.is_dir():
                continue
            for path in skill.rglob("*.md"):
                text = path.read_text()
                for base in BASE:
                    self.assertFalse(f"../{base}/" in text, f"{path.relative_to(ROOT)} reads {base} by path")

    def test_no_base_skill_names_a_kanban_or_behaviour_skill(self):
        names = [p.name for p in (ROOT / "kanban").iterdir()
                 if p.is_dir() and p.name not in BASE and p.name != "helper-skill"]
        names += ["gloss-me", "unslop", "kanban"]
        for base in BASE:
            for path in (ROOT / "kanban" / base).rglob("*.md"):
                text = path.read_text()
                for name in names:
                    self.assertFalse(name in text, f"{path.relative_to(ROOT)} names {name}")
