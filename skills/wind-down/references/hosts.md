# Host mechanics

The workflow in SKILL.md is the same on every host. Only the tools differ. Read the section for the
host you are running on. Use a tool only if it is in your tool list now — a name here is a pointer,
not a promise. If a capability is missing, say so in the checkpoint and use the fallback.

## Claude Code

| Need | Use | Notes |
|---|---|---|
| What runs now | Your own context (agents you launched and their notifications), `ListAgents` if listed, background shell tasks and `Monitor`s you started, `CronList` | Agents launched by another session are not yours. |
| Child processes | `pgrep -P "$CLAUDE_PID"` then `ps -o pid=,etime=,command= -p <pid>` | Ignore MCP servers and `caffeinate`. Never match processes with `pgrep -f` and a short pattern: it hits unrelated work. Check a process's cwd (`lsof -a -p <pid> -d cwd`) and args before you touch it. |
| Detached lane jobs | `ps -axo pid=,ppid=,etime=,command= \| grep -F "<worktree path>"` (parent pid 1) | A worker's background checks outlive it and are not your children. Match by the exact worktree path, then confirm cwd. |
| Message an agent | `SendMessage` | A busy agent reads it only after its current turn. A message to a finished agent wakes it for one more turn — so do not send thanks or acks. |
| Stop an agent | `TaskStop` | Only after its state is saved. It does not stop the agent's own background jobs or nested agents; list those by worktree path and stop each one separately. |
| Timer at the cutoff | `CronCreate` with `recurring: false`; confirm with `CronList`; remove with `CronDelete` | Session-scoped: it fires only while this session is open and idle, and the computer is awake. It is gone when Claude Code exits. `ScheduleWakeup` works only inside `/loop`. Say this limit when you acknowledge a delayed wind-down. |
| Ask the user | `AskUserQuestion` | One question at a time. |
| Waiting | End your turn; agent completion notices wake you | No standalone `sleep` loops. |

Timer prompt to use: `wind-down cutoff check: run python3 <skill>/scripts/wind_down.py check --state <state path> and follow the wind-down skill.`

## Codex

Observed in Codex CLI 0.172 (2026-12). Confirm each name in your tool list before you use it.

| Need | Use | Notes |
|---|---|---|
| What runs now | `list_agents`; your own context | Treat an agent you cannot inspect as "unknown", not finished. |
| Wait for a report | `wait_agent` with a timeout | Never wait without a timeout. |
| Message an agent | `send_message` (or `followup_task` for a new instruction) | Use one boundary message at most. `followup_task` adds work — do not use it to assign anything new. |
| Stop an agent | `interrupt_agent` | Only after its state is saved. |
| Shell | `exec` | Same commands as any shell. |
| Timer at the cutoff | None observed | Do not invent one. Rely on the gate: run `check` before every dispatch and at every turn. Tell the user plainly that nothing wakes the session at the cutoff if it is idle. |
| Ask the user | `request_user_input` if listed, else ask in chat | One question at a time. |

Invocation: `$wind-down`, or a plain request that names the skill. `/wind-down` is Claude syntax;
do not assume Codex registers it as a command.

## Any other host, or a missing tool

- No agent inventory: list what you launched from your own context. Mark anything you cannot
  check as "unknown — could not inspect".
- No way to stop an agent: leave it, save its brief and last known state, and say in the kickoff
  that the old session may still have it running.
- No timer: the gate still works; the cutoff takes effect at your next step after it.
- No question tool: ask in chat, one question per message.
- No `python3`: keep the same state by hand — write `state.json` fields (phase, cutoff with
  offset, frozen_at) in the checkpoint's Run section, and compare times with `date` before every
  dispatch.
