# Learnings — rotate

Short, dated notes from real runs of this skill. Read them before you start. Add one line when a
run teaches something that will happen again, and the skill does not already say it. Format:
`- YYYY-MM-DD — <what to do> (<evidence>)`. No secrets and no customer names.

Public copy: the lessons are real. Project names and run details are removed.

- 2026-12-20 — Before the final rotation, look for hung shells left by your own earlier Bash calls (`ps` children of $CLAUDE_PID). A shell alias can replace a plain command: `ls` aliased to another tool can hang in background commands. Follow step 7's save and stop checks, then use the full path, such as `/bin/ls`.
- 2026-12-21 — Subagent reports can silently stop arriving in a long session. While lanes run, keep a recurring check (15–20 min) that compares ListAgents with your list of lanes, and read a silent agent's last message in `subagents/*.jsonl`.
- 2026-12-21 — The new session can't message the old session's subagents (they aren't in its ListAgents). Have lanes save their reports before replying to the old session. It forwards the paths after transfer. The new session can also read them from disk. Start fix rounds only after transfer and verified lane release, within the cap.
- 2026-12-21 — An open AskUserQuestion blocks the whole turn: peer forwards and crons queue unread until the user answers. Forward pending reports before asking. Keep the freeze on new work.
