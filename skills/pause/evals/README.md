# Pause skill evaluations

Authoring tests only. The `pause` skill never reads this folder at run time.

## Deterministic helper tests (no model, a few seconds)

```bash
cd ../scripts && python3 -m unittest test_pause_record -v
```

## Behavioral runs (real model runs, billed)

**Warning: nothing confines these Claude runs.** The harness starts Claude with
`--dangerously-skip-permissions`, so Claude never stops to ask. Its Bash can read, change or delete any
file that your user account can. It also uses your real `~/.claude` folder to sign in. The test HOME and
test repo only set where the run starts. Run this on a computer or user account without files you need.

`harness/` gives each case a test folder: a temporary HOME, a real temporary git repo, and fake host
tools (`fx.py`) that log every call.


- Claude: `claude -p` with only Bash/Read/Write/Edit/Glob/Grep, `--strict-mcp-config`,
  `--setting-sources project`, `--disable-slash-commands`, `--no-session-persistence`,
  `--dangerously-skip-permissions`. The skill is
  injected the way a `/pause` invocation loads it.
- Codex: `codex exec --ignore-user-config --disable apps --sandbox workspace-write --ephemeral`.
  The with-skill sandbox HOME links `~/.agents/skills/pause`, so Codex discovers it natively.

```bash
W=~/Documents/claude-skill-evals/pause-workspace   # any folder outside the skill
mkdir -p "$W" && cp -R harness "$W/harness"
python3 -I "$W/harness/pause_evals.py" setup "$W/iteration-N"
python3 -I "$W/harness/pause_evals.py" run   "$W/iteration-N" --jobs 4
python3 -I "$W/harness/grade.py"             "$W/iteration-N"
```

`setup` rebuilds its own folders inside `$W/iteration-N`. It deletes only folders that it made
there itself, and refuses any other folder that holds files. Don't keep your own files in them.
The test session runs in US Central time, whatever your computer's zone is. `python3 -m unittest test_harness test_owned_folder`
(in `harness/`) tests both rules. It starts no model.

`cases.py` holds the 11 cases. `grade.py` holds the checks. Close stdin for `codex exec`
(the harness does): with an open pipe it waits forever.

## Trigger tests

`trigger-queries.json` (26 requests, 13 should pick the skill) and `trigger-heldout.json` (10 of
them). Run skill-creator's `run_eval` with `--num-workers 1`, from a test project whose
`.claude/skills/` holds stubs of the neighbor skills, through a `claude` wrapper first on PATH that
adds `--tools Skill,Read --strict-mcp-config --setting-sources project --no-session-persistence`
and a sandbox HOME. Put the test project outside your home folder (for example under
`/private/tmp`): for any folder under `~`, Claude Code also loads `~/.claude/skills`, so the
installed `pause` competes with the test copy. Check the `skills` list in the stream's `init`
event first.
