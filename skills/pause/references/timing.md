# Timing: reset times, timezones, and timers

Read this when the user picks an automatic resume or a reminder, or names a reset as the trigger.

## Where a time may come from

A resume time is only as good as its source. In order of preference:

1. **The user states it**, with a date and a timezone ("2 PM Chicago today"). This is a fixed
   time. At that time the plan runs, even with no usage data, unless a known blocker or a newer
   pause stops it.
2. **One fresh reading** of the usage pool that applies, from a tool this host provides, read now.
   Record which pool it was (session or weekly) and when you read it. Read it once. Do not retry
   or poll.

Never use these as a reset time:

- A usage widget or cache whose fetch time is old or unknown. Check its timestamp first.
- An earlier session's reset time, or a reset schedule remembered from history.
- A config folder's name. `.claude` and `.claude-second` are labels. They do not prove two accounts or
  two separate usage pools.
- The computer's timezone, used alone to read a time the user gave without a zone.

## Session and weekly limits

They are different limits. A session reset does not clear a weekly limit. If the user says "until
the reset", ask which limit if it matters and is unclear. If a weekly limit is known to block until
a later time, say so, and offer that later time instead.

## When the time is unknown

Ask once for the date, time, and timezone. If the user does not know, offer: stay paused until they
say resume, or a fixed clock time they choose as a fallback. Record the plan as `manual` until a
time is confirmed. Never claim an automatic wake you could not schedule.

## Writing the time down

Pass `--at` as ISO 8601 with a UTC offset, for example `2026-12-02T14:00:00-06:00`, and
`--time-source user` (the user stated or confirmed it) or `readout` (a fresh usage reading). The
helper refuses a time with no offset, a time in the past, and a `--tz` name whose offset on that
date differs from the one in `--at`. It prints `at_computer_local` and
`cron_local`: the same moment in the computer's own timezone, which most schedulers use. If the
user's timezone differs from the computer's, tell them both times in your confirmation.

## Timers by host

Use only a scheduler that is in your tool list now. Schedule one one-shot timer per plan. Put the
helper's `timer_prompt` in it, word for word: it names the plan id, and a stale plan id is refused.

### Claude Code: CronCreate

- One-shot: `recurring: false`, with minute, hour, day of month, and month all pinned. Use the
  helper's `cron_local`. It rounds up to a whole minute and moves off :00 and :30, because a
  one-shot job on those minutes can fire up to 90 seconds early. `wake` also refuses an early fire
  and keeps the plan, so it never resumes before the reset.
- Session-only: the job lives in this session's memory. It fires only while the session stays open
  and idle, and the computer stays awake. It is gone when Claude Code exits. Say this in your reply,
  and pass it as `--lifetime`.
- The job id it returns is the `--scheduler-id`. Delete superseded jobs with CronDelete.
- Do not use RemoteTrigger or a cloud scheduled task. It starts a different session somewhere else.
  That does not resume this one, and it spends usage elsewhere.

### Codex

The Codex CLI has no timer of its own. `clock.sleep` blocks the current turn and keeps the session
working, so it is not a pause timer. A Claude Code tool reached through an MCP server (such as
`mcp__claude_code__CronCreate`) schedules inside that separate Claude process, and cannot wake
this session. If your tool list has another scheduling or automation tool, check what it does
before you use it. Otherwise record `--scheduler none` and give the manual way back: reopen the
session with `codex resume`, or paste the record's recovery prompt into a new one, then say
"resume".

### Any host

Do not install an operating-system timer (cron, launchd, `at`, systemd), a daemon, or a startup
change to make a timer possible. A pause with no timer is complete: say so, and give the manual way
back.

## When a timer fires

A timer can fire early. Verify the event and saved plan as described in `resume.md`.
Only the helper checks the time boundary. A timer cannot prove the usage pool has reset or
another session stopped.
