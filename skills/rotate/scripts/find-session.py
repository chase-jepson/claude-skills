#!/usr/bin/env python3
"""Find live Claude Code sessions and rotation files, across every Claude config folder.

Usage (give exactly one mode):
    python3 find-session.py <name> [--project-dir DIR] [--config-dirs DIR ...]
    python3 find-session.py --session-id <id> [--config-dirs DIR ...]
    python3 find-session.py --notes <project root> [--config-dirs DIR ...]
    python3 find-session.py --handoff-search <project root>
    python3 find-session.py --self-check [--config-dirs DIR ...]

Modes:
    <name>            First lookup of a live interactive session by name ('ORC-2' matches 'orc2').
    --session-id      Every later check of that session (still alive? idle or busy?). It uses the
                      target's sessionId, so it can never land on another session.
    --notes           Where to read rotation-notes.md (read_paths) and where to write it (write_path).
    --handoff-search  Recent *handoff*.md files below the project root that the main repo ignores
                      and that no worktree tracks.
    --self-check      Check that this session has what a rotation needs.

Config folders: $CLAUDE_CONFIG_DIR (always, when set) plus every ~/.claude* folder, or the
--config-dirs list. Session lookups read <config dir>/sessions/*.json; a sessionId found in two
folders counts once. The "account" field is the config folder's name, for example ".claude".

Prints JSON to stdout. Exit codes:
    0  found, or self-check ok
    1  error
    2  bad arguments
    3  not found
    4  no session registry (no config folder has a sessions/ folder)
    5  self-check failed
    6  no git (the project root is not inside a git work tree)
    7  ambiguous (--notes: a long project folder name matches 2 or more folders)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
from datetime import datetime
from itertools import islice
from pathlib import Path
from typing import Callable, Iterator, Mapping, NamedTuple, Optional, Tuple

EXIT_FOUND = 0
EXIT_ERROR = 1
EXIT_NOT_FOUND = 3
EXIT_NO_REGISTRY = 4
EXIT_SELF_CHECK_FAILED = 5
EXIT_NO_GIT = 6
EXIT_AMBIGUOUS = 7

PS_TIMEOUT_SECONDS = 5
GIT_TIMEOUT_SECONDS = 10
# The CLI records procStart with this locale and time zone. Any other locale prints other words
# ("sáb. 19 sep" instead of "Sat Sep 19"), so the comparison would fail for every session.
PS_ENV_OVERRIDES = {"LC_ALL": "C", "TZ": "UTC"}
SUPPORTED_PLATFORMS = ("darwin", "linux")
AGENT_TEAMS_ENV = "CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS"
GIT_EXIT_NO_MATCH = 1  # `ls-files --error-unmatch`: the file is not tracked. 128 means git failed.

NOTES_FILE = "rotation-notes.md"
SLUG_MAX_CHARS = 200  # The CLI cuts longer project folder names here and adds a suffix.
FALLBACK_HASH_CHARS = 8
HANDOFF_DIR = ".handoffs"
CONFIG_DIR_PREFIXES = (".claude", ".codex", ".agents")
HANDOFF_MAX_DEPTH = 5  # Same meaning as `find -maxdepth 5`: a file directly in the root is depth 1.
HANDOFF_MAX_AGE_SECONDS = 30 * 24 * 60 * 60
HANDOFF_MAX_RESULTS = 3
HANDOFF_SKIPPED_DIRS = frozenset({"node_modules", ".git"})

_IGNORED_CHARS = re.compile(r"[-_\s]+")
_NON_ALPHANUMERIC = re.compile(r"[^A-Za-z0-9]")
_LSTART = re.compile(r"^[A-Z][a-z]{2} [A-Z][a-z]{2} \d{1,2} \d{2}:\d{2}:\d{2} \d{4}$")


class ProcessState(NamedTuple):
    is_alive: bool
    start: str | None  # `ps -o lstart=` text, or None when ps could not read it


ProcessLookup = Callable[[int], ProcessState]
# (cwd, git arguments) -> (exit code, stdout), or None when git cannot run at all.
GitRunner = Callable[[str, "list[str]"], "tuple[int, str] | None"]
# (mtime, path, config dir or None for the fallback file)
NotesHit = Tuple[float, str, Optional[str]]


# --- Real system access (the only impure functions; the rest take them as arguments) -----------


def ps_env() -> dict[str, str]:
    """The environment for every `ps` call: this process's environment with LC_ALL=C and TZ=UTC."""
    return {**os.environ, **PS_ENV_OVERRIDES}


def _collapse_spaces(text: str) -> str:
    return " ".join(text.split())


def real_proc_start_of(pid: int) -> str | None:
    """`ps -o lstart=` in English and UTC. None when ps fails or prints no date (pid gone, or a ps
    without lstart such as BusyBox). None alone does not mean the process is dead."""
    try:
        command = ["ps", "-o", "lstart=", "-p", str(pid)]
        completed = subprocess.run(command, capture_output=True, text=True, env=ps_env(), timeout=PS_TIMEOUT_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = _collapse_spaces(completed.stdout)
    return text if completed.returncode == 0 and _LSTART.match(text) else None


def real_pid_exists(pid: int) -> bool:
    """Signal 0 checks that the pid exists without touching it. PermissionError: it exists."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OSError, OverflowError):
        return False
    return True


def process_state(pid: int, ps_start: str | None, pid_exists: Callable[[int], bool]) -> ProcessState:
    """Alive with a start time when ps read one. Otherwise ask the kernel whether the pid exists."""
    if ps_start is not None:
        return ProcessState(True, ps_start)
    return ProcessState(pid_exists(pid), None)


def real_process_state(pid: int) -> ProcessState:
    return process_state(pid, real_proc_start_of(pid), real_pid_exists)


def real_git(cwd: str, args: list[str]) -> tuple[int, str] | None:
    try:
        command = ["git", "-C", cwd, *args]
        completed = subprocess.run(command, capture_output=True, text=True, timeout=GIT_TIMEOUT_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return completed.returncode, completed.stdout


# --- Config folders and session records ---------------------------------------------------------


def candidate_config_dirs(home: Path, env_config_dir: str | None = None) -> list[Path]:
    """Every ~/.claude* folder, plus $CLAUDE_CONFIG_DIR whenever it is set, wherever it is."""
    found = [path for path in home.glob(".claude*") if path.is_dir()]
    if env_config_dir:
        found.append(Path(env_config_dir))
    unique: dict[str, Path] = {}
    for path in found:
        unique.setdefault(os.path.realpath(path), path)
    return sorted(unique.values(), key=lambda path: (path.name, str(path)))


def default_config_dirs(home: Path, env_config_dir: str | None = None) -> list[Path]:
    """The candidates that have a sessions/ folder. $CLAUDE_CONFIG_DIR is always kept."""
    own = os.path.realpath(env_config_dir) if env_config_dir else None
    candidates = candidate_config_dirs(home, env_config_dir)
    return [path for path in candidates if (path / "sessions").is_dir() or os.path.realpath(path) == own]


def has_registry(config_dirs: list[Path]) -> bool:
    return any((Path(config_dir) / "sessions").is_dir() for config_dir in config_dirs)


def account_of(config_dir: str) -> str:
    """The account name: the config folder's own name, for example '.claude' or '.claude-second'."""
    return Path(config_dir).name


def _updated_at(record: dict) -> float:
    value = record.get("updatedAt")
    return value if isinstance(value, (int, float)) else 0


def dedupe_by_session_id(records: list[dict]) -> list[dict]:
    """One record per sessionId: the most recently updated copy (the first one on a tie)."""
    kept: list[dict] = []
    position: dict[str, int] = {}
    for record in records:
        session_id = record.get("sessionId")
        if not isinstance(session_id, str) or not session_id:
            kept.append(record)
        elif session_id not in position:
            position[session_id] = len(kept)
            kept.append(record)
        elif _updated_at(record) > _updated_at(kept[position[session_id]]):
            kept[position[session_id]] = record
    return kept


def load_sessions(config_dirs: list[Path]) -> tuple[list[dict], list[str]]:
    """All session records, each tagged with `_configDir`, plus warnings for unreadable files."""
    sessions: list[dict] = []
    warnings: list[str] = []
    for config_dir in config_dirs:
        sessions_dir = Path(config_dir) / "sessions"
        if not sessions_dir.is_dir():
            warnings.append(f"No sessions folder at {sessions_dir}.")
            continue
        for path in sorted(sessions_dir.glob("*.json")):
            try:
                record = json.loads(path.read_text())
            except (OSError, json.JSONDecodeError) as error:
                warnings.append(f"Could not read {path}: {error}.")
                continue
            if isinstance(record, dict):
                sessions.append({**record, "_configDir": str(config_dir)})
    return dedupe_by_session_id(sessions), warnings


def find_self_record(sessions: list[dict], self_session_id: str) -> dict | None:
    """This session's own record, found by CLAUDE_CODE_SESSION_ID. None if the id is empty or unknown."""
    if not self_session_id:
        return None
    return next((record for record in sessions if record.get("sessionId") == self_session_id), None)


# --- Session lookup by name or sessionId --------------------------------------------------------


def normalize(name: str) -> str:
    """Whole-name key: lowercase, without '-', '_' or whitespace ('ORC-2' -> 'orc2')."""
    return _IGNORED_CHARS.sub("", name).lower()


def _label(record: dict) -> str:
    return f"'{record.get('name')}' (pid {record.get('pid')}, {account_of(record['_configDir'])})"


def _is_valid_pid(pid: object) -> bool:
    return isinstance(pid, int) and not isinstance(pid, bool) and pid > 0


def _is_interactive(record: dict) -> bool:
    """A record without a kind comes from an older CLI. Those were all interactive sessions."""
    return (record.get("kind") or "interactive") == "interactive"


def _pid_domain_warning(record: dict, own_domain: str | None) -> str | None:
    """Skip only when both records name a pidDomain and they differ: local ps cannot check that pid."""
    domain = record.get("pidDomain")
    if not own_domain or not domain or domain == own_domain:
        return None
    return (
        f"Skipped {_label(record)}: it runs in another process space ({domain}, this session is in "
        f"{own_domain}), so its process cannot be checked from here."
    )


def _liveness(record: dict, process_of: ProcessLookup) -> tuple[bool, str | None]:
    pid = record.get("pid")
    label = _label(record)
    if not _is_valid_pid(pid):
        return False, f"{label} has no valid pid in its session file."
    state = process_of(pid)
    if not state.is_alive:
        return False, f"{label} matched, but its process is gone."
    if state.start is None:
        return True, f"{label} is alive, pid reuse not checked: ps could not read its start time."
    expected = record.get("procStart")
    if not expected:
        if record.get("procStartFt"):
            note = "has only procStartFt (a start time this script cannot compare), so pid reuse was not checked."
            return True, f"{label} {note}"
        return True, f"{label} has no procStart in its session file, so pid reuse was not checked."
    if _collapse_spaces(state.start) != _collapse_spaces(expected):
        return False, f"{label} matched, but its pid now belongs to another process."
    return True, None


def _check_candidate(record: dict, own_domain: str | None, process_of: ProcessLookup) -> tuple[bool, str | None]:
    skipped = _pid_domain_warning(record, own_domain)
    if skipped:
        return False, skipped
    return _liveness(record, process_of)


def _own_pid_domain(sessions: list[dict], self_session_id: str) -> str | None:
    record = find_self_record(sessions, self_session_id)
    return record.get("pidDomain") if record else None


def _started_local(record: dict) -> str | None:
    started_at = record.get("startedAt")
    if not isinstance(started_at, (int, float)):
        return None
    return datetime.fromtimestamp(started_at / 1000).strftime("%H:%M")


def _view(record: dict) -> dict:
    return {
        "name": record.get("name"),
        "account": account_of(record["_configDir"]),
        "configDir": record["_configDir"],
        "pid": record.get("pid"),
        "sessionId": record.get("sessionId"),
        "cwd": record.get("cwd"),
        "status": record.get("status"),
        "startedAt": record.get("startedAt"),
        "startedLocal": _started_local(record),
        "socket": record.get("messagingSocketPath"),
    }


def _is_within(path: str | None, parent: str) -> bool:
    if not path:
        return False
    child = os.path.realpath(path)
    root = os.path.realpath(parent)
    return child == root or child.startswith(root + os.sep)


def _send_for(target: dict, self_config_dir: str) -> dict | None:
    session_id = target.get("sessionId")
    if not isinstance(session_id, str) or not session_id.strip() or not session_id.isprintable():
        return None
    same_account = os.path.realpath(target["_configDir"]) == os.path.realpath(self_config_dir)
    address = target.get("name" if same_account else "messagingSocketPath")
    if not isinstance(address, str) or not address.strip() or not address.isprintable():
        return None
    if same_account:
        return {"mode": "name", "to": address}
    return {"mode": "uds", "to": f"uds:{address}"} if os.path.isabs(address) else None


def _empty_result(query: str, result: str, warnings: list[str]) -> dict:
    return {"query": query, "result": result, "target": None, "others": [], "send": None, "warnings": warnings}


NO_REGISTRY_WARNING = (
    "No Claude config folder has a sessions/ folder, so there is no session registry to search. "
    "Find the session with ListAgents by name instead."
)


def find_by_id(
    session_id: str, sessions: list[dict], self_config_dir: str, process_of: ProcessLookup, self_session_id: str = ""
) -> dict:
    """The one session with this sessionId, if it is still live. No name match, no ranking."""
    query = f"sessionId {session_id}"
    own_domain = _own_pid_domain(sessions, self_session_id)
    warnings: list[str] = []
    for record in sessions:
        if not session_id or session_id == self_session_id or record.get("sessionId") != session_id or not _is_interactive(record):
            continue
        is_live, warning = _check_candidate(record, own_domain, process_of)
        if warning:
            warnings.append(warning)
        if is_live:
            return {
                "query": query,
                "result": "found",
                "target": _view(record),
                "others": [],
                "send": _send_for(record, self_config_dir),
                "warnings": warnings,
            }
    return _empty_result(query, "not_found", warnings)


def find(
    query: str, sessions: list[dict], self_session_id: str, self_config_dir: str, project_dir: str,
    process_of: ProcessLookup,
) -> dict:
    """List live interactive matches, withholding the address until the target is unique."""
    wanted = normalize(query)
    own_domain = _own_pid_domain(sessions, self_session_id)
    warnings: list[str] = []
    candidates: list[dict] = []
    for record in sessions:
        if normalize(str(record.get("name") or "")) != wanted:
            continue
        if record.get("sessionId") == self_session_id:
            continue
        if not _is_interactive(record):
            continue
        is_live, warning = _check_candidate(record, own_domain, process_of)
        if warning:
            warnings.append(warning)
        if is_live:
            candidates.append(record)

    if not candidates:
        return _empty_result(query, "not_found", warnings)

    ranked = sorted(candidates, key=lambda record: record.get("startedAt") or 0, reverse=True)
    target, others = ranked[0], ranked[1:]
    target_view = _view(target)
    if others:
        warnings.append(
            f"{len(ranked)} live sessions match '{query}'. The newest is listed first. "
            "Check 'others' and verify the user's intended session ID before sending anything."
        )
    if target.get("status") != "idle":
        warnings.append(
            f"The target is {target.get('status')}. A message waits in its queue until its current turn ends."
        )
    if not _is_within(target.get("cwd"), project_dir):
        warnings.append(
            f"The target's cwd ({target.get('cwd')}) is outside the project ({project_dir}). It does not load "
            "this project's CLAUDE.md or memory, so give those paths in the handoff."
        )

    return {
        "query": query,
        "result": "found",
        "target": target_view,
        "others": [_view(record) for record in others],
        "send": None if others else _send_for(target, self_config_dir),
        "warnings": warnings,
    }


# --- --notes: where to read and write rotation-notes.md -----------------------------------------


def project_slug(root: str) -> str:
    """The CLI's project folder name: NFC first, then every char that is not A-Z, a-z, 0-9 becomes '-'."""
    return _NON_ALPHANUMERIC.sub("-", unicodedata.normalize("NFC", root))


def _mtime(path: Path) -> float | None:
    """The file's modified time. None when it is not a file or cannot be read."""
    try:
        return path.stat().st_mtime if path.is_file() else None
    except OSError:
        return None


def _iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp).astimezone().isoformat(timespec="seconds")


def _folder_matches(name: str, slug: str) -> bool:
    """Case-insensitive. Over 200 chars, the CLI adds a suffix, so only the first 200 chars must match."""
    if len(slug) > SLUG_MAX_CHARS:
        return name.lower().startswith(slug[:SLUG_MAX_CHARS].lower())
    return name.lower() == slug.lower()


def _matching_folders(projects_dir: Path, slug: str) -> list[Path]:
    try:
        entries = [path for path in projects_dir.iterdir() if path.is_dir()]
    except OSError:
        return []
    return sorted(path for path in entries if _folder_matches(path.name, slug))


def handoff_dir(root: str, home: Path) -> Path:
    """<project>/.handoffs. A home or agent config folder is no project: those use ~/.local/state."""
    real, real_home = Path(os.path.realpath(root)), Path(os.path.realpath(home))
    is_config = real_home in real.parents and real.relative_to(real_home).parts[0].startswith(CONFIG_DIR_PREFIXES)
    if real != real_home and not is_config:
        return Path(root) / HANDOFF_DIR
    real_root = os.path.realpath(root).encode("utf-8", "surrogateescape")
    digest = hashlib.sha256(real_root).hexdigest()[:FALLBACK_HASH_CHARS]
    return home / ".local" / "state" / "claude-handoffs" / f"{Path(root).name}-{digest}"


def make_handoff_dir(root: str, home: Path, git: GitRunner) -> Path:
    """Create the folder. Its own .gitignore ignores everything in it, so no project setting is needed."""
    folder = handoff_dir(git_root_of(root, git) or root, home)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    ignore = folder / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n")
    return folder


def fallback_notes_path(root: str, home: Path) -> Path:
    return handoff_dir(root, home) / NOTES_FILE


def _write_path(own_config_dir: Path, slug: str, fallback: Path) -> str:
    folders = _matching_folders(own_config_dir / "projects", slug)
    exact = [folder for folder in folders if folder.name == slug]
    chosen = (exact or folders or [None])[0]
    return str(chosen / "memory" / NOTES_FILE) if chosen else str(fallback)


def _notes_hits(places: list[tuple[str | None, Path]]) -> list[NotesHit]:
    """Existing note files, newest first (search order on a tie), each real file once."""
    found = [(_mtime(path), order, str(path), config_dir) for order, (config_dir, path) in enumerate(places)]
    newest_first = sorted((hit for hit in found if hit[0] is not None), key=lambda hit: (-hit[0], hit[1]))
    seen: set[str] = set()
    unique: list[NotesHit] = []
    for mtime, _order, path, config_dir in newest_first:
        real = os.path.realpath(path)
        if real not in seen:
            seen.add(real)
            unique.append((mtime, path, config_dir))
    return unique


def find_notes(root: str, config_dirs: list[Path], home: Path, own_config_dir: Path) -> dict:
    """Every rotation-notes.md for this project (newest first, each file once) and where to write."""
    root = unicodedata.normalize("NFC", root)
    slug = project_slug(root)
    fallback = fallback_notes_path(root, home)
    per_dir = [(str(folder), _matching_folders(Path(folder) / "projects", slug)) for folder in config_dirs]
    folders = [folder for _, found in per_dir for folder in found]
    base = {"slug": slug, "fallback": str(fallback)}
    if len(slug) > SLUG_MAX_CHARS and len({folder.name.lower() for folder in folders}) >= 2:
        candidates = sorted(str(folder) for folder in folders)
        empty = {"read_paths": [], "notes": [], "write_path": None}
        return {**base, **empty, "result": "ambiguous", "candidates": candidates}
    places = [(config_dir, folder / "memory" / NOTES_FILE) for config_dir, found in per_dir for folder in found]
    hits = _notes_hits([*places, (None, fallback)])
    return {
        **base,
        "result": "found" if hits else "not_found",
        "read_paths": [path for _, path, _ in hits],
        "notes": [{"path": path, "configDir": folder, "mtime": _iso(mtime)} for mtime, path, folder in hits],
        "write_path": _write_path(own_config_dir, slug, fallback),
    }


# --- --handoff-search: recent handoff files that git will not commit ----------------------------


def handoff_candidates(root: str, now: float) -> list[tuple[float, str]]:
    """(mtime, path) of every recent *handoff*.md at depth 5 or less, without node_modules or .git."""
    found: list[tuple[float, str]] = []
    for dirpath, dirnames, filenames in os.walk(root):
        relative = os.path.relpath(dirpath, root)
        dir_depth = 0 if relative == "." else relative.count(os.sep) + 1
        # os.walk reads this list to choose which folders to enter next.
        is_deepest = dir_depth >= HANDOFF_MAX_DEPTH - 1
        dirnames[:] = [] if is_deepest else [name for name in dirnames if name not in HANDOFF_SKIPPED_DIRS]
        for name in filenames:
            if "handoff" not in name.lower() or not name.lower().endswith(".md"):
                continue
            path = os.path.join(dirpath, name)
            mtime = _mtime(Path(path))
            if mtime is not None and now - mtime < HANDOFF_MAX_AGE_SECONDS:
                found.append((mtime, path))
    return found


def is_git_work_tree(root: str, git: GitRunner) -> bool:
    result = git(root, ["rev-parse", "--is-inside-work-tree"])
    return result is not None and result[0] == 0 and result[1].strip() == "true"


def git_root_of(cwd: str, git: GitRunner) -> str | None:
    """The main repository root for cwd, also from inside a linked worktree. None outside git."""
    result = git(cwd, ["rev-parse", "--git-common-dir"])
    if result is None or result[0] != 0 or not result[1].strip():
        return None
    common_dir = Path(os.path.normpath(os.path.join(cwd, result[1].strip())))
    return str(common_dir.parent if common_dir.name == ".git" else common_dir)


def _is_ignored_by_main(main_root: str, path: str, git: GitRunner) -> bool:
    # Real paths on both sides: git reports the main root without symlinks (/private/var on macOS).
    relative = os.path.relpath(os.path.realpath(path), os.path.realpath(main_root))
    result = git(main_root, ["check-ignore", "-q", "--", relative])
    return result is not None and result[0] == 0


def _is_untracked_in_own_worktree(path: str, git: GitRunner) -> bool:
    """True only for exit 1 (not tracked). 0 is tracked; 128 means git failed, which is not safe."""
    result = git(os.path.dirname(path), ["ls-files", "--error-unmatch", "--", os.path.basename(path)])
    return result is not None and result[0] == GIT_EXIT_NO_MATCH


def is_safe_handoff(main_root: str, path: str, git: GitRunner) -> bool:
    return _is_ignored_by_main(main_root, path, git) and _is_untracked_in_own_worktree(path, git)


def search_handoffs(root: str, git: GitRunner, now: float) -> dict:
    """The newest handoff files below the root that git will not commit (at most 3)."""
    if not is_git_work_tree(root, git):
        return {"result": "no_git", "files": []}
    main_root = git_root_of(root, git) or root
    newest_first = sorted(handoff_candidates(root, now), reverse=True)
    safe: Iterator[tuple[float, str]] = (item for item in newest_first if is_safe_handoff(main_root, item[1], git))
    top = list(islice(safe, HANDOFF_MAX_RESULTS))
    return {
        "result": "found" if top else "not_found",
        "files": [{"path": path, "mtime": _iso(mtime)} for mtime, path in top],
    }


# --- --self-check -------------------------------------------------------------------------------


def _parse_pid(raw: str | None) -> int | None:
    return int(raw) if raw and raw.strip().isdigit() else None


def _identity_problems(
    session_id: str, record: dict | None, registry_found: bool, claude_pid: str | None
) -> list[str]:
    problems: list[str] = []
    if not session_id:
        problems.append("CLAUDE_CODE_SESSION_ID is not set, so this session cannot find its own session file.")
    elif record is None and registry_found:
        problems.append(f"No session file in any Claude config folder has this session's id ({session_id}).")
    if record is not None and not record.get("messagingSocketPath"):
        problems.append("This session's file has no messaging socket, so sessions in other config folders cannot message it.")
    if record is not None and not record.get("procStart") and not record.get("procStartFt"):
        problems.append(
            "This session's file has no process start time, so other sessions cannot tell it from a new "
            "process that got the same pid."
        )
    if not claude_pid:
        problems.append("CLAUDE_PID is not set, so this session cannot check its own process.")
    elif _parse_pid(claude_pid) is None:
        problems.append(f"CLAUDE_PID ({claude_pid}) is not a process number.")
    return problems


def _process_findings(record: dict | None, pid: int | None, process_of: ProcessLookup) -> tuple[list[str], list[str]]:
    """(problems, warnings) from comparing the live process with this session's file."""
    if record is None or pid is None:
        return [], []
    state = process_of(pid)
    if not state.is_alive:
        return [f"Process {pid} is not running, so this session's file does not match a live process."], []
    if state.start is None:
        return [], [f"Process {pid} is alive, pid reuse not checked: ps could not read its start time."]
    expected = record.get("procStart")
    if expected and _collapse_spaces(state.start) != _collapse_spaces(expected):
        return [
            f"Process {pid} started at {state.start}, but this session's file says "
            f"{_collapse_spaces(expected)}. The file may belong to an older process."
        ], []
    return [], []


def _context_warnings(
    env: Mapping[str, str], record: dict | None, registry_found: bool, project_root: str | None
) -> list[str]:
    warnings: list[str] = []
    if not registry_found:
        warnings.append(NO_REGISTRY_WARNING)
    if record is not None:
        version = record.get("version")
        unknown = "This session's file does not say which Claude Code version wrote it."
        warnings.append(f"Claude Code version {version} wrote this session's file." if version else unknown)
    if not env.get(AGENT_TEAMS_ENV):
        warnings.append(f"{AGENT_TEAMS_ENV} is not set, so ListAgents and SendMessage by name may be off.")
    if project_root is None:
        warnings.append("This folder is not a git repo, so there is no project root.")
    return warnings


def self_check(
    env: Mapping[str, str], sessions: list[dict], registry_found: bool, platform: str, git_root: str | None,
    process_of: ProcessLookup,
) -> dict:
    """Plain-language problems (failures) and warnings for this session's part in a rotation."""
    session_id = env.get("CLAUDE_CODE_SESSION_ID", "")
    claude_pid = env.get("CLAUDE_PID")
    record = find_self_record(sessions, session_id)
    pid = _parse_pid(claude_pid)
    record_pid = record.get("pid") if record is not None else None
    checked_pid = pid if pid is not None else (record_pid if _is_valid_pid(record_pid) else None)
    process_problems, process_warnings = _process_findings(record, checked_pid, process_of)
    problems = _identity_problems(session_id, record, registry_found, claude_pid) + process_problems
    if platform not in SUPPORTED_PLATFORMS:
        problems.append(f"This platform ({platform}) is not supported. Rotation works on macOS and Linux only.")

    own = (
        {**_view(record), "procStart": record.get("procStart"), "pidDomain": record.get("pidDomain")}
        if record is not None
        else {"sessionId": session_id or None}
    )
    return {
        "ok": not problems,
        "problems": problems,
        "warnings": _context_warnings(env, record, registry_found, git_root) + process_warnings,
        "registry": registry_found,
        "self": {**own, "claudePid": pid},
        "cliVersion": record.get("version") if record is not None else None,
        "platform": platform,
        "projectRoot": git_root,
        "gitRoot": git_root or "none",
    }


def self_check_exit_code(result: dict) -> int:
    """No registry anywhere comes first (4), then any problem (5)."""
    if not result["registry"]:
        return EXIT_NO_REGISTRY
    return EXIT_FOUND if result["ok"] else EXIT_SELF_CHECK_FAILED


# --- Command line -------------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Find live Claude Code sessions and rotation files. Give one mode.")
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("name", nargs="?", help="Session name, e.g. orc or orc-2 (first lookup)")
    modes.add_argument("--session-id", help="Check one known session by its sessionId (every later check)")
    modes.add_argument("--notes", metavar="PROJECT_ROOT", help="Where to read and write rotation-notes.md")
    modes.add_argument("--handoff-dir", metavar="PROJECT_ROOT", help="Create and print the project's handoff folder")
    modes.add_argument("--handoff-search", metavar="PROJECT_ROOT", help="Recent handoff files git will not commit")
    modes.add_argument("--self-check", action="store_true", help="Check that this session can join a rotation")
    parser.add_argument("--project-dir", default=os.getcwd(), help="Project folder for a name lookup (default: cwd)")
    folders_help = "Claude config folders to search (default: $CLAUDE_CONFIG_DIR plus every ~/.claude* folder)"
    parser.add_argument("--config-dirs", nargs="+", type=Path, default=None, help=folders_help)
    return parser


def _print(output: dict) -> None:
    print(json.dumps(output, indent=2))


def _absolute_root(parser: argparse.ArgumentParser, raw: str) -> str:
    if not raw.strip():
        parser.error("the project root is empty")
    return os.path.abspath(os.path.expanduser(raw))


def _run_session_lookup(args: argparse.Namespace, config_dirs: list[Path]) -> int:
    self_session_id = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    self_config_dir = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
    query = args.name if args.name is not None else f"sessionId {args.session_id}"
    if not has_registry(config_dirs):
        result, load_warnings = _empty_result(query, "no_registry", [NO_REGISTRY_WARNING]), []
    else:
        sessions, load_warnings = load_sessions(config_dirs)
        if args.session_id is not None:
            result = find_by_id(args.session_id, sessions, self_config_dir, real_process_state, self_session_id)
        else:
            result = find(
                query=args.name,
                sessions=sessions,
                self_session_id=self_session_id,
                self_config_dir=self_config_dir,
                project_dir=args.project_dir,
                process_of=real_process_state,
            )
    unset = "CLAUDE_CODE_SESSION_ID is not set, so this session was not excluded."
    self_warnings = [] if self_session_id else [unset]
    _print(
        {
            **result,
            "self": {
                "sessionId": self_session_id,
                "account": account_of(self_config_dir),
                "configDir": self_config_dir,
                "socket": os.environ.get("CLAUDE_CODE_MESSAGING_SOCKET"),
            },
            "warnings": self_warnings + load_warnings + result["warnings"],
        }
    )
    exit_codes = {"found": EXIT_FOUND, "no_registry": EXIT_NO_REGISTRY}
    return exit_codes.get(result["result"], EXIT_NOT_FOUND)


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.name is not None and not args.name.strip():
        parser.error("the session name is empty")

    home = Path.home()
    env_config_dir = os.environ.get("CLAUDE_CONFIG_DIR") or None

    if args.notes is not None:
        root = _absolute_root(parser, args.notes)
        own_config_dir = Path(env_config_dir) if env_config_dir else home / ".claude"
        config_dirs = args.config_dirs or candidate_config_dirs(home, env_config_dir)
        result = find_notes(root, config_dirs, home, own_config_dir)
        _print(result)
        exit_codes = {"found": EXIT_FOUND, "ambiguous": EXIT_AMBIGUOUS}
        return exit_codes.get(result["result"], EXIT_NOT_FOUND)

    if args.handoff_dir is not None:
        root = _absolute_root(parser, args.handoff_dir)
        if not os.path.isdir(root):
            parser.error(f"the project root {root} is not a folder")
        folder = make_handoff_dir(root, home, real_git)
        _print({"result": "found", "folder": str(folder)})
        return EXIT_FOUND

    if args.handoff_search is not None:
        root = _absolute_root(parser, args.handoff_search)
        if not os.path.isdir(root):
            parser.error(f"the project root {root} is not a folder")
        result = search_handoffs(root, real_git, time.time())
        _print(result)
        exit_codes = {"found": EXIT_FOUND, "no_git": EXIT_NO_GIT}
        return exit_codes.get(result["result"], EXIT_NOT_FOUND)

    config_dirs = args.config_dirs or default_config_dirs(home, env_config_dir)

    if args.self_check:
        sessions, _ = load_sessions([path for path in config_dirs if (Path(path) / "sessions").is_dir()])
        result = self_check(
            env=os.environ,
            sessions=sessions,
            registry_found=has_registry(config_dirs),
            platform=sys.platform,
            git_root=git_root_of(os.getcwd(), real_git),
            process_of=real_process_state,
        )
        _print(result)
        return self_check_exit_code(result)

    return _run_session_lookup(args, config_dirs)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:  # noqa: BLE001 — report any failure as a readable error, exit 1
        print(json.dumps({"result": "error", "error": f"{type(error).__name__}: {error}"}), file=sys.stderr)
        sys.exit(EXIT_ERROR)
