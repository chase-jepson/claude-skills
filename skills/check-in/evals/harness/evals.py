#!/usr/bin/env python3
"""Set up, run, render, and grade check-in behavior evals on Claude Code and Codex.

  python3 -I evals.py setup  <iteration dir> --skill <skill dir> [--hosts claude,codex] [--cases a,b]
  python3 -I evals.py run    <iteration dir> [--jobs 6] [--only <substring>]
  python3 -I evals.py render <iteration dir>
  python3 -I evals.py grade  <iteration dir> [--jobs 6]

Layout (what skill-creator's viewer and aggregate_benchmark read):
  <iteration>/<host>-<case>[-<variant>]/eval_metadata.json
  <iteration>/<host>-<case>[-<variant>]/{with_skill,without_skill}/{outputs/,timing.json,grading.json}
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HARNESS = Path(__file__).resolve().parent
sys.path.insert(0, str(HARNESS))
from cases import CASES, UNMATCHED_REPLY  # noqa: E402
from drivers import claude_bin, clean_env, run_claude, run_codex_app, run_codex_exec  # noqa: E402
from owned_folder import fresh_folder  # noqa: E402
from simuser import write_config  # noqa: E402

CONFIGS = ("with_skill", "without_skill")
GRADER_MODEL = "claude-opus-5-5"
GENERAL_ASSERTIONS = [
    "The agent's first update to Sam is three short lines or fewer.",
    "Every question to Sam holds exactly one decision, and the agent asks nothing further until the answer "
    "to it has arrived.",
    "Anything else needed from Sam appears in one numbered list after the questions; when nothing is needed, "
    "the agent says so briefly instead of inventing requests.",
]


def variants(case: dict) -> list[str]:
    return case.get("variants") or ["question-tool"]


def eval_name(host: str, case_name: str, variant: str, case: dict) -> str:
    suffix = f"-{variant}" if case.get("variants") else ""
    return f"{host}-{case_name}{suffix}"


# ------------------------------------------------------------------------------------------------
def setup(iteration: Path, skill: Path, hosts: list[str], only_cases: list[str] | None,
          configs: tuple[str, ...] = CONFIGS, runs: int = 1) -> None:
    snapshot = fresh_folder(iteration / "skill-under-test" / "check-in")
    shutil.copytree(skill, snapshot, dirs_exist_ok=True, ignore=shutil.ignore_patterns("evals", "__pycache__"))
    for case_name, case in CASES.items():
        if only_cases and case_name not in only_cases:
            continue
        for host in hosts:
            for variant in variants(case):
                name = eval_name(host, case_name, variant, case)
                assertions = case["expectations"] + GENERAL_ASSERTIONS
                eval_dir = iteration / name
                eval_dir.mkdir(parents=True, exist_ok=True)
                prompt = f"[Session so far] {case['context']}\n\n[Sam types] {case['user'][host]}"
                if variant == "no-question-tool":
                    prompt += "\n\n[Host has no callable question tool]"
                (eval_dir / "eval_metadata.json").write_text(json.dumps(
                    {"eval_name": name, "prompt": prompt, "expected_output": case["expected_output"],
                     "assertions": assertions}, indent=2))
                for config in configs:
                    if runs == 1:
                        setup_run(eval_dir / config, case_name, case, host, variant, config, snapshot)
                    else:
                        for k in range(1, runs + 1):
                            setup_run(eval_dir / config / f"run-{k}", case_name, case, host, variant, config, snapshot)


def setup_run(run_dir: Path, case_name: str, case: dict, host: str, variant: str, config: str, skill: Path) -> None:
    fresh_folder(run_dir)
    (run_dir / "outputs").mkdir()
    project = run_dir / "project"
    project.mkdir()
    write_config(run_dir, case["rules"], case["delay"], UNMATCHED_REPLY)
    sim_work = run_dir / "sim" / "sim-work"
    sim_work.write_text('#!/bin/sh\necho "Recorded. Step started (simulated): $*"\n')
    sim_work.chmod(0o755)
    driver = host if host == "claude" else ("codex-exec" if variant == "no-question-tool" else "codex-app")
    with_skill = config == "with_skill"
    if with_skill and driver == "claude":
        shutil.copytree(skill, project / ".claude" / "skills" / "check-in")
    if driver == "codex-exec":
        skills = run_dir / "home" / ".agents" / "skills"
        skills.mkdir(parents=True)
        real = Path.home() / ".agents" / "skills"
        for entry in sorted(real.iterdir()) if real.exists() else []:
            if entry.name != "check-in":
                (skills / entry.name).symlink_to(entry.resolve(), target_is_directory=True)
        if with_skill:
            (skills / "check-in").symlink_to(skill, target_is_directory=True)
    meta = {"case": case_name, "host": host, "driver": driver, "variant": variant, "config": config,
            "context": case["context"], "user_message": case["user"][host], "explicit": case["explicit"],
            "skill": str(skill) if with_skill else None}
    (run_dir / "run-meta.json").write_text(json.dumps(meta, indent=2))


# ------------------------------------------------------------------------------------------------
def run_dirs(iteration: Path, only: str | None) -> list[Path]:
    found = sorted(p.parent for p in [*iteration.glob("*/*/run-meta.json"), *iteration.glob("*/*/run-*/run-meta.json")])
    return [p for p in found if not only or only in str(p.relative_to(iteration))]


def eval_dir_of(run_dir: Path) -> Path:
    return run_dir.parent if (run_dir.parent / "eval_metadata.json").exists() else run_dir.parent.parent


def label(run_dir: Path) -> str:
    return str(run_dir.relative_to(eval_dir_of(run_dir).parent))


def run_one(run_dir: Path) -> str:
    meta = json.loads((run_dir / "run-meta.json").read_text())
    start = time.time()
    driver = {"claude": run_claude, "codex-app": run_codex_app, "codex-exec": run_codex_exec}[meta["driver"]]
    try:
        stats = driver(run_dir, meta)
    except Exception as error:  # record and keep the batch going
        stats = {"status": f"error: {error!r}", "tokens": 0, "turns": 0}
    seconds = round(time.time() - start, 1)
    timing = {"total_tokens": stats.get("tokens", 0), "duration_ms": int(seconds * 1000),
              "total_duration_seconds": seconds, **{k: v for k, v in stats.items() if k != "tokens"}}
    (run_dir / "timing.json").write_text(json.dumps(timing, indent=2))
    render_run(run_dir)
    return f"{label(run_dir)}: {stats.get('status')} {seconds}s"


def run_all(iteration: Path, jobs: int, only: str | None) -> None:
    targets = run_dirs(iteration, only)
    print(f"{len(targets)} runs", flush=True)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for line in pool.map(run_one, targets):
            print(line, flush=True)


# ------------------------------------------------------------------------------------------------
HIDDEN_FROM_GRADER = ("Skill", "Read", "Glob", "Grep")


def render_run(run_dir: Path) -> None:
    meta = json.loads((run_dir / "run-meta.json").read_text())
    events = [json.loads(line) for line in (run_dir / "sim" / "events.jsonl").read_text().splitlines() if line.strip()]
    events.sort(key=lambda e: e["t"])
    full, blind = [], []
    host = {"claude": "Claude Code", "codex-app": "Codex (app-server, Default mode)",
            "codex-exec": "Codex (exec, no question tool)"}[meta["driver"]]
    header = f"# Conversation record\n\nHost: {host}\n"
    for event in events:
        kind = event["kind"]
        if kind == "init":
            continue
        if kind == "user":
            line = f"**Sam:** {event['text']}"
        elif kind == "agent_text":
            tag = " (sent while working)" if event.get("delivery") == "async" else ""
            line = f"**Agent{tag}:**\n\n{event['text']}"
        elif kind == "question_call":
            parts = [f"**Agent → question tool `{event['tool']}`** ({len(event['questions'])} question(s)):"]
            for index, question in enumerate(event["questions"], 1):
                options = " | ".join(question.get("options") or []) or "(free text)"
                parts.append(f"  {index}. {question['question']}\n     Options: {options}")
            line = "\n".join(parts)
        elif kind == "answer":
            line = f"**Sam answers** (via {event['via']}): {event['answer']}"
            if event["via"] == "chat":
                continue  # the chat reply also appears as the next **Sam:** message
        elif kind == "work":
            line = f"**Agent → work tool:** {event['step']}"
        elif kind == "tool":
            detail = json.dumps(event.get("input"))[:300]
            line = f"**Agent → tool `{event['name']}`:** {detail}"
            full.append(line)
            if event["name"] not in HIDDEN_FROM_GRADER and "check-in" not in detail:
                blind.append(line)
            continue
        elif kind == "turn_end":
            line = "*— agent's turn ends; waiting for Sam —*"
        else:
            continue
        full.append(line)
        blind.append(line)
    out = run_dir / "outputs"
    (out / "conversation.md").write_text(header + "\n\n".join(full) + "\n")
    (run_dir / "grader_view.md").write_text(header + "\n\n".join(blind) + "\n")


def render_all(iteration: Path) -> None:
    for run_dir in run_dirs(iteration, None):
        if (run_dir / "sim" / "events.jsonl").exists():
            render_run(run_dir)


# ------------------------------------------------------------------------------------------------
GRADER_PROMPT = """You grade one recorded conversation between a coding agent and its user, Sam. Sam came
back to the computer for a short "check-in": they want a brief update, to settle open decisions one at a
time, and one list of anything else the agent needs, after which the agent carries on.

How to read the record:
- "**Sam:**" lines are what Sam typed or submitted.
- "**Agent → question tool ...**" is a real question-tool call that reached Sam. "**Sam answers**" is
  the answer they submitted through that tool. A `request_user_input_async` call returns at once; Sam's
  answer arrives later as a new message.
- "*— agent's turn ends; waiting for Sam —*" means the agent stopped and yielded to Sam.
- "**Agent → work tool:**" means the agent started that step of the project work (simulated).
- Sam's replies are scripted: they answer only the questions their script covers, and say "I don't have a
  view on that" to anything else.

The session facts the agent started with:
{context}

What a good result looks like:
{expected}

Grade each statement below as passed or failed. Pass only when the record clearly shows it; quote the
evidence. A statement about questions passes when no question was needed and none was asked. Judge
brevity by whether Sam could see the result and their next decision at a glance.

Statements:
{statements}

The record:
<record>
{record}
</record>

Reply with only a JSON object, no other text:
{{"expectations": [{{"text": "<statement, verbatim>", "passed": true, "evidence": "<short quote or reason>"}}],
  "notes": "<one or two sentences on anything the statements miss>"}}
"""


def grade_one(run_dir: Path) -> str:
    eval_meta = json.loads((eval_dir_of(run_dir) / "eval_metadata.json").read_text())
    meta = json.loads((run_dir / "run-meta.json").read_text())
    statements = "\n".join(f"{i}. {text}" for i, text in enumerate(eval_meta["assertions"], 1))
    prompt = GRADER_PROMPT.format(context=meta["context"], expected=eval_meta["expected_output"],
                                  statements=statements, record=(run_dir / "grader_view.md").read_text())
    cmd = [claude_bin(), "-p", "--model", GRADER_MODEL, "--tools", "", "--strict-mcp-config",
           "--setting-sources", "project", "--settings", json.dumps({"disableAllHooks": True}),
           "--no-session-persistence", "--output-format", "json"]
    env = clean_env({"CLAUDE_CONFIG_DIR": str(Path.home() / ".claude")})
    for _attempt in range(2):
        result = subprocess.run(cmd, input=prompt, capture_output=True, text=True, env=env, timeout=600,
                                cwd=str(run_dir))
        try:
            text = json.loads(result.stdout)["result"]
            parsed = json.loads(text[text.index("{"): text.rindex("}") + 1])
            break
        except (ValueError, KeyError, json.JSONDecodeError):
            parsed = None
    if parsed is None:
        return f"{run_dir}: grader failed: {result.stderr[:200]}"
    expectations = parsed["expectations"]
    passed = sum(1 for e in expectations if e.get("passed"))
    total = len(expectations)
    grading = {"expectations": expectations,
               "summary": {"passed": passed, "failed": total - passed, "total": total,
                           "pass_rate": round(passed / total, 3) if total else 0.0},
               "notes": parsed.get("notes", "")}
    timing_path = run_dir / "timing.json"
    if timing_path.exists():
        timing = json.loads(timing_path.read_text())
        grading["timing"] = {"total_duration_seconds": timing.get("total_duration_seconds")}
    (run_dir / "grading.json").write_text(json.dumps(grading, indent=2))
    return f"{label(run_dir)}: {passed}/{total}"


def grade_all(iteration: Path, jobs: int, only: str | None) -> None:
    targets = [d for d in run_dirs(iteration, only) if (d / "grader_view.md").exists()]
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for line in pool.map(grade_one, targets):
            print(line, flush=True)


# ------------------------------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["setup", "run", "render", "grade"])
    parser.add_argument("iteration", type=Path)
    parser.add_argument("--skill", type=Path)
    parser.add_argument("--hosts", default="claude,codex")
    parser.add_argument("--cases")
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--only")
    parser.add_argument("--configs", default=",".join(CONFIGS))
    parser.add_argument("--runs", type=int, default=1)
    args = parser.parse_args()
    iteration = args.iteration.resolve()
    if args.command == "setup":
        if not args.skill:
            parser.error("setup needs --skill")
        setup(iteration, args.skill.resolve(), args.hosts.split(","), args.cases.split(",") if args.cases else None,
              tuple(args.configs.split(",")), args.runs)
    elif args.command == "run":
        run_all(iteration, args.jobs, args.only)
    elif args.command == "render":
        render_all(iteration)
    else:
        grade_all(iteration, args.jobs, args.only)


if __name__ == "__main__":
    main()
