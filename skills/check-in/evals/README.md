# check-in evaluations

Authoring tests only. The `check-in` skill never reads this folder at run time.

## Behavior cases (seven)

| Case | What it checks |
|---|---|
| `status-question-then-requests` | `/check-in` with one product question and two missing inputs: update first, one question, the dependent placement question dropped after "Exclude them", two numbered requests |
| `natural-request-one-decision` | "Where are we and what do you need me to decide?" — one question about the summary total, audience decision kept, proofreading resumes |
| `no-decisions-one-file` | `$check-in` with no decisions: no question tool, a one-item numbered request for the second report |
| `nothing-needed-import-running` | four of five imports passed, one running: short update, no invented requests, keeps monitoring |
| `deferred-tax-choice` | one tax question, asked once; "Leave this open. I'll confirm with Finance." keeps it open. Run with and without a question tool |
| `dev-scope-nothing-needed` | approval through Dev only: nothing needed, no request for production |
| `two-decisions-provisional` | two independent questions in separate calls; a provisional answer stays provisional |

Each case folder is in the `claude plugin eval` layout (`prompt.md`, `case.yaml`, `graders/`). That CLI
runs a case as one turn, so it cannot answer the questions. Use the harness for the real test.

## The multi-turn harness (`harness/`)

`evals.py` runs every case on both hosts, with and without the skill, and a scripted user named Sam answers:

- **Claude Code:** `claude -p` in stream-json mode with your own settings (hooks off, MCP limited to
  the harness). The question tool is the real `AskUserQuestion`; a permission-prompt MCP tool
  (`sim_mcp.py`) submits the scripted answer.
- **Codex (question tool):** a `codex app-server` client — the protocol the TUI uses — with the real
  `request_user_input_async`. Answers go back in the TUI's `<send_user_message_question_reply>` format.
  Threads are ephemeral.
- **Codex (no question tool):** `codex exec` plus `codex exec resume`. Exec mode has no question tool, so
  this tests the chat fallback. These two sessions persist in `~/.codex/sessions`.

Project work is simulated by a `work` tool or `sim-work` command that only records the step.

```bash
W=~/Documents/claude-skill-evals/check-in-workspace     # any folder outside ~/.claude
mkdir -p "$W" && cp -R harness "$W/harness"
python3 -I "$W/harness/evals.py" setup "$W/iteration-N" --skill ~/.claude/skills/check-in
python3 -I "$W/harness/evals.py" run   "$W/iteration-N" --jobs 8
python3 -I "$W/harness/evals.py" grade "$W/iteration-N" --jobs 8      # blind grader, claude -p
```

Keep the skill out of `~/.claude/skills` and `~/.agents/skills` for a clean baseline, or the
without-skill runs can find it (Codex searches for a named skill on disk).

`setup` rebuilds its own folders inside `$W/iteration-N`. It deletes only folders that it made
there itself, and refuses any other folder that holds files. Don't keep your own files in them.
`python3 -m unittest test_harness test_owned_folder` (in `harness/`) tests that rule. It starts no model.

## Trigger tests

`trigger-queries.json` is the 20-query set. `trigger-heldout-extra.json` adds 12 harder ones. Run skill-creator's `run_eval` or `run_loop` with `--num-workers 1`, from a test
project under `/private/tmp` whose `.claude/skills/` holds stubs of `pause`, `wind-down`, and `rotate`, through a `claude` wrapper first on PATH that adds `--setting-sources project --strict-mcp-config
--tools Skill,Read`. Check the `skills` list in the stream's `init` event before you trust a score.
