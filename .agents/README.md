# Agent skills

Task-specific procedures for AI coding assistants working in this repository. They are plain Markdown in the open [Agent Skills](https://agentskills.io) layout, so they are not tied to one assistant.

```
.agents/skills/<name>/SKILL.md                              the source of truth
.claude/skills/<name> -> ../../.agents/skills/<name>        one symlink per skill, so Claude Code discovers them
```

After adding, renaming or removing a skill, run `.agents/link-skills.sh` and commit the changed links. Another assistant is wired up the same way: `.agents/link-skills.sh <its-skills-directory>`, or point its configuration at `.agents/skills`. Do not copy the files.

## How this fits with the other guidance

| File | Holds | Loaded |
|---|---|---|
| `AGENTS.md` (imported by `CLAUDE.md`) | Rules that apply to every task, the layout and the commands | Always |
| `.agents/skills/<name>/SKILL.md` | One procedure each: the steps and the traps | Only when the task matches the skill's `description` |
| `README.md` | User documentation; skills link to it instead of repeating it | When a skill or a rule points there |

## Skills

| Skill | Use it for |
|---|---|
| `support-new-meters` | Unclassified meters in `coverage` or `refresh`, a new Azure product, a model priced at the wrong id or $0 |
| `refresh-snapshot` | Updating the bundled price snapshot from the live API |
| `review-change` | Reviewing a diff, branch or pull request |
| `commit` | Staging and committing a change |
| `update-docs` | README and CHANGELOG with a code change |
| `release` | Cutting a version and publishing it to PyPI |

## Writing or changing a skill

- One directory per skill; the directory name equals `name` in the frontmatter (lowercase letters, digits, hyphens).
- Frontmatter holds only `name` and `description`. Keep the description under about 300 characters: what the skill is for and when to use it, in the words a request would use.
- The body is the procedure: steps in order, the traps that have cost time before, and links to the file that owns the detail. Do not paste the README into a skill.
- Keep it tool-neutral: describe the action, not one assistant's tool names.
- Describe how things are now. No dated history, no personal names.
- Write only what an assistant would not already know: this repository's commands, paths, rules and traps.
- A rule that must hold on every task belongs in `AGENTS.md`, not in a skill.
