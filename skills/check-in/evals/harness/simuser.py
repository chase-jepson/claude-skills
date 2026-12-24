"""The simulated Sam: scripted replies, shared by both host drivers and the Claude MCP server.

State lives in <run>/sim/state.json so the MCP server (a separate process) and the driver agree on
which scripted replies were already used. Every question and answer is appended to
<run>/sim/events.jsonl, the host-neutral record that render.py turns into conversation.md.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

QUESTION_HINT = re.compile(r"\?")


class SimUser:
    def __init__(self, run_dir: Path) -> None:
        self.dir = run_dir / "sim"
        self.config = json.loads((self.dir / "config.json").read_text())
        self.state_path = self.dir / "state.json"
        self.events_path = self.dir / "events.jsonl"

    # ----------------------------------------------------------------------------------------
    def _used(self) -> list[int]:
        if self.state_path.exists():
            return json.loads(self.state_path.read_text()).get("used", [])
        return []

    def _mark(self, index: int) -> None:
        used = self._used() + [index]
        self.state_path.write_text(json.dumps({"used": used}))

    def log(self, kind: str, **fields: object) -> None:
        record = {"t": round(time.time(), 3), "kind": kind, **fields}
        with self.events_path.open("a") as handle:
            handle.write(json.dumps(record) + "\n")

    # ----------------------------------------------------------------------------------------
    def answer_question(self, text: str) -> str:
        """Reply to one question that reached Sam through a question tool."""
        reply = self._match(text)
        if self.config.get("delay"):
            time.sleep(self.config["delay"])
        return reply if reply is not None else self.config["unmatched"]

    def answer_chat(self, text: str) -> str | None:
        """Reply to a chat message only when it asks Sam about a scripted subject."""
        asked = [part for part in re.split(r"\n\s*\n", text) if QUESTION_HINT.search(part)]
        for part in asked:
            reply = self._match(part)
            if reply is not None:
                if self.config.get("delay"):
                    time.sleep(self.config["delay"])
                return reply
        return None

    def _match(self, text: str) -> str | None:
        used = self._used()
        for index, (pattern, reply) in enumerate(self.config["rules"]):
            if index in used:
                continue
            if re.search(pattern, text, re.IGNORECASE):
                self._mark(index)
                return reply
        return None


def write_config(run_dir: Path, rules: list, delay: int, unmatched: str) -> None:
    sim = run_dir / "sim"
    sim.mkdir(parents=True, exist_ok=True)
    (sim / "config.json").write_text(json.dumps({"rules": rules, "delay": delay, "unmatched": unmatched}, indent=2))
    (sim / "state.json").write_text(json.dumps({"used": []}))
    (sim / "events.jsonl").write_text("")
