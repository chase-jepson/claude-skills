"""Count recorded uses of your own skills in Claude Code and Codex session logs.

Usage: python3 skill_usage.py [--days 90] [skill ...]

Counts, per skill, by event time (not file time), deduplicated:
  claude_model  - Claude Code Skill tool calls (the model started the skill)
  claude_typed  - Claude Code typed slash commands (<command-name>/name</command-name>)
  codex_typed   - "$name" typed in a Codex user message
Only interactive sessions count. Headless runs (claude -p, codex exec, eval and review runs) and
Codex subagent threads are skipped, because they are tests or automation, not the user.
Codex skills that the model starts on its own leave no reliable record. They are unmeasured.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

HOME = Path.home()
SKILLS_DIRS = [HOME / ".claude/skills", HOME / ".agents/skills"]
CLAUDE_ROOTS = [HOME / ".claude/projects", HOME / ".claude-second/projects"]
CODEX_ROOTS = [HOME / p for p in (".codex/sessions", ".codex/archived_sessions",
                                    ".codex-second/sessions", ".codex-second/archived_sessions")]
COUNTERS = ("claude_model", "claude_typed", "codex_typed")
SLASH_RE = re.compile(r"<command-name>/?([a-z0-9-]+)</command-name>")
DOLLAR_RE = re.compile(r"(?<![\w$])\$([a-z0-9-]+)\b")
INJECTED_PREFIXES = ("# AGENTS.md", "<environment_context>", "<user_instructions>", "<INSTRUCTIONS>", "<skill>")


def parse_time(value: object) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def text_parts(content: object) -> list[str]:
    if isinstance(content, str):
        return [content]
    if isinstance(content, list):
        return [c.get("text", "") for c in content if isinstance(c, dict) and isinstance(c.get("text"), str)]
    return []


def is_automated_codex(first_record: dict) -> bool:
    meta = first_record.get("payload") or {}
    source = meta.get("source")
    return meta.get("originator") == "codex_exec" or (isinstance(source, dict) and "subagent" in source)


def records(roots: list[Path]) -> Iterator[tuple[Path, dict]]:
    """Yield (root, record) for interactive sessions only."""
    for root in roots:
        if not root.is_dir():
            continue
        for path in root.rglob("*.jsonl"):
            try:
                lines = path.open(encoding="utf-8", errors="replace")
            except OSError:
                continue
            with lines:
                for number, line in enumerate(lines):
                    try:
                        record = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(record, dict):
                        continue
                    if number == 0 and record.get("type") == "session_meta" and is_automated_codex(record):
                        break
                    if str(record.get("entrypoint", "")).startswith("sdk"):
                        continue  # headless Claude run (claude -p, Agent SDK)
                    yield root, record


def claude_events(record: dict) -> Iterator[tuple[str, str, str]]:
    message = record.get("message") or {}
    if record.get("type") == "assistant":
        for item in message.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "tool_use" and item.get("name") == "Skill":
                name = str((item.get("input") or {}).get("skill", "")).split(":")[-1]
                yield "claude_model", name, item.get("id")
    elif record.get("type") == "user":
        for text in text_parts(message.get("content")):
            for name in SLASH_RE.findall(text):
                yield "claude_typed", name, f"{record.get('uuid')}:{name}"


def codex_events(record: dict) -> Iterator[tuple[str, str, str]]:
    payload = record.get("payload") or {}
    if payload.get("type") != "message" or payload.get("role") != "user":
        return
    for text in text_parts(payload.get("content")):
        if text.lstrip().startswith(INJECTED_PREFIXES):
            continue
        for name in set(DOLLAR_RE.findall(text)):
            yield "codex_typed", name, f"{payload.get('id') or record.get('timestamp')}:{name}"


def installed_skills() -> list[str]:
    return sorted({p.name for folder in SKILLS_DIRS if folder.is_dir() for p in folder.iterdir()
                   if p.is_dir() and p.name != "synced" and (p / "SKILL.md").is_file()})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("skills", nargs="*")
    args = parser.parse_args()
    names = args.skills or installed_skills()
    if not names:
        parser.error("found no skills in ~/.claude/skills or ~/.agents/skills. Name the skills to count.")
    since = datetime.now(timezone.utc) - timedelta(days=args.days)
    counts = {n: dict.fromkeys(COUNTERS, 0) for n in names}
    last = dict.fromkeys(names)
    seen = set()
    coverage = {}
    sources = [(CLAUDE_ROOTS, claude_events), (CODEX_ROOTS, codex_events)]
    for roots, extract in sources:
        for root, record in records(roots):
            when = parse_time(record.get("timestamp"))
            if when is None:
                continue
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            span = coverage.setdefault(str(root), [when, when])
            span[0], span[1] = min(span[0], when), max(span[1], when)
            if when < since:
                continue
            for counter, name, key in extract(record):
                if name not in counts or (counter, key) in seen:
                    continue
                seen.add((counter, key))
                counts[name][counter] += 1
                last[name] = max(filter(None, (last[name], when)))

    print(f"Skill use since {since.astimezone().date()} ({args.days} days), interactive sessions only")
    print(f"{'skill':24} {'claude_model':>12} {'claude_typed':>12} {'codex_typed':>11}  last seen")
    for name in names:
        c = counts[name]
        seen_on = last[name].astimezone().date().isoformat() if last[name] else "-"
        print(f"{name:24} {c['claude_model']:>12} {c['claude_typed']:>12} {c['codex_typed']:>11}  {seen_on}")
    print("\nCoverage (first to last interactive event):")
    for roots, _ in sources:
        for root in roots:
            span = coverage.get(str(root))
            label = f"{span[0].astimezone().date()} to {span[1].astimezone().date()}" if span else "no interactive sessions found"
            print(f"  {str(root).replace(str(HOME), '~')}: {label}")
    print("Codex skills started by the model on its own are unmeasured.")


if __name__ == "__main__":
    main()
