"""Tests for find-session.py. Run: python3 -m unittest test_find_session -v"""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "find-session.py"

_spec = importlib.util.spec_from_file_location("find_session", SCRIPT)
fs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fs)

FIRST = "/home/user/.claude"
SECOND = "/home/user/.claude-second"
SELF_ID = "self-0000"
PROJECT = "/home/user/projects/photo-sync"
START = "Fri Nov 20 19:30:30 2026"
OTHER_START = "Sat Nov 21 08:00:00 2026"
LIVE_PID = 1  # init / launchd: always alive
DAY = 24 * 60 * 60
DAYS, MONTHS = "Mon|Tue|Wed|Thu|Fri|Sat|Sun", "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
ENGLISH_LSTART = re.compile(rf"^({DAYS}) ({MONTHS}) +\d{{1,2}} \d{{2}}:\d{{2}}:\d{{2}} \d{{4}}$")
HAS_GIT = shutil.which("git") is not None


def session(name, pid, config_dir=FIRST, **overrides):
    base = {"pid": pid, "sessionId": f"sid-{pid}", "cwd": PROJECT, "startedAt": 1795203030890, "procStart": START}
    shape = {"kind": "interactive", "pidDomain": "darwin", "messagingSocketPath": f"/tmp/cc-socks/{pid}.sock"}
    naming = {"name": name, "nameSource": "user", "status": "idle", "_configDir": config_dir}
    return {**base, **shape, **naming, **overrides}


def without(record, *keys):
    return {key: value for key, value in record.items() if key not in keys}


def started(text):
    return lambda _pid: fs.ProcessState(True, text)


all_live = started(START)
alive_no_start = lambda _pid: fs.ProcessState(True, None)  # noqa: E731
dead = lambda _pid: fs.ProcessState(False, None)  # noqa: E731


def run_find(query, sessions, process_of=all_live, self_config_dir=FIRST, project_dir=PROJECT):
    return fs.find(query, sessions, SELF_ID, self_config_dir, project_dir, process_of)


def raw_ps(pid, lc_all):
    env = {"PATH": "/usr/bin:/bin", "LC_ALL": lc_all, "LANG": lc_all, "TZ": "UTC"}
    out = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, env=env).stdout
    return " ".join(out.split())


def oracle_lstart(pid):
    """Independent of the module under test: ps in English and UTC."""
    return raw_ps(pid, "C")


def run_cli(*args, env=None, cwd=None):
    full_env = {"PATH": "/usr/bin:/bin", "CLAUDE_CODE_SESSION_ID": SELF_ID, **(env or {})}
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, env=full_env, cwd=cwd)


def write_record(config_dir, record):
    sessions_dir = Path(config_dir) / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    (sessions_dir / f"{record['pid']}.json").write_text(json.dumps(without(record, "_configDir")))


def git(cwd, *args):
    identity = ["-c", "user.email=test@example.com", "-c", "user.name=test"]
    subprocess.run(["git", *identity, "-C", str(cwd), *args], check=True, capture_output=True)


def touch(path, age_days=0.0, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    stamp = time.time() - age_days * DAY
    os.utime(path, (stamp, stamp))
    return path


class NormalizeTests(unittest.TestCase):
    def test_normalize_ignores_case_dash_underscore_space(self):
        self.assertEqual([fs.normalize(n) for n in ("ORC-2", "orc 2", "orc_2")], ["orc2"] * 3)


class FindTests(unittest.TestCase):
    def test_matches_renamed_variant(self):
        result = run_find("orc2", [session("orc-2", 101)])
        self.assertEqual(result["result"], "found")
        self.assertEqual(result["target"]["name"], "orc-2")

    def test_no_substring_match(self):
        self.assertEqual(run_find("api", [session("api2", 101)])["result"], "not_found")

    def test_excludes_self(self):
        self.assertEqual(run_find("orc", [session("orc", 101, sessionId=SELF_ID)])["result"], "not_found")

    def test_excludes_non_interactive(self):
        self.assertEqual(run_find("orc", [session("orc", 101, kind="bg")])["result"], "not_found")

    def test_excludes_dead_pid(self):
        self.assertEqual(run_find("orc", [session("orc", 101)], process_of=dead)["result"], "not_found")

    def test_excludes_reused_pid(self):
        result = run_find("orc", [session("orc", 101)], process_of=started(OTHER_START))
        self.assertEqual(result["result"], "not_found")

    def test_procstart_whitespace_collapsed(self):
        sessions = [session("orc", 101, procStart="Tue Nov  3 01:02:03 2026")]
        result = run_find("orc", sessions, process_of=started("Tue Nov 3 01:02:03 2026   "))
        self.assertEqual(result["result"], "found")

    def test_missing_procstart_warns(self):
        result = run_find("orc", [without(session("orc", 101), "procStart")])
        self.assertEqual(result["result"], "found")
        self.assertTrue(any("procStart" in w for w in result["warnings"]))

    def test_lists_newest_first_but_warns_to_verify_ambiguous_target(self):
        sessions = [
            session("orc", 101, status="busy", startedAt=3000),
            session("orc", 102, status="idle", startedAt=1000),
            session("orc", 103, status="idle", startedAt=2000, _configDir=SECOND),
        ]
        result = run_find("orc", sessions)
        self.assertEqual(result["target"]["pid"], 101)
        self.assertEqual(sorted(o["pid"] for o in result["others"]), [102, 103])
        self.assertIsNone(result["send"])
        self.assertTrue(any("newest" in w and "verify" in w and "session ID" in w for w in result["warnings"]))
        self.assertTrue(any("busy" in w for w in result["warnings"]))

    def test_idle_target_has_no_busy_warning(self):
        result = run_find("orc", [session("orc", 101, status="idle")])
        self.assertFalse(any("busy" in w for w in result["warnings"]))


class FindByIdTests(unittest.TestCase):
    def test_unverifiable_or_ineligible_peer_has_no_send_address(self):
        for record in (session("orc", 101, SECOND, messagingSocketPath=None),
                       session("orc", 101, kind="bg"), session("orc", 101, sessionId=SELF_ID),
                       session("orc", 101, sessionId=""), session("", 101)):
            with self.subTest(record=record):
                result = fs.find_by_id(record["sessionId"], [record], FIRST, all_live, SELF_ID)
                self.assertIsNone(result["send"])

    def test_returns_that_session_not_the_newest_namesake(self):
        sessions = [session("orc", 102, startedAt=9000), session("orc", 101, startedAt=1000, _configDir=SECOND)]
        result = fs.find_by_id("sid-101", sessions, FIRST, all_live)
        self.assertEqual(result["result"], "found")
        self.assertEqual(result["target"]["pid"], 101)
        self.assertEqual(result["send"], {"mode": "uds", "to": "uds:/tmp/cc-socks/101.sock"})

    def test_dead_session_is_not_found(self):
        self.assertEqual(fs.find_by_id("sid-101", [session("orc", 101)], FIRST, dead)["result"], "not_found")

    def test_reused_pid_is_not_found(self):
        result = fs.find_by_id("sid-101", [session("orc", 101)], FIRST, started(OTHER_START))
        self.assertEqual(result["result"], "not_found")

    def test_send_mode_name_same_account(self):
        result = run_find("orc", [session("orc", 101, _configDir=FIRST)])
        self.assertEqual(result["send"], {"mode": "name", "to": "orc"})

    def test_send_mode_uds_other_account(self):
        result = run_find("orc", [session("orc", 101, _configDir=SECOND)])
        self.assertEqual(result["send"], {"mode": "uds", "to": "uds:/tmp/cc-socks/101.sock"})
        self.assertEqual(result["target"]["account"], ".claude-second")

    def test_cwd_outside_project_warns(self):
        result = run_find("orc", [session("orc", 101, cwd="/home/user")])
        self.assertTrue(any("cwd" in w for w in result["warnings"]))

    def test_cwd_inside_project_no_warning(self):
        result = run_find("orc", [session("orc", 101, cwd=PROJECT + "/.worktrees/lane-a")])
        self.assertFalse(any("cwd" in w for w in result["warnings"]))



class ConfigDirsTests(unittest.TestCase):
    def test_finds_every_claude_folder_with_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for name in (".claude", ".claude-second", ".claude-other"):
                (home / name / "sessions").mkdir(parents=True)
            (home / ".claude-nosessions").mkdir()
            (home / ".claude.json").write_text("{}")
            found = [p.name for p in fs.default_config_dirs(home)]
            self.assertEqual(found, [".claude", ".claude-other", ".claude-second"])

    def test_claude_config_dir_always_included_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            (home / ".claude" / "sessions").mkdir(parents=True)
            outside = Path(tmp) / "elsewhere" / "cfg"
            outside.mkdir(parents=True)  # no sessions/ and not named .claude*: still included
            self.assertEqual(sorted(p.name for p in fs.default_config_dirs(home, str(outside))), [".claude", "cfg"])
            missing = Path(tmp) / "not-made-yet"
            self.assertIn("not-made-yet", [p.name for p in fs.candidate_config_dirs(home, str(missing))])
            same = fs.default_config_dirs(home, str(home / ".claude"))
            self.assertEqual([p.name for p in same], [".claude"])

    def test_candidates_include_folders_without_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            self.assertEqual([p.name for p in fs.candidate_config_dirs(home)], [".claude"])
            self.assertEqual(fs.default_config_dirs(home), [])

    def test_dedupe_keeps_newest_copy_in_first_position(self):
        records = [
            session("a", 1, updatedAt=1),
            without(session("x", 9), "sessionId"),
            session("a", 1, updatedAt=5, _configDir=SECOND),
            session("b", 2),
        ]
        kept = fs.dedupe_by_session_id(records)
        expected = [("a", SECOND), ("x", FIRST), ("b", FIRST)]
        self.assertEqual([(r["name"], r["_configDir"]) for r in kept], expected)
        self.assertEqual(len(records), 4)  # input not changed

    def test_load_sessions_counts_a_symlinked_registry_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            write_record(home / ".claude", session("orc", 101))
            (home / ".claude-second").mkdir()
            (home / ".claude-second" / "sessions").symlink_to(home / ".claude" / "sessions")
            sessions, _ = fs.load_sessions(fs.default_config_dirs(home))
        self.assertEqual([s["sessionId"] for s in sessions], ["sid-101"])

    def test_cli_duplicate_record_is_one_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = session("orc", LIVE_PID, procStart=oracle_lstart(LIVE_PID))
            dirs = [Path(tmp) / ".claude", Path(tmp) / ".claude-second"]
            for folder in dirs:
                write_record(folder, record)
            completed = run_cli("orc", "--config-dirs", *map(str, dirs))
        output = json.loads(completed.stdout)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(output["others"], [])
        self.assertFalse(any("live sessions match" in w for w in output["warnings"]))



class PsTests(unittest.TestCase):
    def test_ps_env_overrides_locale_and_zone(self):
        with mock.patch.dict(os.environ, {"LC_ALL": "es_MX.UTF-8", "TZ": "Asia/Tokyo", "KEEP": "1"}):
            env = fs.ps_env()
        self.assertEqual((env["LC_ALL"], env["TZ"], env["KEEP"]), ("C", "UTC", "1"))

    def test_real_proc_start_is_english_utc_under_spanish_locale(self):
        if raw_ps(LIVE_PID, "es_MX.UTF-8") == raw_ps(LIVE_PID, "C"):
            self.skipTest("ps prints the same text under es_MX.UTF-8 and C (locale missing), so this cannot fail")
        spanish = {"LC_ALL": "es_MX.UTF-8", "LANG": "es_MX.UTF-8", "LC_TIME": "es_MX.UTF-8", "TZ": "Asia/Tokyo"}
        with mock.patch.dict(os.environ, spanish):
            actual = fs.real_proc_start_of(LIVE_PID)
        self.assertIsNotNone(actual, "ps printed no English date, so LC_ALL=C was not applied")
        self.assertRegex(actual, ENGLISH_LSTART)
        self.assertEqual(actual, oracle_lstart(LIVE_PID))

    def test_ps_output_that_is_not_a_date_is_unknown(self):
        cases = [(0, "ps: lstart: keyword not found\n"), (1, "Fri Nov 20 19:30:30 2026\n"), (0, "")]
        for code, stdout in cases:
            completed = subprocess.CompletedProcess([], code, stdout=stdout, stderr="")
            patched = mock.patch.object(fs.subprocess, "run", return_value=completed)
            with self.subTest(code=code, stdout=stdout), patched:
                self.assertIsNone(fs.real_proc_start_of(123))
        ok = subprocess.CompletedProcess([], 0, stdout="Tue Nov  3 01:02:03 2026  \n", stderr="")
        with mock.patch.object(fs.subprocess, "run", return_value=ok):
            self.assertEqual(fs.real_proc_start_of(123), "Tue Nov 3 01:02:03 2026")

    def test_pid_exists_uses_signal_zero(self):
        for effect, expected in [(ProcessLookupError, False), (PermissionError, True), (None, True)]:
            with self.subTest(effect=effect), mock.patch.object(fs.os, "kill", side_effect=effect) as kill:
                self.assertEqual(fs.real_pid_exists(4242), expected)
                kill.assert_called_once_with(4242, 0)
        with mock.patch.object(fs.os, "kill") as kill:
            self.assertFalse(fs.real_pid_exists(0))
            kill.assert_not_called()

    def test_ps_failure_falls_back_to_pid_check(self):
        self.assertEqual(fs.process_state(7, START, lambda _pid: False), fs.ProcessState(True, START))
        self.assertEqual(fs.process_state(7, None, lambda _pid: True), fs.ProcessState(True, None))
        self.assertEqual(fs.process_state(7, None, lambda _pid: False), fs.ProcessState(False, None))

    def test_real_process_state_live_and_dead(self):
        self.assertEqual(fs.real_process_state(os.getpid()).is_alive, True)
        finished = subprocess.Popen(["true"])
        finished.wait()
        self.assertEqual(fs.real_process_state(finished.pid), fs.ProcessState(False, None))

    def test_alive_without_start_is_live_with_warning(self):
        result = run_find("orc", [session("orc", 101)], process_of=alive_no_start)
        self.assertEqual(result["result"], "found")
        self.assertTrue(any("alive, pid reuse not checked" in w for w in result["warnings"]))



class RecordShapeTests(unittest.TestCase):
    def test_record_without_kind_is_interactive(self):
        self.assertEqual(run_find("orc", [without(session("orc", 101), "kind")])["result"], "found")

    def test_other_pid_domain_is_skipped_with_warning(self):
        sessions = [session("me", 900, sessionId=SELF_ID, pidDomain="darwin"), session("orc", 101, pidDomain="win32")]
        result = run_find("orc", sessions)
        self.assertEqual(result["result"], "not_found")
        self.assertTrue(any("win32" in w and "another process space" in w for w in result["warnings"]))

    def test_kept_unless_both_records_name_a_pid_domain(self):
        me = session("me", 900, sessionId=SELF_ID)
        cases = {
            "same domain": [{**me, "pidDomain": "linux"}, session("orc", 101, pidDomain="linux")],
            "no self record": [session("orc", 101, pidDomain="win32")],
            "self has none": [without(me, "pidDomain"), session("orc", 101, pidDomain="win32")],
            "target has none": [me, without(session("orc", 101), "pidDomain")],
        }
        for label, sessions in cases.items():
            with self.subTest(label):
                result = run_find("orc", sessions)
                self.assertEqual(result["result"], "found")
                self.assertFalse(any("process space" in w for w in result["warnings"]))

    def test_find_by_id_skips_other_pid_domain(self):
        sessions = [session("me", 900, sessionId=SELF_ID, pidDomain="darwin"), session("orc", 101, pidDomain="win32")]
        result = fs.find_by_id("sid-101", sessions, FIRST, all_live, SELF_ID)
        self.assertEqual(result["result"], "not_found")
        self.assertTrue(any("win32" in w for w in result["warnings"]))

    def test_procstartft_only_is_live_with_unchecked_warning(self):
        record = {**without(session("orc", 101), "procStart"), "procStartFt": "134077554300000000"}
        result = run_find("orc", [record], process_of=started(OTHER_START))
        self.assertEqual(result["result"], "found")
        self.assertTrue(any("procStartFt" in w and "pid reuse was not checked" in w for w in result["warnings"]))



class AccountTests(unittest.TestCase):
    def test_account_is_config_folder_name(self):
        self.assertEqual(fs.account_of("/home/user/.claude"), ".claude")
        self.assertEqual(fs.account_of("/home/user/.claude-second/"), ".claude-second")
        self.assertFalse(hasattr(fs, "SUBSCRIPTION_LABELS"))
        self.assertNotIn("subscription", SCRIPT.read_text().lower())

    def test_views_use_account_not_subscription(self):
        sessions = [session("orc", 101, startedAt=2), session("orc", 102, startedAt=1, _configDir=SECOND)]
        result = run_find("orc", sessions)
        self.assertEqual(result["target"]["account"], ".claude")
        self.assertEqual(result["others"][0]["account"], ".claude-second")
        self.assertNotIn("subscription", json.dumps(result))



def notes_file(config_dir, folder):
    return Path(config_dir) / "projects" / folder / "memory" / "rotation-notes.md"


def find_notes(root, home, dirs=(".claude", ".claude-second"), own=".claude"):
    return fs.find_notes(root, [home / name for name in dirs], home, home / own)


class NotesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)

    def test_slug_replaces_every_non_alphanumeric_char(self):
        self.assertEqual(fs.project_slug("/Users/x/projects/foo-bar"), "-Users-x-projects-foo-bar")
        self.assertEqual(fs.project_slug("/Users/x/.claude"), "-Users-x--claude")
        self.assertEqual(fs.project_slug("/srv/my app_v2"), "-srv-my-app-v2")

    def test_slug_normalizes_to_nfc_first(self):
        decomposed_root, composed_root = "/srv/cafe\u0301", "/srv/caf\u00e9"  # NFD and NFC spellings
        self.assertEqual(fs.project_slug(decomposed_root), "-srv-caf-")
        hit = touch(notes_file(self.home / ".claude", "-srv-caf-"))
        decomposed, composed = find_notes(decomposed_root, self.home), find_notes(composed_root, self.home)
        self.assertEqual(decomposed["read_paths"], [str(hit)])
        self.assertEqual(decomposed["fallback"], composed["fallback"])

    def test_read_paths_newest_first_across_config_dirs(self):
        slug = "-Users-x-projects-foo-bar"
        old = touch(notes_file(self.home / ".claude", slug), age_days=2)
        new = touch(notes_file(self.home / ".claude-second", slug), age_days=1)
        touch(notes_file(self.home / ".claude", slug + "-other"))
        result = find_notes("/Users/x/projects/foo-bar", self.home)
        self.assertEqual((result["result"], result["slug"]), ("found", slug))
        self.assertEqual(result["read_paths"], [str(new), str(old)])
        self.assertEqual(result["notes"][0]["configDir"], str(self.home / ".claude-second"))
        self.assertRegex(result["notes"][0]["mtime"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$")

    def test_read_paths_dedupe_a_symlinked_memory_folder(self):
        real = touch(notes_file(self.home / ".claude", "-srv-app"))
        linked = self.home / ".claude-second" / "projects" / "-srv-app"
        linked.mkdir(parents=True)
        (linked / "memory").symlink_to(real.parent)
        self.assertEqual(find_notes("/srv/app", self.home)["read_paths"], [str(real)])

    def test_folder_names_match_case_insensitively(self):
        hit = touch(notes_file(self.home / ".claude", "-SRV-App"))
        result = find_notes("/srv/app", self.home)
        self.assertEqual(result["read_paths"], [str(hit)])
        self.assertEqual(result["write_path"], str(hit))

    def test_write_path_in_own_config_dir_when_project_folder_exists(self):
        (self.home / ".claude-second" / "projects" / "-srv-app").mkdir(parents=True)
        result = find_notes("/srv/app", self.home, own=".claude-second")
        self.assertEqual(result["result"], "not_found")
        self.assertEqual(result["write_path"], str(notes_file(self.home / ".claude-second", "-srv-app")))

    def test_write_path_falls_back_to_the_project_folder(self):
        root = str(self.home / "work" / "app")
        Path(root).mkdir(parents=True)
        (self.home / ".claude-work" / "projects" / fs.project_slug(root)).mkdir(parents=True)  # not own dir
        expected = Path(root) / ".handoffs" / "rotation-notes.md"
        result = find_notes(root, self.home)
        self.assertEqual((result["write_path"], result["fallback"]), (str(expected), str(expected)))

    def test_handoff_dir_is_in_the_main_checkout_and_git_never_sees_it(self):
        root = self.home / "work" / "app"
        root.mkdir(parents=True)
        git = lambda *args, cwd=root: subprocess.run(  # noqa: E731
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
            cwd=cwd, check=True, capture_output=True, text=True).stdout
        git("init", "-q")
        git("commit", "-q", "--allow-empty", "-m", "init")
        lane = self.home / "work" / "lane"
        git("worktree", "add", "-q", str(lane))
        folder = fs.make_handoff_dir(str(lane), self.home, fs.real_git)
        self.assertEqual(os.path.realpath(folder), os.path.realpath(root / ".handoffs"))
        (folder / "2026-handoff.md").write_text("private")
        self.assertEqual(git("status", "--porcelain", "--untracked-files=all"), "")
        git("add", "-A")
        self.assertEqual(git("ls-files"), "")

    def test_home_and_config_folders_never_hold_handoffs(self):
        for root in (self.home, self.home / ".claude", self.home / ".claude-work" / "x"):
            folder = fs.handoff_dir(str(root), self.home)
            self.assertTrue(str(folder).startswith(str(self.home / ".local" / "state")), folder)

    def test_fallback_file_is_read_too(self):
        root = str(self.home / "work" / "app")
        fallback = touch(fs.fallback_notes_path(root, self.home))
        result = find_notes(root, self.home)
        self.assertEqual(result["read_paths"], [str(fallback)])
        self.assertIsNone(result["notes"][0]["configDir"])

    def test_long_slug_matches_by_first_200_chars(self):
        root = "/" + "a" * 250
        slug = fs.project_slug(root)
        hit = touch(notes_file(self.home / ".claude", slug[:200] + "-1a2b3c"))
        touch(notes_file(self.home / ".claude", slug[:199] + "b-zz"))
        self.assertEqual(find_notes(root, self.home)["read_paths"], [str(hit)])

    def test_long_slug_same_folder_in_two_accounts_is_not_ambiguous(self):
        root = "/" + "a" * 250
        folder = fs.project_slug(root)[:200] + "-1a2b3c"
        touch(notes_file(self.home / ".claude", folder), age_days=1)
        newer = touch(notes_file(self.home / ".claude-second", folder))
        self.assertEqual(find_notes(root, self.home)["read_paths"][0], str(newer))

    def test_long_slug_matching_two_folders_is_ambiguous(self):
        root = "/" + "a" * 250
        prefix = fs.project_slug(root)[:200]
        touch(notes_file(self.home / ".claude", prefix + "-old1"), age_days=3)
        touch(notes_file(self.home / ".claude", prefix + "-new2"))
        result = find_notes(root, self.home)
        self.assertEqual(result["result"], "ambiguous")
        self.assertEqual(len(result["candidates"]), 2)
        self.assertEqual((result["read_paths"], result["write_path"]), ([], None))

    def test_cli_notes_exit_codes(self):
        cfg = self.home / ".claude"
        touch(notes_file(cfg, "-srv-app"))
        long_root = "/" + "b" * 250
        for suffix in ("-x1", "-x2"):
            (cfg / "projects" / (fs.project_slug(long_root)[:200] + suffix)).mkdir(parents=True)
        env = {"CLAUDE_CONFIG_DIR": str(cfg)}
        found = run_cli("--notes", "/srv/app", "--config-dirs", str(cfg), env=env)
        self.assertEqual(found.returncode, 0, found.stderr)
        self.assertEqual(json.loads(found.stdout)["write_path"], str(notes_file(cfg, "-srv-app")))
        missing = run_cli("--notes", "/srv/other", "--config-dirs", str(cfg), env=env)
        self.assertEqual((missing.returncode, json.loads(missing.stdout)["result"]), (3, "not_found"))
        ambiguous = run_cli("--notes", long_root, "--config-dirs", str(cfg), env=env)
        self.assertEqual((ambiguous.returncode, json.loads(ambiguous.stdout)["result"]), (7, "ambiguous"))



def fake_git(ignore_code, tracked_code):
    def run(_cwd, args):
        return {"check-ignore": (ignore_code, ""), "ls-files": (tracked_code, "")}[args[0]]

    return run


class HandoffSafetyTests(unittest.TestCase):
    def test_keep_only_ignored_by_main_and_untracked(self):
        cases = {(0, 1): True, (1, 1): False, (128, 1): False, (0, 0): False, (0, 128): False}
        for (ignore_code, tracked_code), expected in cases.items():
            with self.subTest(check_ignore=ignore_code, ls_files=tracked_code):
                git = fake_git(ignore_code, tracked_code)
                self.assertIs(fs.is_safe_handoff("/repo", "/repo/a/handoff.md", git), expected)
        self.assertFalse(fs.is_safe_handoff("/repo", "/repo/a/handoff.md", lambda _cwd, _args: None))


@unittest.skipUnless(HAS_GIT, "git is not installed")
class HandoffSearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        (self.repo / ".gitignore").write_text("notes/\nscratch/\nnode_modules/\n.worktrees/\n")

    def search(self):
        return fs.search_handoffs(str(self.repo), fs.real_git, time.time())

    def paths(self):
        return [f["path"] for f in self.search()["files"]]

    def test_only_the_ignored_handoff_returns(self):
        ignored = touch(self.repo / "notes" / "HANDOFF.md")
        touch(self.repo / "notes" / "tracked-handoff.md")
        git(self.repo, "add", "-f", "notes/tracked-handoff.md")
        touch(self.repo / "docs" / "handoff-plan.md")
        touch(self.repo / "node_modules" / "pkg" / "handoff.md")
        self.assertEqual(self.search()["result"], "found")
        self.assertEqual(self.paths(), [str(ignored)])

    def add_lane(self):
        git(self.repo, "add", ".gitignore")
        git(self.repo, "commit", "-q", "-m", "init")
        git(self.repo, "worktree", "add", "-q", "-b", "lane-x", ".worktrees/lane-x")
        return self.repo / ".worktrees" / "lane-x"

    def test_file_tracked_in_its_own_worktree_is_dropped(self):
        lane = self.add_lane()
        touch(lane / "docs" / "x-handoff.md")
        git(lane, "add", "docs/x-handoff.md")
        git(lane, "commit", "-q", "-m", "handoff")
        kept = touch(self.repo / ".worktrees" / "orch" / "handoff-1.md", age_days=1)
        self.assertEqual(self.paths(), [str(kept)])

    def test_check_ignore_runs_against_the_main_root(self):
        lane = self.add_lane()
        kept = touch(lane / "handoff-lane.md")  # the main repo ignores .worktrees/; the lane's rules do not
        files = fs.search_handoffs(str(lane), fs.real_git, time.time())["files"]
        self.assertEqual([f["path"] for f in files], [str(kept)])

    def test_walker_skips_node_modules_and_git(self):
        touch(self.repo / "node_modules" / "pkg" / "handoff.md")
        touch(self.repo / ".git" / "handoff.md")
        kept = touch(self.repo / "notes" / "handoff.md")
        paths = [path for _mtime, path in fs.handoff_candidates(str(self.repo), time.time())]
        self.assertEqual(paths, [str(kept)])

    def test_depth_five_is_kept_depth_six_is_not(self):
        depth5 = touch(self.repo / "scratch" / "b" / "c" / "d" / "handoff-5.md")
        touch(self.repo / "scratch" / "b" / "c" / "d" / "e" / "handoff-6.md")
        self.assertEqual(self.paths(), [str(depth5)])

    def test_files_30_days_old_or_more_are_skipped(self):
        recent = touch(self.repo / "notes" / "handoff-recent.md", age_days=29)
        touch(self.repo / "notes" / "handoff-old.md", age_days=31)
        self.assertEqual(self.paths(), [str(recent)])

    def test_name_rules(self):
        kept = touch(self.repo / "notes" / "Session-HandOff.MD")
        touch(self.repo / "notes" / "handoff.txt")
        touch(self.repo / "notes" / "notes.md")
        self.assertEqual(self.paths(), [str(kept)])

    def test_newest_three_only(self):
        by_age = {age: touch(self.repo / "notes" / f"handoff-{age}.md", age_days=age) for age in (4, 1, 3, 2)}
        self.assertEqual(self.paths(), [str(by_age[1]), str(by_age[2]), str(by_age[3])])

    def test_not_found_when_no_ignored_handoff(self):
        touch(self.repo / "docs" / "handoff.md")
        self.assertEqual(self.search(), {"result": "not_found", "files": []})

    def test_no_git(self):
        with tempfile.TemporaryDirectory() as tmp:
            touch(Path(tmp) / "handoff.md")
            self.assertEqual(fs.search_handoffs(tmp, fs.real_git, time.time()), {"result": "no_git", "files": []})

    def test_cli_handoff_exit_codes(self):
        touch(self.repo / "notes" / "handoff.md")
        found = run_cli("--handoff-search", str(self.repo))
        self.assertEqual(found.returncode, 0, found.stderr)
        self.assertEqual(len(json.loads(found.stdout)["files"]), 1)
        (self.repo / "notes" / "handoff.md").unlink()
        self.assertEqual(run_cli("--handoff-search", str(self.repo)).returncode, 3)
        with tempfile.TemporaryDirectory() as tmp:
            no_git = run_cli("--handoff-search", tmp)
            self.assertEqual((no_git.returncode, json.loads(no_git.stdout)["result"]), (6, "no_git"))
            self.assertEqual(run_cli("--handoff-search", str(Path(tmp) / "missing")).returncode, 2)



def good_self(**overrides):
    return session("me", 4242, sessionId=SELF_ID, version="2.1.329", **overrides)


GOOD_ENV = {"CLAUDE_CODE_SESSION_ID": SELF_ID, "CLAUDE_PID": "4242", fs.AGENT_TEAMS_ENV: "1"}


def run_self_check(sessions, env=None, platform="darwin", process_of=all_live, registry=True, git_root="/repo"):
    return fs.self_check({**GOOD_ENV, **(env or {})}, sessions, registry, platform, git_root, process_of)


class SelfCheckTests(unittest.TestCase):
    def test_ok_when_everything_is_present(self):
        result = run_self_check([good_self()])
        self.assertEqual(result["problems"], [])
        self.assertTrue(result["ok"])
        self.assertEqual((result["self"]["sessionId"], result["self"]["claudePid"]), (SELF_ID, 4242))
        roots_and_version = (result["projectRoot"], result["gitRoot"], result["cliVersion"])
        self.assertEqual(roots_and_version, ("/repo", "/repo", "2.1.329"))
        self.assertEqual(fs.self_check_exit_code(result), 0)

    def test_procstartft_counts_as_start_time(self):
        record = {**without(good_self(), "procStart"), "procStartFt": "134077554300000000"}
        self.assertTrue(run_self_check([record])["ok"])

    def test_missing_session_id(self):
        result = run_self_check([good_self()], env={"CLAUDE_CODE_SESSION_ID": ""})
        self.assertFalse(result["ok"])
        self.assertTrue(any("CLAUDE_CODE_SESSION_ID" in p for p in result["problems"]))

    def test_own_record_not_found(self):
        result = run_self_check([session("other", 101)])
        self.assertTrue(any("No session file" in p for p in result["problems"]))
        self.assertEqual(fs.self_check_exit_code(result), 5)

    def test_missing_socket_and_start_time(self):
        result = run_self_check([without(good_self(), "messagingSocketPath", "procStart")])
        self.assertEqual(len(result["problems"]), 2)
        self.assertTrue(any("messaging socket" in p for p in result["problems"]))
        self.assertTrue(any("start time" in p for p in result["problems"]))

    def test_claude_pid_not_set_or_not_a_number(self):
        unset = run_self_check([good_self()], env={"CLAUDE_PID": ""})
        self.assertTrue(any("CLAUDE_PID is not set" in p for p in unset["problems"]))
        bad = run_self_check([good_self()], env={"CLAUDE_PID": "abc"})
        self.assertTrue(any("not a process number" in p for p in bad["problems"]))

    def test_ps_start_mismatch(self):
        result = run_self_check([good_self()], process_of=started(OTHER_START))
        self.assertTrue(any("older process" in p for p in result["problems"]))

    def test_ps_uses_claude_pid_then_record_pid(self):
        asked = []
        track = lambda pid: asked.append(pid) or fs.ProcessState(True, START)  # noqa: E731
        run_self_check([good_self()], env={"CLAUDE_PID": "777"}, process_of=track)
        run_self_check([good_self()], env={"CLAUDE_PID": ""}, process_of=track)
        self.assertEqual(asked, [777, 4242])

    def test_process_gone(self):
        result = run_self_check([good_self()], process_of=dead)
        self.assertTrue(any("not running" in p for p in result["problems"]))

    def test_ps_unreadable_is_a_warning_not_a_failure(self):
        result = run_self_check([good_self()], process_of=alive_no_start)
        self.assertTrue(result["ok"])
        self.assertTrue(any("alive, pid reuse not checked" in w for w in result["warnings"]))

    def test_unsupported_platform(self):
        result = run_self_check([good_self()], platform="win32")
        self.assertTrue(any("win32" in p and "not supported" in p for p in result["problems"]))
        self.assertTrue(run_self_check([good_self()], platform="linux")["ok"])

    def test_problems_are_single_lines(self):
        record = without(good_self(), "messagingSocketPath", "procStart")
        result = run_self_check([record], env={"CLAUDE_PID": "x"}, platform="win32")
        self.assertGreaterEqual(len(result["problems"]), 4)
        self.assertTrue(all("\n" not in line for line in result["problems"] + result["warnings"]))

    def test_no_git_repo_is_a_warning_not_a_failure(self):
        result = run_self_check([good_self()], git_root=None)
        self.assertTrue(result["ok"])
        self.assertEqual((result["projectRoot"], result["gitRoot"]), (None, "none"))
        self.assertTrue(any("not a git repo" in w for w in result["warnings"]))

    def test_version_and_agent_teams_warnings(self):
        result = run_self_check([good_self()], env={fs.AGENT_TEAMS_ENV: ""})
        self.assertTrue(result["ok"])
        self.assertTrue(any("2.1.329" in w for w in result["warnings"]))
        self.assertTrue(any(fs.AGENT_TEAMS_ENV in w for w in result["warnings"]))
        self.assertFalse(any(fs.AGENT_TEAMS_ENV in w for w in run_self_check([good_self()])["warnings"]))

    def test_no_registry_comes_before_own_record_not_found(self):
        result = run_self_check([], registry=False, env={"CLAUDE_PID": ""})
        self.assertFalse(any("No session file" in p for p in result["problems"]))
        self.assertTrue(any("ListAgents" in w for w in result["warnings"]))
        self.assertEqual(fs.self_check_exit_code(result), 4)


@unittest.skipUnless(HAS_GIT, "git is not installed")
class GitRootTests(unittest.TestCase):
    def test_subdir_and_linked_worktree_give_main_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(os.path.realpath(tmp)) / "repo"
            (repo / "src").mkdir(parents=True)
            git(repo, "init", "-q")
            touch(repo / "src" / "a.txt")
            git(repo, "add", ".")
            git(repo, "commit", "-q", "-m", "init")
            git(repo, "worktree", "add", "-q", str(repo.parent / "lane"))
            self.assertEqual(fs.git_root_of(str(repo / "src"), fs.real_git), str(repo))
            self.assertEqual(fs.git_root_of(str(repo.parent / "lane"), fs.real_git), str(repo))
            self.assertIsNone(fs.git_root_of(str(repo.parent), fs.real_git))


class SelfCheckCliTests(unittest.TestCase):
    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / ".claude-second"
            write_record(cfg, session("me", LIVE_PID, sessionId=SELF_ID, procStart=oracle_lstart(LIVE_PID)))
            env = {"CLAUDE_PID": str(LIVE_PID), "LC_ALL": "es_MX.UTF-8", "LANG": "es_MX.UTF-8"}
            ok = run_cli("--self-check", "--config-dirs", str(cfg), env=env, cwd=tmp)
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            output = json.loads(ok.stdout)
            self.assertIn(output["platform"], ("darwin", "linux"))
            self.assertEqual((output["ok"], output["projectRoot"], output["gitRoot"]), (True, None, "none"))
            self.assertEqual(output["self"]["account"], ".claude-second")
            self.assertFalse(any("not checked" in w for w in output["warnings"]))  # start time compared

            failed = run_cli("--self-check", "--config-dirs", str(cfg), cwd=tmp)
            self.assertEqual(failed.returncode, 5, failed.stderr)
            self.assertTrue(any("CLAUDE_PID" in p for p in json.loads(failed.stdout)["problems"]))

            stranger = run_cli("--self-check", "--config-dirs", str(cfg), env={"CLAUDE_CODE_SESSION_ID": "nope"})
            self.assertEqual(stranger.returncode, 5, stranger.stderr)
            empty_home = Path(tmp) / "empty-home"
            empty_home.mkdir()
            no_registry = run_cli("--self-check", env={"HOME": str(empty_home), "CLAUDE_PID": "1"}, cwd=tmp)
            self.assertEqual(no_registry.returncode, 4, no_registry.stdout + no_registry.stderr)



class NoRegistryTests(unittest.TestCase):
    def test_given_dirs_without_sessions_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            by_name = run_cli("orc", "--config-dirs", tmp)
            completed_runs = [by_name, run_cli("--session-id", "sid-1", "--config-dirs", tmp)]
        for completed in completed_runs:
            self.assertEqual(completed.returncode, 4, completed.stderr)
            output = json.loads(completed.stdout)
            self.assertEqual(output["result"], "no_registry")
            self.assertTrue(any("ListAgents" in w for w in output["warnings"]))

    def test_default_discovery_with_empty_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            completed = run_cli("orc", env={"HOME": tmp})
        self.assertEqual((completed.returncode, json.loads(completed.stdout)["result"]), (4, "no_registry"))



class ArgumentTests(unittest.TestCase):
    def test_exactly_one_mode(self):
        bad = [[], ["orc", "--session-id", "x"], ["orc", "--notes", "/srv/app"], ["orc", "--self-check"], [""]]
        bad += [["--notes", "/a", "--handoff-search", "/a"], ["--self-check", "--session-id", "x"]]
        bad += [["--handoff-search", "/srv/app", "--self-check"]]
        for argv in bad:
            with self.subTest(argv=argv):
                self.assertEqual(run_cli(*argv).returncode, 2)

    def test_docstring_lists_every_mode_and_exit_code(self):
        doc = fs.__doc__
        for mode in ("<name>", "--session-id", "--notes", "--handoff-search", "--self-check"):
            self.assertIn(mode, doc)
        codes = ["found", "error", "bad arguments", "not found", "no session registry", "self-check failed"]
        codes += ["no git", "ambiguous"]
        for code, meaning in enumerate(codes):
            self.assertRegex(doc, rf"\n\s+{code}\s+{meaning}")

    def test_no_machine_specific_wording(self):
        for text in (SCRIPT.read_text(), run_cli("--help").stdout):
            for word in ("this Mac", "Personal", "Work"):
                self.assertNotIn(word, text)


class CliTests(unittest.TestCase):
    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "cfg"
            # procStart comes from an independent English/UTC ps; the CLI runs in Spanish and Tokyo time.
            write_record(cfg, session("orc", LIVE_PID, procStart=oracle_lstart(LIVE_PID)))
            spanish = {"LC_ALL": "es_MX.UTF-8", "LANG": "es_MX.UTF-8", "TZ": "Asia/Tokyo"}
            found = run_cli("orc", "--config-dirs", str(cfg), "--project-dir", PROJECT, env=spanish)
            by_id = run_cli("--session-id", f"sid-{LIVE_PID}", "--config-dirs", str(cfg), env=spanish)
            for completed in (found, by_id):
                self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
                self.assertEqual(json.loads(completed.stdout)["target"]["pid"], LIVE_PID)
                self.assertNotIn("not checked", completed.stdout)  # the start time was really compared
            self.assertEqual(run_cli("nosuch", "--config-dirs", str(cfg)).returncode, 3)

    def test_cli_self_account_and_pid_domain_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / ".claude-second"
            write_record(cfg, session("me", 4242, sessionId=SELF_ID, pidDomain="darwin"))
            write_record(cfg, session("orc", LIVE_PID, pidDomain="win32", procStart=oracle_lstart(LIVE_PID)))
            completed = run_cli("orc", "--config-dirs", str(cfg), env={"CLAUDE_CONFIG_DIR": str(cfg)})
        self.assertEqual(completed.returncode, 3, completed.stderr)
        output = json.loads(completed.stdout)
        self.assertEqual(output["self"]["account"], ".claude-second")
        self.assertNotIn("subscription", completed.stdout)
        self.assertTrue(any("win32" in w for w in output["warnings"]))


if __name__ == "__main__":
    unittest.main()
