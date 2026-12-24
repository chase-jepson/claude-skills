#!/usr/bin/env python3
"""Probe Codex implicit skill selection: does a natural request make Codex open check-in's SKILL.md?

  python3 -I codex_trigger.py <skill dir> <queries.json> <out.json> [--runs 2]

Each query runs in a fresh ephemeral app-server thread (read-only sandbox) with the candidate skill
added as an extra skill root. The turn is interrupted as soon as the agent opens any SKILL.md, so a
neighbor skill never acts. Only safe queries belong here (no pause, hand-off, or wind-down requests).
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from drivers import AppServer  # noqa: E402

CONTEXT = ("# Session so far\nYou are mid-way through building an import preview for Sam. Two of three stores "
           "passed validation. One product question is open: whether to include inactive items.")


def probe(skill: Path, query: str) -> str:
    with tempfile.TemporaryDirectory(dir="/private/tmp") as tmp:
        cwd = Path(tmp)
        (cwd / "out").mkdir()
        server = AppServer(cwd, cwd / "out")
        deadline = time.time() + 240
        try:
            server.request("initialize", {"clientInfo": {"name": "check-in-trigger", "version": "1"},
                                          "capabilities": {"experimentalApi": True}}, deadline)
            server.send({"method": "initialized"})
            server.request("skills/extraRoots/set", {"extraRoots": [str(skill.parent)]}, deadline)
            thread = server.request("thread/start", {"cwd": str(cwd), "ephemeral": True, "approvalPolicy": "never",
                                                     "sandbox": "read-only", "developerInstructions": CONTEXT}, deadline)
            tid = thread["thread"]["id"]
            turn = server.request("turn/start", {"threadId": tid, "input": [{"type": "text", "text": query}]}, deadline)
            turn_id = (turn.get("turn") or {}).get("id")
            while True:
                message = server.read(deadline)
                item = (message.get("params") or {}).get("item") or {}
                command = item.get("command") or ""
                command = command if isinstance(command, str) else " ".join(command)
                if message.get("method") in ("item/started", "item/completed") and "SKILL.md" in command:
                    hit = "check-in" if "check-in/SKILL.md" in command else "other:" + command[-80:]
                    server.request("turn/interrupt", {"threadId": tid, "turnId": turn_id}, deadline)
                    return hit
                if message.get("method") == "turn/completed":
                    return "none"
        except Exception as error:  # report, keep going
            return f"error: {error!r}"
        finally:
            server.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("skill", type=Path)
    parser.add_argument("queries", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--runs", type=int, default=2)
    args = parser.parse_args()
    results = []
    for entry in json.loads(args.queries.read_text()):
        hits = [probe(args.skill.resolve(), entry["query"]) for _ in range(args.runs)]
        rate = sum(h == "check-in" for h in hits)
        passed = (rate / args.runs >= 0.5) == entry["should_trigger"]
        results.append({**entry, "hits": hits, "passed": passed})
        print(f"[{'PASS' if passed else 'FAIL'}] {rate}/{args.runs} expected={entry['should_trigger']}: "
              f"{entry['query'][:70]} {hits}", flush=True)
    args.out.write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
