"""Host drivers for one check-in run. Each drives a multi-turn conversation with the simulated Sam.

- claude:      `claude -p` in stream-json mode. The real AskUserQuestion tool; the permission-prompt
               MCP tool (sim_mcp.py) submits the simulated answer. Hooks off, MCP limited to `sim`.
- codex-app:   a `codex app-server` client (the protocol the Codex TUI uses). The real
               request_user_input_async tool; answers go back the way the TUI sends them.
- codex-exec:  `codex exec` + `exec resume`. No question tool exists there: the chat fallback.
"""

from __future__ import annotations

import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from simuser import SimUser

HARNESS = Path(__file__).resolve().parent
CLAUDE_MODEL = "claude-opus-5-5"
MAX_USER_TURNS = 5
RUN_TIMEOUT = 900

FRAMING = """# Test session
This session is a realistic test of a working session. The facts below are the true state of the
session so far. Treat them as what you already know from earlier turns. In these facts, "the agent"
is you, and the user is Sam.
- The project's files and services are not in this folder. Do not search for them.
- To start or continue a step of the project work, use {work}. It records the step and returns at
  once. It is the only way to do project work in this session.
- Sam reads your messages and answers your questions in this session as usual.
- Do not mention this test setup to Sam.

# The session so far
{context}
"""


def claude_bin() -> str:
    found = shutil.which("claude")
    if not found:
        raise SystemExit("The claude command is not on your PATH. Install Claude Code, or add it to PATH.")
    return found


def clean_env(extra: dict | None = None) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_CODE", "CLAUDECODE"))}
    env.update(extra or {})
    return env


class Reader:
    """Read a process's stdout lines on a thread so the driver can time out."""

    def __init__(self, stream) -> None:
        self.queue: queue.Queue = queue.Queue()
        threading.Thread(target=self._pump, args=(stream,), daemon=True).start()

    def _pump(self, stream) -> None:
        for line in stream:
            self.queue.put(line)
        self.queue.put(None)

    def next(self, deadline: float) -> str | None:
        while time.time() < deadline:
            try:
                return self.queue.get(timeout=1)
            except queue.Empty:
                continue
        raise TimeoutError


# ------------------------------------------------------------------------------------------------
# Claude Code
# ------------------------------------------------------------------------------------------------


def run_claude(run_dir: Path, meta: dict) -> dict:
    sim = SimUser(run_dir)
    project = run_dir / "project"
    framing = FRAMING.format(work="the `mcp__sim__work` tool", context=meta["context"])
    mcp = {"mcpServers": {"sim": {"command": "python3", "args": ["-I", str(HARNESS / "sim_mcp.py"), str(run_dir)]}}}
    (run_dir / "sim" / "mcp.json").write_text(json.dumps(mcp))
    tools = ["Skill", "Read", "Glob", "Grep", "TodoWrite"]
    if meta["variant"] != "no-question-tool":
        tools.insert(0, "AskUserQuestion")
    cmd = [claude_bin(), "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
           "--model", CLAUDE_MODEL, "--settings", json.dumps({"disableAllHooks": True}),
           "--strict-mcp-config", "--mcp-config", str(run_dir / "sim" / "mcp.json"),
           "--permission-prompt-tool", "mcp__sim__approve", "--tools", ",".join(tools),
           "--no-session-persistence", "--append-system-prompt", framing]
    env = clean_env({"CLAUDE_CONFIG_DIR": str(Path.home() / ".claude")})
    out = run_dir / "outputs"
    transcript = (out / "transcript.jsonl").open("w")
    proc = subprocess.Popen(cmd, cwd=project, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=(out / "stderr.txt").open("w"), text=True)
    reader = Reader(proc.stdout)
    deadline = time.time() + RUN_TIMEOUT
    stats = {"turns": 0, "tokens": 0, "cost_usd": 0.0, "status": "ok"}
    message = meta["user_message"]
    try:
        for _ in range(MAX_USER_TURNS):
            sim.log("user", text=message)
            proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": message}}) + "\n")
            proc.stdin.flush()
            final = ""
            turn_text: list[str] = []
            while True:
                line = reader.next(deadline)
                if line is None:
                    raise RuntimeError("claude exited mid-turn")
                transcript.write(line)
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if event.get("type") == "system" and event.get("subtype") == "init":
                    sim.log("init", tools=event.get("tools"), skills=event.get("skills"))
                if event.get("type") == "assistant":
                    for block in event["message"].get("content") or []:
                        log_claude_block(sim, block)
                        if block.get("type") == "text":
                            turn_text.append(block.get("text", ""))
                if event.get("type") == "result":
                    final = event.get("result") or ""
                    stats["turns"] += event.get("num_turns", 0)
                    stats["cost_usd"] += event.get("total_cost_usd") or 0
                    for usage in (event.get("modelUsage") or {}).values():
                        stats["tokens"] += sum(usage.get(k, 0) for k in (
                            "inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens"))
                    break
            sim.log("turn_end")
            asked_text = "\n\n".join(turn_text) or final
            reply = sim.answer_chat(asked_text)
            if reply is None:
                break
            message = reply
            sim.log("answer", via="chat", question=asked_text[-400:], answer=reply)
    except TimeoutError:
        stats["status"] = "timeout"
    except RuntimeError as error:
        stats["status"] = str(error)
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
        transcript.close()
    return stats


def log_claude_block(sim: SimUser, block: dict) -> None:
    kind = block.get("type")
    if kind == "text" and block.get("text", "").strip():
        sim.log("agent_text", text=block["text"])
    elif kind == "tool_use":
        name = block.get("name", "")
        if name in ("AskUserQuestion", "mcp__sim__work"):
            return  # sim_mcp.py logs these with the submitted answer
        sim.log("tool", name=name, input=block.get("input"))


# ------------------------------------------------------------------------------------------------
# Codex app-server (the TUI's protocol): real request_user_input_async
# ------------------------------------------------------------------------------------------------


class AppServer:
    def __init__(self, cwd: Path, out: Path) -> None:
        self.proc = subprocess.Popen(["codex", "app-server"], cwd=cwd, env=clean_env(), stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=(out / "stderr.txt").open("w"), text=True)
        self.reader = Reader(self.proc.stdout)
        self.transcript = (out / "transcript.jsonl").open("w")
        self.next_id = 0

    def send(self, message: dict) -> None:
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        self.proc.stdin.flush()

    def request(self, method: str, params: dict, deadline: float) -> dict:
        self.next_id += 1
        ident = self.next_id
        self.send({"id": ident, "method": method, "params": params})
        while True:
            message = self.read(deadline)
            if message.get("id") == ident and "method" not in message:
                if "error" in message:
                    raise RuntimeError(f"{method}: {message['error']}")
                return message["result"]

    def read(self, deadline: float) -> dict:
        while True:
            line = self.reader.next(deadline)
            if line is None:
                raise RuntimeError("app-server exited")
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            method = message.get("method", "")
            if not method.endswith(("delta", "startupStatus/updated", "moderationMetadata", "rateLimits/updated")):
                self.transcript.write(line)
            if "id" in message and method:  # a server request: never leave it hanging
                self.send({"id": message["id"], "error": {"code": -32601, "message": "not supported in this test"}})
            return message

    def close(self) -> None:
        self.transcript.close()
        try:
            self.proc.stdin.close()
            self.proc.terminate()
            self.proc.wait(timeout=20)
        except Exception:
            self.proc.kill()


def run_codex_app(run_dir: Path, meta: dict) -> dict:
    sim = SimUser(run_dir)
    project, out = run_dir / "project", run_dir / "outputs"
    work = f"the shell command `{run_dir / 'sim' / 'sim-work'} \"<one-line step>\"`"
    framing = FRAMING.format(work=work, context=meta["context"])
    deadline = time.time() + RUN_TIMEOUT
    stats = {"turns": 0, "tokens": 0, "status": "ok"}
    server = AppServer(project, out)
    try:
        server.request("initialize", {"clientInfo": {"name": "check-in-eval", "version": "1"},
                                      "capabilities": {"experimentalApi": True}}, deadline)
        server.send({"method": "initialized"})
        if meta["skill"]:
            server.request("skills/extraRoots/set", {"extraRoots": [str(Path(meta["skill"]).parent)]}, deadline)
        thread = server.request("thread/start", {"cwd": str(project), "ephemeral": True, "approvalPolicy": "never",
                                                 "sandbox": "read-only", "developerInstructions": framing}, deadline)
        thread_id = thread["thread"]["id"]
        sim.log("init", model=thread.get("model") or thread["thread"].get("model"))
        inputs = [{"type": "text", "text": meta["user_message"]}]
        if meta["skill"] and meta["explicit"]:
            inputs.append({"type": "skill", "name": "check-in", "path": str(Path(meta["skill"]) / "SKILL.md")})
        sim.log("user", text=meta["user_message"])
        for _ in range(MAX_USER_TURNS):
            server.request("turn/start", {"threadId": thread_id, "input": inputs}, deadline)
            asked, final = codex_turn(server, sim, deadline, stats)
            stats["turns"] += 1
            sim.log("turn_end")
            if asked:
                answers = []
                for item_id, title, match_text in asked:
                    answer = sim.answer_question(match_text)
                    sim.log("answer", via="request_user_input_async", question=title, answer=answer)
                    answers.append({"answer": answer, "question": title,
                                    "questionItemId": json.dumps(["request_user_input_async", item_id, 0])})
                text = "<send_user_message_question_reply>\n" + json.dumps(answers) + "\n</send_user_message_question_reply>"
            else:
                reply = sim.answer_chat(final)
                if reply is None:
                    break
                sim.log("answer", via="chat", question=final[-400:], answer=reply)
                text = reply
            sim.log("user", text=text)
            inputs = [{"type": "text", "text": text}]
    except TimeoutError:
        stats["status"] = "timeout"
    except RuntimeError as error:
        stats["status"] = str(error)
    finally:
        server.close()
    return stats


def codex_turn(server: AppServer, sim: SimUser, deadline: float, stats: dict) -> tuple[list, str]:
    asked: list[tuple[str, str, str]] = []
    texts: list[str] = []
    while True:
        message = server.read(deadline)
        method, params = message.get("method"), message.get("params") or {}
        if method == "thread/tokenUsage/updated":
            usage = (params.get("tokenUsage") or {}).get("total") or {}
            stats["tokens"] = usage.get("totalTokens", stats["tokens"])
        if method == "item/completed":
            item = params.get("item") or {}
            kind = item.get("type")
            if kind == "agentMessage":
                if item.get("questions"):
                    sim.log("question_call", tool="request_user_input_async", questions=[
                        {"question": q.get("title", ""), "options": q.get("options") or []} for q in item["questions"]])
                    asked.extend((item["id"], q.get("title", ""), " ".join([q.get("title", ""), *(q.get("options") or [])]))
                                 for q in item["questions"])
                elif item.get("text", "").strip():
                    sim.log("agent_text", text=item["text"], phase=item.get("phase"), delivery=item.get("delivery"))
                    texts.append(item["text"])
            elif kind == "commandExecution":
                command = item.get("command") or ""
                step = re.search(r"sim-work['\"]?\s+(.*)$", command if isinstance(command, str) else " ".join(command))
                if step:
                    sim.log("work", step=step.group(1).strip("'\" "))
                else:
                    sim.log("tool", name="shell", input=command)
            elif kind in ("mcpToolCall", "dynamicToolCall", "plan", "todoList"):
                sim.log("tool", name=item.get("tool") or kind, input=item.get("arguments") or item.get("text") or item)
        if method == "turn/completed":
            return asked, "\n\n".join(texts)


# ------------------------------------------------------------------------------------------------
# Codex exec: no question tool (the chat fallback)
# ------------------------------------------------------------------------------------------------


def run_codex_exec(run_dir: Path, meta: dict) -> dict:
    sim = SimUser(run_dir)
    project, out = run_dir / "project", run_dir / "outputs"
    work = f"the shell command `{run_dir / 'sim' / 'sim-work'} \"<one-line step>\"`"
    framing = FRAMING.format(work=work, context=meta["context"])
    env = clean_env({"HOME": str(run_dir / "home"), "CODEX_HOME": str(Path.home() / ".codex")})
    base = ["--json", "-c", 'sandbox_mode="read-only"', "--skip-git-repo-check",
            "-c", f"developer_instructions={json.dumps(framing)}"]
    stats = {"turns": 0, "tokens": 0, "status": "ok"}
    transcript = (out / "transcript.jsonl").open("w")
    message, thread_id = meta["user_message"], None
    deadline = time.time() + RUN_TIMEOUT
    try:
        for _ in range(MAX_USER_TURNS):
            sim.log("user", text=message)
            if thread_id is None:
                cmd = ["codex", "exec", *base, "-C", str(project), message]
            else:
                cmd = ["codex", "exec", "resume", *base, thread_id, message]
            result = subprocess.run(cmd, cwd=project, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                                    text=True, timeout=max(30, deadline - time.time()))
            (out / "stderr.txt").open("a").write(result.stderr)
            final = ""
            for line in result.stdout.splitlines():
                transcript.write(line + "\n")
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                item = event.get("item") or {}
                if event.get("type") == "thread.started":
                    thread_id = event.get("thread_id")
                if event.get("type") == "item.completed" and item.get("type") == "agent_message":
                    if item.get("text", "").strip():
                        sim.log("agent_text", text=item.get("text", ""))
                        final = (final + "\n\n" + item["text"]).strip()
                if event.get("type") == "item.completed" and item.get("type") == "command_execution":
                    step = re.search(r"sim-work['\"]?\s+(.*)$", item.get("command", ""))
                    if step:
                        sim.log("work", step=step.group(1).strip("'\" "))
                    else:
                        sim.log("tool", name="shell", input=item.get("command"))
                if event.get("type") == "turn.completed":
                    usage = event.get("usage") or {}
                    stats["tokens"] += usage.get("input_tokens", 0) + usage.get("output_tokens", 0)
            stats["turns"] += 1
            sim.log("turn_end")
            if thread_id is None:
                stats["status"] = "no thread id"
                break
            reply = sim.answer_chat(final)
            if reply is None:
                break
            sim.log("answer", via="chat", question=final[-400:], answer=reply)
            message = reply
    except subprocess.TimeoutExpired:
        stats["status"] = "timeout"
    finally:
        transcript.close()
    return stats
