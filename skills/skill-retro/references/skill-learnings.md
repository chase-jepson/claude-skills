# Skill Learnings — skills that improve themselves

Each of your own skills has a `LEARNINGS.md` next to `SKILL.md`. It holds short, dated notes from
real runs. Read it when you load the skill. Add to it when a run teaches something.

Applies to skills you wrote in `~/.claude/skills/` or `~/.agents/skills/` (not `synced/`) and commands in `~/.claude/commands/`.
Every account and host that links to the folder shares these files, so a note written in one session
helps every later session.

## When to add a note

Add one line before you finish the task, only if all three are true:

1. Something cost you a retry, a wrong result, or a correction from the user.
2. It will happen again on a future run of this skill.
3. The skill's files do not already say it.

Most runs teach nothing new. Then write nothing.

## What a note looks like

```
- 2026-01-15 — `deploy.sh` exits 0 even when the upload fails; check the last log line instead. (invented example)
```

- One line. Date first. State the fact or the fix, then the evidence in parentheses.
- Write what to do, not the story of how you found it.
- No secrets and no customer data.
- If a note corrects an older one, delete the older one.

## What does not belong

- One-off facts about a single ticket or project — those go in project memory.
- Preferences about how the user likes to work in general — those go in memory or `CLAUDE.md`.
- Anything you inferred but did not verify.

## Keep it small

- Cap each `LEARNINGS.md` at about 30 lines. At the cap, fold the oldest notes into the skill
  (`/skill-retro`) or drop the ones that no longer hold.
- If a note describes a step the skill gets wrong, fix the skill file directly and skip the note.

## Plugin skills

Plugin caches are overwritten on update. For a plugin you own, write the note in its source repo.
For third-party plugins, do nothing.
