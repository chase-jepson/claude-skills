# The final reply: a new-session kickoff

The whole final reply is this prompt. Nothing before it, nothing after it — no "Here is your
prompt", no closing summary. Plain text the user can copy as-is: no outer code fence.

Keep the shape below and its labels ("Checkpoint:", "Read, in order:", "State at stop",
"Subagent cap:", "First action:"), even if your host usually formats replies differently. The next
session and the user scan for those labels. Write every path as a plain absolute path — never a
markdown link, because a rendered link shows only its text and the path is lost when the user
copies it. No headings or bold.

The reader is a fresh session with no memory of this one. It may start outside the repository, on
a different host (Claude or Codex), days later. So every path is absolute, every fact carries its
time and its source, and nothing depends on this session's agent IDs, timers, or transcript.

Keep it to roughly 25–50 lines. Point to the checkpoint for detail; do not paste the roadmap, the
spec, or long reports. Drop any line that does not apply (for example, every Git line in a non-Git
task). Never drop the cap line.

## Shape

```
Pick up <project / task> from the session that stopped at <YYYY-MM-DD HH:MM TZ>.
Checkpoint: <absolute path to checkpoint.md>   ← or: "Not saved to disk: <why>. Everything you need is below."
<If the user asked for a context-only start: "Gather context only, then tell the user you are ready. Take no other action until they say so.">

Goal: <one or two lines>
Where: <repo main checkout path>; worktrees: <path — branch — owner: the old session | another session, by name | unknown>   ← non-Git: "Working folder: <path>"

Read, in order:
1. <checkpoint path>
2. <state-of-record doc, if the project has one>
3. <the brief or report the first action needs>
4. <project rules: CLAUDE.md / AGENTS.md paths>

State at stop (<timestamp>; local = this computer, remote = code host as checked at <time>, unverified = not checked):
- <lane>: <real phase> — <evidence> (<label>) — next: <step>
- Uncommitted work: <where, what> — preserved, not committed
- Pending: <checks running, reviews owed, rechecks owed>
- Old session: <"nothing still running (checked HH:MM)" | "still running at stop: <what>, writing to <path>; treat as unresolved">

Rules in force:
- Subagent cap: "<exact words>" (<scope: active agents / lanes / nested / across sessions>)   ← or: "unknown — ask the user before you dispatch any agent"
- Questions: <hold until the user checks in | ask one at a time>
- Allowed: <...>. Needs the user's yes: <...>. Spent — do not reuse: <...>.
- Fences: <files, branches, or systems not to touch>

Open product questions (recommendations, not decisions):
1. <question> — recommended: <...>

Setup lessons: <N> in the checkpoint. Offer them at the user's next check-in. Apply none before a yes.   ← drop this line when there are none

Before you change anything: recheck git status and HEAD in each worktree, who owns each worktree,
the code-host state your first step depends on, and the rules the user gives you now. This prompt is
a snapshot, not proof.
Verify that the previous worker and its jobs have stopped before
restarting a lane. Hold unresolved lanes. Start replacements only
within the verified agent cap and current approvals.

First action: <the next step in the user's own flow — never reorder their steps> — needs: <prerequisites>.
```

## Checks before you send it

- The cap appears in the user's words, with its scope — or says unknown.
- Each lane shows its real phase. Nothing interrupted, failed, or unverified reads as done.
- Spent approvals say spent. No permission is wider than what the user gave.
- The checkpoint path exists (you wrote it in this run), or the prompt says it was not saved.
- No agent ID, session ID, socket, timer ID, or "resume agent X" instruction.
- Every path is plain text, not a link. The "Before you change anything" lines are present.
- It still makes sense to someone who starts in their home folder.
