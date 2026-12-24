"""The harness may delete only a folder that it made, at that exact place.

Run: python3 -m unittest test_owned_folder
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HARNESS = Path(__file__).resolve().parent
sys.path.insert(0, str(HARNESS))
from owned_folder import MARKER, fresh_folder  # noqa: E402


class OwnedFolderTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        self.addCleanup(os.chdir, os.getcwd())

    def add_personal_files(self, folder: Path) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "thesis.txt").write_text("years of work")
        (folder / "photo.txt").write_text("only copy")
        return folder

    def assert_kept(self, folder: Path) -> None:
        with self.assertRaisesRegex(SystemExit, "Nothing was changed"):
            fresh_folder(folder)
        self.assertEqual((folder / "thesis.txt").read_text(), "years of work")
        self.assertEqual((folder / "photo.txt").read_text(), "only copy")

    def test_rebuilds_a_folder_that_it_made(self) -> None:
        folder = fresh_folder(self.tmp / "deep" / "fixture")
        (folder / "old.txt").write_text("from the last run")
        fresh_folder(folder)
        self.assertEqual([p.name for p in folder.iterdir()], [MARKER])

    def test_copied_marker_does_not_count(self) -> None:
        made = fresh_folder(self.tmp / "fixture")
        mine = self.add_personal_files(self.tmp / "mine")
        shutil.copy2(made / MARKER, mine / MARKER)
        self.assert_kept(mine)

    def test_fixture_copied_into_a_folder_does_not_count(self) -> None:
        made = fresh_folder(self.tmp / "fixture")
        (made / "home").mkdir()
        mine = self.add_personal_files(self.tmp / "mine")
        shutil.copytree(made, mine, dirs_exist_ok=True)
        self.assert_kept(mine)

    def test_moved_fixture_does_not_count(self) -> None:
        moved = fresh_folder(self.tmp / "fixture").rename(self.tmp / "mine")
        self.assert_kept(self.add_personal_files(moved))

    def test_file_with_the_marker_name_does_not_count(self) -> None:
        for number, (name, content) in enumerate(((MARKER, b""), (MARKER.upper(), b""), (MARKER, b"\xff\xfe"))):
            with self.subTest(name=name, content=content):
                mine = self.add_personal_files(self.tmp / f"mine-{number}")
                (mine / name).write_bytes(content)
                self.assert_kept(mine)

    def test_empty_folder_handed_over_and_filled_later_is_kept(self) -> None:
        mine = self.tmp / "mine"
        mine.mkdir()
        self.assertEqual(fresh_folder(mine), mine)
        self.assert_kept(self.add_personal_files(mine))

    def test_files_that_appear_during_the_check_are_kept(self) -> None:
        mine = self.tmp / "mine"
        mine.mkdir()
        real_iterdir = Path.iterdir

        def files_arrive_after_the_look(path):
            found = list(real_iterdir(path))
            if path == mine and not found:
                self.add_personal_files(mine)
            return iter(found)

        with mock.patch.object(Path, "iterdir", files_arrive_after_the_look):
            fresh_folder(mine)
        self.assert_kept(mine)

    def test_home_and_folders_above_it_are_never_deleted(self) -> None:
        home = fresh_folder(self.tmp / "users") / "me"
        fresh_folder(home)
        with mock.patch.dict(os.environ, {"HOME": str(home)}):
            for folder in (home, home.parent):
                with self.subTest(folder=folder.name):
                    self.assert_kept(self.add_personal_files(folder))

    def test_current_folder_and_folders_above_it_are_never_deleted(self) -> None:
        above = fresh_folder(self.tmp / "above")
        here = fresh_folder(above / "here")
        os.chdir(here)
        for folder in (here, above):
            with self.subTest(folder=folder.name):
                self.assert_kept(self.add_personal_files(folder))


if __name__ == "__main__":
    unittest.main()
