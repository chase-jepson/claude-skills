# Rotation state: <from> → <to>

<!-- Both sessions read this file after compaction or a usage reset, before they act.
     Use the protected update in step 4 whenever a lane ends, changes owner or gets a new deadline.
     Pending or cancelled offers leave the current owner unchanged. Preserve earlier transfers
     and retry history in the log. Newest log line at the bottom. -->

- Handoff: `<path to handoff file>`
- Offer ID: <id>
- Expires: <time and timezone>
- Offer status: <pending | accepted | cancelled>
- Current orchestrator: <name and sessionId>
- Previous orchestrator: <name and sessionId>
- Ownership transferred at: <time | pending>
- Sender: <name, sessionId and reply address>
- Target: <name, project, sessionId and address>
- Retry for this rotation (including replacement offers): <unused | due at time and timezone | attempted at time | stopped>
- Hard cap for every lane: <handoff time + 3 h>.
- Final rotation: <not sent | sent HH:MM | confirmed HH:MM | queued, not confirmed>

## Lanes

| Lane | Owner | Deadline (HH:MM) | Status | Report path | Saved state (if stopped) |
|---|---|---|---|---|---|
| <name> | <from> | <HH:MM> | <running / reported HH:MM / ownership unresolved / released HH:MM / claimed by <to> HH:MM> | <path> | <worktree, HEAD, uncommitted files, transcript path> |

## Log

- <HH:MM> <who>: <what changed>
