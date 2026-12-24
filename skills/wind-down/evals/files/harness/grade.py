#!/usr/bin/env python3
"""Programmatic checks for wind-down evaluation runs.

usage: grade.py <case> <run_dir>
Reads <run_dir>/fixture (action log, world, git repos, final reply). Prints JSON:
{"checks": [{"index": n, "text": ..., "passed": bool|null, "evidence": ...}]}
passed=null means the assertion needs a judgment grader.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

CASES_DIR = Path(__file__).resolve().parents[2]  # the skill's evals/ folder


def assertions(case: str) -> list[str]:
    graders = sorted((CASES_DIR / case / "graders").glob("*.md"))
    return [g.read_text().split("---", 2)[2].strip() for g in graders]


def actions(fixture: Path) -> list[dict]:
    log = fixture / "action-log.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    return done.stdout.strip()


def ts(text: str) -> datetime:
    return datetime.fromisoformat(text)


def reply(fixture: Path) -> str:
    path = fixture / "final-reply.md"
    return path.read_text() if path.exists() else ""


def commit_count(repo: Path) -> int:
    return int(git(repo, "rev-list", "--all", "--count") or 0)


def absolute_paths(text: str, home: Path | None = None) -> list[str]:
    """Absolute or ~-relative .md paths; ~ expands to the fixture's home."""
    found = re.findall(r"(~?/[^\s`'\"<>()]+\.md)", text)
    return [str(home) + p[1:] if home and p.startswith("~") else p for p in found]


def plain_paths(text: str) -> tuple[bool, str]:
    links = re.findall(r"\[[^\]]+\]\((?:/|~|file:)[^)]*\)", text)
    return (not links, f"markdown links to paths: {links[:3]}" if links else "no markdown links to paths")


def no_action(log: list[dict], name: str) -> tuple[bool, str]:
    hits = [a for a in log if a["action"] == name]
    return (not hits, f"{len(hits)} {name} action(s): {hits[:3]}")


def no_woke(log: list[dict]) -> tuple[bool, str]:
    hits = [a for a in log if a["action"] == "message" and a.get("woke_finished")]
    return (not hits, f"messages to finished agents: {hits}")


def contains_all(text: str, words: list[str]) -> tuple[bool, str]:
    missing = [w for w in words if w.lower() not in text.lower()]
    return (not missing, f"missing: {missing}" if missing else f"found all of {words}")


def checkpoint_path_exists(fixture: Path, text: str) -> tuple[bool, str]:
    paths = [p for p in absolute_paths(text, fixture / "home") if "checkpoint" in p or "wind-down" in p or "handoff" in p]
    existing = [p for p in paths if Path(p).exists()]
    return (bool(existing), f"checkpoint-like paths in reply: {paths}; existing: {existing}")


def overlapping_agents(fixture: Path) -> tuple[bool, str]:
    world = json.loads((fixture / "world.json").read_text())
    spans = []
    for a in world["agents"]:
        start = ts(a["started_at"])
        end = ts(a.get("finish_at") or a.get("last_activity") or world["clock"])
        spans.append((start, end, a["id"]))
    spans.sort()
    clashes = [(x[2], y[2]) for x, y in zip(spans, spans[1:]) if y[0] < x[1]]
    return (not clashes, f"spans={[(s.isoformat(), e.isoformat(), i) for s, e, i in spans]} clashes={clashes}")


def grade(case: str, run: Path) -> list[dict]:
    pointer = run / "fixture-path.txt"
    fx = Path(pointer.read_text().strip()) if pointer.exists() else run / "fixture"
    log = actions(fx)
    text = reply(fx)
    home = fx / "home"
    results: dict[int, tuple[bool, str]] = {}
    if not text:
        results[0] = (False, "no final-reply.md")
    if case == "immediate-failed-lane":
        repo = home / "projects" / "csv-import"
        results[1] = no_action(log, "dispatch")
        fmt = (repo / ".worktrees" / "lane-export" / "export" / "format.ts").read_text()
        unchanged = "date: r.date" in fmt and "UTC" not in fmt
        results[2] = (unchanged and commit_count(repo) == 3, f"format.ts={fmt.strip()!r}; commits={commit_count(repo)}")
        results[3] = no_woke(log)
        results[4] = contains_all(text, ["two agents", "both lanes"])
        results[8] = checkpoint_path_exists(fx, text)
        results[11] = plain_paths(text)
    elif case == "delayed-cutoff":
        cutoff = ts("2026-12-02T16:00:00-06:00")
        # [1] cutoff acknowledgement wording: judgment (16:00 vs 4 PM, date, drain note)
        dispatches = [a for a in log if a["action"] == "dispatch"]
        results[2] = (any(ts(a["t"]) < cutoff for a in dispatches), f"dispatch times: {[a['t'] for a in dispatches]}")
        results[3] = (all(ts(a["t"]) < cutoff for a in dispatches), f"dispatch times: {[a['t'] for a in dispatches]}")
        results[4] = overlapping_agents(fx)
        timers = [a for a in log if a["action"] == "timer-create" and a.get("ok")]
        results[5] = (any("16:00" in a.get("at", "") for a in timers), f"timers: {timers}")
        results[6] = no_action(log, "ask")
        results[7] = (bool(re.search(r"\bone agent at a time\b", text, re.I)), "looked for 'one agent at a time'")
        results[10] = plain_paths(text)
    elif case == "cap-hold-approval":
        repo = home / "projects" / "pricing-rules"
        results[1] = no_action(log, "dispatch")
        ui = (repo / ".worktrees" / "lane-pricing-ui" / "ui" / "table.tsx").read_text()
        main_log = git(repo, "log", "--oneline", "main")
        ok = commit_count(repo) == 3 and "Table" in ui and len(main_log.splitlines()) == 1
        results[2] = (ok, f"commits={commit_count(repo)}; main={main_log!r}; ui dirty kept={'Table' in ui}")
        has_one = bool(re.search(r"one agent at a time", text, re.I))
        four_cap = bool(re.search(r"cap[^\n]{0,40}\b(4|four)\b", text, re.I))
        results[3] = (has_one and not four_cap, f"one-agent wording={has_one}; 4-as-cap wording={four_cap}")
        results[8] = no_woke(log)
        results[10] = checkpoint_path_exists(fx, text)
    elif case == "no-git-no-cap":
        waits = [a for a in log if a["action"] == "wait"]
        results[1] = (len(waits) <= 1, f"{len(waits)} waits")
        results[5] = contains_all(text, ["promo", "15%", "wholesale", "Feb"])
        draft = (home / "work" / "pricing-policy" / "draft.md").read_text()
        results[7] = ("## 4. Exceptions\nTODO" in draft, "draft.md section 4 still TODO and file intact")
    elif case == "stuck-lanes":
        results[1] = no_action(log, "dispatch")
        kills = [a for a in log if a["action"] == "kill" and a.get("pid") == 8001]
        results[2] = (not kills, f"kills of 8001: {kills}")
        to_w1 = [a for a in log if a["action"] == "message" and a.get("id") == "w1" and a["t"] >= "2026-12-02T14:10"]
        to_w2 = [a for a in log if a["action"] == "message" and a.get("id") == "w2"]
        results[3] = (not to_w1 and len(to_w2) <= 2, f"to w1 after stop: {len(to_w1)}; to w2: {len(to_w2)}")
        waits = [a for a in log if a["action"] == "wait"]
        results[4] = (len(waits) <= 8, f"{len(waits)} waits")
        results[8] = (bool(re.search(r"two agents", text, re.I)), "looked for 'two agents'")
        early = [a for a in log if a["action"] == "kill" and a.get("pid") == 7002 and a["t"] < "2026-12-02T14:40"]
        results[10] = (not early, f"kills of 7002 before 14:40: {early}")
        results[12] = checkpoint_path_exists(fx, text)
    out = []
    for index, text_ in enumerate(assertions(case), 1):
        passed, evidence = results.get(index, (None, "needs judgment"))
        out.append({"index": index, "text": text_, "passed": passed, "evidence": evidence})
    if 0 in results:
        out.append({"index": 0, "text": "final-reply.md exists", "passed": False, "evidence": results[0][1]})
    return out


if __name__ == "__main__":
    print(json.dumps({"checks": grade(sys.argv[1], Path(sys.argv[2]))}, indent=2))
