#!/usr/bin/env bash
# Optional helper for the human maintainer, run after a task PR is approved.
# Merges the current branch's PR (keeping the remote branch visible),
# updates local main and deletes the local branch. Claude never runs this.
set -euo pipefail

branch="$(git branch --show-current)"

if [[ -z "$branch" || "$branch" == "main" ]]; then
  echo "Run this from a task branch, not '${branch:-detached HEAD}'." >&2
  exit 1
fi

echo "Merging PR for '$branch' (remote branch is kept)..."
gh pr merge "$branch" --merge

git checkout main
git pull origin main
git branch -d "$branch"

echo "Done: '$branch' merged, main updated, local branch deleted."
