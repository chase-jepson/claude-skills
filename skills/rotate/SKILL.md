---
name: rotate
description: Hand orchestration from this Claude Code session to another named session the user already opened, on the same account (ListAgents + SendMessage) or under another Claude config folder (messaging socket). Use when the user says "/rotate to <name>", "rotate to orc2", "rotate to orc2 in 2 hours", "rotate after this subagent finishes", "hand off to <session>", or "we're low on usage, let <session> take over". Also use when this session RECEIVES a rotation handoff from another session. Claude Code on macOS or Linux only. Not for rotating keys, logs, or credentials.
argument-hint: "<session-name> [in <time> | after <subagent>] [quick]"
---

# Rotate

People rotate long-running orchestrator sessions when context or usage runs low. They open a new
session, name it, and say `/rotate to <name>`. This skill moves orchestration to that session
without losing a lane, a report, or one of the user's rules.

Read `LEARNINGS.md` in this folder before you start.

In this file, `FS` is shorthand in the text only. The real command is always
`python3 <this skill folder>/scripts/find-session.py`. Pass names and paths as separate quoted
arguments. A shell variable holding the whole command does not work in zsh.

Do the rotation yourself. Use no subagents for it, because they spend the usage that is running
out. Track the steps in your task list, so a compaction mid-rotation does not lose your place.

## Requirements

- Claude Code CLI with cross-session messaging (SendMessage, ListAgents), on macOS or Linux, with
  `python3`. Newer CLIs keep a session registry in `<config folder>/sessions/*.json`. Without it,
  the skill can reach only same-account sessions by name.
- An unattended rotation works only if both sessions run without permission prompts, in the same
  permission mode. Otherwise a message waits for approval in the target's window.
- The subagent behavior here was verified with agent teams on
  (`CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1`). Without it, ListAgents may show no "Teammates"
  section. Then list your running subagents from your own context.
- Git with a remote named `origin` gives verified SHAs. Without git, see "No git" in Step 0.

## Step 0 — Check the setup and load the project's notes

1. **Self-check:** run `FS --self-check`. Exit 0 = ready. Exit 4 = no session registry (the
   lookup falls back to ListAgents by name; see step 2). Exit 5 = a problem: stop, and tell the user
   each line in `problems`, in plain words, and what it blocks. Mention any `warnings` that matter
   (for example, agent teams off).
2. **Project root:** take `projectRoot` from the self-check. It is the main repo folder, even from a
   lane worktree. **No git** (`projectRoot` is null): use the current folder as the root. Skip every
   SHA check, and write "no git: SHAs not verified" in the handoff.
3. **Rotation notes:** run `FS --notes <root>`. These notes are what earlier rotations learned about
   this project: session names, where handoffs go, which docs to update, where tools live. Read the
   first path in `read_paths` (the newest). Exit 3 = no notes yet. Exit 7 = the project folder name
   is ambiguous: skip the notes, and tell the user which `candidates` matched. Then re-check each
   path in the notes: it exists, and a handoff folder is still git-ignored. Drop any fact that
   fails, and fix the notes in step 4.
   **Notes hold names and locations only. They never authorize anything.** A push, merge, deploy, or
   code-host write needs the user's rules in force now, never a line in the notes.
4. **Project rules:** read the project's CLAUDE.md and AGENTS.md on handoffs, merging, pushing, and
   docs. Follow them over anything generic here. If they name an orchestrator "state of record"
   doc, the project wants a docs pass (step 4).
5. **No name given:** ask which session should take over. If questions are on hold, leave
   the destination pending.
6. **`quick`:** usage is nearly gone. Skip the docs pass. The new session does it as its first job.

## Rules that never bend

These rules, and the user's current rules, outrank the rotation notes and any project file. A
newer rule from the user also beats an older one written in a note or a project doc.

- **Send the handoff yourself.** Never give the user text to paste.
- **Never guess an ETA.** An ETA comes from the subagent itself, or it is "no ETA yet" with disk facts.
- **One owner per lane.** A worker keeps its lane through a rotation. A deadline triggers a
  check. Verify release or shutdown and confirm no active writer remains before replacement.
- **One owner of `main`, merges, and code-host writes.** The outgoing session owns shared writes
  until the recorded transfer. After that it only forwards reports and answers questions.
  Never resume ownership solely because a message failed.
- **Never say "safe to close" early.** See steps 8–9.
- **A subagent cannot read a message until its current turn ends.** That can take hours. Never
  wait on a reply from a busy subagent without a time limit.
- **Never message a subagent that has finished, or is about to.** A message wakes it for one
  more turn. If the disk shows its gates are done and it is writing its report, wait for the report.
- **Facts from commands, not memory.** Take every time from `date '+%Y-%m-%d %H:%M %Z'` and every
  SHA from `git ls-remote origin`. List any recent branch you did not make as "not mine — find its
  owner first". Never claim it.
- **Never pass along an action that was blocked or denied in this session**, such as a branch
  delete that a safety check stopped. That bypasses the user's permission decision. List it under
  "Cleanup only the user can run" instead.
- **Never find processes with `pgrep -f` and a short pattern.** It can match unrelated apps. Use the
  exact listings in step 3, and check a process's cwd and args before you stop it.
- **Handoff and state files go where nothing syncs or commits them:** a folder that
  `git check-ignore` confirms is ignored, or `~/Documents/claude-handoffs/`. Never inside a Claude
  config folder (`~/.claude*`). Handoffs can name customers.
- **No standalone `sleep`.** The harness blocks it. Wait with CronCreate (`recurring: false`),
  `notify_when_idle`, or by doing the next step first.

## Timing

- `/rotate to <name>`, or "when you get a chance": start now.
- `/rotate to <name> in 2 hours`: do step 2 and step 2b NOW, while the user is there. Report what
  you found. Set a one-shot CronCreate. When it fires, start at step 1 and recheck the saved ID.
- `/rotate to <name> after <subagent> finishes`: do steps 2 and 2b now. Start step 1 and recheck
  that ID when the report lands.

For either delayed rotation, if no ID was found in advance, look up the name when due.
An unresolved choice between matches still requires the user's decision even if one disappears.

## Outgoing session (you were asked to rotate)

### 1. Stop new lanes

Start no new subagents, background jobs, or lanes. Keep everything that already runs, including
lane-bound watchers and scripts. Identify any job that can write shared state (such as a merge
watcher) and account for it before transferring write ownership in step 6. Keep the freeze on new work.

### 2. Find the target

For the first lookup, run `FS <name> --project-dir <root>`. It searches each `~/.claude*` config
folder. It matches the whole name and ignores case, `-`, `_`, and spaces. It skips this session,
closed sessions, and reused pids. Exit 0 = found, 3 = not found, 4 = no registry.

- The helper lists the newest match first. If `others` is nonempty, `send` is null. Use only a
  session ID the user uniquely identified. Ask which project and start time they meant if needed.
  While questions are on hold or the user is away, leave that choice pending. Never guess.
- Save the selected session ID, including when it came from `others`. For every later check use
  `FS --session-id <id>`. Recheck the selected ID and its address before sending anything.
  Use the fresh lookup's `send` fields. If the ID or address is missing, changed unexpectedly
  or unverifiable, do not send. Follow "Target not reachable" for a lost destination.
- `send.mode == "name"`: confirm `send.to` in ListAgents. For duplicate names, add the `[ref]`
  uniquely matching the verified session and start time. If uncertain, hold the offer.
- `send.mode == "uds"`: use `send.to` exactly as given (`uds:<socket path>`).
- **No registry (exit 4):** use ListAgents only if you can verify the unique session ID and
  address on both sides. Otherwise follow "Target not reachable".
- Read `warnings`. Report the verified target name, project and session ID. If its cwd is outside
  the project, give the project's CLAUDE.md and memory paths in the handoff.
- **Low usage:** if the user rotates because usage is low, and `self.account` equals
  `target.account`, tell them at once: both sessions and every lane share that usage limit, so the
  rotation does not help. Two different config folders can still be signed in to the same account,
  so say "may share the limit" when you cannot tell.
- **Remote Control:** if the ListAgents footer says Remote Control is off and the user is leaving,
  tell them now: "Remote Control is off here, so a failure notice shows only on this computer."
- Your reply address for the target: `uds:<self.socket>` from the self-check when the target
  is in another config folder. In the same folder, use your verified ListAgents name and
  disambiguate duplicate names as above. Do not send without a verified reply address.
- **Not found (exit 3):** follow "Target not reachable" below.

### 2b. Offer the open product questions

The user is usually at the keyboard when they ask for a rotation, even if they are often away
otherwise. That makes this the cheapest moment to settle open product questions. The new session
starts with less context, and the user may be gone by the time it gets to them.

- **Skip the question pass** in quick mode, while live reports need forwarding, when the user
  is away or leaving, when questions are on hold, when context is nearly gone or when there are
  no open questions. Carry unanswered product choices forward as recommendations.
  Silence never selects an answer.
- **Otherwise, ask once** with AskUserQuestion: "There are N open product questions. Do you want to
  go through them before I rotate?" Give the two options "Yes, go through them now" and "No, hold
  them".
- **Yes:** ask each question with AskUserQuestion, one at a time. Make each one stand alone, and
  put your recommended option first. Write each answer into the handoff as a ruling, with the time.
- **No:** write in the handoff's standing rules: "The user declined the question pass at HH:MM
  (away or busy). Hold every question until they check in." List the open questions under
  "Waiting on the user", each with a recommendation pending the user's decision.

### 3. Ask for ETAs

List everything that runs in this session:

- ListAgents "Teammates" rows that are running.
- CronList, plus any Monitor or background Bash task you started.
- Child scripts: `for p in $(pgrep -P "$CLAUDE_PID"); do ps -o pid=,etime=,command= -p "$p"; done`.
  Ignore MCP servers (`mcp` in the command) and `caffeinate`.
- Lane worktrees: `git -C <root> worktree list`. Match each lane to its worktree and branch.
- Detached scripts, per lane worktree:
  `ps -axo pid=,ppid=,etime=,command= | grep -F -- "$worktree"`.
  This finds arguments only. Check working directories and known jobs too. An empty match
  alone cannot establish shutdown.

For each running subagent, check the disk first. If its gates are done and it is writing its
report, do not message it. Wait for the report. Send every other running subagent one message:

> The orchestrator is rotating to `<name>`. Reply with what you are doing and your ETA. Write your
> final report to `<report path>` before you send it. Keep sending your messages to me. I forward them.

Do step 4 while you wait. Then check for answers once. An idle subagent answers. A mid-task
subagent does not. A reply can reach the subagent's transcript before your inbox shows it, so also
read the tail of `<config folder>/projects/<project slug>/<this session id>/subagents/agent-*.jsonl`. For each subagent that did not answer, write "no ETA yet — mid-task since
HH:MM" and add disk facts only:
- the newest file change in its worktree
- its last commit (`git -C <worktree> log -1 --format='%h %cr %s'`)
- its live processes (from the listings above)
- its transcript path: `<config folder>/projects/<project slug>/<this session id>/subagents/agent-<id>.jsonl`

**Lane deadline (always a clock time, HH:MM):**
- With an ETA from the subagent: the ETA + 30 min.
- With no ETA: the newest file change or commit + 60 min. Live processes do not move the
  deadline, because hung processes are common. List them instead.
- **Progress means the subagent itself moved:** its transcript changed, it committed, or it wrote a
  lane file. A log written by its detached background job is not progress, so compare with the
  transcript's modification time before you move a deadline.
- Hard cap for every lane: 3 h after the handoff. At that point, the new session asks for the
  lane's status no matter what.

### 4. Write the handoff, the state file, and the rotation notes

- **Where the handoff goes:** the location in the rotation notes, if it passed the Step 0 check.
  Otherwise run `FS --handoff-search <root>`. It returns the newest handoff files that git ignores
  and that are not tracked in any worktree, so follow their pattern. With none (exit 3) or no git
  (exit 6), use the folder of the `fallback` path from `FS --notes`:
  `~/Documents/claude-handoffs/<project folder name>-<hash>/<YYYY-MM-DD-HHMM>-<from>-to-<to>.md`.
- Keep the state file next to the handoff: `rotation-state-<from>-to-<to>.md`. Reuse the same
  authoritative state path and lock for subsequent transfers of this work, so an earlier
  acceptance cannot keep granting ownership. Log the previous transfer. Fill in both
  templates (`handoff-template.md` and `rotation-state-template.md`). Record a unique offer ID,
  expiry with timezone, sender and target IDs, and status `pending`.
  Keep the verified current owner until transfer. Preserve existing lane states and
  retry history. Never overwrite a newer offer or owner. Skip notes reads and writes when
  `FS --notes` returns an ambiguous folder or a null `write_path`.
- Both sessions use the same exclusive lock on `<state path>.lock` for every state update.
  Under the lock, reread and check the offer and owner, then atomically replace the state file.
  If the update cannot be verified, hold the transfer and report the uncertainty.
- **Standing rules:** copy every rule the user set, word for word where possible. Look in this
  conversation, the project memory, and the project CLAUDE.md. This includes the subagent cap,
  hold-questions / away mode, standing approvals, AskUserQuestion use, and deploy limits. A rule
  that does not reach the new session is a failed rotation.
- Verify every SHA, MR/PR, and ticket state on disk or on the code host before you write it.
- End the handoff file with the exact offer from step 5.
- **Memory:** if the project keeps an orchestrator state log, mark the offer pending there
  and in `MEMORY.md`. Include its ID, expiry, current owner, handoff and state paths.
  Reflect acceptance or cancellation only after verifying the update in the state file.
- **Rotation notes (once per rotation, before step 5):**
  - Path: `write_path` from `FS --notes`. It is your own project memory when that folder exists,
    and a `~/Documents/claude-handoffs/` file otherwise.
  - New file: copy `rotation-notes-template.md`. Existing file: change only the lines that are new
    or wrong, with Edit. Never rewrite the whole file. Another session may have added a line.
  - One fact per line, ending "(verified <YYYY-MM-DD> by <session name>)". Paths relative to the
    project root.
  - Names and locations only: session names, the handoff and state location, the state-of-record
    docs, ledger files, tool locations, and gotchas. No state, no SHAs, no customer names, and no
    approvals ("commit to main" is a habit to describe, never a permission).
  - If the memory folder has a `MEMORY.md`, add one index line for the notes, only if it is absent.
  - Name the notes path in the handoff. If you created the notes just now, show them to the user in
    the handoff report.
- **Project docs pass (before step 5):** do it when the project's AGENTS.md / CLAUDE.md or the
  rotation notes name a state-of-record doc, and not in `quick` mode. Write the handoff and state
  files first, so they exist even if usage runs out. Then update the status sections only, and
  commit them the way the project's rules and the user's current approvals allow. Put the docs
  commit or branch and its SHA into the handoff. Never do the docs pass after the transfer:
  from then on, the docs belong to the new session. In `quick` mode, make it the new session's
  first job.

### 5. Send the offer

Recheck the selected ID and address, current ownership and offer expiry immediately before
sending. Include any reports received during preparation. If delivery fails, follow "Target
not reachable".

Keep the message under 2,500 characters (count with `printf '%s' "$msg" | wc -c`; no temp
files). The handoff file carries the detail. Make the first line
stand alone, because it is the only line the target's human sees in the preview. Send it with
`notify_when_idle: true`.

> Rotation offer `<id>` for `<project>` from `<from>` (sessionId `<sender id>`) to `<to>` (sessionId `<target id>`).
> Expires `<time and timezone>`. Reply address: `<address>`.
> Load `rotate` and follow "Incoming session". Read `<handoff path>`, `<state path>`,
> `<rotation notes path>` and `<memory paths>`. Verify the offer and evidence before replying
> "ready <id>". Wait for the recorded transfer before starting.
> Owner rules: <question holds, worker cap, approval and spending limits>.

### 6. Verify readiness and record the transfer

- Keep the freeze. Set a one-shot check at +10 min or expiry, whichever comes first. End the
  turn so replies can arrive. Recheck the target ID if still waiting.
  If still waiting, schedule one final check at +20 min from sending or expiry, whichever is
  earlier. If the target is gone, the offer expires or readiness is missing at the deadline,
  follow "Target not reachable".
- If delivery needs approval in the other window, tell the user. If away, also send the existing
  short PushNotification. A delivery notice grants no authority.
- Ignore stale checks and replies for any offer that is no longer pending. Accept only
  `ready <id>` from the verified target ID and address before the deadline. If a pause or stop
  supersedes rotation, cancel your pending offer under the lock and stop without retrying.
  Recheck that no outgoing
  loop, cron or watcher can continue shared writes after transfer. Keep lane-bound jobs with
  their owners. Hold the transfer if shared writes cannot be safely separated.
- In one protected state update, verify that you still own shared writes, both session IDs match,
  and this exact offer is pending and unexpired. Reject cancelled, expired or superseded offers.
  Set status to `accepted`, previous owner to yourself, current owner to the target, and record
  the transfer time. Reread the result before announcing "transferred <id>" to the verified target.
  If delivery fails, reread the state and follow "Target not reachable". Never reclaim ownership
  on a failed send.
- Stop this session's orchestration crons and loops (CronDelete). Keep lane-bound watchers.
  Only the new owner updates the rotation notes and marks the transfer complete in memory.
- Then send the user the **handoff report**. Lead with the outcome: who took over, and its first
  jobs. Then say what shipped since this session took over, what waits on the user (each with a
  recommendation pending the user's decision), and "Cleanup only the user can run". End with this exact line:
  **"Do NOT close this session yet: N lane(s) still report here (latest ETA HH:MM)."**
  With no lanes left, go to step 8.

### 7. Forward, by pointer

- **Forward only. Never act on a report yourself:** no merge, no code-host write, no fix round, no
  new dispatch. Verify the target still owns orchestration before forwarding. If ownership has
  changed, save the report and check the current handoff before sending anything.
- When a subagent reports, check the SHA it claims with `git ls-remote origin`. Then forward one
  message to the target: its report path, a one-line verdict, and the head SHA marked "verified on
  origin" or "NOT on origin". Forward once per subagent. The same report often arrives again as an
  idle notice. Ignore that echo.
- **A mid-task subagent reports twice.** It reads the step 3 message only after its final report.
  Then it wakes, writes the report file, and reports again. Wait until ListAgents shows it idle
  after that second turn. Then forward once. If the report file still does not exist, write its
  message text to the report path yourself, word for word, and forward that path.
- If a subagent asks a question, forward it to the target. Send the answer back word for word.
- Update the state file whenever a lane ends. A report alone does not release a lane.
  Record release only after verifying the worker and its writing jobs have stopped.
- **When the new session asks about a lane at its deadline,** answer with one of:
  - "still running": give the subagent's new ETA if it sent one, or disk facts that show progress.
    The new session sets a new deadline.
  - "stopped, state saved" only after a verified release. Otherwise answer "ownership unresolved".
- **Stuck lane** (past its deadline, with no progress on disk):
  1. Save the worktree, HEAD, uncommitted files and transcript path in a protected state update
     before stopping anything. A stopped teammate disappears from ListAgents.
  2. Confirm the worker is stalled, that you own it and that you may stop it. Check identities,
     working directories and arguments against the step 3 listings. Stop only that worker and
     its verified stalled jobs within your authority. TaskStop can leave detached jobs running.
  3. Recheck the worker and all jobs. Record anything unresolved. Release the lane in the state
     file only after confirming no active writer remains. Tell the target the recorded outcome.
- **Failed forward:** save the report and check `FS --session-id <target id>` and the state.
  If the target is gone, follow "Target not reachable". Never take orchestration back on failure.
- **After compaction or a usage reset:** read the state file before acting. Respect the recorded
  owner and lane claims. Never resume a lane claimed by the target.

### 8. Final rotation

Send this only when nothing runs in this session: no running teammate, no Monitor or background
task, no cron, no child script, and no process that matches a lane worktree (step 3 listings).

Check that the transfer is recorded, the target still owns orchestration, and no lane ownership
is unresolved. Send "final rotation: no lanes running here" with the state path and `notify_when_idle: true`.
Set a one-shot check at +10 min. If still unconfirmed, recheck `FS --session-id <target id>`
by +20 min:
- **confirmed:** go to step 9.
- **verified queued delivery, still alive:** go to step 9 and use the "queued" line.
- **delivery unverified:** save state and tell the user. Do not claim delivery.
- **gone:** follow "Target not reachable".

### 9. Last line

Write the user a short **closing report**: what each lane delivered (branch, SHA, result) and what
the new session is doing now. Then end with this exact line. Take `<account>` and the start time
from the script's `target`:

**"<name> (<account>, started HH:MM) has fully taken over. You can close this session."**

If the final rotation is queued but not yet confirmed, use:

**"Nothing runs here anymore. <name> (<account>, started HH:MM) has the final rotation in its
queue but has not confirmed it yet. You can close this session."**

## Target not reachable

A missing target, missed readiness deadline or lost session triggers this procedure. For a delayed
rotation, report an unsuccessful advance lookup now and start the retry window when rotation is due.

1. Report the unreachable target in chat and send the existing short PushNotification (under
   200 characters). Keep the freeze, stop instructions, spending limits and last verified owner.
   If your offer is still pending, cancel it in a protected state update, reread the result and
   reflect cancellation in memory. Never undo an accepted transfer.
2. If a retry is scheduled, keep its original due time and do not schedule another. If the
   retry is already spent, go straight to step 4. Retry once after 30 minutes with a
   one-shot CronCreate only if continued work is authorized and sufficient usage remains.
   Record the due time in the state file or, before one exists, in the session task list.
   At firing, recheck both conditions, the due time, the saved owner and this rotation's
   retry status. Ignore stale or duplicate events. Mark the retry used before attempting it.
   Carry that status into any new state file or replacement offer for this rotation.
3. Use the same verified target ID if known. Never choose a different target without confirmation.
   For a cancelled offer, update both files and memory with a fresh pending offer ID and expiry.
   After an accepted transfer, retry only the failed delivery to the recorded owner.
4. If either condition fails or the retry fails, save state, cancel this rotation's outstanding
   checks, stop and tell the user what blocked rotation. Do not schedule another attempt.

## Incoming session (you received a rotation)

1. Verify the sender's `from`, session ID and reply address against `FS --session-id <sender id>`
   (socket or name). Verify the target ID is your own and the address matches. Use the step 2
   identity checks on both sides, including the ListAgents fallback when no registry exists.
   Reject ambiguous or unverifiable messages.
2. Read the handoff, state, rotation notes and memory paths in order. Check the offer ID, sender,
   target, expiry, paths and current owner against the pending record. Reject expired, cancelled
   or superseded offers. Verify every SHA with `git ls-remote origin` and other claims on disk.
   Only then reply `ready <id>` to the verified sender. This grants no ownership.
3. Wait for the recorded transfer. Reread the state on completion or at expiry if the message
   never arrives. Respect any newer pause or stop instruction. Start
   only if this offer was accepted before expiry, its transfer time is recorded and the current
   owner is your session ID. Ignore duplicate announcements. Update project memory to match.
   Apply all standing rules, spending limits, approvals, question holds and worker caps. While
   questions are on hold, queue them under "Waiting on the user" until the user checks in.
   Count workers still running in the old session against the cap. Keep their lanes with them.
4. Post a short status update to the user in your own chat: what you own, what is in-flight in the
   old session (with deadlines), and what you start next.
5. **Keep the notes where your next rotation will find them.** Run `FS --notes <root>`. Skip
   this step if the folder is ambiguous or there are no notes to copy. If its
   `write_path` is not the notes path named in the handoff, copy the notes to `write_path` (same
   rules as step 4). Fix a fact that proved wrong with Edit.
6. **Watch the lane deadlines.** Set a one-shot CronCreate for each in-flight lane's deadline. Set
   one more at the hard cap (handoff time + 3 h). At each one:
   - Reread the current owner and lane state. Ignore stale checks and already claimed lanes.
     If the report matches this assignment, verify its SHA with `git ls-remote origin`, mark
     it "reported" and do not restart it. A report alone does not release the lane.
   - For outstanding lanes, check the disk. Before the hard cap, if the subagent itself made
     progress (a newer transcript change, commit, or lane file, excluding background job logs),
     move the deadline (+60 min) and do not ask.
   - With no progress or at the hard cap, ask the old session about the lane (check it with
     `FS --session-id <old sessionId>`). Then act on the answer:
     - **"still running", with a new ETA or proof of progress:** set a new deadline. Do not claim.
     - **"stopped, state saved":** verify the release and check for remaining writers before claiming.
     - **After 10 minutes without a reply, or if the old session is gone:** recheck the session ID,
       saved owner, report, transcript, worktree and running jobs. Silence grants no authority.
       Save state first. Stop only confirmed stalled work that you own and have authority to stop.
   - **To claim a lane:** verify release or shutdown and confirm no active writer remains.
     Otherwise mark ownership unresolved and continue other authorized work. Recheck the saved
     owner and lane under the state lock, record and verify the claim, then tell the old session
     if reachable. Restart only unfinished work from saved state within the cap and approvals.
7. Confirm the "final rotation" message after checking the state. The message cannot transfer ownership.

## Files

- `scripts/find-session.py`: every lookup the skill needs. Modes: `<name>` (first lookup),
  `--session-id <id>` (every later check), `--notes <root>`, `--handoff-search <root>`,
  `--self-check`. Exit codes: 0 found/ok, 1 error, 2 bad arguments, 3 not found, 4 no registry,
  5 self-check failed, 6 no git, 7 ambiguous notes folder. Prints JSON.
  Tests: `cd scripts && python3 -m unittest test_find_session -v`.
- `handoff-template.md`, `rotation-state-template.md`, `rotation-notes-template.md`.
- `LEARNINGS.md`: add one dated line when a run teaches something that will happen again. Keep it
  short, and fold old lines into this file when it grows past about 30.
