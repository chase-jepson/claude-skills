"""Model-free tests of the harness. Run: python3 -m unittest test_harness"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HARNESS = Path(__file__).resolve().parent
SKILL = HARNESS.parents[1]
sys.path.insert(0, str(HARNESS))
import drivers  # noqa: E402


class HarnessTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()

    def setup_evals(self, iteration: Path) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-I", str(HARNESS / "evals.py"), "setup", str(iteration), "--skill", str(SKILL),
                               "--hosts", "claude", "--cases", "deferred-tax-choice"],
                              env={**os.environ, "HOME": str(self.tmp)}, capture_output=True, text=True)

    def test_setup_keeps_folders_it_did_not_make(self) -> None:
        for rel in ("skill-under-test/check-in", "claude-deferred-tax-choice-question-tool/with_skill"):
            with self.subTest(folder=rel):
                iteration = self.tmp / rel.split("/")[0]
                mine = iteration / rel / "mine.txt"
                mine.parent.mkdir(parents=True)
                mine.write_text("only copy")
                done = self.setup_evals(iteration)
                self.assertTrue(mine.exists(), "a folder the harness did not make was deleted")
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("did not make", done.stderr)

    def test_setup_can_run_twice(self) -> None:
        for _ in range(2):
            done = self.setup_evals(self.tmp / "iteration-1")
            self.assertEqual(done.returncode, 0, done.stderr)

    def test_claude_is_found_on_path(self) -> None:
        tool = self.tmp / "claude"
        tool.write_text("#!/bin/sh\n")
        tool.chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": str(self.tmp)}):
            self.assertEqual(drivers.claude_bin(), str(tool))
        with mock.patch.dict(os.environ, {"PATH": ""}), self.assertRaisesRegex(SystemExit, "PATH"):
            drivers.claude_bin()


if __name__ == "__main__":
    unittest.main()
