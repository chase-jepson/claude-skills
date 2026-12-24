# Learnings — check-in

Short, dated notes from real runs of this skill. Read them before you start. Add one line when a
run teaches something that will happen again, and the skill does not already say it. Format:
`- YYYY-MM-DD — <what to do> (<evidence>)`. No secrets and no customer names.

Public copy: the lessons are real. Project names and run details are removed.

- 2026-12-10 — In Claude Code, the "next step started in the background" must be a harness background task that will notify you. A `nohup … & disown` job never wakes the session, so the session sits idle after the close.
