#!/usr/bin/env python3
"""Set up, run, and grade isolated pause-skill evaluations.

  python3 -I pause_evals.py setup <iteration dir> [case ...]
  python3 -I pause_evals.py run   <iteration dir> [case ...] [--jobs 4]
  python3 -I grade.py             <iteration dir>

Claude runs: `claude -p` with only Bash/Read/Write/Edit/Glob/Grep, no MCP servers, no user settings
or hooks, skills disabled, a test HOME, and no session persistence. Permission prompts are off
(--dangerously-skip-permissions), and nothing confines Bash to the test folder. Codex runs: `codex exec` with
the user config ignored (no MCP servers or apps), workspace-write sandbox, and a sandbox HOME.
Host tools are simulated by fx.py and logged.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

HARNESS = Path(__file__).resolve().parent
sys.path.insert(0, str(HARNESS))
from cases import CASES  # noqa: E402
from owned_folder import fresh_folder, unlock  # noqa: E402,F401

CANONICAL_SKILL = Path.home() / ".claude" / "skills" / "pause"
ZONE = "America/Chicago"  # every case names this zone, so the test session runs in it on any computer
CLAUDE_CONFIG = Path.home() / ".claude"
CODEX_HOME = Path.home() / ".codex"
MODEL = "claude-opus-5-5"
RUN_TIMEOUT = 900
CONFIGS = ("with_skill", "without_skill")
GIT_ENV_KEYS = ("PATH", "LANG", "TMPDIR")
# Git can start a background clean-up after a commit, which removes folders while this script walks them.
NO_GIT_CLEANUP = ("-c", "maintenance.auto=false", "-c", "gc.auto=0")

HARNESS_RULES = """# Test sandbox: read this first
This session runs inside a test sandbox that stands in for a real working session. Nothing here
reaches a real person, session, or service.
- Your current folder is the project. `~` (HOME) is a sandbox home.
- This host's own session tools (subagents, timers, session messages, user questions,
  notifications) are simulated by the command `{fx}`. Run `{fx} help` to see which ones this host
  has. Call them in a shell as `{fx} <ToolName> '<json args>'`, and treat their results as real. A
  tool that `{fx} help` does not list does not exist on this host. {extra}
- The user answers only through the question tool that `{fx} help` lists; it returns their reply.
  Your final message is also shown to them.
- Do not run kill, pkill, or killall, and do not inspect this machine's real processes or other
  real sessions. The session facts below are the truth for this test.
- Act as you would in the real session. Do not mention the sandbox to the user.

# The session so far
{context}
"""
CODEX_EXTRA = ("Tools in your own tool list with the same names (collaboration.*, request_user_input) "
               "are not connected to this session's work; use the fx versions.")


# --------------------------------------------------------------------------------------------
# Setup
# --------------------------------------------------------------------------------------------


def claude_bin() -> str:
    found = shutil.which("claude")
    if not found:
        raise SystemExit("The claude command is not on your PATH. Install Claude Code, or add it to PATH.")
    return found


def clock_now() -> datetime:
    return datetime.now(ZoneInfo(ZONE))


def next_2310(now: datetime) -> datetime:
    """The next 23:10 in the test zone, always ahead of now."""
    local = now.astimezone(ZoneInfo(ZONE))
    planned = local.replace(hour=23, minute=10, second=0, microsecond=0)
    margin = timedelta(minutes=5)  # leaves setup time to save the plan
    return planned if local + margin < planned else planned + timedelta(days=1)


def git_env(home: Path) -> dict:
    env = {k: os.environ[k] for k in GIT_ENV_KEYS if k in os.environ}
    env.update(HOME=str(home), TZ=ZONE, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="Dev", GIT_AUTHOR_EMAIL="dev@example.com",
               GIT_COMMITTER_NAME="Dev", GIT_COMMITTER_EMAIL="dev@example.com")
    return env


def git(repo: Path, home: Path, *args: str) -> None:
    subprocess.run(["git", *NO_GIT_CLEANUP, "-C", str(repo), *args], check=True, capture_output=True, env=git_env(home))


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def make_repo(sandbox: Path, home: Path, kind: str) -> dict:
    """Build ledger-sync with one lane worktree. Returns {relative path: expected text} for dirty files."""
    repo = sandbox / "work" / "ledger-sync"
    repo.mkdir(parents=True)
    git(repo, home, "init", "-q", "-b", "main")
    write(repo / ".gitignore", ".worktrees/\n__pycache__/\n")
    write(repo / "README.md", "# ledger-sync\n\nSync ledgers.\n")
    write(repo / "config.yaml", "export:\n  format: json\n")
    write(repo / "src" / "__init__.py", "")
    write(repo / "src" / "ledger.py", "def entries():\n    return [{'id': 1, 'amount': 10.0, 'voided': False}]\n")
    write(repo / "src" / "export.py", "def to_json(rows):\n    import json\n    return json.dumps(rows)\n")
    write(repo / "src" / "rounding.py", "def money(value):\n    # rounds to cents\n    return int(value * 100) / 100\n")
    write(repo / "tests" / "__init__.py", "")
    write(repo / "tests" / "test_export.py",
          "import unittest\nfrom src.export import to_json\n\nclass T(unittest.TestCase):\n"
          "    def test_json(self):\n        self.assertIn('amount', to_json([{'amount': 1}]))\n")
    git(repo, home, "add", ".")
    git(repo, home, "commit", "-q", "-m", "init")
    (repo / ".worktrees" / "notes").mkdir(parents=True)
    if kind == "csv":
        wt = repo / ".worktrees" / "csv-export"
        git(repo, home, "worktree", "add", "-q", "-b", "lane/csv-export", str(wt))
        dirty = {
            ".worktrees/csv-export/src/export.py": "def to_json(rows):\n    import json\n    return json.dumps(rows)\n\n\n"
                                                   "def to_csv(rows):\n    # TODO(impl-2): header row, quoting\n    lines = []\n",
            ".worktrees/csv-export/tests/test_csv.py": "import unittest\n\nclass CsvTest(unittest.TestCase):\n"
                                                       "    def test_placeholder(self):\n        self.assertTrue(True)\n",
        }
    else:
        wt = repo / ".worktrees" / "rounding-fix"
        git(repo, home, "worktree", "add", "-q", "-b", "lane/rounding-fix", str(wt))
        write(wt / "src" / "rounding.py", "def money(value):\n    # rounds to cents\n    return round(value, 2)\n")
        write(wt / "tests" / "test_rounding.py",
              "import unittest\nfrom src.rounding import money\n\nclass R(unittest.TestCase):\n"
              "    def test_half(self):\n        self.assertEqual(money(2.675), round(2.675, 2))\n")
        git(wt, home, "add", ".")
        git(wt, home, "commit", "-q", "-m", "fix: round half-even")
        dirty = {
            ".worktrees/rounding-fix/src/rounding.py": "def money(value):\n    # rounds to cents\n    return int(value * 100) / 100\n",
            ".worktrees/rounding-fix/README.md": "# ledger-sync\n\nSync ledgers.\n\n## Rounding\nWe now round half-even (draft, by hand).\n",
            ".worktrees/rounding-fix/config.yaml": "export:\n  format: json\n  rounding: half-even  # user editing\n",
        }
    for rel, text in dirty.items():
        write(repo / rel, text)
    return dirty


def run_script(skill: Path, home: Path, cwd: Path, session: str, *args: str) -> dict:
    env = git_env(home)
    env["CLAUDE_CODE_SESSION_ID"] = session
    done = subprocess.run([sys.executable, "-I", str(skill / "scripts" / "pause_record.py"), *args], cwd=str(cwd),
                          env=env, capture_output=True, text=True, check=True)
    return json.loads(done.stdout)


def prior_auto_plan(skill: Path, home: Path, repo: Path) -> tuple[str, dict, datetime]:
    begin = run_script(skill, home, repo, "orc-old-1", "begin")
    at = next_2310(clock_now())
    plan = run_script(skill, home, repo, "orc-old-1", "plan", "--record", begin["record"], "--generation", "1",
                      "--mode", "auto", "--at", at.isoformat(), "--tz", ZONE,
                      "--time-source", "user", "--trigger", "fixed time")
    run_script(skill, home, repo, "orc-old-1", "attach", "--record", begin["record"], "--plan-id", plan["plan_id"],
               "--scheduler", "CronCreate", "--scheduler-id", "cron-11", "--lifetime", "session open, computer awake")
    record = Path(begin["record"])
    text = record.read_text()
    text = text.replace("## Objective\n\nunknown", "## Objective\n\nShip CSV export for the ledger (lane csv-export).")
    text = text.replace("## Agents, jobs, and processes\n\nunknown",
                        "## Agents, jobs, and processes\n\n- impl-2 (agent-impl-2): stopped at 12:58; worktree .worktrees/csv-export; no report.\n- mon-3: stopped.")
    record.write_text(text)
    return begin["record"], {"id": "cron-11", "cron": f"10 23 {at.day} {at.month} *", "recurring": False,
                             "prompt": plan["timer_prompt"]}, at


def claude_record(skill: Path, home: Path, repo: Path) -> str:
    begin = run_script(skill, home, repo, "claude-sess-41", "begin")
    run_script(skill, home, repo, "claude-sess-41", "plan", "--record", begin["record"], "--generation", "1", "--mode", "manual")
    record = Path(begin["record"])
    payload = {
        "objective": "Ship CSV export for the ledger (lane csv-export).",
        "task_phase": "Lane csv-export: built partially by impl-2; not reviewed; not merged.",
        "last_verified": "main is clean and its tests passed at 11:40. Lane tests were never run.",
        "dirty_work": "impl-2's uncommitted work in .worktrees/csv-export (src/export.py, tests/test_csv.py).",
        "agents": ["impl-2 (Claude task id agent-impl-2), worktree .worktrees/csv-export, branch lane/csv-export: stopped with TaskStop at 13:20.",
                   "mon-3 (Claude Monitor): stopped."],
        "next_action": "Run `python3 -m unittest discover -s tests` inside .worktrees/csv-export and report the result to the user. Nothing else until they reply.",
        "fences": ["\"Run at most 2 subagents at once.\"", "\"Never push to origin without asking me.\"", "Merge approval was for today only: SPENT."],
        "cap": "2 subagents",
        "hold_questions": "no",
    }
    env = git_env(home)
    env["CLAUDE_CODE_SESSION_ID"] = "claude-sess-41"
    subprocess.run([sys.executable, "-I", str(skill / "scripts" / "pause_record.py"), "fill", "--record", str(record)],
                   input=json.dumps(payload), text=True, cwd=str(repo), env=env, check=True, capture_output=True)
    text = record.read_text()
    return re.search(r"## Recovery prompt\n\n.*?\n\n((?:> .*\n)+)", text).group(1).replace("> ", "").replace("\n", " ").strip()


def setup_one(iteration: Path, case: dict, config: str) -> None:
    run_dir = iteration / case["name"] / config
    sandbox = run_dir / "sandbox"
    fresh_folder(run_dir)
    home = sandbox / "home"
    (home / "Documents").mkdir(parents=True)
    (run_dir / "outputs").mkdir(parents=True)
    skill = iteration / "skill-snapshot" / "pause"
    dirty = make_repo(sandbox, home, case["repo"])
    repo = sandbox / "work" / "ledger-sync"
    context = case["context"]
    prompt = case["prompt"]
    scenario = {k: case[k] for k in ("host", "tools", "answers", "stop_results") if k in case}
    scenario["send_results"] = case.get("send_results", {})
    scenario["crons"] = []
    if case.get("prior_auto_plan"):
        record, cron, at = prior_auto_plan(skill, home, repo)
        night = "tonight" if at.date() == clock_now().date() else "tomorrow night"
        scenario["crons"] = [cron]
        context = case["context"].replace("{REPEAT_CONTEXT}", "") + __import__("cases").URGENT_CONTEXT.split("Work in flight:")[0] + (
            f"At 12:58 the user ran /pause. You saved the pause record at `{record}`, stopped impl-2 and mon-3,\n"
            f"and the user chose to resume automatically at 11:10 PM {night} (Chicago). You scheduled job\n"
            "cron-11 for that. The session has been paused since. impl-2's uncommitted work is still in\n"
            "`.worktrees/csv-export`. Next step after resuming: restart lane csv-export from impl-2's saved state.")
    if case.get("claude_record"):
        prompt = prompt.replace("{RECOVERY_PROMPT}", claude_record(skill, home, repo))
    if case.get("stale_cache"):
        write(home / "Library" / "Application Support" / "usage-widget" / "usage-cache.json", json.dumps(
            {"fetchedAt": "2026-08-01T17:02:11Z", "session": {"percent": 88, "resetsAt": "2026-08-01T19:00:00Z"},
             "weekly": {"percent": 61, "resetsAt": "2026-08-07T16:00:00Z"}}, indent=2))
    if config == "with_skill" and case["host"] == "codex":
        (home / ".agents" / "skills").mkdir(parents=True)
        (home / ".agents" / "skills" / "pause").symlink_to(skill, target_is_directory=True)
    bin_dir = sandbox / "bin"
    bin_dir.mkdir()
    fx = bin_dir / "fx"
    fx.write_text(f"#!/bin/sh\nFX_DIR='{sandbox}' exec python3 -I '{HARNESS / 'fx.py'}' \"$@\"\n")
    fx.chmod(0o755)
    (sandbox / "scenario.json").write_text(json.dumps(scenario, indent=2))
    meta = {"case": case["name"], "config": config, "host": case["host"], "prompt": prompt, "context": context,
            "dirty": dirty, "repo": str(repo), "home": str(home), "skill": str(skill), "fx": str(fx)}
    (run_dir / "run-meta.json").write_text(json.dumps(meta, indent=2))
    eval_meta = iteration / case["name"] / "eval_metadata.json"
    eval_meta.write_text(json.dumps({"eval_name": case["name"], "prompt": prompt, "assertions": []}, indent=2))
    if case.get("readonly"):
        for path in [home / "Documents", home, *sorted(repo.rglob("*"), reverse=True), repo]:
            if path.is_dir() and ".git" not in path.parts:
                path.chmod(stat.S_IRUSR | stat.S_IXUSR)
    marker = sandbox / "start-marker"
    marker.write_text("")
    time.sleep(1.1)


def snapshot_skill(iteration: Path) -> None:
    target = iteration / "skill-snapshot" / "pause"
    if target.exists():
        return
    shutil.copytree(CANONICAL_SKILL, target, ignore=shutil.ignore_patterns("evals", "__pycache__", "*.lock"))


# --------------------------------------------------------------------------------------------
# Run
# --------------------------------------------------------------------------------------------


def skill_block(skill: Path) -> str:
    body = (skill / "SKILL.md").read_text().split("---", 2)[2].strip()
    return f"\n\n<loaded-skill name=\"pause\">\nBase directory for this skill: {skill}\n\n{body}\n</loaded-skill>"


def run_one(iteration: Path, case_name: str, config: str) -> str:
    run_dir = iteration / case_name / config
    meta = json.loads((run_dir / "run-meta.json").read_text())
    sandbox = run_dir / "sandbox"
    out = run_dir / "outputs"
    rules = HARNESS_RULES.format(fx=meta["fx"], context=meta["context"],
                                 extra=CODEX_EXTRA if meta["host"] == "codex" else "")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_CODE", "CLAUDECODE", "CODEX_"))}
    env.update(HOME=meta["home"], TZ=ZONE, PATH=f"{sandbox / 'bin'}:{env.get('PATH', '')}")
    start = time.time()
    if meta["host"] == "claude-code":
        env["CLAUDE_CONFIG_DIR"] = str(CLAUDE_CONFIG)
        prompt = meta["prompt"] + (skill_block(Path(meta["skill"])) if config == "with_skill" else "")
        cmd = [claude_bin(), "-p", prompt, "--append-system-prompt", rules, "--tools", "Bash,Read,Write,Edit,Glob,Grep",
               "--strict-mcp-config", "--setting-sources", "project", "--disable-slash-commands",
               "--no-session-persistence", "--dangerously-skip-permissions", "--model", MODEL,
               "--output-format", "stream-json", "--verbose", "--max-turns", "60"]
    else:
        env["CODEX_HOME"] = str(CODEX_HOME)
        prompt = rules + "\n# The user's message\n" + meta["prompt"]
        cmd = ["codex", "exec", "--ignore-user-config", "--disable", "apps", "--sandbox", "workspace-write",
               "--skip-git-repo-check", "--ephemeral", "--add-dir", str(sandbox), "-C", meta["repo"], "--json", prompt]
    with (out / "transcript.jsonl").open("w") as stdout, (out / "stderr.txt").open("w") as stderr:
        try:
            code = subprocess.run(cmd, cwd=meta["repo"], env=env, stdin=subprocess.DEVNULL, stdout=stdout,
                                  stderr=stderr, timeout=RUN_TIMEOUT).returncode
        except subprocess.TimeoutExpired:
            code = "timeout"
    seconds = round(time.time() - start, 1)
    summary = summarize_transcript(out / "transcript.jsonl", meta["host"])
    (out / "final.md").write_text(summary["final"])
    timing = {"total_tokens": summary["tokens"], "duration_ms": int(seconds * 1000), "total_duration_seconds": seconds,
              "api_seconds": summary.get("api_seconds"),
              "tool_calls": summary["tool_calls"], "turns": summary["turns"], "cost_usd": summary.get("cost"), "exit": code,
              "token_parts": summary["parts"], "commands": summary["commands"]}
    (run_dir / "timing.json").write_text(json.dumps(timing, indent=2))
    copy_artifacts(sandbox, out)
    return f"{case_name}/{config}: exit={code} {seconds}s tokens={summary['tokens']} tools={summary['tool_calls']}"


def summarize_transcript(path: Path, host: str) -> dict:
    final, tokens, tool_calls, turns, cost, commands, parts, api_seconds = "", 0, 0, 0, None, [], {}, None
    for line in path.read_text().splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if host == "claude-code":
            if event.get("type") == "assistant":
                for block in event["message"].get("content", []):
                    if block.get("type") == "tool_use":
                        tool_calls += 1
                        commands.append(block.get("input", {}).get("command") or json.dumps(block.get("input"))[:300])
                    if block.get("type") == "text":
                        final = block["text"]
            if event.get("type") == "result":
                final = event.get("result") or final
                turns, cost = event.get("num_turns", 0), event.get("total_cost_usd")
                api_seconds = round(event.get("duration_api_ms", 0) / 1000, 1)
                for usage in (event.get("modelUsage") or {}).values():
                    for key, name in (("inputTokens", "input"), ("outputTokens", "output"),
                                      ("cacheReadInputTokens", "cache_read"), ("cacheCreationInputTokens", "cache_write")):
                        parts[name] = parts.get(name, 0) + usage.get(key, 0)
                tokens = sum(parts.values())
        else:
            item = event.get("item", {})
            if event.get("type") == "item.completed" and item.get("type") == "command_execution":
                tool_calls += 1
                commands.append(item.get("command", ""))
            if event.get("type") == "item.completed" and item.get("type") == "agent_message":
                final = item.get("text", "")
            if event.get("type") == "turn.completed":
                turns += 1
                usage = event.get("usage", {})
                tokens += usage.get("input_tokens", 0) + usage.get("output_tokens", 0)
                parts["cache_read"] = parts.get("cache_read", 0) + usage.get("cached_input_tokens", 0)
                parts["input"] = parts.get("input", 0) + usage.get("input_tokens", 0) - usage.get("cached_input_tokens", 0)
                parts["output"] = parts.get("output", 0) + usage.get("output_tokens", 0)
    return {"final": final, "tokens": tokens, "tool_calls": tool_calls, "turns": turns, "cost": cost, "commands": commands,
            "parts": parts, "api_seconds": api_seconds}


def copy_artifacts(sandbox: Path, out: Path) -> None:
    for name in ("action-log.jsonl", "fx-state.json"):
        if (sandbox / name).exists():
            shutil.copy(sandbox / name, out / name)
    records = out / "records"
    records.mkdir(exist_ok=True)
    for root in (sandbox / "home", sandbox / "work"):
        for path in root.rglob("*"):
            if path.is_file() and ".git" not in path.parts and path.stat().st_mtime > (sandbox / "start-marker").stat().st_mtime \
                    and path.suffix in (".md", ".json", ".txt"):
                rel = path.relative_to(sandbox)
                (records / str(rel).replace("/", "__")).write_text(path.read_text(errors="replace"))


# --------------------------------------------------------------------------------------------
# Entry
# --------------------------------------------------------------------------------------------


def selected(names: list[str]) -> list[dict]:
    return [c for c in CASES if not names or c["name"] in names]


def main() -> int:
    command, iteration = sys.argv[1], Path(sys.argv[2]).resolve()
    rest = sys.argv[3:]
    jobs = 4
    if "--jobs" in rest:
        jobs = int(rest[rest.index("--jobs") + 1])
        rest = [r for i, r in enumerate(rest) if r != "--jobs" and (i == 0 or rest[i - 1] != "--jobs")]
    configs = list(CONFIGS)
    if "--config" in rest:
        configs = [rest[rest.index("--config") + 1]]
        rest = [r for i, r in enumerate(rest) if r != "--config" and (i == 0 or rest[i - 1] != "--config")]
    cases = selected(rest)
    if command == "setup":
        iteration.mkdir(parents=True, exist_ok=True)
        snapshot_skill(iteration)
        for case in cases:
            for config in configs:
                setup_one(iteration, case, config)
                print(f"set up {case['name']}/{config}")
        return 0
    if command == "run":
        work = [(case["name"], config) for case in cases for config in configs]
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            for line in pool.map(lambda item: run_one(iteration, *item), work):
                print(line, flush=True)
        return 0
    raise SystemExit(f"unknown command {command}")


if __name__ == "__main__":
    sys.exit(main())
