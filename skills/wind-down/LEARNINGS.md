# Learnings — wind-down

Short, dated notes from real runs of this skill. Read them before you start. Add one line when a
run teaches something that will happen again, and the skill does not already say it. Format:
`- YYYY-MM-DD — <what to do> (<evidence>)`. No secrets and no customer names.

Public copy: the lessons are real. Project names and run details are removed.

- 2026-12-03 — For a cutoff past midnight, pass a full ISO date-time to `arm --at` (for example `2026-12-03T02:08-06:00`). A bare HH:MM means today, so it is refused as already past.
- 2026-12-04 — A one-shot timer can fire many hours late when the computer sleeps. A background check can hang meanwhile and hold a shared lock. At the freeze, read each background check's log time and the machine load, not only its status.
- 2026-12-04 — A check that ran across a computer sleep reports hours-long durations and mass timeouts. Record it as VOID, not failed, and rely on the lane's own re-run.
