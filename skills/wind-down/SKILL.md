---
name: wind-down
description: End a work session cleanly. Let the agents already working finish their current assignments, start nothing new, save a checkpoint, and make the final reply a prompt the user pastes into a fresh session (usually tomorrow). Use for /wind-down or $wind-down, "stop after this agent finishes", "call it a night", "keep working two hours (or until 6 pm), then wind down", or any request whose last message should be a new-session launch prompt. Not for pausing this same session until usage resets (pause), handing off to a session that is already open (rotate), a status update that keeps working, or pausing one job, tool, or computer use.
argument-hint: "[now | in <duration> | at <time>]"
---

# Wind down

The user is done for the day, now or at a set time. The agents already working finish what they
were given. Nothing new starts. The session saves what the next session needs, then its **final
reply is a prompt the user pastes into a fresh session** — and after that, the session stays
stopped.

Two failures matter most, because both happened before: the session wrote the handoff and then
**kept working**, and a handoff **lost the user's agent cap or approvals**. Everything below
guards against those two.

`<skill>` means the folder that holds this file, as you reached it (Codex may reach it through a
symlink). The gate helper is `python3 <skill>/scripts/wind_down.py`; it prints JSON. `arm` prints
this run's `state` path; every later command takes `--state <that path>`.

## Ground rules

- **The gate decides, not you and not a timer.** Admission closes at the cutoff. After that, start
  no new agent, review round, fix round, or development step — even a small one, even one a worker
  suggested. Run `check --state <path>` before every dispatch or development step, and after any
  compaction or resume. Exit 0 = allowed. **Any other exit = closed** — including an error.
- **Draining means finishing, not continuing.** An agent may finish its current assignment,
  including the checks that assignment already includes. A failed check, a "changes requested"
  review, or a suggested patch becomes a next-session item — not another cycle.
- **Do the wind-down yourself.** No new agents to write, review, or research the handoff: they are
  more work to drain.
- **Keep it cheap.** Inspect only what the checkpoint needs. No audits, docs rewrites, releases,
  or cleanups — list those as deferred.
- **Preserve, don't tidy.** Do not commit, stash, reset, push, merge, deploy, or delete anything as
  a wind-down step unless the user's current authority clearly covers it. Dirty work stays as is
  and goes in the checkpoint.
- **Your session only.** Other sessions, their worktrees, and their processes are not yours. Never
  find or message a successor session — that is `rotate`.

## Host notes

Claude Code: `/wind-down`. Codex: `$wind-down` or a request that names the skill. Tool names
differ — when you need to list agents, message or stop one, or set a timer, read
`references/hosts.md` for your host. If a tool is missing, use the fallback there; never call a
tool that is not in your tool list.

## 1. Set the cutoff

- **Immediate** (`/wind-down`, "after this agent finishes", "now"): run
  `wind_down.py arm --now --project-root <root>`. Admission is closed from this moment.
- **Delayed** ("for two hours", "at 6 pm"): `arm --in 2h` or `arm --at 18:00`. The script turns it
  into one date, time, and timezone and saves it. If the time is ambiguous or already past, ask
  once. Then acknowledge in one or two lines:
  > Wind-down set for Wed 16:00 CST. Until then, normal work. At 16:00 I start nothing new; agents
  > running then finish first, so the final prompt comes after they report.
- Set one wakeup at the cutoff if your host has a timer, and confirm it exists by listing it. If
  the host has none, or it only fires while the session is open, say so in that same reply. The
  timer only wakes you to run `check`. A late, early, or duplicate wakeup changes nothing: `check`
  is idempotent and freezes admission at the cutoff instant, not at the wakeup.
- `arm` picks the checkpoint folder (an ignored, untracked handoff folder the project already
  uses, else `~/Documents/claude-handoffs/<project>-<hash>/`; never a config folder). If the
  project rules or the user name a folder, pass `--dir`. Each session gets its own run. Put the
  printed `state` path in your task list so a compaction keeps it; if it is lost anyway,
  `status --project-root <root>` lists the project's runs with their session ids.
  Exit 6: this session already has a run — use `reschedule` or `cancel` on it. Exit 5: no durable
  folder; the gate still works from a temporary folder, but say so in the kickoff and put the
  minimum inline (step 5).
- Only a new instruction from the user moves or cancels the cutoff:
  `reschedule --state <path> --in 1h --user-instruction "<their words>"` or
  `cancel --state <path> --user-instruction "..."`.

**Before the cutoff:** work as usual, within the authority you already have. If nothing
authorized is left before the cutoff, close early with `advance --state <path> --to draining --reason "..."`
rather than idling.

## 2. At the freeze: write the first checkpoint before you wait

Take stock of what is in flight at this moment — this is the drain set. Use what you already know,
agent status tools, logs, and saved reports. Do not message agents just to ask for status.

Fill the checkpoint `arm` created (`references/checkpoint-template.md` shapes it) with a compact
first pass, **before you wait on anyone**. Usage or context can run out mid-drain; a saved
checkpoint survives that.

The parts that must not be lost:

- **The subagent cap, in the user's words, with its scope** — active agents, dedicated lanes,
  nested agents, or across sessions, if the user said. Your runtime's slot count is not the cap. If
  no cap was set, write "unknown — resolve before dispatch". Never borrow a number from an old
  project.
- **Authority:** away mode and question holds; each approval with its condition; approvals already
  used or day-scoped from an earlier day marked **SPENT**; write fences; a context-only start, if
  asked. A handoff cannot renew permission to merge, deploy, publish, message people, or delete.
- **Each lane's real phase:** built, reviewed, fixed, awaiting recheck, checks running, failed,
  reported, interrupted. Idle is not finished — background checks may still be running. A
  passing local check is not CI, a deploy, or customer acceptance.
- **Dirty and untracked work**, per worktree or folder. In a non-Git folder, list the changed files
  and skip SHAs and branches entirely.

## 3. Drain

- Let each in-flight assignment finish. Send a boundary message only when an agent's brief would
  carry it into new work: one message — "Finish only your current assignment, save your report to
  `<reports dir>/<lane>.md`, and stop."
- When a report arrives: save it to the reports folder if it exists only in chat, update that
  lane's row, once. A duplicate report or echo changes nothing.
- Do not dispatch a replacement, a reviewer, a fixer, or a recheck. Do not apply a worker's
  suggested fix yourself. Write each as the next session's work.
- **An idle agent with no report** often started its checks in the background and will not wake on
  its own. Watch that check's own process or log, not the agent. While the check still runs, it
  is progress — even if it is slow. When it ends, send that agent one message asking for its
  report. Collecting a report is part of the current assignment, not new work.
- **A stuck lane** — hung, out of usage, or impossible to inspect: do not wait forever, and do not
  kill it just to finish on time. A check that is slower than you expected is not hung. Watch for
  progress (transcript, files, commits, the check's log). If the user set a limit, use it. If the
  user is here, ask once: wait or stop it. If they are away and the lane shows no progress across
  two checks well apart, save its brief and last known state and record it as "still running at
  stop — unresolved" (or "interrupted" if you stopped it through a supported control and authority
  allowed). Never record it as done.

## 4. Checkpoint and closure check

When the drain set is done or explicitly saved as unresolved:

- Reconcile narrowly: `git status` and HEAD per worktree (label "local"); code-host state only if
  the next action depends on it and it is cheap (label "remote at HH:MM"). Unchecked = "unverified".
- Update the project's state-of-record doc only if the project rules require it at session end and
  current authority allows the write. Otherwise list it under deferred.
- Closure: list what this session still owns — agents, its timers and loops, monitors, background
  tasks, lane processes. Remove your own wind-down timer and any other timer or loop you created
  that would wake the model to do more work. Stop only what you positively identified as this
  session's and are authorized to stop. Leave everything else alone. A job you keep on purpose gets
  a line: owner, output path, risk if the session closes. If you could not verify something, say so.
- **Setup lessons.** Fill the checkpoint's section of that name with at most three fixes to the
  setup, most valuable first. Use only what you already know from this session: something the user
  had to say twice, a mistake a check would have caught, a slow search, missing access, a costly
  tool or agent that gave little, a rule that was stale or in conflict. Each one needs what
  happened, the evidence, and the exact change and file. Pick the strongest fix that fits, in this
  order: remove the cause, a test or lint rule, a hook, a skill, a written rule. Do not search
  transcripts for lessons and do not apply a fix now: the next check-in offers them to the user.
  "None" is a good answer. No secrets and no customer names.
- `advance --state <path> --to checkpointed`.

## 5. The final reply is the kickoff

Read `references/kickoff-template.md` and fill it. Run `advance --state <path> --to stopped`, then send the
kickoff as your **entire** final reply — no preface, no closing report. Closure status goes inside
it, so the next session can tell the user whether the old one is safe to close.

If no file could be saved, say so on the kickoff's second line and include the recoverable minimum
inline — at least the goal, lane phases, cap, fences, and first action. Never claim a saved file
you did not write.

## After the kickoff

The session is stopped. `check` returns closed. If a late report arrives, save it to the reports
folder, append it to the checkpoint's Addendum, and reply with the **updated full kickoff** (still
nothing else) so the last message stays paste-ready. Do not acknowledge the agent. Only a new
instruction from the user resumes work — then `cancel --state <path> --user-instruction "..."` and continue.

## Files

- `scripts/wind_down.py` — the gate: `arm`, `check`, `status`, `advance`, `reschedule`, `cancel`,
  `where`. Exit codes: 0 ok, 2 bad arguments, 3 `check` says closed, 4 no run, 5 no durable folder, 6 run
  exists. Tests: `python3 -m unittest discover -s <skill>/scripts -p 'test_*.py'`.
- `references/checkpoint-template.md`, `references/kickoff-template.md`, `references/hosts.md`.
- `LEARNINGS.md` — read it before you start; add a dated line when a run teaches something new.
