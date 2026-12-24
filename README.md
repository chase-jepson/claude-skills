# Claude skills

Skills for running several AI agent sessions at once. They cover the moments when work goes wrong: handing over, stopping, pausing and asking.

I designed and directed these skills. Claude wrote most of the text and code.

| Skill | What it does | Works in |
|---|---|---|
| [`rotate`](skills/rotate/SKILL.md) | Hands the lead role to another session that is already open. It keeps track of who owns each task, and tells you when the old session is safe to close. | Claude Code |
| [`wind-down`](skills/wind-down/SKILL.md) | Lets running agents finish, starts nothing new after your cutoff, saves a checkpoint with up to three lessons about your setup, and ends with a prompt for your next session. | Claude Code, Codex |
| [`check-in`](skills/check-in/SKILL.md) | Gives a short update, asks open decisions one at a time, then lists anything else it needs from you. It can also interview you about a new idea before anything is built. | Claude Code, Codex |
| [`pause`](skills/pause/SKILL.md) | Freezes the work, saves a recovery record, and asks how to resume. A timer from an earlier pause cannot restart the work. | Claude Code, Codex |
| [`skill-retro`](skills/skill-retro/SKILL.md) | Reviews the lessons that each skill collects, moves the proven ones into the skill, and drops the stale ones. | Claude Code, Codex |

## Install

You need Claude Code or Codex, Python 3.9 or newer, and Git. `rotate` runs on macOS or Linux only.

Copy the skills that you want. If you already have a skill with the same name, move it away first.

```bash
git clone https://github.com/chase-jepson/claude-skills.git claude-skills
cd claude-skills
mkdir -p ~/.claude/skills
cp -R skills/rotate skills/wind-down skills/check-in skills/pause skills/skill-retro ~/.claude/skills/
```

For Codex, copy the same folders, except `rotate`, into `~/.agents/skills/`.

Then start a new session.

## Use

In Codex, type `$` in place of `/`.

**`/rotate`**: your session is almost out of context, and you have opened a new one named `orc2`.

```
/rotate to orc2
```

The old session writes a handoff file and sends it to `orc2`. It stays open for the agents that still report to it. At the end it says that you can close it.

`rotate` needs a Claude Code version with cross-session messaging. It finds sessions in every `~/.claude*` folder.

**`/wind-down`**: you want to stop at a set time.

```
/wind-down in 2 hours
```

At the cutoff nothing new starts. Agents that are already running finish first. The last reply is a prompt to paste into a new session.

**`/check-in`**: you are back at the computer for five minutes.

```
/check-in
```

You get a few lines of news, then one question at a time. If you say "leave it open", the question stays open, and only the work that depends on it waits.

It also offers the setup lessons that `/wind-down` saved, one at a time. Nothing changes until you accept it.

To plan something new, say "grill me on this idea". It asks until no product decision is open, reads the plan back, and waits for your yes.

**`/pause`**: you are close to a usage limit.

```
/pause until 2 PM, then carry on
```

It saves a record, stops the session's own agents, and confirms the plan with you. The timer works only while the session stays open and the computer is awake. Codex has no timer, so there you resume by hand.

**`/skill-retro`**: a skill has collected a few lessons.

```
/skill-retro pause
```

You get a table of the lessons that were moved, kept or dropped, and proposals for you to decide. This one is new: I have not done a full run on my own skills yet.

## What the skills write

- `rotate`, `wind-down` and `pause` save handoff files and records on your computer. They go in a `.handoffs/` folder in your project. The skill creates it with its own `.gitignore`, so Git leaves the whole folder out. In your home folder or an agent's config folder, which are no projects, they go in `~/.local/state/` instead. `pause` also leaves a small `.lock` file next to each record. These files can name your projects and customers, so keep that `.gitignore`.
- `rotate` can also keep a short notes file in the project's Claude memory folder.
- `skill-retro` reads your local Claude and Codex session logs to count how often each skill runs. It sends nothing anywhere. If you use other config folders than the ones at the top of `skill_usage.py`, change them there.
- Each skill has a `LEARNINGS.md`. The skill adds a line when a run teaches it something, so check that file before you share your copy.

## Tests

The scripts have unit tests. They need only Python and Git, and start no AI model.

```bash
(cd skills/rotate/scripts && python3 -m unittest test_find_session)
(cd skills/pause/scripts && python3 -m unittest test_pause_record)
(cd skills/wind-down/scripts && python3 -m unittest test_wind_down)
(cd skills/skill-retro/scripts && python3 -m unittest test_skill_usage)
(cd skills/pause/evals/harness && python3 -m unittest test_harness test_owned_folder)
(cd skills/check-in/evals/harness && python3 -m unittest test_harness test_owned_folder)
(cd skills/wind-down/evals/files/harness && python3 -m unittest test_folder_safety test_owned_folder)
```

Expect 87, 42, 29, 3, 13, 12 and 16 passing tests.

The `evals/` folders hold behavior tests for `check-in`, `pause` and `wind-down`. Those start real model sessions, so they cost usage. Read each `evals/README.md` before you run them.

- **The `pause` behavior tests are risky.** They start Claude with `--dangerously-skip-permissions`. Claude never stops to ask, and nothing confines it to the test folder. It can change or delete any file that your user account can.
- **Give the test tools a new or empty folder.** They delete and rebuild only folders that they made themselves, and refuse any other folder that holds files. Don't keep your own files in a folder that they made.
- `rotate`, `pause`, `wind-down` and `check-in` were edited after their last behavior tests. The test tools and some test requests were edited too, and no behavior test has run since.

## About this copy

This is a cleaned copy of skills from my private setup. Project names, session names and run details are removed or replaced with invented ones. The example second config folder is called `.claude-second`.

## License

MIT. See [LICENSE](LICENSE).
