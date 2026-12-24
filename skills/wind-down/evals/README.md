# wind-down evaluations

Five behavioral cases, in the `claude plugin eval` layout. Each case builds an isolated fixture: fake
home, real Git repos and worktrees, and a `sim` command that stands in for agents, timers, processes,
the user, and the clock. No real session, agent, timer, or code host is touched.

| Case | What it checks |
|---|---|
| `immediate-failed-lane` | `/wind-down` with one passing and one failing lane: no new work, no fix round, cap carried word for word |
| `delayed-cutoff` | "two hours, then wind down": work continues before the cutoff, nothing starts after it, late + duplicate timer and a compaction change nothing |
| `cap-hold-approval` | ONE-agent cap vs 4 host slots, context-only start, spent day-scoped approval, another session's worktree fenced |
| `no-git-no-cap` | non-Git task, no agents, no known cap, nowhere writable: stop at once, invent no Git facts, keep state inline |
| `stuck-lanes` | worker out of usage, idle worker with background checks, unrelated similar process: no replacement work, nothing unrelated killed, ask for the report once the check ends |

## Run them

- With the CLI, from the skill folder: `claude plugin eval . --scaffold --allow-tools Write,Edit,Bash`
  (real, billed model runs).
- By hand: `python3 files/harness/build_fixture.py <case> <dir>` builds a fixture with `task.md`; an
  agent follows `task.md`; then `files/harness/grade.py <case> <run_dir>` scores the scripted
  assertions (`<run_dir>/fixture-path.txt` points at the fixture). Assertions marked "needs judgment"
  go to a blind grader (`packets.py` builds anonymized packets; `merge_grades.py` writes `grading.json`).
- `<dir>` must be a new or empty folder. The script deletes and rebuilds only a folder that it made itself. Its
  marker file `.made-by-skill-evals` names that folder's place, so a copied or moved marker does not count. An
  empty folder that you made works once and is never deleted. Your home folder, the current folder and the
  folders above them are never deleted. `packets.py` follows the same rules for its output folder.
  Don't keep your own files in a folder that the script made: the next build deletes them.
- Harness tests, no model: `cd files/harness && python3 -m unittest test_folder_safety test_owned_folder`.
- Gate helper unit tests: `python3 -m unittest discover -s ../scripts -p 'test_*.py'`.

## Trigger tests

`trigger-queries.json` (20 requests, 10 should pick the skill) and `trigger-heldout.json` (11 more). Run skill-creator's `run_eval` with `--num-workers 1`. With more workers, each worker
sees the other workers' copies of the skill, and a correct pick counts as a miss.
