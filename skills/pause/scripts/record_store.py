"""Record storage for the pause skill: locations, git snapshot, the record file, and its lock.

Standard library only. Python 3.9 or newer. pause_record.py holds the subcommands and the CLI.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows: fall back to an exclusive-create lock file
    fcntl = None

SCHEMA_VERSION = 1
EXIT_OK, EXIT_ERROR, EXIT_BAD_INPUT, EXIT_REFUSED, EXIT_EARLY = 0, 1, 2, 3, 4
SESSION_ENV_VARS = ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "CODEX_SESSION_ID")
CONFIG_ENV_VARS = ("CLAUDE_CONFIG_DIR", "CODEX_HOME")
CONFIG_DIR_PREFIXES = (".claude", ".codex", ".agents")
HANDOFF_FOLDER = ".handoffs"
STATE_FOLDER = "claude-handoffs"
PROJECT_HASH_CHARS = 8
GIT_TIMEOUT_SECONDS = 10
MAX_DIRTY_LINES = 40
MAX_WORKTREES = 20
MAX_HISTORY_LINES = 30
MAX_SUPERSEDED_PLANS = 5
LOCK_WAIT_SECONDS = 5.0
STALE_LOCK_SECONDS = 60.0
EARLY_TOLERANCE_SECONDS = 0
LIVE_PLAN_STATUSES = ("pending-schedule", "scheduled")
PAUSED_STATUSES = ("paused-config-pending", "paused-manual", "paused-auto", "paused-remind")
STATE_BEGIN, STATE_END = "<!-- pause:state:begin -->", "<!-- pause:state:end -->"
SNAP_BEGIN, SNAP_END = "<!-- pause:snapshot:begin -->", "<!-- pause:snapshot:end -->"
HIST_BEGIN, HIST_END = "<!-- pause:history:begin -->", "<!-- pause:history:end -->"
FILL_SECTIONS = {
    "objective": "Objective",
    "task_phase": "Current task and phase",
    "last_verified": "Last verified step",
    "dirty_work": "Dirty work and owners",
    "agents": "Agents, jobs, and processes",
    "next_action": "Next action",
    "fences": "Fences, cap, and approvals",
    "open_questions": "Open questions",
}
RECOVERY_ONLY_KEYS = ("cap", "hold_questions")
RECOVERY_FIELDS = ("task_phase", "next_action", "cap", "fences", "hold_questions")
STATE_RE = re.compile(re.escape(STATE_BEGIN) + r"\s*```json\n(.*?)\n```\s*" + re.escape(STATE_END), re.S)


class PauseError(Exception):
    def __init__(self, message: str, code: int = EXIT_ERROR, **extra):
        super().__init__(message)
        self.code = code
        self.extra = extra


# --------------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------------


def now_local() -> datetime:
    return datetime.now().astimezone()


def iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def detect_session(explicit: str | None) -> str | None:
    if explicit:
        return explicit
    for name in SESSION_ENV_VARS:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return None


def detect_host() -> str:
    if os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("CLAUDECODE"):
        return "claude-code"
    if any(os.environ.get(name) for name in ("CODEX_THREAD_ID", "CODEX_SESSION_ID", "CODEX_HOME")):
        return "codex"
    return "unknown"


def config_label() -> str | None:
    """The config folder's name only. A label is not an account and says nothing about usage pools."""
    for name in CONFIG_ENV_VARS:
        value = os.environ.get(name, "").strip()
        if value:
            return Path(value).name
    return None


def safe_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-") or "session"


def git(cwd: Path, *args: str) -> tuple[int, str] | None:
    try:
        done = subprocess.run(
            ["git", "-C", str(cwd), *args],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.returncode, done.stdout


def git_out(cwd: Path, *args: str) -> str | None:
    result = git(cwd, *args)
    if result is None or result[0] != 0:
        return None
    return result[1].strip()


def main_repo_root(cwd: Path) -> Path | None:
    """The main repository root, also from inside a linked worktree. None outside git."""
    common = git_out(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not common:
        return None
    common_path = Path(common)
    return common_path.parent if common_path.name == ".git" else common_path


def project_folder(root: Path, home: Path) -> Path:
    """<project>/.handoffs. A home or agent config folder is no project: those use ~/.local/state."""
    if os.path.realpath(str(root)) != os.path.realpath(str(home)) and not inside_config_dir(root, home):
        return root / HANDOFF_FOLDER
    real_root = os.path.realpath(str(root)).encode("utf-8", "surrogateescape")
    digest = hashlib.sha256(real_root).hexdigest()[:PROJECT_HASH_CHARS]
    return home / ".local" / "state" / STATE_FOLDER / f"{root.name}-{digest}"


def ignore_in_git(folder: Path) -> None:
    """A .gitignore of its own keeps the project's handoff folder out of git, whatever the project ignores."""
    if folder.name != HANDOFF_FOLDER:
        return
    try:
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        ignore = folder / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*\n", encoding="utf-8")
    except OSError as error:
        raise PauseError(f"could not write in {folder}: {error}. No durable file was saved.")


def inside_config_dir(path: Path, home: Path) -> bool:
    try:
        relative = Path(os.path.realpath(str(path))).relative_to(os.path.realpath(str(home)))
    except ValueError:
        return False
    return bool(relative.parts) and relative.parts[0].casefold().startswith(CONFIG_DIR_PREFIXES)


def check_location(record: Path, home: Path, chosen: bool) -> str | None:
    """Refuse a config-folder location, and a git-tracked one. A folder the agent chose (`chosen`)
    inside a work tree must also be git-ignored. The default location only gets a warning
    when git does not ignore it, so a pause can still save.
    """
    if inside_config_dir(record, home):
        raise PauseError(
            f"{record} is inside an agent config folder; omit --dir/--record to use the default location",
            EXIT_BAD_INPUT,
        )
    folder = record.parent
    probe = folder if folder.exists() else next((p for p in folder.parents if p.exists()), None)
    if probe is None or git_out(probe, "rev-parse", "--is-inside-work-tree") != "true":
        return None
    tracked = git(probe, "ls-files", "--error-unmatch", "--", str(record))
    if tracked is not None and tracked[0] == 0:
        raise PauseError(f"{record} is tracked by git; choose another location", EXIT_BAD_INPUT)
    ignored = git(probe, "check-ignore", "-q", "--", str(record))
    if ignored is not None and ignored[0] == 0:
        return None
    if chosen:
        raise PauseError(
            f"{record} is inside a git work tree and is not git-ignored; omit --dir to use the default location",
            EXIT_BAD_INPUT,
        )
    return f"{record} sits inside a git work tree and is not ignored. Do not commit it; it can name customers."


# --------------------------------------------------------------------------------------------
# Snapshot
# --------------------------------------------------------------------------------------------


def take_snapshot(project: Path) -> dict:
    snap: dict = {"taken_at": iso(now_local()), "cwd": str(project), "git": None}
    top = git_out(project, "rev-parse", "--show-toplevel")
    if not top:
        return snap
    dirty = dirty_entries(project)
    worktrees = []
    listing = git_out(project, "worktree", "list", "--porcelain") or ""
    for block in listing.split("\n\n")[:MAX_WORKTREES]:
        fields = dict(line.split(" ", 1) for line in block.splitlines() if " " in line)
        if "worktree" in fields:
            path = fields["worktree"]
            same = os.path.realpath(path) == os.path.realpath(top)
            entries = dirty if same else dirty_entries(Path(path))
            worktrees.append(
                {
                    "path": path,
                    "branch": fields.get("branch", "(detached)").replace("refs/heads/", ""),
                    "head": fields.get("HEAD", "")[:12],
                    "dirty_count": None if entries is None else len(entries),
                    "dirty": (entries or [])[:MAX_DIRTY_LINES],
                }
            )
    snap["git"] = {
        "toplevel": top,
        "branch": git_out(project, "rev-parse", "--abbrev-ref", "HEAD"),
        "head": git_out(project, "rev-parse", "--short=12", "HEAD"),
        "dirty_count": None if dirty is None else len(dirty),
        "dirty": (dirty or [])[:MAX_DIRTY_LINES],
        "worktrees": worktrees,
        "worktree_dirty_count": sum_known(
            w["dirty_count"] for w in worktrees if os.path.realpath(w["path"]) != os.path.realpath(top)
        ),
    }
    return snap


def sum_known(counts) -> int | None:
    values = list(counts)
    return None if any(v is None for v in values) else sum(values)


def dirty_entries(folder: Path) -> list[str] | None:
    """Uncommitted and untracked entries, or None when git status failed (unknown, not clean)."""
    status = git(folder, "status", "--porcelain=v1", "--untracked-files=all")
    return status[1].splitlines() if status and status[0] == 0 else None


def render_snapshot(snap: dict, generation: int) -> str:
    lines = [f"Taken {snap['taken_at']} (generation {generation}) in `{snap['cwd']}`."]
    info = snap.get("git")
    if not info:
        lines.append("- Not a git work tree. No branch or dirty-file facts were recorded.")
        return "\n".join(lines)
    lines.append(f"- Branch `{info['branch']}` at `{info['head']}` in `{info['toplevel']}`.")
    if info["dirty_count"] is None:
        lines.append("- Uncommitted entries: unknown (git status failed). Assume there is work to preserve.")
    else:
        lines.append(f"- Uncommitted or untracked entries: {info['dirty_count']}. Preserve them; do not reset, clean, or stash.")
    lines.extend(f"  - `{entry}`" for entry in info["dirty"])
    if (info["dirty_count"] or 0) > len(info["dirty"]):
        lines.append(f"  - … {info['dirty_count'] - len(info['dirty'])} more (run `git status`).")
    others = [w for w in info["worktrees"] if os.path.realpath(w["path"]) != os.path.realpath(info["toplevel"])]
    if others:
        lines.append("- Other worktrees (preserve their uncommitted work too):")
    for tree in others:
        count = "unknown (git status failed)" if tree["dirty_count"] is None else tree["dirty_count"]
        lines.append(f"  - `{tree['path']}` on `{tree['branch']}` at `{tree['head']}`: {count} uncommitted or untracked")
        lines.extend(f"    - `{entry}`" for entry in tree["dirty"])
        if (tree["dirty_count"] or 0) > len(tree["dirty"]):
            lines.append(f"    - … {tree['dirty_count'] - len(tree['dirty'])} more")
    return "\n".join(lines)


# --------------------------------------------------------------------------------------------
# Record file
# --------------------------------------------------------------------------------------------


def recovery_text(record: Path, recovery: dict) -> str:
    def field(key: str) -> str:
        return (recovery.get(key) or "unknown").rstrip(". ") or "unknown"

    return (
        "Paste this into this session or a new one (Claude or Codex) to resume:\n\n"
        f"> Resume the paused work recorded in `{record}`. Read that file in full before any action. If the "
        "`pause` skill is installed, follow its `references/resume.md`; otherwise follow \"Resume checks\" in "
        f"the record. Phase: {field('task_phase')}. Next authorized action: {field('next_action')}. "
        f"Cap: {field('cap')}. Fences: {field('fences')}. Hold questions: {field('hold_questions')}."
    )


def new_record_text(record: Path, state: dict, snapshot_md: str, history_line: str) -> str:
    project = Path(state["project_root"]).name
    return f"""# Pause record: {project} / session {state['session']}

Read this whole file before resuming. It is a snapshot from the pause, not proof of the current
state. `scripts/pause_record.py` in the `pause` skill owns the state block, the snapshot, and the
history. Fill in the other sections. Write `unknown` rather than guess.

{STATE_BEGIN}
```json
{json.dumps(state, indent=2)}
```
{STATE_END}

## Recovery prompt

{recovery_text(record, {})}

## Objective

unknown

## Current task and phase

unknown

## Last verified step

unknown (say what is proven, what is interrupted, and what is not yet checked)

## Dirty work and owners

unknown (see the snapshot below; name who owns each change)

## Agents, jobs, and processes

unknown (id, owner, worktree/branch, task, report path, stop status: stopped / stop unconfirmed /
still running by choice)

## Next action

unknown

## Fences, cap, and approvals

unknown (copy the user's current rules word for word; mark day-scoped approvals as spent)

## Open questions

none recorded

## Resume checks

1. For a timer, verify the event, session, scheduler ID and plan per the installed pause skill's `references/resume.md` before `wake`. Without verification stay paused. For a manual resume use `resume` when installed. Stop if it refuses.
2. Compare git state with the snapshot. Never reset, clean, or stash someone else's changes.
3. Confirm lane ownership and that the previous worker and its writing jobs stopped before restarting. Hold unresolved lanes.
4. If a check or proof was interrupted, treat it as not run. Restore any deliberate test break first.
5. Re-check remote or code-host facts before any write. Keep the cap and fences above.
6. Do the next authorized action once. A reminder plan does not authorize work.

## Snapshot at pause

{SNAP_BEGIN}
{snapshot_md}
{SNAP_END}

## History

{HIST_BEGIN}
{history_line}
{HIST_END}
"""


def read_record(record: Path) -> tuple[str, dict]:
    try:
        text = record.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise PauseError(f"no pause record at {record}", EXIT_BAD_INPUT)
    match = STATE_RE.search(text)
    if not match:
        raise PauseError(f"{record} is damaged: its state block is missing. Nothing was changed.")
    try:
        state = json.loads(match.group(1))
    except json.JSONDecodeError as error:
        raise PauseError(f"{record} is damaged: the state block is not valid JSON ({error}). Nothing was changed.")
    return text, state


def replace_between(text: str, begin: str, end: str, body: str) -> str:
    start, stop = text.find(begin), text.find(end)
    if start < 0 or stop < start:
        raise PauseError(f"record is damaged: marker {begin} is missing. Nothing was changed.")
    return text[: start + len(begin)] + "\n" + body + "\n" + text[stop:]


def history_body(text: str, line: str) -> str:
    start, stop = text.find(HIST_BEGIN), text.find(HIST_END)
    old = text[start + len(HIST_BEGIN) : stop].strip().splitlines() if 0 <= start < stop else []
    return "\n".join([*old, line][-MAX_HISTORY_LINES:])


def update_text(text: str, state: dict, history_line: str, snapshot_md: str | None = None) -> str:
    text = replace_between(text, STATE_BEGIN, STATE_END, "```json\n" + json.dumps(state, indent=2) + "\n```")
    if snapshot_md is not None:
        text = replace_between(text, SNAP_BEGIN, SNAP_END, snapshot_md)
    return replace_between(text, HIST_BEGIN, HIST_END, history_body(text, history_line))


def write_atomic(record: Path, text: str) -> None:
    try:
        record.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temp = record.with_name(f".{record.name}.{os.getpid()}.tmp")
        temp.write_text(text, encoding="utf-8")
        os.replace(temp, record)
    except OSError as error:
        raise PauseError(f"could not write the pause record at {record}: {error}. No durable file was saved.")


@contextmanager
def locked(record: Path):
    lock = record.with_name(record.name + ".lock")
    deadline = time.monotonic() + LOCK_WAIT_SECONDS
    try:
        record.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        handle = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600) if fcntl else None
    except OSError as error:
        raise PauseError(f"could not lock {record}: {error}. No durable file was saved.")
    if fcntl is None:
        with _exclusive_file_lock(lock, deadline):
            yield
        return
    try:
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    raise PauseError(f"{record} is locked by another pause_record call; try again once")
                time.sleep(0.05)
        yield
    finally:
        os.close(handle)


@contextmanager
def _exclusive_file_lock(lock: Path, deadline: float):
    """Fallback where flock is missing. A lock older than STALE_LOCK_SECONDS is treated as abandoned."""
    while True:
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            break
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > STALE_LOCK_SECONDS:
                    lock.unlink()
                    continue
            except FileNotFoundError:
                continue
            if time.monotonic() > deadline:
                raise PauseError(f"{lock} is held by another pause_record call; try again once")
            time.sleep(0.05)
    try:
        yield
    finally:
        try:
            lock.unlink()
        except FileNotFoundError:
            pass


def history(event: str, generation: int) -> str:
    return f"- {iso(now_local())} — generation {generation}: {event}"


