#!/usr/bin/env python3
"""Write grading.json for every run of one case: scripted checks + blind judgment grades.

usage: merge_grades.py <iteration_dir> <case> <packets_dir> <map_file>
Assertions that neither source graded are left out and listed in a note.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from grade import grade  # noqa: E402


def main() -> int:
    iteration, case, packets, map_file = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4])
    label_of = {run: label for label, run in json.loads(map_file.read_text()).items()}
    grades_path = packets / case / "grades.json"
    raw = json.loads(grades_path.read_text())["runs"] if grades_path.exists() else {}
    judged = {key.removeprefix("run-"): value for key, value in raw.items()}  # graders write "A" or "run-A"
    for run in sorted(p for p in (iteration / case).iterdir() if p.is_dir() and (p / "outputs").is_dir()):
        label = label_of.get(run.name)
        by_index = {e["index"]: e for e in judged.get(label, {}).get("expectations", [])}
        expectations, ungraded = [], []
        for check in grade(case, run):
            if check["passed"] is not None:
                expectations.append({"text": check["text"], "passed": bool(check["passed"]),
                                     "evidence": f"[script] {check['evidence']}"})
            elif check["index"] in by_index:
                j = by_index[check["index"]]
                expectations.append({"text": check["text"], "passed": bool(j["passed"]),
                                     "evidence": f"[blind grader] {j['evidence']}"})
            else:
                ungraded.append(check["text"])
        passed = sum(e["passed"] for e in expectations)
        out = {"expectations": expectations,
               "summary": {"passed": passed, "failed": len(expectations) - passed, "total": len(expectations),
                           "pass_rate": round(passed / len(expectations), 2) if expectations else 0.0},
               "ungraded": ungraded,
               "uncovered_issues": judged.get(label, {}).get("uncovered_issues", [])}
        timing = run / "timing.json"
        if timing.exists():
            out["timing"] = json.loads(timing.read_text())
        (run / "grading.json").write_text(json.dumps(out, indent=2))
        print(f"{case}/{run.name}: {passed}/{len(expectations)}" + (f" (ungraded {len(ungraded)})" if ungraded else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
