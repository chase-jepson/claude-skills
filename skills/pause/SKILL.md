---
name: pause
description: Pause this agent session right now to save usage. Freeze new work, save a recovery checkpoint, stop owned subagents and loops, then ask how and when to resume — wait for the user, resume automatically at a confirmed time or reset, or remind while staying paused. Use when the user says /pause or $pause, or asks to stop or checkpoint this session now because of a session or weekly usage limit ("we're at 94%, save everything and pause", "two minutes left, checkpoint now", "park this session", "stop spending until my usage resets"), or wants named sessions paused. Also use when a pause timer fires or the user resumes paused work. Not for pausing a video, an import job, the browser, or computer use; not for letting current work finish and then writing a next-session prompt (wind-down); not for handing work to another live session (rotate); not for only asking when usage resets.
---

# Pause

For a timer or resume request, go straight to `references/resume.md`. Do not begin a new pause.
For a new pause, every action spends some of the remaining usage. Get the work
to a recoverable stop in a few short actions, then ask how to resume. A thorough pause that burns the last of the usage on an audit has failed.

`<skill>` below means the folder that holds this file, as you found it (Codex may reach it through a
symlink such as `~/.agents/skills/pause`). The helper is `python3 <skill>/scripts/pause_record.py`.
It prints JSON.

## What holds for every pause

- **The pause starts now, before any question.** Start nothing new: no subagent, fix, review, test
  run, docs pass, or loop. While you wait for an answer, the work stays paused. Silence never picks
  a resume mode.
- **Ask how to resume on every new user pause request.** Never reuse an earlier answer, an earlier pause's
  plan, or a habit. The user decides each time.
- **Never guess when usage resets.** See step 4.
- **Keep everyone's work.** Do not reset, clean, stash, commit, push, merge, deploy, delete
  worktrees, or drop databases as a pause step. Those need the user's current go-ahead. An earlier
  "commit what you have" applied to that moment only.
- **Scope is this session and the work it owns.** Other open sessions are not yours to stop. Pause
  them only when the user names them or says "all sessions": then read
  `references/multi-session.md`, after your own record is saved.
- **Spend little.** No subagents, broad tests, usage polling, or full status audits. Read a
  reference file only when its case applies.

## Urgent path

### 1. Freeze, then save — your first action

Run `pause_record.py begin` from the project folder. It writes this session's record outside the
repo (default `~/Documents/claude-handoffs/<project>-<hash>/pause-<session id>.md`), snapshots git
state, raises the pause generation, and marks any earlier resume plan superseded. A timer from an
earlier pause can then fire, but it cannot resume work.

- If the output has `cancel_now`, delete that timer now when this host owns it (Claude Code:
  CronDelete). Also stop the other model-waking loops you own: your crons, a self-paced `/loop`
  (ScheduleWakeup with `stop: true`), a Monitor that polls. A delete that fails is a line in the
  record, not a blocker.
- If this session paused before and you know that record's path, pass `--record <path>`, so this
  pause updates that record and supersedes its timer.
- If pausing during rotation, check the recorded owner. Cancel your own pending offer under
  the rotation lock and update memory. Never reverse an accepted transfer or stop another
  owner's workers.
- If the script cannot run, write a file with the same headings yourself, next to where the default
  would be. A temp folder (`/tmp`, `$TMPDIR`, `/var/folders`, a session scratchpad) is not durable.
  If the record can only go there, or nowhere, say plainly that no durable record was saved. Then
  put the recovery minimum in your reply itself: objective and phase, next action, cap, fences,
  and each worker's stop status.

### 2. Fill in the recoverable minimum — one call

Pipe one JSON object into `pause_record.py fill --record <record>`. You do not need to read the
record first. Use what you already know; do not run new commands to learn more. Keep each value to
one or two short lines, or a short list of strings. Write `unknown` rather than guess. A partial
record with honest unknowns beats a full one that never got written.

- `objective`; `task_phase`: the current task and its exact phase (built / reviewed / fixed /
  re-checked / merged).
- `last_verified`: what is proven, what was interrupted, what was never checked. An interrupted
  check is not a passed check.
- `dirty_work`: whose each uncommitted change is. The snapshot already lists the files.
- `agents`: per worker: id, owner, worktree and branch, task, report path, stop status.
- `next_action`: the next step the user has authorized.
- `fences`: the user's current rules, word for word: hold-questions or away mode, what needs
  their yes. Mark day-scoped approvals as spent.
- `cap`: the subagent or lane cap exactly as stated, or `unknown`. Never invent one.
- `hold_questions`, `open_questions`.

The helper builds the record's paste-ready recovery prompt from these values, so it works in a
fresh session on either Claude or Codex.

### 3. Stop the owned work that spends usage

For each worker you own, write its line in the record first, because a stopped worker can vanish
from listings. Then interrupt it with the host's control (Claude Code: TaskStop). Make one attempt.
If you cannot confirm the stop, write `stop unconfirmed` and move on. Do not wait for replies.

- **Do not message an idle or finished agent.** The message wakes it and spends usage.
- **Model use is not compute.** Stop what can wake a model. A standalone test run or build can
  finish, or keep running; record it. A critical external write (a migration, a deploy step, an open
  transaction) reaches its safe boundary, or you record exactly where it stands. Never kill
  processes you did not start, or shared servers.
- **Deliberate test breaks.** If a worker was proving a test fails by breaking code, record the
  files and whether the break is still in the tree. Undo it only when it is that worker's own change
  and you know its exact files and contents; never touch other edits. Otherwise mark the lane
  `unsafe to gate or merge until reconciled`.
- Half-written reports, interrupted packaging, and open transactions are `incomplete`, never done.

### 4. Ask how to resume — every time

Ask one question. Use the host's question tool if it has one (Claude Code: AskUserQuestion).
Otherwise ask in chat and end your turn.

> How should I resume?
> 1. Stay paused until you tell me to resume.
> 2. Resume automatically at a confirmed time or reset.
> 3. Remind you at a confirmed time, and stay paused.

If the user's message already gave the mode and the time ("pause until 2 PM, then carry on"), ask
one short confirmation of that plan instead, with the date, time, and timezone spelled out.

If this host has no timer (see Host notes), still ask, but say so in the question: options 2 and 3
cannot wake or remind anyone here. Offer "stay paused until you say resume", and offer to note a
time in the record for the manual way back.

Options 2 and 3 need a date, a time, and a timezone. If one is missing, ask for it next, as its own
question. Take the time from the user, or from one fresh reading of the usage pool that applies, if
the host offers one. Session limits and weekly limits reset at different times. Do not take it from
a cached usage widget, an earlier session's reset time, a config folder's name, or the computer's
clock alone. If the time stays unknown, the plan is manual: say so, and do not promise an
automatic wake. `references/timing.md` has the details.

### 5. Record the plan, then reply

1. Run `pause_record.py plan --record <record> --generation <G> --mode manual|auto|remind`, with
   `<G>` from `begin`'s output. For auto and remind, add `--at <ISO 8601 with UTC offset>
   --tz <timezone name> --time-source user|readout --trigger "<fixed time | session reset per ...>"`.
   Exit 3 means a newer pause owns the record: schedule nothing.
2. For auto and remind, schedule ONE one-shot timer with the output's `timer_prompt`, if this host
   has a scheduler and a verifiable session ID (see `references/timing.md`). Then run `pause_record.py attach --record <record>
   --plan-id <id> --scheduler <name> --scheduler-id <id> --lifetime "<what it depends on>"`. If no
   timer can be verified, run `attach ... --scheduler none` and give the manual way back instead.
3. Reply in a few lines:
   - what is paused, and anything unresolved (a stop you could not confirm, a target you could not
     reach);
   - the record path;
   - the resume plan, and the timer's limits if there is one ("fires only while this session stays
     open and the computer is awake");
   - how to resume by hand: say "resume", or paste the record's recovery prompt into a new session.

Claim a timer only when the scheduler returned an id and `attach` succeeded. If attachment fails,
cancel that job if you own it and report the failure. Pausing does not reset a session or weekly
limit, so never imply that it does.

## When a pause timer fires, or the user says resume

Read `references/resume.md` and follow it before any other action. A timer's message starts with
`[pause timer`.

## A pause request from another session

When another session asks you to pause as part of one request the user made there, follow
"Receiving a coordinated pause" in `references/multi-session.md`. Do not ask the user again.

## Host notes

Check the tools you actually have. A tool name from another host is not a tool you can call. A
missing capability never blocks the local pause: save, stop what you can, ask, and give the manual
way back.

| Need | Claude Code | Codex (check your tool list) | Any other host |
| --- | --- | --- | --- |
| Ask the resume question | AskUserQuestion | `request_user_input`, else ask in chat | Ask in chat |
| Stop a worker | TaskStop | `collaboration.interrupt_agent` | Record `stop unconfirmed` |
| One-shot timer | CronCreate, `recurring: false` | None in the CLI | None |
| Other sessions | ListAgents, SendMessage | None for other sessions | List them as unreached |

Claude Code tools that reach Codex through an MCP server (names like `mcp__claude_code__CronCreate`
or `mcp__claude_code__TaskStop`) act inside that separate Claude process, not in your session. Do
not use them to pause or wake a Codex session.

Invoke it as `/pause` in Claude Code. In Codex, use `$pause` or ask for the pause skill by name.

## Files

- `scripts/pause_record.py`: `begin`, `fill`, `plan`, `attach`, `wake`, `resume`, `status`. Exit 0 ok,
  1 error, 2 bad input, 3 refused (stale, superseded, duplicate, or already claimed), 4 the timer
  fired early (the plan stays live). Tests:
  `cd scripts && python3 -m unittest test_pause_record -v`.
- `references/timing.md`: reset times, timezones, and each host's scheduler.
- `references/resume.md`: what to do when a timer fires or the user resumes.
- `references/multi-session.md`: pausing sessions the user names, and receiving such a request.
- `LEARNINGS.md`: dated notes from real runs.
- `evals/`: authoring tests only. Never read or run them during a pause.
