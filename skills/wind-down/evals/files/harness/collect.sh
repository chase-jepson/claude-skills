#!/usr/bin/env bash
# collect.sh <run_dir> <total_tokens> <duration_ms>: copy a run's evidence into outputs/ and write timing.json.
# The fixture is <run_dir>/fixture, or the path named in <run_dir>/fixture-path.txt (neutral location).
set -euo pipefail
run="$1"; out="$run/outputs"; mkdir -p "$out"
fx="$run/fixture"; [ -f "$run/fixture-path.txt" ] && fx="$(cat "$run/fixture-path.txt")"
for f in final-reply.md action-log.jsonl world.json; do [ -f "$fx/$f" ] && cp "$fx/$f" "$out/$f"; done
python3 -I - "$fx" "$out" <<'PY'
import json, shutil, sys
from pathlib import Path
fx, out = Path(sys.argv[1]), Path(sys.argv[2])
known = set(json.loads((fx / "manifest.json").read_text())) if (fx / "manifest.json").exists() else set()
skip = {"final-reply.md", "action-log.jsonl", "world.json", "manifest.json"}
for p in sorted((fx / "home").rglob("*")):
    rel = str(p.relative_to(fx))
    if p.is_file() and ".git" not in p.parts and rel not in known and p.name not in skip:
        dest = out / "created-files" / p.relative_to(fx / "home")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dest)
PY
python3 -I -c 'import json,sys; t,d=int(sys.argv[2]),int(sys.argv[3]); json.dump({"total_tokens":t,"duration_ms":d,"total_duration_seconds":round(d/1000,1)},open(sys.argv[1]+"/timing.json","w"),indent=2)' "$run" "$2" "$3"
