---
name: skill-retro
description: Consolidate the LEARNINGS.md notes in the user's own skills — fold proven notes into the skill files, drop stale ones, and flag skills that should be split or retired. Use when the user types /skill-retro or asks to clean up, consolidate, or review skill learnings.
disable-model-invocation: true
---

# Skill Retro

Each skill collects one-line notes in its own `LEARNINGS.md` (rules:
`references/skill-learnings.md`). This command turns those notes into better skills.

Invoke from Claude Code with `/skill-retro` or from Codex with `$skill-retro`.

Scope: only skills the user wrote, in `~/.claude/skills/` and `~/.agents/skills/` (Codex). Skip
`synced/` and any skill from someone else. If you cannot tell who wrote one, ask. With an argument (`/skill-retro pause`),
do that skill only.

## Steps

1. **List the notes.** For each skill, read `LEARNINGS.md`. Skip skills with no notes.

2. **Decide each note.** One of:

   | Decision | When | Action |
   |----------|------|--------|
   | **Fold in** | The note corrects or adds a step, a command, a valid value, or a trap | Edit the right place in `SKILL.md` or the reference file. Delete the note. |
   | **Keep** | True and useful, but it does not belong to one step | Leave it. |
   | **Drop** | No longer true, a one-off, or the skill already says it | Delete the note. |
   | **Ask** | It changes an output, a rule, or anything the user decides | Ask the user. Do not fold it in on your own. |

   Verify a note before you fold it in when you can test it cheaply — run the command, check the
   file. Notes are written mid-task and can be wrong.

3. **Check each skill's shape** while you are in it:
   - `SKILL.md` is over about 300 lines → move detail into a reference file.
   - The description no longer matches what the skill does → rewrite it. Say what the skill does
     and when to use it, with the words the user really types.
   - Two skills overlap, or one skill covers two unrelated jobs → propose a merge or a split.
   - Paths, model names, repo groups, or people are out of date → fix them.

4. **Check use over the last 90 days.** Run the bundled counter. `<skill>` is the folder that holds
   this file:

   ```bash
   python3 -I "<skill>/scripts/skill_usage.py" --days 90
   ```

   It reads the Claude and Codex logs in every config folder listed at the top of the script. It
   counts by event date, and skips headless and test runs (`claude -p`, `codex exec`, subagents). Columns:
   `claude_model` (the model started the skill), `claude_typed` (the user typed `/name`), and
   `codex_typed` (the user typed `$name`). Codex skills that the model starts on its own leave no
   reliable record, so a zero there means "unmeasured", not "unused". Check the coverage lines
   before you trust a zero. A skill with no recorded runs and no recent notes is a candidate to
   retire. Propose it; the user decides.

5. **Run the skill's tests** if it has any (for example `rotate/scripts`), and fix what fails.

6. **Report.** A short table: skill, notes folded in, notes dropped, notes kept, other changes.
   Then the proposals that need the user's decision, one per line.

## Rules

- Keep the wording of a table or command exact when you move it. People rely on
  these skills for real work.
- Do not delete a skill or a reference file. Propose it.
- Keep `LEARNINGS.md` in every skill, even when it is empty.
