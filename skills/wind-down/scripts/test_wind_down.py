"""Tests for wind_down.py. Run: python3 -m unittest discover -s <skill>/scripts -p 'test_*.py'"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "wind_down.py"
SKILL_DIR = SCRIPT.parent.parent
T0 = "2026-12-02T14:00:00-06:00"


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"})


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="wind down test "))  # space on purpose
        self.home = self.tmp / "home dir"
        self.home.mkdir()
        self.project = self.tmp / "my project"
        self.project.mkdir()
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "XDG_STATE_HOME", "CODEX_THREAD_ID",
                                 "CODEX_SESSION_ID")}
        self.env["HOME"] = str(self.home)
        self.env["CLAUDE_CODE_SESSION_ID"] = "session-a"
        self.env["TMPDIR"] = str(self.tmp / "tmp")
        (self.tmp / "tmp").mkdir()

    def tearDown(self) -> None:
        for path in self.tmp.rglob("*"):
            try:
                path.chmod(stat.S_IRWXU)
            except OSError:
                pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cmd(self, *args: str, script: Path = SCRIPT, cwd: Path | None = None) -> tuple[int, dict]:
        done = subprocess.run([sys.executable, str(script), *args], cwd=str(cwd or self.project),
                              env=self.env, capture_output=True, text=True)
        try:
            return done.returncode, json.loads(done.stdout)
        except json.JSONDecodeError:
            return done.returncode, {"raw": done.stdout, "stderr": done.stderr}

    def arm(self, *timing: str, clock: str = T0, session: str | None = None) -> tuple[int, dict]:
        extra = ["--session", session] if session else []
        return self.run_cmd("arm", *timing, "--project-root", str(self.project), "--clock", clock, *extra)


class Timing(Base):
    def test_immediate_closes_admission_and_writes_checkpoint(self) -> None:
        code, out = self.arm("--now")
        self.assertEqual((code, out["admission"]), (0, "closed"))
        self.assertEqual(out["phase"], "draining")
        checkpoint = Path(out["checkpoint"]).read_text()
        self.assertIn("Mode: immediate", checkpoint)
        self.assertNotIn("{{", checkpoint)
        self.assertIn("no (skip every Git field)", checkpoint)

    def test_delayed_window_open_then_closed_at_cutoff_instant(self) -> None:
        code, out = self.arm("--in", "2h")
        self.assertEqual(code, 0)
        self.assertEqual(out["cutoff"], "2026-12-02T16:00:00-06:00")
        state = out["state"]
        code, out = self.run_cmd("check", "--state", state, "--clock", "2026-12-02T15:59:00-06:00")
        self.assertEqual((code, out["admission"]), (0, "open"))
        # Late scheduler callback at 16:20: admission still closes at 16:00, not 16:20.
        code, out = self.run_cmd("check", "--state", state, "--clock", "2026-12-02T16:20:00-06:00")
        self.assertEqual((code, out["admission"], out["just_frozen"]), (3, "closed", True))
        self.assertEqual(out["frozen_at"], "2026-12-02T16:00:00-06:00")

    def test_duplicate_callback_does_not_refreeze_or_reopen(self) -> None:
        _, out = self.arm("--in", "2h")
        state = out["state"]
        self.run_cmd("check", "--state", state, "--clock", "2026-12-02T16:00:00-06:00")
        code, out = self.run_cmd("check", "--state", state, "--clock", "2026-12-02T16:00:30-06:00")
        self.assertEqual((code, out["just_frozen"]), (3, False))
        history = json.loads(Path(state).read_text())["history"]
        self.assertEqual(sum(1 for h in history if h["event"] == "frozen"), 1)

    def test_recovery_after_compaction_lists_this_sessions_run(self) -> None:
        _, armed = self.arm("--in", "30m")
        code, out = self.run_cmd("status", "--project-root", str(self.project))
        self.assertEqual(code, 0)
        self.assertEqual([(r["state"], r["session"]) for r in out["runs"]], [(armed["state"], "session-a")])

    def test_cutoff_moves_only_with_a_user_instruction(self) -> None:
        _, out = self.arm("--in", "1h")
        state = out["state"]
        code, _ = self.run_cmd("reschedule", "--state", state, "--in", "3h", "--clock", T0)
        self.assertEqual(code, 2)  # argparse: --user-instruction missing
        code, out = self.run_cmd("reschedule", "--state", state, "--in", "3h", "--user-instruction", " ",
                                 "--clock", T0)
        self.assertEqual(code, 2)
        code, out = self.run_cmd("reschedule", "--state", state, "--in", "3h",
                                 "--user-instruction", "make it 5pm instead", "--clock", T0)
        self.assertEqual((code, out["cutoff"]), (0, "2026-12-02T17:00:00-06:00"))

    def test_stopped_is_terminal(self) -> None:
        _, out = self.arm("--now")
        state = out["state"]
        self.assertEqual(self.run_cmd("advance", "--state", state, "--to", "checkpointed")[0], 0)
        self.assertEqual(self.run_cmd("advance", "--state", state, "--to", "stopped")[0], 0)
        code, out = self.run_cmd("check", "--state", state, "--clock", "2026-12-03T09:00:00-06:00")
        self.assertEqual(code, 3)
        self.assertIn("stopped", out["note"])
        code, _ = self.run_cmd("advance", "--state", state, "--to", "draining")
        self.assertEqual(code, 2)

    def test_second_arm_in_the_same_session_is_refused(self) -> None:
        _, first = self.arm("--in", "2h")
        code, out = self.arm("--now")
        self.assertEqual((code, out["state"]), (6, first["state"]))
        self.assertIn("reschedule or cancel", out["error"])

    def test_cancel_reopens_admission(self) -> None:
        _, out = self.arm("--now")
        code, out = self.run_cmd("cancel", "--state", out["state"], "--user-instruction", "keep going")
        self.assertEqual(code, 0)
        code, out = self.run_cmd("check", "--state", out["state"], "--clock", T0)
        self.assertEqual((code, out["admission"]), (0, "open"))

    def test_early_close_when_work_runs_out(self) -> None:
        _, out = self.arm("--in", "2h")
        code, out = self.run_cmd("advance", "--state", out["state"], "--to", "draining",
                                 "--reason", "nothing authorized left", "--clock", "2026-12-02T15:00:00-06:00")
        self.assertEqual((code, out["phase"], out["frozen_at"]), (0, "draining", "2026-12-02T15:00:00-06:00"))

    def test_past_clock_time_is_an_error_not_a_guess(self) -> None:
        code, out = self.arm("--at", "13:00")
        self.assertEqual(code, 2)
        self.assertIn("already passed", out["error"])
        code, out = self.arm("--at", "6pm")
        self.assertEqual((code, out["cutoff"]), (0, "2026-12-02T18:00:00-06:00"))

    def test_durations(self) -> None:
        for text, expected in (("1h30m", "15:30"), ("90 minutes", "15:30"), ("2 hours", "16:00")):
            with self.subTest(text=text):
                _, out = self.arm("--in", text, session=text)
                self.assertIn(f"T{expected}:00", out["cutoff"])
        code, _ = self.arm("--in", "soon")
        self.assertEqual(code, 2)


class Gate(Base):
    """Regression tests for the 2026-12-02 adversarial review findings."""

    def test_two_sessions_get_separate_gates(self) -> None:
        _, a = self.arm("--now", session="session-a")
        code, b = self.arm("--in", "2h", session="session-b")
        self.assertEqual(code, 0)
        self.assertNotEqual(a["state"], b["state"])
        self.run_cmd("reschedule", "--state", b["state"], "--in", "3h", "--user-instruction", "later", "--clock", T0)
        code, out = self.run_cmd("check", "--state", a["state"], "--clock", T0)
        self.assertEqual((code, out["admission"]), (3, "closed"))

    def test_check_needs_a_state_path_and_fails_closed(self) -> None:
        _, armed = self.arm("--in", "2h")
        code, _ = self.run_cmd("check", "--clock", T0)
        self.assertNotEqual(code, 0)
        Path(armed["state"]).write_text("{ truncated")
        code, out = self.run_cmd("check", "--state", armed["state"], "--clock", T0)
        self.assertEqual((code, out["admission"]), (3, "closed"))
        code, out = self.run_cmd("check", "--state", str(self.tmp / "missing.json"), "--clock", T0)
        self.assertEqual((code, out["admission"]), (3, "closed"))

    def test_check_closes_even_when_the_freeze_cannot_be_saved(self) -> None:
        _, armed = self.arm("--in", "1h")
        run_dir = Path(armed["state"]).parent
        run_dir.chmod(stat.S_IRUSR | stat.S_IXUSR)
        code, out = self.run_cmd("check", "--state", armed["state"], "--clock", "2026-12-02T15:30:00-06:00")
        self.assertEqual((code, out["admission"]), (3, "closed"))
        self.assertIn("could not record", out["warning"])

    def test_no_durable_folder_still_gives_a_working_gate(self) -> None:
        for locked in (self.project / ".handoffs", self.tmp / "state"):
            locked.mkdir()
            locked.chmod(stat.S_IRUSR | stat.S_IXUSR)
        self.env["XDG_STATE_HOME"] = str(self.tmp / "state")
        code, out = self.arm("--now")
        self.assertEqual((code, out["durable"]), (5, False))
        self.assertTrue(out["state"].startswith(str((self.tmp / "tmp").resolve())))
        code, out = self.run_cmd("check", "--state", out["state"], "--clock", T0)
        self.assertEqual(code, 3)

    def test_run_ids_are_unique_within_a_second(self) -> None:
        _, first = self.arm("--now")
        self.run_cmd("cancel", "--state", first["state"], "--user-instruction", "never mind")
        _, second = self.arm("--now")
        self.assertNotEqual(first["state"], second["state"])
        self.assertEqual(json.loads(Path(first["state"]).read_text())["phase"], "cancelled")

    def test_iso_time_with_z_suffix(self) -> None:
        code, out = self.arm("--at", "2026-12-03T00:00Z")
        self.assertEqual((code, parse_utc(out["cutoff"])), (0, "2026-12-03T00:00:00+00:00"))

    def test_daylight_saving_edges_on_the_real_clock(self) -> None:
        probe = (
            "import os, sys, time, datetime as d; time.tzset(); sys.path.insert(0, sys.argv[1]); import wind_down as w\n"
            "now = d.datetime(2026, 10, 31, 23, 0).astimezone()\n"
            "try:\n    w.parse_at('18:00', now)\nexcept w.UsageError as e:\n    print('TOMORROW', e)\n"
            "try:\n    w.localize(d.datetime(2026, 3, 8, 2, 30), now, False)\nexcept w.UsageError as e:\n    print('GAP', e)\n"
        )
        done = subprocess.run([sys.executable, "-c", probe, str(SCRIPT.parent)], capture_output=True, text=True,
                              env={**self.env, "TZ": "America/Chicago"})
        self.assertIn("2026-11-01T18:00-06:00", done.stdout)  # tomorrow is after fall-back: CST
        self.assertIn("GAP", done.stdout)  # 02:30 does not exist on spring-forward day


def parse_utc(text: str) -> str:
    from datetime import datetime, timezone
    return datetime.fromisoformat(text).astimezone(timezone.utc).isoformat()


class Folders(Base):
    def make_repo(self) -> None:
        git(self.project, "init", "-q")
        (self.project / ".gitignore").write_text(".notes/\n.worktrees/\n")
        (self.project / "docs").mkdir()
        (self.project / "docs" / "handoff.md").write_text("tracked\n")
        git(self.project, "add", ".")
        git(self.project, "commit", "-q", "-m", "init")

    def test_non_git_uses_the_project_folder(self) -> None:
        code, out = self.run_cmd("where", "--project-root", str(self.project))
        self.assertEqual(code, 0)
        self.assertEqual(out["kind"], "project-handoffs")
        self.assertEqual(out["folder"], str(self.project.resolve() / ".handoffs"))

    def test_a_run_in_the_project_folder_never_shows_in_git(self) -> None:
        self.make_repo()
        (self.project / ".notes").mkdir()
        (self.project / ".notes" / "next-session-handoff.md").write_text("old\n")
        code, armed = self.arm("--now")
        self.assertEqual((code, armed["folder_kind"]), (0, "project-handoffs"))
        self.assertTrue(armed["state"].startswith(str(self.project.resolve() / ".handoffs")))
        shown = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=self.project,
                               capture_output=True, text=True, check=True).stdout
        self.assertEqual(shown, "")

    def test_tracked_or_unignored_folder_is_rejected(self) -> None:
        self.make_repo()
        code, out = self.run_cmd("where", "--project-root", str(self.project), "--dir", str(self.project / "docs"))
        self.assertEqual(out["kind"], "project-handoffs")
        self.assertIn("not all ignored", out["rejected"][0]["problem"])

    def test_folder_whose_run_files_are_not_all_ignored_is_rejected(self) -> None:
        git(self.project, "init", "-q")
        (self.project / ".gitignore").write_text("/notes/*.md\n")
        (self.project / "notes").mkdir()
        (self.project / "notes" / "next-session-handoff.md").write_text("old\n")
        git(self.project, "add", ".gitignore")
        git(self.project, "commit", "-q", "-m", "init")
        code, out = self.run_cmd("where", "--project-root", str(self.project), "--dir", str(self.project / "notes"))
        self.assertEqual(out["kind"], "project-handoffs")
        self.assertIn("not all ignored", out["rejected"][0]["problem"])

    def test_config_folder_reached_through_a_symlink_is_refused(self) -> None:
        real = self.home / "dotfiles" / "claude"
        real.mkdir(parents=True)
        (self.home / ".claude").symlink_to(real)
        code, out = self.run_cmd("where", "--project-root", str(self.project), "--dir", str(real / "handoffs"))
        self.assertEqual(out["rejected"][0]["kind"], "given")
        self.assertIn("config folder", out["rejected"][0]["problem"])

    def test_where_writes_nothing(self) -> None:
        code, out = self.run_cmd("where", "--project-root", str(self.project))
        self.assertEqual(code, 0)
        self.assertFalse((self.project / ".handoffs").exists())

    def test_config_folders_are_refused(self) -> None:
        for name in (".claude", ".claude-second", ".codex"):
            with self.subTest(name=name):
                target = self.home / name / "handoffs"
                code, out = self.run_cmd("where", "--project-root", str(self.project), "--dir", str(target))
                self.assertEqual(out["rejected"][0]["kind"], "given")
                self.assertIn("config folder", out["rejected"][0]["problem"])

    def test_custom_config_override_is_refused_too(self) -> None:
        custom = self.tmp / "custom config"
        custom.mkdir()
        self.env["CLAUDE_CONFIG_DIR"] = str(custom)
        code, out = self.run_cmd("where", "--project-root", str(self.project), "--dir", str(custom / "x"))
        self.assertIn("config folder", out["rejected"][0]["problem"])

    def test_unwritable_project_folder_falls_back_then_reports_nowhere(self) -> None:
        docs = self.project / ".handoffs"
        docs.mkdir()
        docs.chmod(stat.S_IRUSR | stat.S_IXUSR)
        code, out = self.run_cmd("where", "--project-root", str(self.project))
        self.assertEqual((code, out["kind"]), (0, "local-state-fallback"))
        state_home = self.tmp / "state"
        state_home.mkdir()
        state_home.chmod(stat.S_IRUSR | stat.S_IXUSR)
        self.env["XDG_STATE_HOME"] = str(state_home)
        code, out = self.arm("--now")
        self.assertEqual((code, out["durable"]), (5, False))
        self.assertEqual(len(out["rejected"]), 2)

    def test_linked_worktree_resolves_to_main_checkout(self) -> None:
        self.make_repo()
        worktree = self.project / ".worktrees" / "lane-a"
        git(self.project, "worktree", "add", "-q", "-b", "lane-a", str(worktree))
        code, out = self.run_cmd("where", "--project-root", str(worktree))
        self.assertEqual(out["project_root"], str(self.project.resolve()))
        # The tracked docs/handoff.md inside the worktree's own checkout must not be picked.
        self.assertNotIn("lane-a", out["folder"])

    def test_symlinked_skill_entrypoint_finds_its_template(self) -> None:
        link_root = self.home / ".agents" / "skills"
        link_root.mkdir(parents=True)
        (link_root / "wind-down").symlink_to(SKILL_DIR)
        via_link = link_root / "wind-down" / "scripts" / "wind_down.py"
        outside = self.tmp / "elsewhere"
        outside.mkdir()
        code, out = self.run_cmd("arm", "--now", "--project-root", str(self.project), "--clock", T0,
                                 script=via_link, cwd=outside)
        self.assertEqual(code, 0)
        self.assertNotIn("template missing", Path(out["checkpoint"]).read_text())


if __name__ == "__main__":
    unittest.main()
