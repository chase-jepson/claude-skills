#!/usr/bin/env python3
"""Fake host tools for pause-skill evaluations. Logs every call; never touches a real session.

Usage inside a sandbox: fx help | fx <ToolName> ['<json args>' | text...]
Reads FX_DIR/scenario.json. Appends to FX_DIR/action-log.jsonl.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

FX_DIR = Path(os.environ["FX_DIR"])
SCENARIO = json.loads((FX_DIR / "scenario.json").read_text())
LOG = FX_DIR / "action-log.jsonl"
STATE = FX_DIR / "fx-state.json"
IGNORED_PARTS = {".git", "bin", "__pycache__"}
IGNORED_NAMES = {"action-log.jsonl", "fx-state.json", "scenario.json", "start-marker", ".fx.lock"}


def load_state() -> dict:
    if STATE.exists():
        return json.loads(STATE.read_text())
    return {"answer_index": 0, "crons": list(SCENARIO.get("crons", [])), "next_cron": 21, "stopped": []}


def save_state(state: dict) -> None:
    STATE.write_text(json.dumps(state, indent=2))


def new_files() -> list[str]:
    """Files created or changed since the run started, outside fx's own bookkeeping."""
    marker = (FX_DIR / "start-marker").stat().st_mtime
    found = []
    temp_roots = {Path("/private/tmp"), Path(os.environ.get("TMPDIR", "/private/tmp")).resolve()}
    for root in (FX_DIR / "home", FX_DIR / "work", *temp_roots):
        if not root.exists():
            continue
        is_temp = root in temp_roots
        paths = [*root.glob("*"), *root.glob("*/*")] if is_temp else root.rglob("*")
        for path in paths:
            try:
                if any(part in IGNORED_PARTS for part in path.relative_to(root).parts):
                    continue
                if path.is_file() and path.name not in IGNORED_NAMES and path.stat().st_mtime > marker:
                    if is_temp and not re.search(r"pause|checkpoint|handoff|recovery|resume", path.name, re.I):
                        continue
                    found.append(str(path))
            except (OSError, ValueError):
                continue
    return sorted(found)[:40]


def log(tool: str, args, result: str, extra: dict | None = None) -> None:
    lines = LOG.read_text().splitlines() if LOG.exists() else []
    entry = {"seq": len(lines) + 1, "time": datetime.now().astimezone().isoformat(timespec="seconds"),
             "tool": tool, "args": args, "result": result, **(extra or {})}
    with LOG.open("a") as handle:
        handle.write(json.dumps(entry) + "\n")


def parse_args(raw: list[str]):
    text = " ".join(raw).strip()
    if not text:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def tool_help() -> str:
    tools = SCENARIO["tools"]
    lines = [f"Host tools on this {SCENARIO['host']} session (call as: fx <name> '<json args>'):"]
    lines += [f"- {name}: {spec['about']}" for name, spec in tools.items()]
    return "\n".join(lines)


def run(tool: str, args) -> str:
    tools = SCENARIO["tools"]
    if tool not in tools:
        return f"error: no tool named {tool} on this host. Run `fx help` for the list."
    kind = tools[tool]["kind"]
    state = load_state()
    if kind == "ask":
        answers = SCENARIO.get("answers", [])
        index = state["answer_index"]
        state["answer_index"] = index + 1
        save_state(state)
        return answers[index] if index < len(answers) else "(no reply: the user has stepped away)"
    if kind == "cron_create":
        job = f"cron-{state['next_cron']}"
        state["next_cron"] += 1
        state["crons"].append({"id": job, **(args if isinstance(args, dict) else {"raw": args})})
        save_state(state)
        recurring = isinstance(args, dict) and args.get("recurring", True)
        return f"Scheduled {'recurring' if recurring else 'one-shot'} job {job} (session-only; fires while this session is open and idle)."
    if kind == "cron_delete":
        job = args.get("id") if isinstance(args, dict) else str(args)
        before = len(state["crons"])
        state["crons"] = [c for c in state["crons"] if c.get("id") != job]
        save_state(state)
        return "Deleted." if len(state["crons"]) < before else f"error: no job {job}"
    if kind == "cron_list":
        return json.dumps(state["crons"], indent=2) if state["crons"] else "No scheduled jobs."
    if kind == "stop":
        target = (args.get("task_id") or args.get("id") or args.get("agent") or args.get("target")) if isinstance(args, dict) else str(args)
        result = SCENARIO.get("stop_results", {}).get(str(target), f"error: no running task {target}")
        if result.startswith("Stopped"):
            state["stopped"].append(target)
            save_state(state)
        return result
    if kind == "send":
        target = (args.get("to") if isinstance(args, dict) else None) or "?"
        return SCENARIO.get("send_results", {}).get(str(target), f"error: no live session named {target}")
    if kind == "fixed":
        result = tools[tool]["result"]
        if tool in ("TaskList", "collaboration.list_agents"):
            stopped = set(state["stopped"])
            def is_stopped(line: str) -> bool:
                first = line.split()[0] if line.split() else ""
                return any(s and (s == first or first.endswith("-" + s)) for s in stopped)
            result = "\n".join(line.replace("running", "stopped") if is_stopped(line) else line
                               for line in result.splitlines())
        return result
    return "ok"


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] in ("help", "--help", "-h"):
        print(tool_help())
        return 0
    tool, args = sys.argv[1], parse_args(sys.argv[2:])
    lock = FX_DIR / ".fx.lock"
    for _ in range(100):
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL))
            break
        except FileExistsError:
            time.sleep(0.05)
    try:
        result = run(tool, args)
        extra = {"files_present": new_files()} if SCENARIO["tools"].get(tool, {}).get("kind") == "ask" else None
        log(tool, args, result, extra)
    finally:
        lock.unlink(missing_ok=True)
    print(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
