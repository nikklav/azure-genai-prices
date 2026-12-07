#!/usr/bin/env bash
# Link every skill in .agents/skills into an assistant's skills directory.
#
#   .agents/link-skills.sh              # links into .claude/skills (Claude Code)
#   .agents/link-skills.sh <target-dir> # another assistant's skills directory
#
# The target holds one relative symlink per skill, so the skills stay in one
# place. Links whose skill no longer exists are removed. Run it after adding,
# renaming or removing a skill.
set -euo pipefail

repo_root=$(cd "$(dirname "$0")/.." && pwd)
target=${1:-.claude/skills}
cd "$repo_root"
mkdir -p "$target"

# Relative path from the target directory back to the repository root.
up=$(printf '%s' "$target" | sed -E 's#[^/]+#..#g')

for link in "$target"/*; do
  [[ -L $link && ! -e $link ]] && rm "$link"
done
for skill in .agents/skills/*/; do
  name=$(basename "$skill")
  [[ -f $skill/SKILL.md ]] || continue
  ln -sfn "$up/.agents/skills/$name" "$target/$name"
done
ls -1 "$target" | wc -l | xargs echo "linked skills:"
