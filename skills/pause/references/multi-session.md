# Pausing other sessions

Read this only when the user names other sessions, or says "all sessions", in a pause request. Save
your own record first (urgent path steps 1–3).

Other open sessions are context. They are not permission to control them. Pause exactly the
sessions the user named. If a name matches more than one session, or "all" is unclear, ask one
short question about scope.

## Coordinating

You coordinate this one request. Ask the resume question once, for the whole named scope (urgent
path step 4). The targets do not ask again.

1. **Find each target by id, not by display name.** Use this host's session tools (Claude Code:
   ListAgents; the `rotate` skill's `scripts/find-session.py --session-id` or `<name>` lookup, if
   that skill is installed, finds sessions in other config folders). Two sessions can share a name.
   Do not guess between them. Recheck the chosen ID and address before sending. Treat a
   missing or unverifiable address as unreached.
2. **Send each target one message**, after the user answers the resume question:

   > Coordinated pause from `<your session name and ID>` to `<target ID>` (the user asked). Pause now: load the `pause`
   > skill and follow "Receiving a coordinated pause" in `references/multi-session.md`. Resume plan
   > the user chose: `<manual | auto at ISO time | remind at ISO time>`. You own your own timer.
   > Reply once to `<your address>` with your status, record path and timer ID or "no timer".

3. **Do not retry in a loop.** Send once. If delivery fails, or no reply comes when you next look,
   the target is unreached. Do not start a polling loop to wait for confirmations.
4. **One wake owner per target.** Each reachable target schedules its own timer, because only it can
   reliably wake itself. Do not also schedule one for it. Record each target's owner in your
   record's "Agents, jobs, and processes" section.
5. **Report each target honestly**, with one of these statuses:
   - `local paused`: this session.
   - `confirmed paused`: the target replied with its record path.
   - `request queued`: delivered, no reply yet. A queued message is not a pause.
   - `unreachable`: not found, or delivery failed.
   - `still running`: the target said it is still working, or you can see it is.

   Never write "all sessions paused" unless every named target confirmed.

If this host has no session tools, pause locally and list the named targets that still need the
user's attention.

Do not hand the work to another session or account, or start work elsewhere to get around the
limit. That is `rotate`, and only when the user asks for it.

## Receiving a coordinated pause

Another session sent you a pause request that names a resume plan the user chose there.

1. Verify the sender ID, reply address and your target ID as above. If you cannot verify them,
   follow urgent steps 1–3 locally, schedule nothing, report the doubt locally and stop here.
   Do not send the record path.
2. Follow urgent path steps 1–3.
3. Skip step 4. Use step 5 for the verified plan. Use `--time-source user` for the time the
   user confirmed in the coordinating session. A manual plan has no timer.
4. Reply once to the coordinator: your status, your record path, your timer id or "no timer".

A pause the user asks for directly in your own session is a new invocation. Ask the resume question
again.
