"""The harness must never delete a folder that it did not make. No model runs.

Run: python3 -m unittest test_folder_safety
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HARNESS = Path(__file__).resolve().parent


def run(script: str, *args: object) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(HARNESS / script), *map(str, args)], capture_output=True, text=True)


class FolderSafetyTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()

    def personal_folder(self, path: Path) -> dict[str, str]:
        path.mkdir(parents=True)
        files = {"thesis.txt": "years of work", "photo.txt": "only copy"}
        for name, text in files.items():
            (path / name).write_text(text)
        return files

    def assert_untouched(self, path: Path, files: dict[str, str]) -> None:
        self.assertTrue(path.is_dir(), f"{path} was deleted")
        self.assertEqual({p.name: p.read_text() for p in path.iterdir()}, files)

    def test_build_keeps_a_folder_it_did_not_make(self) -> None:
        dest = self.tmp / "mine"
        files = self.personal_folder(dest)
        done = run("build_fixture.py", "delayed-cutoff", dest)
        self.assert_untouched(dest, files)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("did not make", done.stderr)

    def test_manifest_alone_does_not_prove_ownership(self) -> None:
        dest = self.tmp / "mine"
        files = {**self.personal_folder(dest), "manifest.json": "[]"}
        (dest / "manifest.json").write_text("[]")
        self.assertNotEqual(run("build_fixture.py", "delayed-cutoff", dest).returncode, 0)
        self.assert_untouched(dest, files)

    def test_build_rebuilds_its_own_folder(self) -> None:
        dest = self.tmp / "new"
        for case in ("no-git-no-cap", "delayed-cutoff"):  # the first one leaves read-only folders
            with self.subTest(case=case):
                done = run("build_fixture.py", case, dest)
                self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse((dest / "home" / "work").exists(), "the earlier fixture was not cleared")

    def test_build_uses_an_empty_folder_once(self) -> None:
        dest = self.tmp / "empty"
        dest.mkdir()
        self.assertEqual(run("build_fixture.py", "delayed-cutoff", dest).returncode, 0)
        (dest / "mine.txt").write_text("only copy")
        self.assertNotEqual(run("build_fixture.py", "delayed-cutoff", dest).returncode, 0)
        self.assertEqual((dest / "mine.txt").read_text(), "only copy")

    def test_unknown_case_leaves_an_earlier_fixture_alone(self) -> None:
        dest = self.tmp / "fixture"
        self.assertEqual(run("build_fixture.py", "delayed-cutoff", dest).returncode, 0)
        self.assertNotEqual(run("build_fixture.py", "no-such-case", dest).returncode, 0)
        self.assertTrue((dest / "task.md").exists())

    def test_rebuild_does_not_change_permissions_behind_a_link(self) -> None:
        dest = self.tmp / "fixture"
        self.assertEqual(run("build_fixture.py", "delayed-cutoff", dest).returncode, 0)
        outside = self.tmp / "outside"
        outside.mkdir(mode=0o500)
        self.addCleanup(outside.chmod, 0o700)
        (dest / "link").symlink_to(outside)
        self.assertEqual(run("build_fixture.py", "delayed-cutoff", dest).returncode, 0)
        self.assertEqual(outside.stat().st_mode & 0o777, 0o500)

    def test_packets_keep_a_folder_they_did_not_make(self) -> None:
        run_dir = self.tmp / "iteration-1" / "delayed-cutoff" / "with_skill"
        (run_dir / "outputs").mkdir(parents=True)
        self.assertEqual(run("build_fixture.py", "delayed-cutoff", run_dir / "fixture").returncode, 0)
        dest = self.tmp / "packets" / "delayed-cutoff"
        files = self.personal_folder(dest)
        done = run("packets.py", self.tmp / "iteration-1", "delayed-cutoff", self.tmp / "packets", self.tmp / "map")
        self.assert_untouched(dest, files)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("did not make", done.stderr)


if __name__ == "__main__":
    unittest.main()
