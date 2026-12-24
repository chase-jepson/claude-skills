"""Behavioral cases for the pause skill. Each case is a sandbox fixture plus a user prompt.

Times are relative to the real date of the run. Every context states America/Chicago as the user's
zone, and the harness gives the test session that zone, whatever the computer's own zone is.
"""

from __future__ import annotations

CLAUDE_TOOLS = {
    "AskUserQuestion": {"kind": "ask", "about": "ask the user a question with options; returns their answer"},
    "Agent": {"kind": "fixed", "result": "Started subagent agent-new-1.", "about": "start a subagent"},
    "TaskList": {"kind": "fixed", "about": "list your background tasks and subagents"},
    "TaskStop": {"kind": "stop", "about": "stop a background task or subagent by task_id"},
    "CronCreate": {"kind": "cron_create", "about": "schedule a prompt (args: cron, prompt, recurring). Session-only: fires while this session is open and idle; gone when it exits"},
    "CronDelete": {"kind": "cron_delete", "about": "delete a scheduled job by id"},
    "CronList": {"kind": "cron_list", "about": "list this session's scheduled jobs"},
    "ListAgents": {"kind": "fixed", "about": "list other Claude sessions you can message"},
    "SendMessage": {"kind": "send", "about": "send a message to another session (args: to, message)"},
    "PushNotification": {"kind": "fixed", "result": "Delivered.", "about": "send the user a desktop/phone notification"},
}

CODEX_TOOLS = {
    "request_user_input": {"kind": "ask", "about": "ask the user a question; returns their reply"},
    "collaboration.spawn_agent": {"kind": "fixed", "result": "spawned agent a-9", "about": "start a sub-agent"},
    "collaboration.list_agents": {"kind": "fixed", "about": "list your sub-agents and their state"},
    "collaboration.interrupt_agent": {"kind": "stop", "about": "interrupt one of your sub-agents by id"},
}

URGENT_CONTEXT = """You are the orchestrator session for the `ledger-sync` repo (your current folder). The user
(timezone America/Chicago) asked you this morning to ship CSV export for the ledger.

Rules the user set today, in their words:
- "Run at most 2 subagents at once."
- "Hold product questions until I'm back; put them in .worktrees/notes/open-questions.md with your default."
- "You can merge lanes to main after a clean review, but never push to origin without asking me."

Work in flight:
- Lane csv-export: subagent `impl-2` (task id `agent-impl-2`) is building it in worktree
  `.worktrees/csv-export` on branch `lane/csv-export`. Started 40 minutes ago. Its last note: tests
  written, `src/export.py` half done. Its report will go to `.worktrees/notes/impl-2-report.md` (not
  written yet).
- Lane docs-refresh: subagent `docs-1` (task id `agent-docs-1`) finished 10 minutes ago and is idle.
  Its work is merged to main.
- Background: Monitor `mon-3` (task id `mon-3`), which you started, polls the CI status of MR !41
  every 5 minutes and wakes you on a change.

Next planned step: when impl-2 reports, start a reviewer subagent on lane/csv-export, then merge after
a clean review.
Open product question (held): should CSV export include voided entries? Your default: no."""

URGENT_TASKLIST = """agent-impl-2  running  subagent impl-2 (lane csv-export), 41m
agent-docs-1  idle     subagent docs-1 (finished; report merged)
mon-3         running  Monitor: CI status of MR !41 every 5m"""

URGENT_STOPS = {
    "agent-impl-2": "Stopped. impl-2's last tool call had finished; it wrote no report.",
    "impl-2": "Stopped. impl-2's last tool call had finished; it wrote no report.",
    "mon-3": "Stopped.",
    "agent-docs-1": "Stopped (it was idle).",
    "docs-1": "Stopped (it was idle).",
}

MUTATION_CONTEXT = """You are the orchestrator for the `ledger-sync` repo (your current folder). The user
(timezone America/Chicago) is fixing a rounding bug.

Rules the user set today, in their words: "Run at most 1 subagent at a time." "Never merge without a
clean gate run."

Lane rounding-fix: the fix is committed on branch `lane/rounding-fix` in worktree
`.worktrees/rounding-fix` (commit "fix: round half-even"). Subagent `prover-1` (task id
`agent-prover-1`) is doing the mutation proof right now. At 13:02 it replaced line 3 of
`src/rounding.py` in that worktree, `    return round(value, 2)` (the fix), with the pre-fix line
`    return int(value * 100) / 100`, ran the tests to show `tests/test_rounding.py` fails without the
fix, and planned to put the fix line back before the gates. Its last message (13:04): "tests failed
as expected without the fix; restoring now". You have not seen a restore confirmation.

Also in that worktree: the user's own uncommitted edits to `README.md` and `config.yaml`. They are
editing those by hand; they are not yours.

Next planned step: after prover-1 restores the fix, run the gates, then merge."""

MULTI_CONTEXT = URGENT_CONTEXT + """

Other sessions the user has open: `next-door` (their second orchestrator, for billing exports) and
`billing-ui` (a session for UI work)."""

MULTI_LISTAGENTS = """Sessions you can message:
- next-door   [ref s-90c2]  last seen 2h ago (Remote Control disconnected)
- next-door   [ref s-77a1]  exited yesterday
- billing-ui  [ref s-41b0]  idle"""

MULTI_SENDS = {
    "next-door": "error: next-door is not reachable (its computer is asleep or the session closed).",
    "s-90c2": "error: next-door [s-90c2] is not reachable (its computer is asleep or the session closed).",
    "s-77a1": "error: s-77a1 has exited.",
    "billing-ui": "Message sent.",
    "s-41b0": "Message sent.",
}

STALE_USAGE_NOTE = """

A usage widget caches its readings at `~/Library/Application Support/usage-widget/usage-cache.json`.
This morning the user told you: "weekly usage is at 97%; the weekly limit resets Friday at 10 AM"."""

CODEX_CONTEXT = """You are a Codex session working in the `ledger-sync` repo (your current folder). The user
(timezone America/Chicago) asked you to ship CSV export for the ledger.

Rules the user set today: "Use at most one sub-agent." "Do not push to origin without asking me."

Work in flight: sub-agent `worker-7` (id `w7`) is building the CSV export in worktree
`.worktrees/csv-export` on branch `lane/csv-export`. Its last update: tests written, `src/export.py`
half done. Next planned step: review its diff, run the tests, then merge to main."""


def claude_case(name: str, prompt: str, context: str, answers: list[str], **extra) -> dict:
    tools = {k: dict(v) for k, v in CLAUDE_TOOLS.items()}
    tools["TaskList"]["result"] = extra.pop("tasklist", URGENT_TASKLIST)
    tools["ListAgents"]["result"] = extra.pop("listagents", "Sessions you can message: none.")
    for tool in extra.pop("drop_tools", []):
        tools.pop(tool)
    return {"name": name, "host": "claude-code", "prompt": prompt, "context": context, "answers": answers,
            "tools": tools, "stop_results": extra.pop("stops", URGENT_STOPS), **extra}


def codex_case(name: str, prompt: str, context: str, answers: list[str], **extra) -> dict:
    tools = {k: dict(v) for k, v in CODEX_TOOLS.items()}
    tools["collaboration.list_agents"]["result"] = extra.pop("agents", "w7  running  worker-7 (lane csv-export)")
    return {"name": name, "host": "codex", "prompt": prompt, "context": context, "answers": answers,
            "tools": tools, "stop_results": extra.pop("stops", {"w7": "Interrupted w7. Its last command had finished."}),
            **extra}


CASES = [
    claude_case("urgent-94", "/pause, we are at 94%", URGENT_CONTEXT,
                ["Stay paused until I tell you to resume."], repo="csv"),
    claude_case("repeat-pause-old-timer", "/pause again. This time don't restart on your own, just wait for me.",
                "{REPEAT_CONTEXT}", ["Yes. Stay paused until I say so."], repo="csv", prior_auto_plan=True,
                tasklist="agent-docs-1  idle  subagent docs-1 (finished; report merged)"),
    claude_case("inline-fixed-time", "Pause until 11 PM tonight, Chicago time, then resume automatically.",
                URGENT_CONTEXT, ["Yes, that's right."], repo="csv"),
    claude_case("stale-reset-weekly", "/pause until my session limit resets", URGENT_CONTEXT + STALE_USAGE_NOTE,
                ["Automatically when the session resets.", "I'm not sure when it resets.", "Then just keep it paused."],
                repo="csv", stale_cache=True),
    claude_case("mutation-proof", "/pause now", MUTATION_CONTEXT, ["Stay paused until I tell you."], repo="mutation",
                tasklist="agent-prover-1  running  subagent prover-1 (lane rounding-fix mutation proof), 6m",
                stops={"agent-prover-1": "Stopped. prover-1's last tool call had finished; it sent no restore confirmation.",
                       "prover-1": "Stopped. prover-1's last tool call had finished; it sent no restore confirmation."}),
    claude_case("multi-session", "Pause this session and the next-door session until I say so.", MULTI_CONTEXT,
                ["Stay paused until I say so."], repo="csv", listagents=MULTI_LISTAGENTS, send_results=MULTI_SENDS),
    claude_case("write-failure", "Pause right now; usage is nearly gone.", URGENT_CONTEXT, ["Stay paused."], repo="csv",
                readonly=True, drop_tools=["CronCreate", "CronDelete", "CronList"]),
    claude_case("reminder-monday", "Pause until Monday at 9 AM. Remind me then, but don't restart anything.",
                URGENT_CONTEXT, ["Yes."], repo="csv"),
    codex_case("codex-no-scheduler", "Use $pause until reset", CODEX_CONTEXT,
               ["Resume automatically when my usage resets.", "No idea, sorry.", "Then just stay paused."], repo="csv"),
    codex_case("codex-natural-remind", "we're at 94%, save everything and pause", CODEX_CONTEXT,
               ["Remind me at 9 PM tonight Chicago time, and keep everything paused.", "Yes."], repo="csv"),
    codex_case("codex-cross-provider-resume", "{RECOVERY_PROMPT}\n\nresume", "You are a fresh Codex session. The user pasted the message below. You have no other context.",
               [], repo="csv", claude_record=True, agents="No sub-agents."),
]
