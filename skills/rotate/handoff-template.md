# Handoff: <from> → <to> (<YYYY-MM-DD HH:MM TZ>)

<!-- Fill in every section. Write "none" when a section is empty. Never delete a section.
     Every time comes from `date`, every SHA from `git ls-remote origin`. Plain, short sentences. -->

## 1. Rotation

- From: `<from>` (<config folder>, sessionId `<id>`, reply address `<uds:/tmp/cc-socks/<pid>.sock or name>`)
- To: `<to>` (<config folder>, project `<project>`, sessionId `<id>`, address `<address>`, started HH:MM)
- Offer: `<id>`, expires <time and timezone>. Verify both sessions, state and evidence before
  replying `ready <id>`. Reject cancelled or expired offers. Start only after the state records
  acceptance before expiry and names your session as current owner.
- Why: <low context | low usage | the user's call | ...>. The user is <present | away until ~HH:MM>.
- State file: `<path to rotation-state file>`
- Rotation notes: `<path to rotation-notes.md>` (<created now | updated | unchanged>)
- Where this file lives, and whether git ignores it: <...>. What does not survive (e.g. `/private/tmp` is wiped at reboot): <...>

## 2. The user's standing rules (carry over word for word)

<!-- Every rule in force NOW, from this conversation, the project memory, and the project CLAUDE.md. -->
- Subagent cap: <N at a time — lanes still running in the old session count against it>
- Questions: <"The user declined the question pass at HH:MM (away or busy). Hold every question until they check in." | "The user went through the questions at HH:MM; rulings below." | question pass skipped, recommendations pending | ask with AskUserQuestion, one at a time>
- Rulings from the question pass: <question → answer (HH:MM), one bullet each — or "none">
- Other rulings this stint: <ruling (HH:MM), and which lanes have NOT acknowledged it yet — or "none">
- Push, merge, and code host: <what is authorized now, and what needs the user's yes>
- Limits: <no prod deploys, no tags, screen open/closed, ...>
- <any other rule, with its date>

## 3. State (verified <YYYY-MM-DD HH:MM TZ>)

- Docs pass: <docs commit or branch @ sha8 | "quick rotation: do the docs pass first" | "not needed">

- `main` = `<sha8>` (from `git ls-remote origin`).
- Branches in flight, one bullet each: `<branch>` `<sha8>` — <lane>; <gate/review status>; owed: <...>.
- Branches I did not make: `<branch>` — "not mine — find its owner first".
- MRs/PRs: <number — state, pipeline, next action>
- Tickets: <#N — state>
- Usage limits: <which account, % or "at limit", reset time — or "none known">

## 4. In-flight lanes (stay with their verified owners until safely released)

| Lane | Kind (subagent / script / watcher) | Task | ETA (from the subagent) | Deadline (HH:MM) | Report path | Worktree | Branch @ last pushed SHA | Transcript |
|---|---|---|---|---|---|---|---|---|
| <name> | subagent | <...> | <HH:MM, or "no ETA yet — mid-task since HH:MM; last file change HH:MM; last commit abc123 (12 min ago); live procs: ..."> | <HH:MM> | <path> | <path> | <branch @ sha8> | <path> |

Deadline = the subagent's ETA + 30 min. With no ETA: the newest file change or commit + 60 min.
Hard cap for every lane: <handoff time + 3 h>.

At a deadline, recheck the owner and lane in the state file. Ignore stale checks. Verify that
the report matches the assignment and check its SHA. Mark it "reported" and do not restart it.
A report alone does not release a lane. For outstanding lanes, progress by the worker itself
moves the deadline +60 min. With no progress or at the hard cap, ask the old session:
- "still running" with a new ETA or proof of progress → set a new deadline. Do not claim.
- "stopped, state saved" → verify the release and check for remaining writers before claiming.
- After 10 minutes without a reply, or if the old session is gone, recheck the session ID,
  saved owner, report, transcript, worktree and running jobs. Silence grants no authority.
  Save state first. Stop only confirmed stalled work that you own and have authority to stop.

Verify release or shutdown and confirm no active writer remains before claiming a lane.
Otherwise mark ownership unresolved and continue other authorized work. Record and verify
the claim under the state lock, tell the old session if reachable and restart only unfinished
work within the cap and approvals.

## 5. What shipped since <from> took over

<Grouped by outcome, one line per group, with SHAs.>

## 6. Next steps after the recorded transfer

1. <...>

## 7. Tools

<Gate scripts, lane rules, briefs, merge recipes, watchers: absolute paths. Say which live in a
scratchpad (a reboot clears it) and what the new session must copy or edit — or "none">

## 8. Read, in order

1. This file.
2. The state file.
3. Rotation notes if available.
4. Memory: `<absolute path>/MEMORY.md`, especially <named memories>.
5. <project docs, plans, ledger tail — absolute paths>

## 9. Waiting on the user

1. <question — recommendation pending the user's decision — where it is queued — or "none">

## 10. Cleanup only the user can run

<Actions that were blocked or denied for agents (branch deletes, worktree removal), in the order
to run them. Never pass these to the new session. — or "none">

## 11. Lessons from this stint

<Only new ones, one line each — or "none">

## 12. Rotation offer

<!-- The exact offer sent in step 5. The state file determines ownership. -->
> <offer message>
