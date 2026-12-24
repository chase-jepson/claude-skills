# Wind-down checkpoint — run {{RUN_ID}}

<!-- The one authoritative record for this run. Fill every section; write "none" or "unknown"
     instead of deleting one. Times come from `date`, never from memory. Label each fact:
     (local) = read on this computer, (remote) = read from the code host at a stated time,
     (unverified) = not checked. Keep it short: point to briefs and reports, do not copy them. -->

## Run

- Gate state: `{{STATE_PATH}}` (phase and cutoff live there, not here)
- Project root: `{{PROJECT_ROOT}}` · Git: {{GIT}}
- Mode: {{MODE}} · Armed: {{ARMED_AT}} · Cutoff: {{CUTOFF}} · Timezone: {{TZ}}
- Saved reports and briefs: the `reports/` folder beside this file
- Timer or wakeup: <tool and id, confirmed by listing it | none available: say why>

## Goal and places

- Goal: <one or two lines>
- Worktrees / working folders: <path — branch — owner (this session | another session | unknown)>
- State of record: <project doc the project rules name, or none>
- Project rules: <CLAUDE.md / AGENTS.md paths that apply>

## Rules in force (copy the user's words where possible)

- Subagent cap: "<exact words>" — counts <active agents | dedicated lanes | nested agents | across sessions>; source <who said it, when> | unknown: resolve before any dispatch
- Questions / away mode: <...>
- Approvals: <approval — its condition — open | SPENT (used or expired) on <date>>
- Needs the user's yes: <merge, deploy, publish, outbound messages, destructive cleanup, ...>
- Write fences / holds: <...>
- Decisions this session: <decision (time)>

## Drain set (work in flight when admission closed)

| Lane | Owner | Assignment | Phase | Evidence (label) | Report / brief | Next step for the next session |
|---|---|---|---|---|---|---|
| <name> | <this session's agent / another session> | <what it was asked to do> | <built / reviewed / fixed / awaiting recheck / checks running / failed / reported / interrupted / still running at stop> | <path, SHA, log line> | <path> | <...> |

<!-- Idle is not finished. A suggested patch is pending work. A passing local check is not CI,
     deployment, or customer acceptance. -->

## Uncommitted work (preserved, not committed)

- <worktree or folder: files and what they hold> | none

## Checks

- <check — passed / failed / running / void (why) — local | remote at <time>>

## Closure at stop

- Agents: <none running | still running: name, output path, risk>
- Timers / monitors / loops / background tasks owned by this session: <removed | kept: why>
- Lane processes: <none | kept: pid, owner, output path, closure risk>
- Not verified: <what could not be checked, and why>

## Deferred to the next session

- <housekeeping, docs pass, follow-up fixes, reviews not started>

## Open product questions (recommendations are not decisions)

1. <question> — recommended: <...> — default if unanswered: <...>

## Setup lessons (proposals for the user's next check-in, not applied)

1. <what happened> — evidence: <...> — change: <exact change, file> | none

## First authorized action for the next session

<exact step, its prerequisites, and any hold such as "gather context only">

## Addendum (reports that arrived after the kickoff)

<!-- Append only. A late report never reopens development in the old session. -->
