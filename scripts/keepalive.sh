#!/usr/bin/env bash
#
# keepalive.sh - keep the kituals/ytkace-source repository active.
#
# GitHub disables scheduled workflows in public repositories after 60 days
# without repository activity. This updates a "last checked" timestamp in
# README.md and pushes it, which resets that timer.
#
# Intended to run from cron on an always-on machine. Safe to run by hand.
#
# Environment overrides:
#   REPO_DIR  clone to operate on (default: $HOME/ytkace-source, or the
#             repository containing this script when run from a checkout)
#   BRANCH    branch to push to (default: main)
#   REMOTE    git remote (default: origin)

set -euo pipefail

export PATH="/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"

if [[ -z "${REPO_DIR:-}" ]]; then
    if [[ -d "$HOME/ytkace-source/.git" ]]; then
        REPO_DIR="$HOME/ytkace-source"
    else
        REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
    fi
fi
BRANCH="${BRANCH:-main}"
REMOTE="${REMOTE:-origin}"
MARKER="_Source last checked:"

cd "$REPO_DIR"

# Only one run at a time. Prefer flock; fall back to a lock directory.
LOCK_FILE="${TMPDIR:-/tmp}/ytkace-keepalive.lock"
if command -v flock >/dev/null 2>&1; then
    exec 9>"$LOCK_FILE"
    flock -n 9 || { echo "another run is in progress; exiting"; exit 0; }
else
    LOCK_DIR="${LOCK_FILE}.d"
    if ! mkdir "$LOCK_DIR" 2>/dev/null; then
        echo "another run is in progress; exiting"
        exit 0
    fi
    trap 'rmdir "$LOCK_DIR" 2>/dev/null || true' EXIT
fi

git fetch --quiet "$REMOTE" "$BRANCH"
git checkout --quiet "$BRANCH"
git pull --quiet --rebase --autostash "$REMOTE" "$BRANCH"

STAMP="$(date -u +'%Y-%m-%d %H:%M UTC')"
NEW_LINE="${MARKER} ${STAMP}_"

if grep -qF "$MARKER" README.md; then
    sed -i.bak "s|^${MARKER}.*|${NEW_LINE}|" README.md
    rm -f README.md.bak
else
    printf '\n%s\n' "$NEW_LINE" >> README.md
fi

if git diff --quiet -- README.md; then
    echo "README.md already current; nothing to push"
    exit 0
fi

git add README.md
git commit --quiet -m "chore: keep-alive ${STAMP} [skip ci]"

# The update workflow may push to main at the same time; rebase and retry.
for attempt in 1 2 3; do
    if git push --quiet "$REMOTE" "$BRANCH"; then
        echo "pushed keep-alive commit for ${STAMP}"
        exit 0
    fi
    echo "push attempt ${attempt} failed; rebasing and retrying" >&2
    sleep 5
    git pull --quiet --rebase --autostash "$REMOTE" "$BRANCH"
done

echo "could not push keep-alive commit after 3 attempts" >&2
exit 1
