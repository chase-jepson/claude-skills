#!/usr/bin/env python3
"""Pause record helper for the `pause` skill. Standard library only. Python 3.9 or newer.

One record per session. It holds a JSON state block that this script owns, plus plain sections
that the agent fills in. The "generation" goes up at every pause. A resume plan gets an id tied to
its generation, so a timer from an older pause or an older plan can never resume work.

Subcommands (each prints one JSON object):
  begin   [--record PATH | --dir DIR] [--session ID] [--project DIR]
  fill    --record PATH  < JSON object on stdin (see FILL_SECTIONS)
  plan    --record PATH --generation N --mode manual|auto|remind [--at ISO] [--tz NAME]
          [--time-source user|readout] [--trigger TEXT]
  attach  --record PATH --plan-id ID --scheduler NAME [--scheduler-id ID] [--lifetime TEXT]
  wake    --record PATH --plan-id ID [--session ID]
  resume  --record PATH [--session ID]
  status  [--record PATH | --project DIR]

Exit codes: 0 ok, 1 error (nothing changed), 2 bad input, 3 refused (stale, superseded, duplicate,
or already claimed), 4 timer fired early (plan kept; re-arm it).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import sys
from datetime import datetime, timedelta
from pathlib import Path

# Import the sibling module by real path, so this works through a symlink and under `python3 -I`.
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

from record_store import (  # noqa: E402
    EARLY_TOLERANCE_SECONDS,
    EXIT_BAD_INPUT,
    EXIT_EARLY,
    EXIT_OK,
    EXIT_REFUSED,
    FILL_SECTIONS,
    LIVE_PLAN_STATUSES,
    MAX_SUPERSEDED_PLANS,
    PAUSED_STATUSES,
    PauseError,
    RECOVERY_FIELDS,
    RECOVERY_ONLY_KEYS,
    SCHEMA_VERSION,
    check_location,
    ignore_in_git,
    config_label,
    detect_host,
    detect_session,
    history,
    iso,
    locked,
    main_repo_root,
    new_record_text,
    now_local,
    project_folder,
    read_record,
    recovery_text,
    render_snapshot,
    safe_name,
    take_snapshot,
    update_text,
    write_atomic,
)


# --------------------------------------------------------------------------------------------
# Subcommands
# --------------------------------------------------------------------------------------------


def resolve_record(args, home: Path, session: str | None) -> tuple[Path, Path, list[str]]:
    project = Path(args.project or os.getcwd()).resolve()
    root = main_repo_root(project) or project
    warnings = []
    if getattr(args, "record", None):
        return Path(args.record).expanduser().resolve(), root, warnings
    name = session
    if not name:
        name = "unnamed-" + now_local().strftime("%Y%m%d-%H%M%S")
        warnings.append(
            "No session id was found. Pass --record with this path on every later call, "
            "so a repeated pause updates this record instead of making a new one."
        )
    folder = Path(args.dir).expanduser().resolve() if args.dir else project_folder(root, home)
    return folder / f"pause-{safe_name(name)}.md", root, warnings


def cmd_begin(args, home: Path) -> dict:
    session = detect_session(args.session)
    record, root, warnings = resolve_record(args, home, session)
    if not args.dir and not getattr(args, "record", None):
        ignore_in_git(record.parent)
    note = check_location(record, home, chosen=bool(args.dir))
    if note:
        warnings.append(note)
    project = Path(args.project or os.getcwd()).resolve()
    snap = take_snapshot(project)
    with locked(record):
        superseded = None
        if record.exists():
            text, state = read_record(record)
            if session and state.get("session") not in (session, None):
                warnings.append(f"This record belonged to session {state.get('session')}; this pause takes it over.")
            plan = state.get("plan")
            if plan and plan.get("status") in LIVE_PLAN_STATUSES:
                plan = {**plan, "status": "superseded", "superseded_at": iso(now_local())}
                superseded = plan
            older = list(state.get("superseded_plans") or [])
            if plan:
                older = (older + [plan])[-MAX_SUPERSEDED_PLANS:]
            generation = int(state.get("generation", 0)) + 1
            state = {
                **state,
                "session": session or state.get("session"),
                "host": detect_host(),
                "config_label": config_label(),
                "generation": generation,
                "status": "paused-config-pending",
                "paused_at": iso(now_local()),
                "plan": None,
                "superseded_plans": older,
                "claim": None,
            }
            event = "paused again; earlier plan superseded" if superseded else "paused again"
            text = update_text(text, state, history(event + "; resume plan pending", generation), render_snapshot(snap, generation))
        else:
            generation = 1
            state = {
                "schema": SCHEMA_VERSION,
                "session": session,
                "host": detect_host(),
                "config_label": config_label(),
                "project_root": str(root),
                "generation": generation,
                "status": "paused-config-pending",
                "paused_at": iso(now_local()),
                "plan": None,
                "superseded_plans": [],
                "claim": None,
            }
            text = new_record_text(
                record, state, render_snapshot(snap, generation), history("paused; resume plan pending", generation)
            )
        write_atomic(record, text)
    result = {
        "ok": True,
        "record": str(record),
        "generation": generation,
        "status": state["status"],
        "dirty_count": (snap.get("git") or {}).get("dirty_count"),
        "worktree_dirty_count": (snap.get("git") or {}).get("worktree_dirty_count"),
        "superseded_plan": superseded,
        "fill_keys": [*FILL_SECTIONS, *RECOVERY_ONLY_KEYS],
        "warnings": warnings,
    }
    if superseded and superseded.get("scheduler_id"):
        result["cancel_now"] = {
            "scheduler": superseded.get("scheduler"),
            "scheduler_id": superseded["scheduler_id"],
            "note": "Delete this timer now if this host owns it. The record already blocks it if it fires.",
        }
    return result


def clean(text: str) -> str:
    """Neutralize the record's own markers inside agent text."""
    return text.replace("<!--", "<!- -")


def check_value(key: str, value) -> None:
    items = value if isinstance(value, list) else [value]
    if not all(isinstance(item, str) for item in items):
        raise PauseError(f"fill value for {key!r} must be a string or a list of strings", EXIT_BAD_INPUT)


def render_value(value) -> str:
    items = value if isinstance(value, list) else [value]
    lines = [f"- {clean(item)}" for item in items] if isinstance(value, list) else [clean(value)]
    text = "\n".join(lines).strip() or "unknown"
    # A value must not open a new section of the record.
    return "\n".join("  " + line if line.startswith("#") else line for line in text.splitlines())


def flat(value) -> str:
    """One line for the recovery prompt: no newlines, so no value can open a new section."""
    items = value if isinstance(value, list) else [value]
    return "; ".join(" ".join(clean(str(item)).split()) for item in items)


def replace_section(text: str, heading: str, body: str) -> str:
    marker = f"\n## {heading}\n\n"
    start = text.find(marker)
    if start < 0:
        raise PauseError(f"record is damaged: section '{heading}' is missing. Nothing was changed.")
    body_start = start + len(marker)
    end = text.find("\n## ", body_start)
    end = len(text) if end < 0 else end
    return text[:body_start] + body.rstrip() + "\n" + text[end:]


def cmd_fill(args, home: Path) -> dict:
    record = Path(args.record).expanduser().resolve()
    try:
        data = json.loads(sys.stdin.read())
    except json.JSONDecodeError as error:
        raise PauseError(f"fill needs one JSON object on stdin: {error}", EXIT_BAD_INPUT)
    if not isinstance(data, dict) or not data:
        raise PauseError("fill needs one non-empty JSON object on stdin", EXIT_BAD_INPUT)
    allowed = (*FILL_SECTIONS, *RECOVERY_ONLY_KEYS)
    unknown = sorted(set(data) - set(allowed))
    if unknown:
        raise PauseError(f"unknown fill keys {unknown}; allowed: {list(allowed)}", EXIT_BAD_INPUT)
    for key, value in data.items():
        check_value(key, value)
    with locked(record):
        text, state = read_record(record)
        for key, heading in FILL_SECTIONS.items():
            if key in data:
                text = replace_section(text, heading, render_value(data[key]))
        recovery = {**(state.get("recovery") or {}), **{k: flat(data[k]) for k in RECOVERY_FIELDS if k in data}}
        state = {**state, "recovery": recovery}
        text = replace_section(text, "Recovery prompt", recovery_text(record, recovery))
        write_atomic(record, update_text(text, state, history("record filled: " + ", ".join(sorted(data)), int(state["generation"]))))
    return {"ok": True, "record": str(record), "filled": sorted(data)}


def parse_when(raw: str) -> datetime:
    text = raw.strip().replace(" ", "T", 1)
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    text = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", text)  # -0600 -> -06:00
    # Python 3.9 needs three or six fractional digits. Never round a confirmed time down.
    fraction = re.search(r"[.,](\d+)(?=[+-])", text)
    if fraction:
        digits = fraction.group(1)
        text = text[:fraction.start()] + "." + digits[:6].ljust(6, "0") + text[fraction.end():]
    try:
        moment = datetime.fromisoformat(text)
        if fraction and digits[6:].strip("0"):
            moment += timedelta(microseconds=1)
    except (ValueError, OverflowError):
        raise PauseError(f"--at {raw!r} is not an ISO 8601 date-time", EXIT_BAD_INPUT)
    if moment.tzinfo is None:
        raise PauseError(
            f"--at {raw!r} has no UTC offset. Ask the user for the timezone; do not assume the computer's.",
            EXIT_BAD_INPUT,
        )
    return moment


def check_tz(name: str | None, moment: datetime) -> None:
    if not name:
        return
    try:
        from zoneinfo import ZoneInfo

        expected = ZoneInfo(name).utcoffset(moment.replace(tzinfo=None))
    except Exception:
        raise PauseError(f"--tz {name!r} is not a known IANA timezone name (e.g. America/Chicago)", EXIT_BAD_INPUT)
    if expected != moment.utcoffset():
        raise PauseError(
            f"--at offset {moment.utcoffset()} does not match {name} on that date ({expected}). Fix one of them.",
            EXIT_BAD_INPUT,
        )


def timer_minute(at: datetime) -> datetime:
    """The first whole local minute at or after `at`, moved off :00 and :30, where one-shot timers may fire early."""
    local = at.astimezone()
    minute = local.replace(second=0, microsecond=0)
    if minute < local:
        minute += timedelta(minutes=1)
    if minute.minute in (0, 30):
        minute += timedelta(minutes=1)
    return minute


def timer_prompt(record: Path, plan: dict) -> str:
    verb = "reminder" if plan["mode"] == "remind" else "resume"
    path = str(record)
    if not path.isprintable():
        path = json.dumps(path)
    return (
        f"[pause timer: {verb}] plan {plan['plan_id']}. "
        f"Record: {path}. "
        "Follow the pause skill's references/resume.md."
    )


def cmd_plan(args, home: Path) -> dict:
    record = Path(args.record).expanduser().resolve()
    with locked(record):
        text, state = read_record(record)
        current = int(state.get("generation", 0))
        if args.generation != current:
            raise PauseError(
                f"generation {args.generation} is stale; the current pause is generation {current}. "
                "Do not record or schedule this plan.",
                EXIT_REFUSED,
            )
        if state.get("status") not in PAUSED_STATUSES:
            raise PauseError(f"the record is {state.get('status')}, not paused; no plan was recorded", EXIT_REFUSED)
        at = None
        if args.mode in ("auto", "remind"):
            if not args.at:
                raise PauseError(
                    f"mode {args.mode} needs --at with a confirmed date, time, and UTC offset. "
                    "If the time is unknown, ask for it or record --mode manual.",
                    EXIT_BAD_INPUT,
                )
            at = parse_when(args.at)
            if at <= now_local():
                raise PauseError(f"--at {args.at} is in the past", EXIT_BAD_INPUT)
            check_tz(args.tz, at)
            if not args.time_source:
                raise PauseError("auto and remind plans need --time-source user|readout", EXIT_BAD_INPUT)
        previous = state.get("plan")
        revision = int((previous or {}).get("revision", 0)) + 1
        plan = {
            "plan_id": f"g{current}-r{revision}-{secrets.token_hex(3)}",
            "revision": revision,
            "mode": args.mode,
            "at": at.isoformat() if at else None,
            "tz": args.tz,
            "time_source": args.time_source if at else None,
            "trigger": args.trigger,
            "owner_session": detect_session(None) or state.get("session"),
            "chosen_at": iso(now_local()),
            "status": "pending-schedule" if at else "none-needed",
            "scheduler": None,
            "scheduler_id": None,
            "lifetime": None,
        }
        state = {**state, "plan": plan, "status": f"paused-{args.mode}"}
        older = list(state.get("superseded_plans") or [])
        if previous:
            replaced = {**previous, "status": "replaced", "replaced_at": iso(now_local())}
            state["superseded_plans"] = (older + [replaced])[-MAX_SUPERSEDED_PLANS:]
        when = f" at {plan['at']}" if at else ""
        write_atomic(record, update_text(text, state, history(f"resume plan {args.mode}{when} ({plan['plan_id']})", current)))
    result = {"ok": True, "record": str(record), "plan_id": plan["plan_id"], "mode": args.mode, "status": state["status"]}
    if previous and previous.get("scheduler_id") and previous.get("status") in LIVE_PLAN_STATUSES:
        result["cancel_now"] = {"scheduler": previous.get("scheduler"), "scheduler_id": previous["scheduler_id"]}
    if at:
        fire = timer_minute(at)
        result.update(
            at=plan["at"],
            at_computer_local=at.astimezone().isoformat(),
            timer_at_computer_local=iso(fire),
            cron_local=f"{fire.minute} {fire.hour} {fire.day} {fire.month} *",
            timer_prompt=timer_prompt(record, plan),
        )
    return result


def cmd_attach(args, home: Path) -> dict:
    record = Path(args.record).expanduser().resolve()
    with locked(record):
        text, state = read_record(record)
        plan = state.get("plan") or {}
        if plan.get("plan_id") != args.plan_id or plan.get("status") not in LIVE_PLAN_STATUSES:
            raise PauseError(
                f"plan {args.plan_id} is no longer current. Delete the timer you just created"
                + (f" ({args.scheduler_id})" if args.scheduler_id else "")
                + ".",
                EXIT_REFUSED,
            )
        unscheduled = args.scheduler == "none"
        if not unscheduled and not (args.scheduler_id or "").strip():
            raise PauseError("A scheduled timer needs --scheduler-id.", EXIT_BAD_INPUT)
        plan = {
            **plan,
            "scheduler": None if unscheduled else args.scheduler,
            "scheduler_id": None if unscheduled else args.scheduler_id,
            "lifetime": args.lifetime,
            "status": "unscheduled" if unscheduled else "scheduled",
        }
        state = {**state, "plan": plan}
        event = "no timer could be scheduled; manual recovery only" if unscheduled else f"timer {args.scheduler_id} on {args.scheduler}"
        write_atomic(record, update_text(text, state, history(event, int(state["generation"]))))
    return {"ok": True, "record": str(record), "plan_id": plan["plan_id"], "plan_status": plan["status"]}


def claim(state: dict, via: str, session: str | None, plan_id: str | None) -> dict:
    return {**state, "status": "resuming", "claim": {"via": via, "by": session, "at": iso(now_local()), "plan_id": plan_id}}


def cmd_wake(args, home: Path) -> dict:
    record = Path(args.record).expanduser().resolve()
    session = detect_session(None) or args.session
    with locked(record):
        text, state = read_record(record)
        plan = state.get("plan") or {}
        generation = int(state.get("generation", 0))
        if plan.get("plan_id") != args.plan_id:
            raise PauseError(
                f"stale timer: plan {args.plan_id} is not the current plan "
                f"(generation {generation}, status {state.get('status')}). Do nothing else.",
                EXIT_REFUSED,
                current_plan=plan.get("plan_id"),
            )
        if (plan.get("status") != "scheduled" or not plan.get("scheduler") or not plan.get("scheduler_id")
                or not session or session != plan.get("owner_session") or session != state.get("session")
                or not isinstance(plan.get("at"), str) or not plan["at"]):
            raise PauseError("No verified timer for this session and time. Stay paused.", EXIT_REFUSED)
        planned = parse_when(plan["at"])
        if now_local() < planned - timedelta(seconds=EARLY_TOLERANCE_SECONDS):
            fire = timer_minute(planned)
            raise PauseError(
                f"timer fired early (planned {plan['at']}). The plan is still live: schedule one new one-shot "
                f"timer at cron {fire.minute} {fire.hour} {fire.day} {fire.month} * with the same prompt, then "
                "attach its id. Start no work now.",
                EXIT_EARLY,
                cron_local=f"{fire.minute} {fire.hour} {fire.day} {fire.month} *",
                timer_prompt=timer_prompt(record, plan),
            )
        if state.get("status") == "paused-remind" and plan.get("mode") == "remind":
            plan = {**plan, "status": "reminder-sent", "fired_at": iso(now_local())}
            state = {**state, "plan": plan, "status": "paused-manual"}
            write_atomic(record, update_text(text, state, history("reminder fired; still paused until the user resumes", generation)))
            return {
                "ok": True,
                "action": "remind",
                "record": str(record),
                "message": "Send the reminder. Keep all work paused. Only an explicit user instruction resumes.",
            }
        if state.get("status") == "paused-auto" and plan.get("mode") == "auto":
            plan = {**plan, "status": "fired", "fired_at": iso(now_local())}
            state = claim({**state, "plan": plan}, "timer", session, args.plan_id)
            write_atomic(record, update_text(text, state, history(f"timer fired; resume claimed by {session}", generation)))
            return {
                "ok": True,
                "action": "resume",
                "record": str(record),
                "planned_at": plan.get("at"),
                "time_source": plan.get("time_source"),
                "trigger": plan.get("trigger"),
                "message": "Claimed. Run the readiness checks in references/resume.md before any work.",
            }
        raise PauseError(
            f"duplicate or cancelled timer: the record is {state.get('status')} and the plan is {plan.get('status')}. Do nothing else.",
            EXIT_REFUSED,
        )


def cmd_resume(args, home: Path) -> dict:
    record = Path(args.record).expanduser().resolve()
    session = detect_session(args.session)
    with locked(record):
        text, state = read_record(record)
        claim_by = (state.get("claim") or {}).get("by")
        if state.get("status") == "resuming" and session and claim_by == session:
            return {"ok": True, "action": "resume", "record": str(record), "already_claimed_by_you": True,
                    "message": "You already hold this resume. Run the readiness checks in references/resume.md."}
        if state.get("status") == "resuming":
            raise PauseError(
                f"already claimed: {json.dumps(state.get('claim'))}. If that is another session, ask it or the user "
                "who owns the work before you start anything.",
                EXIT_REFUSED,
                claim=state.get("claim"),
            )
        plan = state.get("plan")
        cancel = None
        if plan and plan.get("status") in LIVE_PLAN_STATUSES:
            cancel = {"scheduler": plan.get("scheduler"), "scheduler_id": plan.get("scheduler_id")}
            plan = {**plan, "status": "cancelled", "cancelled_at": iso(now_local())}
        state = claim({**state, "plan": plan}, "manual", session, None)
        write_atomic(record, update_text(text, state, history(f"manual resume claimed by {session}", int(state["generation"]))))
    result = {"ok": True, "action": "resume", "record": str(record), "message": "Run the readiness checks in references/resume.md before any work."}
    if cancel and cancel.get("scheduler_id"):
        result["cancel_now"] = cancel
    return result


def cmd_status(args, home: Path) -> dict:
    if args.record:
        record = Path(args.record).expanduser().resolve()
        _, state = read_record(record)
        return {"ok": True, "record": str(record), "state": state}
    project = Path(args.project or os.getcwd()).resolve()
    folder = project_folder(main_repo_root(project) or project, home)
    found = []
    for path in sorted(folder.glob("pause-*.md"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            _, state = read_record(path)
        except PauseError:
            continue
        found.append({"record": str(path), "session": state.get("session"), "status": state.get("status"), "generation": state.get("generation")})
    return {"ok": True, "folder": str(folder), "records": found}


# --------------------------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Pause record helper for the pause skill.")
    sub = parser.add_subparsers(dest="command", required=True)

    begin = sub.add_parser("begin", help="start or repeat a pause; supersede any older plan")
    where = begin.add_mutually_exclusive_group()
    where.add_argument("--record", help="an existing or chosen record path")
    where.add_argument("--dir", help="a git-ignored folder for the record (default: documents folder)")
    begin.add_argument("--session", help="session id (default: from the host environment)")
    begin.add_argument("--project", help="project folder (default: current folder)")

    fill = sub.add_parser("fill", help="write the agent's sections from a JSON object on stdin")
    fill.add_argument("--record", required=True)

    plan = sub.add_parser("plan", help="record this invocation's resume plan")
    plan.add_argument("--record", required=True)
    plan.add_argument("--generation", required=True, type=int)
    plan.add_argument("--mode", required=True, choices=("manual", "auto", "remind"))
    plan.add_argument("--at", help="ISO 8601 date-time with UTC offset, e.g. 2026-12-02T14:00:00-06:00")
    plan.add_argument("--tz", help="the timezone name the user gave, e.g. America/Chicago")
    plan.add_argument("--time-source", choices=("user", "readout"), help="required for auto and remind")
    plan.add_argument("--trigger", help="what the time means, e.g. 'fixed time' or 'session reset per fresh readout'")

    attach = sub.add_parser("attach", help="record the confirmed timer for the current plan")
    attach.add_argument("--record", required=True)
    attach.add_argument("--plan-id", required=True)
    attach.add_argument("--scheduler", required=True, help="scheduler name, or 'none' when no timer exists")
    attach.add_argument("--scheduler-id")
    attach.add_argument("--lifetime", help="what the timer depends on, e.g. 'session open, computer awake'")

    wake = sub.add_parser("wake", help="a timer fired: check it is current and claim it once")
    wake.add_argument("--record", required=True)
    wake.add_argument("--plan-id", required=True)
    wake.add_argument("--session")

    resume = sub.add_parser("resume", help="the user said resume: cancel pending timers and claim")
    resume.add_argument("--record", required=True)
    resume.add_argument("--session")

    status = sub.add_parser("status", help="show a record, or list this project's records")
    group = status.add_mutually_exclusive_group()
    group.add_argument("--record")
    group.add_argument("--project")
    return parser


COMMANDS = {
    "begin": cmd_begin,
    "fill": cmd_fill,
    "plan": cmd_plan,
    "attach": cmd_attach,
    "wake": cmd_wake,
    "resume": cmd_resume,
    "status": cmd_status,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    home = Path.home()
    try:
        result = COMMANDS[args.command](args, home)
    except PauseError as error:
        print(json.dumps({"ok": False, "error": str(error), **error.extra}, indent=2))
        return error.code
    print(json.dumps(result, indent=2))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
