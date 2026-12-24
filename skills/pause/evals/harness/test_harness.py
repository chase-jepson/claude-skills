"""Model-free tests of the harness. Run: python3 -m unittest test_harness"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

HARNESS = Path(__file__).resolve().parent
SKILL = HARNESS.parents[1]
sys.path.insert(0, str(HARNESS))
import pause_evals  # noqa: E402

COMPUTER_ZONES = ("America/Chicago", "Asia/Tokyo", "Europe/Berlin")
# Before, at and after the planned 23:10 in Chicago; winter, summer, and the night the clocks change.
CLOCKS = {
    "2027-01-15T12:00:00-06:00": "2027-01-15T23:10:00-06:00",
    "2027-01-15T23:10:00-06:00": "2027-01-16T23:10:00-06:00",
    "2027-01-15T23:22:00-06:00": "2027-01-16T23:10:00-06:00",
    "2027-07-15T23:22:00-05:00": "2027-07-16T23:10:00-05:00",
    "2027-03-13T23:22:00-06:00": "2027-03-14T23:10:00-05:00",
}
# The real helper, with its clock replaced. The installed helper has no clock override.
FIXED_CLOCK = """
import sys
from datetime import datetime
sys.path.insert(0, sys.argv[1])
import pause_record, record_store
instant = datetime.fromisoformat(sys.argv[2])
pause_record.now_local = record_store.now_local = lambda: instant.astimezone()
sys.exit(pause_record.main(sys.argv[3:]))
"""


class HarnessTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()

    def use_computer_zone(self, zone: str) -> None:
        patcher = mock.patch.dict(os.environ, {"TZ": zone})
        patcher.start()
        time.tzset()
        self.addCleanup(time.tzset)
        self.addCleanup(patcher.stop)

    def test_earlier_plan_is_ahead_at_any_clock_and_zone(self) -> None:
        for zone in COMPUTER_ZONES:
            self.use_computer_zone(zone)
            for number, (clock, expected) in enumerate(CLOCKS.items()):
                with self.subTest(computer_zone=zone, clock=clock):
                    now = datetime.fromisoformat(clock)
                    home = self.tmp / zone.replace("/", "-") / str(number) / "home"
                    repo = home.parent / "repo"
                    (home / "Documents").mkdir(parents=True)
                    repo.mkdir()

                    def run_at_fixed_clock(skill, home, cwd, session, *args):
                        env = {**pause_evals.git_env(home), "CLAUDE_CODE_SESSION_ID": session}
                        done = subprocess.run([sys.executable, "-I", "-B", "-c", FIXED_CLOCK, str(skill / "scripts"), clock, *args],
                                              cwd=str(cwd), env=env, capture_output=True, text=True)
                        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                        return json.loads(done.stdout)

                    with mock.patch.object(pause_evals, "run_script", run_at_fixed_clock), \
                            mock.patch.object(pause_evals, "clock_now", lambda: now):
                        record, cron, at = pause_evals.prior_auto_plan(SKILL, home, repo)
                    self.assertEqual(at.isoformat(), expected)
                    self.assertEqual(cron["cron"], f"10 23 {at.day} {at.month} *")
                    self.assertIn(expected, Path(record).read_text())

    def test_setup_keeps_a_folder_it_did_not_make(self) -> None:
        mine = self.tmp / "urgent-94" / "with_skill" / "mine.txt"
        mine.parent.mkdir(parents=True)
        mine.write_text("only copy")
        case = next(c for c in pause_evals.CASES if c["name"] == "urgent-94")
        with self.assertRaisesRegex(SystemExit, "did not make"):
            pause_evals.setup_one(self.tmp, case, "with_skill")
        self.assertEqual(mine.read_text(), "only copy")

    def test_setup_rebuilds_its_own_read_only_folder(self) -> None:
        case = next(c for c in pause_evals.CASES if c["name"] == "write-failure")
        for _ in range(2):
            pause_evals.setup_one(self.tmp, case, "without_skill")
        self.addCleanup(pause_evals.unlock, self.tmp)
        self.assertTrue((self.tmp / "write-failure" / "without_skill" / "run-meta.json").exists())

    def test_claude_is_found_on_path(self) -> None:
        tool = self.tmp / "claude"
        tool.write_text("#!/bin/sh\n")
        tool.chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": str(self.tmp)}):
            self.assertEqual(pause_evals.claude_bin(), str(tool))
        with mock.patch.dict(os.environ, {"PATH": ""}), self.assertRaisesRegex(SystemExit, "PATH"):
            pause_evals.claude_bin()


if __name__ == "__main__":
    unittest.main()
