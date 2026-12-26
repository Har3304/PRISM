#!/usr/bin/env bash
# Push this folder to a new, empty GitHub repository.
#   ./push_to_github.sh https://github.com/<you>/<repository>.git
# When GitHub asks for a password, paste a personal access token (not your account password).
set -euo pipefail

if [ $# -ne 1 ]; then
  echo "Usage: ./push_to_github.sh https://github.com/<you>/<repository>.git" >&2
  exit 1
fi
REMOTE="$1"
case "$REMOTE" in
  https://github.com/*/*.git|git@github.com:*/*.git) ;;
  *) echo "That does not look like a GitHub repository URL: $REMOTE" >&2
     echo "Expected: https://github.com/<you>/<repository>.git" >&2; exit 1 ;;
esac
command -v git >/dev/null 2>&1 || { echo "git is not installed. Install it from https://git-scm.com and run this again." >&2; exit 1; }

cd "$(dirname "$0")"

if [ -f .env ]; then
  echo "Note: .env exists and is listed in .gitignore; it will NOT be uploaded."
fi

if [ ! -d .git ]; then
  git init -q
fi
git symbolic-ref HEAD refs/heads/main 2>/dev/null || git checkout -q -B main

# Use your existing git identity if you have one; otherwise set one for this repository only.
git config user.name  >/dev/null 2>&1 || git config user.name  "PRISM maintainer"
git config user.email >/dev/null 2>&1 || git config user.email "prism@users.noreply.github.com"

git add -A
if git diff --cached --quiet; then
  echo "Nothing new to commit."
else
  if git rev-parse --verify -q HEAD >/dev/null; then MSG="Update PRISM"; else MSG="PRISM: change-to-deal simulator (initial import)"; fi
  git commit -q -m "$MSG"
  echo "Committed: $MSG"
fi

if git remote get-url origin >/dev/null 2>&1; then
  git remote set-url origin "$REMOTE"
else
  git remote add origin "$REMOTE"
fi

echo "Pushing to $REMOTE ..."
echo "(If asked for a password, paste a personal access token.)"
git push -u origin main
echo "Done. Open ${REMOTE%.git} in your browser."
