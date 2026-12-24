"""Run: python3 -m unittest test_skill_usage"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().with_name("skill_usage.py")


class InstalledSkillsTests(unittest.TestCase):
    def count(self, *skill_dirs: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as home:
            for rel in skill_dirs:
                folder = Path(home) / rel
                folder.mkdir(parents=True)
                (folder / "SKILL.md").write_text("---\nname: demo\n---\n")
            return subprocess.run([sys.executable, "-I", str(SCRIPT)], env={**os.environ, "HOME": home},
                                  capture_output=True, text=True)

    def test_finds_skills_installed_for_either_host(self) -> None:
        for folder in (".claude/skills", ".agents/skills"):
            with self.subTest(folder=folder):
                done = self.count(f"{folder}/demo")
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("\ndemo ", done.stdout)

    def test_skill_in_both_folders_is_listed_once(self) -> None:
        self.assertEqual(self.count(".claude/skills/demo", ".agents/skills/demo").stdout.count("\ndemo "), 1)

    def test_no_skills_gives_a_clear_error(self) -> None:
        done = self.count()
        self.assertEqual(done.returncode, 2)
        self.assertIn("found no skills", done.stderr)
        self.assertNotIn("Traceback", done.stderr)


if __name__ == "__main__":
    unittest.main()
