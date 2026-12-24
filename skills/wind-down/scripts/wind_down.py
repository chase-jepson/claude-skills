#!/usr/bin/env python3
"""Wind-down gate: one state file per run that says whether new work may start.

The model asks this file before every dispatch. A timer, a late callback, or a
compaction summary never decides on its own. Standard library only, Python 3.9+.

Commands (all print JSON):
  arm         start a run for this session: --now | --in 2h | --at 18:00
              [--project-root DIR] [--dir DIR] [--session ID]. Prints the run's `state` path.
  check       --state PATH: may new work start? exit 0 = yes; ANY other exit = no.
  status      --state PATH shows one run; --project-root DIR lists this project's runs.
  advance     --state PATH --to draining | checkpointed | stopped
  reschedule  --state PATH --in/--at/--now --user-instruction "<the user's words>"
  cancel      --state PATH --user-instruction "<the user's words>"
  where       show which checkpoint folder arm would use. Writes nothing.

Exit codes: 0 ok (for check: admission open), 1 error, 2 bad arguments,
3 check: admission closed (also every check that cannot read or save its state),
4 no run found, 5 no durable folder (the gate still works from a temporary folder),
6 this session already has an active run.

--clock ISO overrides "now". Use it only in tests and simulations.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

SCHEMA = 2
PHASES = ["scheduled", "draining", "checkpointed", "stopped"]
ENDED = {"stopped", "cancelled"}
RUN_PREFIX = "wind-down-"
HANDOFF_DIR = ".handoffs"  # in the project; its own .gitignore keeps it out of git
HASH_CHARS = 8
SEARCH_DEPTH = 4
GIT_CHUNK = 200
SESSION_ENV = ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "CODEX_SESSION_ID")
CONFIG_PREFIXES = (".claude", ".codex", ".agents")
HANDOFF_NAME = re.compile(
    r"(handoff|hand-off|kickoff|checkpoint|wind-down|next-session|continue|rotation-state)[^/]*\.md$",
    re.IGNORECASE,
)
PRUNE_DIRS = {".git", "node_modules", ".venv", "venv", "dist", "build", ".next", "target", "__pycache__"}
SKILL_DIR = Path(__file__).resolve().parent.parent
TEMPLATE = SKILL_DIR / "references" / "checkpoint-template.md"
# Paths a run writes, relative to its parent folder. The parent must ignore every one of them.
RUN_PROBES = (f"{RUN_PREFIX}probe/state.json", f"{RUN_PREFIX}probe/checkpoint.md", f"{RUN_PREFIX}probe/reports/r.md")

EXIT_OK, EXIT_ERR, EXIT_ARGS, EXIT_CLOSED, EXIT_NONE, EXIT_NOWHERE, EXIT_ACTIVE = 0, 1, 2, 3, 4, 5, 6


class UsageError(Exception):
    pass


def emit(payload: dict, code: int = EXIT_OK) -> int:
    print(json.dumps(payload, indent=2))
    return code


# ---------- time ----------

def parse_iso(text: str) -> datetime:
    value = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))  # 3.9 does not read "Z"
    return value if value.tzinfo else value.astimezone()


def now_local(clock: str | None) -> tuple[datetime, bool]:
    """The current time, and whether it is a simulated clock."""
    if clock:
        return parse_iso(clock), True
    return datetime.now().astimezone(), False


def localize(naive: datetime, now: datetime, simulated: bool) -> datetime:
    """A local wall-clock time as an aware datetime. Refuses times that do not exist (DST gap)."""
    if simulated:
        return naive.replace(tzinfo=now.tzinfo)
    aware = naive.astimezone()
    if aware.astimezone().replace(tzinfo=None) != naive:
        raise UsageError(f"{naive:%Y-%m-%d %H:%M} does not exist on this computer's clock "
                         "(a daylight-saving change skips it); pick another time")
    return aware


def relabel(moment: datetime, simulated: bool) -> datetime:
    """Show a moment with the local offset in force at that moment (DST-correct)."""
    return moment if simulated else moment.astimezone()


def human(moment: datetime) -> str:
    return moment.strftime("%a %Y-%m-%d %H:%M ") + (moment.tzname() or moment.strftime("UTC%z"))


def tz_label(moment: datetime) -> str:
    name = moment.tzname() or ""
    zone = os.environ.get("TZ", "")
    if "/" not in zone:
        try:
            link = os.readlink("/etc/localtime")
            zone = link.split("zoneinfo/", 1)[1] if "zoneinfo/" in link else ""
        except OSError:
            zone = ""
    if zone:
        return f"{zone} ({name})" if name else zone
    return name or moment.strftime("UTC%z")


DURATION = re.compile(r"(\d+(?:\.\d+)?)\s*(hours|hour|hrs|hr|h|minutes|minute|mins|min|m)(?![a-z])", re.IGNORECASE)


def parse_duration(text: str) -> timedelta:
    parts = DURATION.findall(text)
    leftover = DURATION.sub("", text).replace("and", "").strip(" ,")
    if not parts or leftover:
        raise UsageError(f"cannot read the duration {text!r}; use forms like 2h, 90m, 1h30m")
    total = timedelta()
    for amount, unit in parts:
        hours = unit.lower().startswith("h")
        total += timedelta(hours=float(amount)) if hours else timedelta(minutes=float(amount))
    if total <= timedelta():
        raise UsageError("the duration must be more than zero")
    return total


CLOCK_TIME = re.compile(r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$", re.IGNORECASE)


def parse_at(text: str, now: datetime, simulated: bool = False) -> datetime:
    """An ISO date-time, or a clock time today. A time already past is an error, never a guess."""
    raw = text.strip()
    match = CLOCK_TIME.match(raw)
    if not match:
        try:
            value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError as exc:
            raise UsageError(f"cannot read the time {text!r}; use 18:00, 6pm, or 2026-12-02T18:00") from exc
        value = value if value.tzinfo else localize(value, now, simulated)
        if value <= now:
            raise UsageError(f"{human(value)} is already past")
        return value
    hour, minute, meridiem = int(match.group(1)), int(match.group(2) or 0), (match.group(3) or "").lower()
    if meridiem:
        if not 1 <= hour <= 12:
            raise UsageError(f"bad clock time {text!r}")
        hour = hour % 12 + (12 if meridiem == "pm" else 0)
    if hour > 23 or minute > 59:
        raise UsageError(f"bad clock time {text!r}")
    target = now.replace(tzinfo=None, hour=hour, minute=minute, second=0, microsecond=0)
    candidate = localize(target, now, simulated)
    if candidate <= now:
        tomorrow = localize(target + timedelta(days=1), now, simulated)  # fresh offset for tomorrow's date
        raise UsageError(f"{target:%H:%M} has already passed today; pass a full date-time, "
                         f"for example --at {tomorrow.isoformat(timespec='minutes')}")
    return candidate


# ---------- git ----------

def git(args: list[str], cwd: Path, stdin: str | None = None) -> tuple[int, str]:
    try:
        done = subprocess.run(["git", *args], cwd=str(cwd), input=stdin, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""
    return done.returncode, done.stdout


def ignored_paths(top: Path, rels: list[str]) -> set[str]:
    """Which of these repo-relative paths git ignores. One process per chunk."""
    found: set[str] = set()
    for start in range(0, len(rels), GIT_CHUNK):
        chunk = rels[start:start + GIT_CHUNK]
        _, out = git(["check-ignore", "--stdin"], top, "\n".join(chunk) + "\n")
        found.update(line for line in out.splitlines() if line)
    return found


def tracked_paths(top: Path, rels: list[str]) -> set[str]:
    found: set[str] = set()
    for start in range(0, len(rels), GIT_CHUNK):
        _, out = git(["ls-files", "--", *rels[start:start + GIT_CHUNK]], top)
        found.update(line for line in out.splitlines() if line)
    return found


def nearest_existing(path: Path) -> Path:
    for candidate in [path, *path.parents]:
        if candidate.exists():
            return candidate
    return Path("/")


def repo_top(path: Path) -> Path | None:
    anchor = nearest_existing(path)
    code, top = git(["rev-parse", "--show-toplevel"], anchor if anchor.is_dir() else anchor.parent)
    return Path(top.strip()) if code == 0 and top.strip() else None


def project_root(given: str | None) -> tuple[Path, bool]:
    """The main checkout (also from a linked worktree), or the folder itself without git."""
    start = (Path(given).expanduser() if given else Path.cwd()).resolve()
    code, common = git(["rev-parse", "--path-format=absolute", "--git-common-dir"], start)
    if code == 0 and common.strip():
        common_path = Path(common.strip())
        if common_path.name == ".git":
            return common_path.parent, True
        top = repo_top(start)
        if top:
            return top, True
    return start, False


# ---------- folders ----------

def inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def config_problem(path: Path) -> str | None:
    """Agent config folders (~/.claude*, ~/.codex*, ~/.agents, overrides) never hold handoffs.
    Checked on both the path as written and its resolved target, so symlinks cannot slip past."""
    home = Path(os.path.abspath(Path.home()))
    roots: list[Path] = []
    try:
        roots.extend(entry for entry in home.iterdir() if entry.name.startswith(CONFIG_PREFIXES))
    except OSError:
        pass
    roots.extend(home / prefix for prefix in CONFIG_PREFIXES)
    roots.extend(Path(os.environ[env]).expanduser() for env in ("CLAUDE_CONFIG_DIR", "CODEX_HOME") if os.environ.get(env))
    forms = {Path(os.path.abspath(path)), path.resolve()}
    for root in roots:
        for root_form in {Path(os.path.abspath(root)), root.resolve()}:
            if any(inside(form, root_form) for form in forms):
                return str(root)
    for form in forms:
        for base in {home, home.resolve()}:
            try:
                first = form.relative_to(base).parts[0]
            except (ValueError, IndexError):
                continue
            if first.startswith(CONFIG_PREFIXES):
                return str(base / first)
    return None


def ignores_itself(folder: Path, create: bool) -> bool:
    """The project's own handoff folder brings its .gitignore. True when that file is, or will be, new."""
    ignore = folder / ".gitignore"
    if folder.name != HANDOFF_DIR or ignore.exists():
        return False
    if create:
        try:
            folder.mkdir(parents=True, exist_ok=True)
            ignore.write_text("*\n")
        except OSError:
            pass  # folder_problem reports it as not writable
        return not ignore.exists()
    return True


def folder_problem(folder: Path, create: bool) -> str | None:
    """Why this folder cannot hold wind-down runs, or None. Writes nothing unless create=True."""
    written = Path(os.path.abspath(folder.expanduser()))
    resolved = written.resolve()
    config = config_problem(written)
    if config:
        return f"inside a config folder ({config}); handoffs can name customers and config folders sync"
    top = repo_top(resolved)
    if top:
        rel_dir = os.path.relpath(resolved, top)
        probes = [os.path.normpath(os.path.join(rel_dir, probe)) for probe in RUN_PROBES]
        if not ignores_itself(resolved, create) and not set(probes) <= ignored_paths(top, probes):
            return f"inside the git repo {top} but the files a run writes there are not all ignored; they could be committed"
        if tracked_paths(top, [rel_dir]) and rel_dir != ".":
            return f"git tracks files in {rel_dir}; a handoff there could be committed"
    if not create:
        anchor = nearest_existing(resolved)
        if not os.access(anchor, os.W_OK | os.X_OK):
            return f"not writable ({anchor})"
        return None
    try:
        resolved.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=str(resolved), prefix=".wind-down-probe-"):
            pass
    except OSError as exc:
        return f"not writable ({exc.strerror or exc})"
    return None


def existing_handoff_dirs(root: Path) -> list[Path]:
    """Folders under root that already hold ignored, untracked handoff-like notes, newest first."""
    found: list[tuple[float, str]] = []
    root_depth = len(root.parts)
    for current, dirs, files in os.walk(root):
        here = Path(current)
        depth = len(here.parts) - root_depth
        if depth > 0 and (here / ".git").exists():
            dirs[:] = []  # another checkout or linked worktree: its files belong to its own branch
            continue
        dirs[:] = [d for d in dirs if d not in PRUNE_DIRS and depth < SEARCH_DEPTH]
        for name in files:
            if HANDOFF_NAME.search(name):
                full = here / name
                try:
                    found.append((full.stat().st_mtime, os.path.relpath(full, root)))
                except OSError:
                    continue
    if not found:
        return []
    rels = [rel for _, rel in found]
    keep = ignored_paths(root, rels) - tracked_paths(root, rels)
    folders: list[Path] = []
    for _, rel in sorted(found, reverse=True):
        if rel not in keep:
            continue
        folder = (root / rel).parent
        home = folder.parent if folder.name.startswith(RUN_PREFIX) else folder  # a past run's parent
        if home not in folders:
            folders.append(home)
    return folders


def project_key(root: Path) -> str:
    digest = hashlib.sha256(os.path.realpath(root).encode("utf-8", "surrogateescape")).hexdigest()[:HASH_CHARS]
    return f"{root.name}-{digest}"


def candidate_dirs(root: Path, is_git: bool, explicit: str | None) -> list[tuple[str, Path]]:
    home = Path.home()
    out: list[tuple[str, Path]] = []
    if explicit:
        out.append(("given", Path(explicit).expanduser()))
    if os.path.realpath(root) != os.path.realpath(home):
        out.append(("project-handoffs", root / HANDOFF_DIR))
    if is_git:
        out.extend(("existing-ignored-handoff-folder", d) for d in existing_handoff_dirs(root))
    state_home = Path(os.environ.get("XDG_STATE_HOME") or home / ".local" / "state")
    out.append(("local-state-fallback", state_home / "wind-down" / project_key(root)))
    return out


def choose_dir(root: Path, is_git: bool, explicit: str | None, create: bool) -> tuple[Path | None, str, list[dict]]:
    rejected = []
    for kind, folder in candidate_dirs(root, is_git, explicit):
        problem = folder_problem(folder, create)
        if problem is None:
            return folder.expanduser().resolve(), kind, rejected
        rejected.append({"folder": str(folder), "kind": kind, "problem": problem})
    return None, "", rejected


# ---------- state ----------

def session_id(given: str | None) -> str | None:
    return given or next((os.environ[name] for name in SESSION_ENV if os.environ.get(name)), None)


def load(state_path: Path) -> dict:
    state = json.loads(state_path.read_text())
    if not isinstance(state, dict) or "phase" not in state or "cutoff" not in state:
        raise ValueError("state file is missing phase or cutoff")
    return state


def save(state_path: Path, state: dict) -> None:
    tmp = state_path.with_name(state_path.name + ".tmp")
    tmp.write_text(json.dumps(state, indent=2) + "\n")
    os.replace(tmp, state_path)


def event(state: dict, at: datetime, kind: str, detail: str = "") -> dict:
    entry = {"at": at.isoformat(timespec="seconds"), "event": kind}
    if detail:
        entry["detail"] = detail
    return {**state, "history": [*state.get("history", []), entry]}


def summary(state: dict, state_path: Path, now: datetime) -> dict:
    cutoff = parse_iso(state["cutoff"])
    out = {"state": str(state_path), "checkpoint": state.get("checkpoint"), "durable": state.get("durable", True),
           "session": state.get("session"), "phase": state["phase"], "mode": state.get("mode"),
           "cutoff": state["cutoff"], "cutoff_human": human(cutoff), "frozen_at": state.get("frozen_at"),
           "now": now.isoformat(timespec="seconds")}
    if state["phase"] == "scheduled":
        out["minutes_until_cutoff"] = max(0, int((cutoff - now).total_seconds() // 60))
    return out


def run_folders(root: Path, is_git: bool, explicit: str | None) -> list[Path]:
    folders = [folder.expanduser().resolve() for _, folder in candidate_dirs(root, is_git, explicit)]
    folders.append(Path(tempfile.gettempdir()).resolve() / "wind-down" / project_key(root))
    return [f for f in dict.fromkeys(folders) if f.is_dir() and not config_problem(f)]


def find_runs(root: Path, is_git: bool, explicit: str | None) -> list[dict]:
    """Every run for this project, newest first. Unreadable ones are listed, never skipped silently."""
    runs = []
    for folder in run_folders(root, is_git, explicit):
        for state_path in folder.glob(f"{RUN_PREFIX}*/state.json"):
            try:
                state = load(state_path)
            except (OSError, ValueError) as exc:
                runs.append({"state": str(state_path), "error": f"unreadable: {exc}",
                             "mtime": state_path.stat().st_mtime})
                continue
            if Path(state.get("project_root", "")).resolve() != root.resolve():
                continue
            runs.append({"state": str(state_path), "session": state.get("session"), "phase": state["phase"],
                         "cutoff": state["cutoff"], "mtime": state_path.stat().st_mtime})
    return sorted(runs, key=lambda r: r["mtime"], reverse=True)


def write_checkpoint(run_dir: Path, state: dict, state_path: Path) -> Path:
    checkpoint = run_dir / "checkpoint.md"
    try:
        body = TEMPLATE.read_text()
    except OSError:
        body = "# Wind-down checkpoint\n\n<!-- template missing: fill in by hand -->\n"
    fills = {"{{RUN_ID}}": state["run_id"], "{{STATE_PATH}}": str(state_path),
             "{{PROJECT_ROOT}}": state["project_root"], "{{MODE}}": state["mode"], "{{ARMED_AT}}": state["armed_at"],
             "{{CUTOFF}}": f'{state["cutoff"]} ({human(parse_iso(state["cutoff"]))})', "{{TZ}}": state["timezone"],
             "{{GIT}}": "yes" if state["git"] else "no (skip every Git field)"}
    for key, value in fills.items():
        body = body.replace(key, value)
    checkpoint.write_text(body)
    return checkpoint


# ---------- commands ----------

def cutoff_from(args, now: datetime, simulated: bool) -> datetime:
    if args.now:
        return now
    if args.in_:
        return relabel(now + parse_duration(args.in_), simulated)
    return parse_at(args.at, now, simulated)


def cmd_where(args) -> int:
    root, is_git = project_root(args.project_root)
    folder, kind, rejected = choose_dir(root, is_git, args.dir, create=False)
    return emit({"project_root": str(root), "git": is_git, "folder": str(folder) if folder else None,
                 "kind": kind or None, "rejected": rejected}, EXIT_OK if folder else EXIT_NOWHERE)


def cmd_arm(args) -> int:
    now, simulated = now_local(args.clock)
    root, is_git = project_root(args.project_root)
    session = session_id(args.session)
    cutoff = cutoff_from(args, now, simulated)
    mode = "immediate" if args.now else "delayed"
    if session:
        mine = [r for r in find_runs(root, is_git, args.dir) if r.get("session") == session and r.get("phase") not in ENDED]
        if mine:
            return emit({"error": "this session already has an active wind-down run; use reschedule or cancel "
                                  "with its --state path, quoting the user's new instruction",
                         "state": mine[0]["state"], "phase": mine[0]["phase"], "cutoff": mine[0]["cutoff"]}, EXIT_ACTIVE)
    folder, kind, rejected = choose_dir(root, is_git, args.dir, create=True)
    durable = folder is not None
    if not durable:
        folder, kind = Path(tempfile.gettempdir()).resolve() / "wind-down" / project_key(root), "temporary"
    run_id = f"{now:%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
    stamp = now.isoformat(timespec="seconds")
    state = {"schema": SCHEMA, "run_id": run_id, "session": session, "project_root": str(root), "git": is_git,
             "durable": durable, "mode": mode, "phase": "draining" if mode == "immediate" else "scheduled",
             "armed_at": stamp, "cutoff": cutoff.isoformat(timespec="seconds"), "timezone": tz_label(cutoff),
             "frozen_at": stamp if mode == "immediate" else None,
             "freeze_noticed_at": stamp if mode == "immediate" else None, "checkpoint": None, "history": []}
    state = event(state, now, "armed", f"{mode}; cutoff {state['cutoff']}")
    if mode == "immediate":
        state = event(state, now, "frozen", "immediate wind-down: admission closed now")
    run_dir = folder / f"{RUN_PREFIX}{run_id}"
    try:
        (run_dir / "reports").mkdir(parents=True, exist_ok=True)
        state_path = run_dir / "state.json"
        state = {**state, "checkpoint": str(run_dir / "checkpoint.md")}
        save(state_path, state)
        write_checkpoint(run_dir, state, state_path)
    except OSError as exc:
        return emit({"error": f"could not save the gate anywhere ({exc}); keep the cutoff in your task list, "
                              "compare times with `date` before every dispatch, and put the minimum inline "
                              "in the kickoff", "unsaved_state": state, "rejected": rejected}, EXIT_NOWHERE)
    payload = {**summary(state, state_path, now), "folder_kind": kind, "reports_dir": str(run_dir / "reports"),
               "admission": "closed" if mode == "immediate" else "open", "rejected": rejected}
    if not durable:
        payload["note"] = ("no durable folder: the gate works from this temporary folder, which a reboot can "
                           "clear. Say in the kickoff that nothing durable was saved and put the minimum inline.")
    return emit(payload, EXIT_OK if durable else EXIT_NOWHERE)


def cmd_check(args) -> int:
    """Fail closed: anything unexpected answers 'closed', never 'open'."""
    try:
        now, _ = now_local(args.clock)
        state_path = Path(args.state).expanduser()
        state = load(state_path)
        cutoff = parse_iso(state["cutoff"])
    except Exception as exc:  # noqa: BLE001 — any doubt closes the gate
        return emit({"admission": "closed", "error": f"cannot read the gate ({type(exc).__name__}: {exc})",
                     "note": "fail-safe: start nothing new until the gate is readable again"}, EXIT_CLOSED)
    phase = state["phase"]
    if phase == "cancelled":
        return emit({**summary(state, state_path, now), "admission": "open",
                     "note": "this wind-down was cancelled by the user; it no longer limits work"}, EXIT_OK)
    if phase == "scheduled" and now < cutoff:
        return emit({**summary(state, state_path, now), "admission": "open"}, EXIT_OK)
    just_frozen = phase == "scheduled"
    warning = None
    if just_frozen:
        state = event({**state, "phase": "draining", "frozen_at": state["cutoff"],
                       "freeze_noticed_at": now.isoformat(timespec="seconds")},
                      now, "frozen", "cutoff reached; admission closed at the cutoff instant")
        try:
            save(state_path, state)
        except OSError as exc:
            warning = f"could not record the freeze ({exc}); admission is closed anyway"
    payload = {**summary(state, state_path, now), "admission": "closed", "just_frozen": just_frozen,
               "note": ("stopped: the kickoff was delivered. Only a new user instruction can resume work."
                        if state["phase"] == "stopped" else
                        "closed: start no new agent, review, fix, or development step. "
                        "Only assignments already running may finish.")}
    if warning:
        payload["warning"] = warning
    return emit(payload, EXIT_CLOSED)


def cmd_status(args) -> int:
    now, _ = now_local(args.clock)
    if args.state:
        state_path = Path(args.state).expanduser()
        state = load(state_path)
        return emit({**summary(state, state_path, now), "history": state.get("history", [])})
    root, is_git = project_root(args.project_root)
    runs = [{k: v for k, v in r.items() if k != "mtime"} for r in find_runs(root, is_git, args.dir)]
    if not runs:
        return emit({"error": f"no wind-down run found for {root}"}, EXIT_NONE)
    return emit({"project_root": str(root), "this_session": session_id(None), "runs": runs,
                 "note": "your run is the one with your session id, or the newest you armed"})


def cmd_advance(args) -> int:
    now, _ = now_local(args.clock)
    state_path = Path(args.state).expanduser()
    state = load(state_path)
    current, target = state["phase"], args.to
    if current == "cancelled":
        raise UsageError("this run was cancelled; arm a new one if the user asks again")
    if PHASES.index(target) < PHASES.index(current):
        raise UsageError(f"cannot move back from {current} to {target}; only a user instruction "
                         "(reschedule or cancel) reopens work")
    if target == current:
        return emit({**summary(state, state_path, now), "note": "already there"})
    if current == "scheduled":
        stamp = now.isoformat(timespec="seconds")
        earlier = now < parse_iso(state["cutoff"])
        state = event({**state, "frozen_at": stamp, "freeze_noticed_at": stamp,
                       "cutoff": stamp if earlier else state["cutoff"]}, now, "frozen",
                      args.reason or "admission closed early")
    state = event({**state, "phase": target}, now, f"advanced-to-{target}", args.reason or "")
    save(state_path, state)
    return emit(summary(state, state_path, now))


def require_instruction(args) -> str:
    text = (args.user_instruction or "").strip()
    if not text:
        raise UsageError("--user-instruction is required: quote the user's new instruction. "
                         "A timer, callback, or summary can never move or cancel the cutoff.")
    return text


def cmd_reschedule(args) -> int:
    now, simulated = now_local(args.clock)
    instruction = require_instruction(args)
    state_path = Path(args.state).expanduser()
    state = load(state_path)
    if state["phase"] == "cancelled":
        raise UsageError("this run was cancelled; arm a new one instead")
    cutoff = cutoff_from(args, now, simulated)
    immediate = cutoff <= now
    stamp = now.isoformat(timespec="seconds")
    state = event({**state, "cutoff": cutoff.isoformat(timespec="seconds"),
                   "phase": "draining" if immediate else "scheduled", "mode": "immediate" if immediate else "delayed",
                   "frozen_at": stamp if immediate else None, "freeze_noticed_at": stamp if immediate else None},
                  now, "rescheduled", f"user: {instruction}")
    save(state_path, state)
    return emit({**summary(state, state_path, now), "admission": "closed" if immediate else "open"})


def cmd_cancel(args) -> int:
    now, _ = now_local(args.clock)
    instruction = require_instruction(args)
    state_path = Path(args.state).expanduser()
    state = event({**load(state_path), "phase": "cancelled"}, now, "cancelled", f"user: {instruction}")
    save(state_path, state)
    return emit({**summary(state, state_path, now), "note": "cancelled: the gate no longer limits work"})


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = top.add_subparsers(dest="command", required=True)

    def add(name: str, func, help_text: str, state: str = "none", project: bool = False) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--clock", help="ISO time to use as now (tests and simulations only)")
        if state != "none":
            p.add_argument("--state", required=(state == "required"), help="the run's state.json (printed by arm)")
        if project:
            p.add_argument("--project-root", help="project folder (default: current folder)")
            p.add_argument("--dir", help="checkpoint folder the project or user named")
        p.set_defaults(func=func)
        return p

    def timing(p: argparse.ArgumentParser) -> argparse.ArgumentParser:
        group = p.add_mutually_exclusive_group(required=True)
        group.add_argument("--now", action="store_true", help="close admission now")
        group.add_argument("--in", dest="in_", help="close admission after a duration: 2h, 90m, 1h30m")
        group.add_argument("--at", help="close admission at a time: 18:00, 6pm, or an ISO date-time")
        return p

    arm = timing(add("arm", cmd_arm, "start a wind-down run for this session", project=True))
    arm.add_argument("--session", help="session id (default: from the host's environment, if it sets one)")
    add("check", cmd_check, "may new work start?", state="required")
    add("status", cmd_status, "show a run, or list this project's runs", state="optional", project=True)
    adv = add("advance", cmd_advance, "move the run forward", state="required")
    adv.add_argument("--to", required=True, choices=PHASES[1:])
    adv.add_argument("--reason")
    res = timing(add("reschedule", cmd_reschedule, "move the cutoff on a new user instruction", state="required"))
    res.add_argument("--user-instruction", required=True)
    can = add("cancel", cmd_cancel, "end the run on a new user instruction", state="required")
    can.add_argument("--user-instruction", required=True)
    add("where", cmd_where, "show the checkpoint folder arm would use (writes nothing)", project=True)
    return top


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.func(args)
    except UsageError as exc:
        return emit({"error": str(exc)}, EXIT_ARGS)
    except (OSError, ValueError, KeyError) as exc:
        return emit({"error": f"{type(exc).__name__}: {exc}"}, EXIT_ERR)


if __name__ == "__main__":
    sys.exit(main())
