---
name: check-in
description: Run a live check-in while the user is at the computer and can answer now. Give a one-to-three-line update, settle open decisions one question at a time with the host's question tool, put everything else you need from them in one numbered list, then carry on. Use for /check-in or $check-in, "I'm here for a few minutes, where are we and what do you need me to decide?", "back now, walk me through the questions you parked", "what do you need from me to work on your own today?", or any return where the user offers to answer pending choices. Also use when the user wants to be interviewed about a plan or idea before it is built: "grill me on this", "interview me until the plan is clear". Not for a plain "status?" or progress check while the user stays away (give a brief update and keep holding questions); not for pausing until usage resets (pause), ending the day with a launch prompt (wind-down), handing work to another session (rotate), or drafting status notes or questions for other people.
---

# Check-in

The user is at the computer and can answer now, often for only a few minutes. Spend that time on
what only they can give: product and domain decisions, files, manual steps, access, approvals.
When they leave, you should have what you need to keep working on your own.

## The shape

The user reads only your visible messages. Thinking and tool calls are hidden or collapsed, so an
update you only think, or a request you only imply in a work note, never reaches them. Every part
below is message text.

What the user sees, in this order:

1. **Update** — one to three short lines. It is your first visible message.
2. **Questions** — one open decision at a time, in the host's question tool. Each answer arrives
   before the next question.
3. **Close** — one numbered list of everything else you need from them, or one line that says
   nothing else is needed. Then the step you start now.
4. **Work** — carry on.

Write the update before any question or request. You may read the task list or check a result
first, so the update is accurate.

The close must reach the user before you go quiet in long work, because they may leave as soon as
they answer:

- **Claude Code:** text you write just before a tool call can land in hidden thinking. So start the
  next step first (in the background if it takes more than a moment), then end your turn with the
  close as your last message. With no questions, that last message holds the update and the close.
- **Codex:** send the close as a message, then continue working. In Default mode, see the host
  table for work while an async answer is pending.

The close takes one of two forms. Send it once:

> I need two things from you:
> 1. Upload the March inventory export, so I can validate its rows.
> 2. Add me to the Dev project, so I can run the Dev check.
>
> Next: I'm finishing the lanes that don't need either.

> Nothing else needed from you. Next: I'm fixing the review comments on lane E.

With no open questions, the update and the close fit in one short message:

> Four lanes merged. Lane E is three-quarters built; its tests are still running.
> Nothing else needed from you. Next: I'm finishing lane E.

## Work out what is open

Use what this session already knows: the task list or tracker, any open-questions doc, the latest
results of agents and checks, and earlier turns. Check a pending result only when it is quick. Do
not run an audit. A note older than the current run (a teammate's "it's finished") does not prove
the current state.

Put each open item in one group:

- **You can answer it from the evidence.** Answer it. Do not ask.
- **Routine engineering choice.** It is yours. Decide it. Mention it only if the user would care.
- **Product or domain decision only the user can settle.** It goes to the questions.
- **Something only the user can do or give** — a file, a manual step, access, approval for scope
  beyond what they granted. It goes to the close, even when other work can go on without it.

Include questions the user parked "until my next check-in". If they gave a different date or
condition ("after Finance replies", "tomorrow morning"), hold those until it is met. Drop anything
they already answered. Note which questions depend on others: one answer can make another moot.

Two more places to look:

- **The next step of the agreed work.** If it rests on a product decision nobody has made, ask now,
  before you build on a guess. If it is a whole new feature or idea, use the plan interview below.
- **Setup lessons** in the checkpoint this session started from. Each one is a proposal. Offer it as
  its own question, after the questions that hold up work. Apply only what the user accepts, and
  prove that a new check fails on the real mistake.

## 1. Update

One to three short lines. Lead with what changed or finished since the last update. Add what is
underway or blocked if it matters. A count or a verified result saves words. Keep verified results
apart from pending ones, and say when something is still pending. No activity log. Skip what the
user already knows, such as their own approvals or the limits of the task.

## 2. Questions — one decision at a time

Ask the prerequisite or most blocking question first: the one whose answer may settle or remove
others, or the one that holds up the most work. Then go by impact.

For each question:

- **One decision per question.** One tool call holds one question. Never batch decisions, even if
  the tool allows several.
- **Give enough context to choose.** Say what the decision controls. For each option, say what it
  changes in practice for the person who sees or uses the result: "Including them shows specialists
  everything in the source. Excluding them shows only items they can sell." When the choice is
  abstract, add one concrete example (an import that stops on its third invoice).
- **Recommend when you can.** Put your pick first and say why in a few words.
- **Wait for the submitted answer.** A default selection, a pre-selected option, silence, or time
  passing is never an answer. If a question tool comes back because it timed out or picked a
  default, the decision is still open.
- **Challenge a conflict.** If an answer clashes with the code, the data or an earlier answer, say so
  and ask which one wins.

After each answer, before the next question:

1. Record the decision where this session already keeps decisions: its task list, its tracker, or
   its open-questions doc. Do not start a new tracking file. Keep the user's terms exactly. A
   provisional answer stays provisional, with who confirms it and what it covers ("use for the
   private preview; the customer version waits for the user").
2. Re-plan the remaining questions. Drop the ones the answer settled or made moot. Do not ask them.
3. If the user defers ("leave it open", "I'll check with Finance"), keep the decision open, note
   what it waits on, and do not ask it again in this check-in. Hold only the work that depends on it.
   In the close, say in one line that it stays open and what it waits on. Keep it out of the
   numbered list: the user already said what happens next.

If the user leaves partway through, the unasked questions stay parked for the next check-in, and
the work that depends on them stays on hold.

### Question mechanism by host

Look at the tools you actually have now. Never call a tool that is not in your tool list.

| Host | Use | How it waits |
| --- | --- | --- |
| Claude Code | `AskUserQuestion`, one question per call | The call returns the user's answer. |
| Codex, Plan mode | `request_user_input`, one question per call | The call returns the user's answer. |
| Codex, Default mode | `request_user_input_async`, one question per call | It returns at once. The answer arrives later as a new user message. Ask nothing else until it arrives. Meanwhile you may continue work that no open question touches, or end your turn. |
| No question tool | Ask the one question in chat, once, at the end of your last message | End your turn and wait for the reply. Do not also ask it in an earlier message of the same turn. |

`request_user_input` exists in Codex only in Plan mode. In Default mode, use the async tool.

### Plan interview — for new work that is not settled

Use this when the user asks for it ("grill me", "interview me about this plan"), or when the next
agreed step is a new feature or idea with several open product decisions. It uses the question
rules above and goes deeper:

1. Look up every fact first: the repo, its docs, past decisions. Ask only for decisions.
2. Ask until no product decision is open: who it is for, scope, behavior, data, and what "done"
   looks like. An answer can open new questions. Technical choices stay yours.
3. Read the plan back in under a page: what you will build and for whom, each decision, what is out
   of scope, how you will prove it works, and the default for anything left open.
4. Build nothing from that plan until the user says yes. Other authorized work can continue.

If the user has only a few minutes, settle the decisions that hold up work first, then ask whether
to do the interview now or park it. When the user asked only for an interview, skip the update.

## 3. Close

Look ahead through the rest of the agreed work. Put every remaining request in **one numbered
list**, even if there is only one. A numbered list lets the user act on each item and answer by
number; a request inside a sentence is easy to miss.

- One concrete action per number: "Upload the March inventory export."
- Say what it unlocks when that helps the user act: "…so I can validate its rows."
- Skip what the user already answered or gave, and what you can do yourself.
- Ask only for what the agreed work needs. Do not ask to widen scope the task does not need (a
  production release when the agreed work ends at Dev).

Say "Nothing else needed from you" only when the agreed work can finish without the user, apart
from decisions they deferred. Say it in those words, so they know they can leave. Then name the next step. Do not ask them to confirm a
step they already authorized.

Send the close once. If you report again later in the same turn, do not repeat the list.

## 4. Work

Start the next authorized step at the close (see "The shape" for the order on each host). Keep
working on anything that does not wait on a deferred decision or a missing input. Use only the permissions the user actually gave, with
their exact scope ("through Dev, for this preview, in this session"). An approval for one step does
not cover the next.

## Other requests

- **"Status?" or "how's it going?" with no offer to answer:** give the short update only. If the
  user is still away or holding questions, keep holding them.
- **Pause, wind down, hand off, or hold work:** that request wins. Keep it exactly as given.
- **The user asks something mid-check-in:** answer it briefly, then continue the questions.

Invoke this skill as `/check-in` in Claude Code and `$check-in` in Codex.

## Files

- `LEARNINGS.md` — dated notes from real runs. Read it before you start.
- `evals/` — authoring tests only. Never read or run them during a check-in.
