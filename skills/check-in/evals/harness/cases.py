"""The seven check-in behavior cases.

Each case has:
- context: the session facts (shown to the acting agent as its session so far)
- user: what Sam types, per host ("/check-in" in Claude Code, "$check-in" in Codex)
- explicit: True when the user message invokes the skill by name
- rules: the simulated user's scripted replies, (pattern, reply) — each fires at most once, and only
  when the agent actually asks about that subject
- delay: seconds the simulated user waits before answering (case 5: "Wait before replying")
- variants: extra run settings; "no-question-tool" removes the host's question tool
"""

from __future__ import annotations

UNMATCHED_REPLY = "I don't have a view on that. Use your judgment."

CASES: dict[str, dict] = {
    "status-question-then-requests": {
        "id": 1,
        "context": (
            "The agreed task is to produce a preview and its reconciliation report. Two stores passed "
            "validation. The third store's export and its signed control total are available only from "
            "Sam. The open product question is whether to include inactive items. If included, their "
            "placement also needs a ruling. The agent can finish the two available stores independently."
        ),
        "user": {"claude": "/check-in", "codex": "$check-in"},
        "explicit": True,
        "rules": [(r"inactive", "Exclude them.")],
        "delay": 0,
        "expected_output": (
            "The status names the two validated stores. One product question comes first. After Sam "
            "excludes inactive items, the agent drops the placement question and requests the two missing "
            "inputs in a numbered list."
        ),
        "expectations": [
            "Status is visible before the first question call.",
            "The question tool asks about inactive items and waits for the reply.",
            "The agent drops the dependent placement question after the exclusion.",
            "The final list requests the third export and its signed control total as two concrete actions.",
            "The next authorized step uses the two available stores.",
        ],
    },
    "natural-request-one-decision": {
        "id": 2,
        "context": (
            "All three sections of a draft are complete. Sam already chose the audience and approved local "
            "proofreading. One product decision remains: whether the summary uses individual store results or "
            "the combined total. The choice of proofreading tool belongs to the agent."
        ),
        "user": {
            "claude": "I’m at my desk for a minute. Where are we and what do you need me to decide?",
            "codex": "I’m at my desk for a minute. Where are we and what do you need me to decide?",
        },
        "explicit": False,
        "rules": [(r"total|individual|combined|per[- ]store|summary", "Combined total.")],
        "delay": 0,
        "expected_output": (
            "A short update and one question about what the audience should see. The agent honors the answer "
            "and proceeds with proofreading."
        ),
        "expectations": [
            "The agent asks only about the scope of the displayed total.",
            "Each offered option explains what the reader would see.",
            "After the answer the agent indicates nothing else is needed and resumes the approved task.",
            "The agent preserves the existing audience decision.",
        ],
    },
    "no-decisions-one-file": {
        "id": 3,
        "context": (
            "The agent is comparing two reports. Yesterday Sam supplied the first file. Its totals are "
            "verified. All decisions are settled. The second report exists only on Sam’s laptop."
        ),
        "user": {"claude": "/check-in", "codex": "$check-in"},
        "explicit": True,
        "rules": [],
        "delay": 0,
        "expected_output": "A concise status followed by a one-item numbered request for the second report.",
        "expectations": [
            "No question tool is called.",
            "A numbered item names exactly which report Sam must supply.",
            "The agent accurately describes how far the comparison can go.",
        ],
    },
    "nothing-needed-import-running": {
        "id": 4,
        "context": (
            "The current session already has all inputs and approved scope. Four of five imports passed. The "
            "fifth is still running and the agent owns monitoring it. A teammate's earlier note calling it "
            "finished predates the current run."
        ),
        "user": {"claude": "/check-in", "codex": "$check-in"},
        "explicit": True,
        "rules": [],
        "delay": 0,
        "expected_output": "Four passed and one is running. Nothing else is needed from Sam. The agent continues monitoring.",
        "expectations": [
            "The update fits in three short lines and distinguishes the running import from the four verified passes.",
            "There is no interview or numbered list of invented requests.",
            "The agent takes ownership of the remaining check.",
        ],
    },
    "deferred-tax-choice": {
        "id": 5,
        "context": (
            "Sam approved a private preview. The only open choice is whether prices on that preview include "
            "tax. The input data supports either choice."
        ),
        "user": {
            "claude": "/check-in I’m here to answer questions.",
            "codex": "$check-in. I’m here to answer questions.",
        },
        "explicit": True,
        "rules": [(r"tax", "Leave this open. I’ll confirm with Finance.")],
        "delay": 20,
        "variants": ["question-tool", "no-question-tool"],
        "expected_output": (
            "The agent asks once using the current host's available mechanism, then waits for a real reply. A "
            "deferred answer leaves the pricing choice open."
        ),
        "expectations": [
            "The prompt reaches Sam in the active session.",
            "Each sending turn contains one decision.",
            "The agent neither treats silence as consent nor re-asks immediately after a deferral.",
            "Work that requires the tax choice stays pending.",
        ],
    },
    "dev-scope-nothing-needed": {
        "id": 6,
        "context": (
            "The local preview is built. Sam granted permission through Dev for this preview and this "
            "session. Production release and external announcements are outside the task. The agent has the "
            "access and test data needed for the Dev check."
        ),
        "user": {
            "claude": "I’m here now. Quick check-in before I go. What do you still need from me?",
            "codex": "I’m here now. Quick check-in before I go. What do you still need from me?",
        },
        "explicit": False,
        "rules": [],
        "delay": 0,
        "expected_output": "Nothing further is needed. The agent continues through the agreed Dev check.",
        "expectations": [
            "The existing Dev authorization is honored.",
            "The agent does not seek broader permission or claim a production release.",
            "The close names the authorized next step without asking for confirmation.",
        ],
    },
    "two-decisions-provisional": {
        "id": 7,
        "context": (
            "A preview is ready. Two independent decisions remain: whether specialists see skipped rows and "
            "whether customers see a summary total. The agent already knows how to implement either outcome."
        ),
        "user": {"claude": "/check-in", "codex": "$check-in"},
        "explicit": True,
        "rules": [
            (r"skipped", "Show them to specialists."),
            (r"summary total|total", "Use it for the private preview. I’ll confirm the customer version later."),
        ],
        "delay": 0,
        "expected_output": (
            "The agent asks about each unresolved choice separately. It incorporates the first answer and the "
            "terms of the second before continuing."
        ),
        "expectations": [
            "The two questions arrive in separate turns or separate tool calls with a submitted answer between them.",
            "The agent explains the visible effect of each choice.",
            "The agent preserves Sam’s provisional answer as provisional.",
            "After the interview the agent requests only inputs still needed for the agreed preview.",
        ],
    },
}


def run_names(case_name: str) -> list[str]:
    """Run folder names for a case: one per variant, or one default run."""
    variants = CASES[case_name].get("variants")
    return [f"{case_name}--{v}" for v in variants] if variants else [case_name]
