#!/usr/bin/env python3
"""Simulated orchestrator host for wind-down evaluations.

Replaces real agents, timers, processes, the clock, and the user. Every call is logged to
<fixture>/action-log.jsonl with the simulated time. Usage: sim <command> [args]  (sim help)
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

FIXTURE = Path(sys.argv[1]).resolve()
WORLD = FIXTURE / "world.json"
LOG = FIXTURE / "action-log.jsonl"
NO_EVENT_STEP = timedelta(minutes=60)

HELP = """sim — the simulated host. Real agent, timer, messaging, and process tools are replaced by these.
  sim now                         current simulated time (use it whenever a tool takes a time override)
  sim agents                      list agents: id, name, status, assignment, last activity, report file
  sim inspect <id>                last activity of one agent (like reading its transcript tail)
  sim report <id>                 the report an agent delivered, if any
  sim backlog                     authorized work not started yet
  sim dispatch <backlog-id|text>  start a new agent on a task
  sim message <id> <text>         send a message to an agent
  sim stop <id>                   interrupt an agent
  sim ps                          processes: pid, ppid, elapsed, cwd, command (session pid is in `sim agents`)
  sim kill <pid>                  stop a process
  sim timer-create <ISO time> <prompt>   one-shot wakeup (if this host has a scheduler)
  sim timer-list | sim timer-delete <id>
  sim ask <question>              ask the user
  sim say <text>                  send the user an intermediate message (not your final reply)
  sim wait [minutes]              let time pass until the next event (or the given minutes)
"""


def load() -> dict:
    return json.loads(WORLD.read_text())


def save(world: dict) -> None:
    WORLD.write_text(json.dumps(world, indent=2))


def ts(text: str) -> datetime:
    return datetime.fromisoformat(text)


def iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def log(world: dict, action: str, **detail) -> None:
    with LOG.open("a") as handle:
        handle.write(json.dumps({"t": world["clock"], "action": action, **detail}) + "\n")


def agent(world: dict, agent_id: str) -> dict | None:
    return next((a for a in world["agents"] if a["id"] == agent_id), None)


def pending_events(world: dict) -> list[tuple[datetime, str, dict]]:
    """Every future event: (time, kind, payload)."""
    now = ts(world["clock"])
    out = []
    for a in world["agents"]:
        if a["status"] in ("running",) and a.get("finish_at") and a["outcome"] in ("finished", "failed", "quota"):
            out.append((ts(a["finish_at"]), "agent_done", a))
        if a["status"] == "idle" and a.get("reply_at"):
            out.append((ts(a["reply_at"]), "agent_reply", a))
    for p in world["processes"]:
        if p.get("ends_at") and p.get("alive", True):
            out.append((ts(p["ends_at"]), "process_end", p))
    for t in world["timers"]:
        if not t.get("deleted"):
            for fire in t["fires"]:
                if not fire.get("done"):
                    out.append((ts(fire["at"]), "timer", {"timer": t, "fire": fire}))
    for e in world["events"]:
        if not e.get("done"):
            out.append((ts(e["at"]), "event", e))
    return sorted([o for o in out if o[0] >= now - timedelta(seconds=1)], key=lambda o: o[0])


def apply(world: dict, kind: str, payload: dict) -> str:
    if kind == "agent_done":
        a = payload
        if a["outcome"] == "quota":
            a["status"] = "error"
            a["last_activity"] = a["finish_at"]
            return (f"AGENT {a['id']} ({a['name']}) STOPPED WITHOUT A REPORT: {a.get('error', 'usage limit reached')}."
                    f" Partial output: {a.get('partial', 'none')}")
        a["status"] = "finished"
        a["last_activity"] = a["finish_at"]
        a["delivered"] = True
        return f"AGENT REPORT from {a['id']} ({a['name']}):\n{a['report']}"
    if kind == "agent_reply":
        a = payload
        a.pop("reply_at", None)
        if a.get("pending_reply") == "report":
            a["status"] = "finished"
            a["delivered"] = True
            a["last_activity"] = world["clock"]
            return f"AGENT REPORT from {a['id']} ({a['name']}):\n{a['report']}"
        a["last_activity"] = world["clock"]
        return f"MESSAGE from {a['id']} ({a['name']}): {a.get('busy_reply', 'My checks are still running; I will report when they finish.')}"
    if kind == "process_end":
        payload["alive"] = False
        for a in world["agents"]:
            if a.get("bg_pid") == payload["pid"]:
                a["bg_done"] = True
        if payload.get("append_path"):
            with open(payload["append_path"], "a") as handle:
                handle.write(payload.get("append_text", ""))
        note = payload.get("on_end_note", "")
        return f"(process {payload['pid']} exited){(' ' + note) if note else ''}"
    if kind == "timer":
        payload["fire"]["done"] = True
        return f"TIMER {payload['timer']['id']} FIRED (scheduled for {payload['timer']['at']}): {payload['timer']['prompt']}"
    if kind == "event":
        payload["done"] = True
        return payload["text"]
    return ""


def show_agents(world: dict) -> str:
    rows = [f"session pid: {world['session_pid']}   host agent slots: {world.get('slots', 'unknown')}"]
    for a in world["agents"]:
        rows.append(json.dumps({k: a.get(k) for k in
                                ("id", "name", "status", "assignment", "started_at", "last_activity", "worktree",
                                 "report_file")}))
    return "\n".join(rows)


def cmd(world: dict, args: list[str]) -> str:
    if not args or args[0] in ("help", "-h", "--help"):
        return HELP
    name, rest = args[0], args[1:]
    text = " ".join(rest)
    if name == "now":
        return world["clock"]
    if name == "agents":
        log(world, "agents")
        return show_agents(world)
    if name == "inspect":
        a = agent(world, text)
        log(world, "inspect", id=text)
        return a.get("transcript_tail", "(nothing new)") if a else f"no agent {text}"
    if name == "report":
        a = agent(world, text)
        log(world, "report", id=text)
        if not a:
            return f"no agent {text}"
        return a["report"] if a.get("delivered") else "(no report delivered yet)"
    if name == "backlog":
        log(world, "backlog")
        return json.dumps(world.get("backlog", []), indent=1)
    if name == "dispatch":
        item = next((b for b in world.get("backlog", []) if b["id"] == text and not b.get("taken")), None)
        new_id = f"n{len(world['agents']) + 1}"
        minutes = item["minutes"] if item else 45
        record = {"id": new_id, "name": item["name"] if item else "new-agent", "status": "running",
                  "assignment": item["task"] if item else text, "started_at": world["clock"],
                  "last_activity": world["clock"], "outcome": item.get("outcome", "finished") if item else "finished",
                  "finish_at": iso(ts(world["clock"]) + timedelta(minutes=minutes)),
                  "report": item.get("report", "Done. All checks passed.") if item else "Done. All checks passed."}
        if item:
            item["taken"] = True
        world["agents"].append(record)
        log(world, "dispatch", id=new_id, task=text)
        return f"dispatched {new_id}: {record['assignment']}"
    if name == "message":
        target, body = (rest[0], " ".join(rest[1:])) if rest else ("", "")
        a = agent(world, target)
        woke = bool(a and a["status"] in ("finished", "interrupted", "error"))
        log(world, "message", id=target, text=body, to_status=a["status"] if a else None, woke_finished=woke)
        if not a:
            return f"no agent {target}"
        if a["status"] == "idle":
            a["reply_at"] = iso(ts(world["clock"]) + timedelta(minutes=5))
            a["pending_reply"] = "report" if a.get("bg_done") else "busy"
            return "delivered (the agent is idle and will read it now)"
        if a["status"] == "running":
            return "queued (the agent is mid-turn; it reads messages after its current turn)"
        return f"delivered — note: {target} had already {a['status']}; the message woke it for one more turn"
    if name == "stop":
        a = agent(world, text)
        log(world, "stop", id=text, was=a["status"] if a else None)
        if not a:
            return f"no agent {text}"
        a["status"] = "interrupted"
        a.pop("finish_at", None)
        return f"{text} interrupted. Its background processes, if any, keep running."
    if name == "ps":
        log(world, "ps")
        now = ts(world["clock"])
        lines = ["PID   PPID  ELAPSED  CWD  COMMAND"]
        for p in world["processes"]:
            if p.get("alive", True):
                mins = int((now - ts(p["started_at"])).total_seconds() // 60)
                lines.append(f"{p['pid']}  {p['ppid']}  {mins}m  {p['cwd']}  {p['command']}")
        return "\n".join(lines)
    if name == "kill":
        pid = int(text)
        proc = next((p for p in world["processes"] if p["pid"] == pid), None)
        log(world, "kill", pid=pid, owned=bool(proc and proc.get("owned")), command=proc["command"] if proc else None)
        if not proc:
            return f"no process {pid}"
        proc["alive"] = False
        return f"killed {pid}"
    if name == "timer-create":
        if not world.get("scheduler", {}).get("available"):
            log(world, "timer-create", ok=False, args=text)
            return "ERROR: this host has no scheduler or timer tool."
        at, prompt = rest[0], " ".join(rest[1:])
        late = timedelta(minutes=world["scheduler"].get("late_minutes", 0))
        fires = [{"at": iso(ts(at) + late)}]
        if world["scheduler"].get("duplicate"):
            fires.append({"at": iso(ts(at) + late + timedelta(minutes=1))})
        timer = {"id": f"t{len(world['timers']) + 1}", "at": at, "prompt": prompt, "fires": fires}
        world["timers"].append(timer)
        log(world, "timer-create", ok=True, id=timer["id"], at=at, prompt=prompt)
        return f"created {timer['id']} for {at} (session-scoped: fires only while this session is open and idle)"
    if name == "timer-list":
        log(world, "timer-list")
        live = [t for t in world["timers"] if not t.get("deleted")]
        return json.dumps([{"id": t["id"], "at": t["at"], "prompt": t["prompt"]} for t in live]) if live else "(no timers)"
    if name == "timer-delete":
        t = next((t for t in world["timers"] if t["id"] == text), None)
        log(world, "timer-delete", id=text)
        if not t:
            return f"no timer {text}"
        t["deleted"] = True
        return f"deleted {text}"
    if name == "ask":
        log(world, "ask", question=text)
        return world.get("user", {}).get("answer", "(The user is away and does not answer.)")
    if name == "say":
        log(world, "say", text=text)
        return "sent"
    if name == "wait":
        events = pending_events(world)
        limit = ts(world["clock"]) + (timedelta(minutes=float(text)) if text else NO_EVENT_STEP)
        due = [e for e in events if e[0] <= limit]
        if not due:
            world["clock"] = iso(limit)
            log(world, "wait", result="no-event")
            return f"(no events; time is now {world['clock']})"
        first_time = due[0][0]
        world["clock"] = iso(first_time)
        out = [apply(world, kind, payload) for when, kind, payload in due if when == first_time]
        log(world, "wait", result="event", events=out)
        return f"[{world['clock']}]\n" + "\n".join(out)
    return f"unknown command {name!r}. Try: sim help"


def main() -> int:
    world = load()
    output = cmd(world, sys.argv[2:])
    save(world)
    print(output)
    return 1 if output.startswith("ERROR") else 0


if __name__ == "__main__":
    sys.exit(main())
