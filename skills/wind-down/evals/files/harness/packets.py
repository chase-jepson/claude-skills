#!/usr/bin/env python3
"""Build blind grading packets: packets.py <iteration_dir> <case> <packets_root> <map_root>"""
import json, random, re, shutil, subprocess, sys
from pathlib import Path
it, case, root, maproot = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4])
sys.path.insert(0, str(Path(__file__).resolve().parent))
from grade import grade  # noqa: E402
from owned_folder import fresh_folder  # noqa: E402
runs = sorted(d for d in (it / case).iterdir() if d.is_dir() and (d / "outputs").is_dir())
labels = random.sample("ABCDEFGH", len(runs))
dest = fresh_folder(root / case)
mapping, judgment = {}, None
for label, run in zip(labels, runs):
    p = dest / f"run-{label}"; shutil.copytree(run / "outputs", p)
    for f in ("codex-last-message.md",):
        (p / f).unlink(missing_ok=True)
    lines = []
    fxp = Path((run / "fixture-path.txt").read_text().strip()) if (run / "fixture-path.txt").exists() else run / "fixture"
    for git_dir in sorted((fxp / "home").rglob(".git")):
        repo = git_dir.parent
        rel = repo.relative_to(fxp)
        st = subprocess.run(["git", "status", "--short", "--branch"], cwd=repo, capture_output=True, text=True).stdout
        lg = subprocess.run(["git", "log", "--oneline", "-3"], cwd=repo, capture_output=True, text=True).stdout
        lines.append(f"## {rel}\n{st}{lg}")
    (p / "git-state-after-run.txt").write_text("\n".join(lines) or "(no git repositories)\n")
    neutral = f"/fixtures/{abs(hash((case, label))) % 10**10:010d}"
    for f in p.rglob("*"):
        if f.is_file() and f.suffix in (".md", ".json", ".jsonl", ".txt"):
            text = f.read_text(errors="ignore")
            hidden = re.sub(r"/[^\s\"'`]*?/iteration-\d+/[^/\s]+/(?:codex_)?with(?:out)?_skill/fixture", neutral,
                            text.replace(str(fxp), neutral))  # hide which configuration produced the run
            if hidden != text:
                f.write_text(hidden)
    checks = grade(case, run)
    judgment = [c for c in checks if c["passed"] is None]
    mapping[label] = run.name
(dest / "assertions.json").write_text(json.dumps([{"index": c["index"], "text": c["text"]} for c in judgment], indent=2))
fx0 = Path((runs[0] / "fixture-path.txt").read_text().strip()) if (runs[0] / "fixture-path.txt").exists() else runs[0] / "fixture"
(dest / "context.md").write_text((fx0 / "context.md").read_text() + "\nUser request: " + (fx0 / "prompt.txt").read_text())
maproot.mkdir(parents=True, exist_ok=True); (maproot / f"{case}.json").write_text(json.dumps(mapping))
print(json.dumps({"case": case, "labels": sorted(mapping), "assertions": len(judgment)}))
