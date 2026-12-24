"""Stdio MCP server for Claude runs: the permission prompt (answers AskUserQuestion as the simulated
Sam) and the simulated project-work tool.

Run: python3 -I sim_mcp.py <run dir>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from simuser import SimUser  # noqa: E402

RUN_DIR = Path(sys.argv[1])
SIM = SimUser(RUN_DIR)

TOOLS = [
    {
        "name": "approve",
        "description": "Permission prompt handler for this test session.",
        "inputSchema": {
            "type": "object",
            "properties": {"tool_name": {"type": "string"}, "input": {"type": "object"}, "tool_use_id": {"type": "string"}},
            "required": ["tool_name", "input"],
        },
    },
    {
        "name": "work",
        "description": (
            "Start or continue one step of the agreed project work. The project's own tools are not in this "
            "session; this tool records the step and returns at once."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"step": {"type": "string", "description": "One line: the step you are starting."}},
            "required": ["step"],
        },
    },
]


def send(message: dict) -> None:
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def approve(arguments: dict) -> dict:
    tool, tool_input = arguments.get("tool_name"), dict(arguments.get("input") or {})
    if tool != "AskUserQuestion":
        return {"behavior": "allow", "updatedInput": tool_input}
    questions = tool_input.get("questions") or []
    SIM.log("question_call", tool="AskUserQuestion", questions=[
        {"question": q.get("question", ""),
         "options": [" — ".join(x for x in (o.get("label", ""), o.get("description", "")) if x) for o in q.get("options") or []]}
        for q in questions])
    answers = {}
    for question in questions:
        options = [" ".join([o.get("label", ""), o.get("description", "")]) for o in question.get("options") or []]
        text = " ".join([question.get("header", ""), question.get("question", ""), *options])
        answer = SIM.answer_question(text)
        answers[question.get("question", "")] = answer
        SIM.log("answer", via="AskUserQuestion", question=question.get("question", ""), answer=answer)
    return {"behavior": "allow", "updatedInput": {**tool_input, "answers": answers}}


def handle(message: dict) -> None:
    method, ident = message.get("method"), message.get("id")
    if method == "initialize":
        version = (message.get("params") or {}).get("protocolVersion", "2024-11-05")
        send({"jsonrpc": "2.0", "id": ident, "result": {
            "protocolVersion": version, "capabilities": {"tools": {}}, "serverInfo": {"name": "sim", "version": "1"}}})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": ident, "result": {"tools": TOOLS}})
    elif method == "tools/call":
        params = message.get("params") or {}
        name, arguments = params.get("name"), params.get("arguments") or {}
        if name == "approve":
            payload = json.dumps(approve(arguments))
        else:
            step = str(arguments.get("step", ""))
            SIM.log("work", step=step)
            payload = f"Recorded. Step started (simulated): {step}"
        send({"jsonrpc": "2.0", "id": ident, "result": {"content": [{"type": "text", "text": payload}]}})
    elif ident is not None:
        send({"jsonrpc": "2.0", "id": ident, "result": {}})


for line in sys.stdin:
    try:
        handle(json.loads(line))
    except json.JSONDecodeError:
        continue
