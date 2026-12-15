#!/usr/bin/env bash
# Commit new files under live/ and push them. Does nothing when there is nothing new.
# Run by the daily workflow. The message says what was added and that a machine did it.
set -euo pipefail

git add live
if git diff --cached --quiet; then
  echo "nothing new to record"
  exit 0
fi

# The record is append-only. A changed or deleted file means a bug, so stop before committing it.
if ! git diff --cached --quiet --diff-filter=MDR -- live; then
  echo "refusing to commit: an existing record file was changed" >&2
  git diff --cached --name-status --diff-filter=MDR -- live >&2
  exit 1
fi

newest() {
  git diff --cached --name-only --diff-filter=A -- "live/$1" | sed 's#.*/##; s#\.json$##' | sort | tail -1
}

if [[ -n "$(newest forecasts)" ]]; then
  message="forecast: $(newest forecasts) (automated)"
elif [[ -n "$(newest scores)" ]]; then
  message="score: $(newest scores) (automated)"
else
  message="record: $(date -u +%F) inputs (automated)"
fi

export GIT_AUTHOR_NAME="Jordan Otomu" GIT_AUTHOR_EMAIL="64937883+jordanotomu@users.noreply.github.com"
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"
git commit --quiet -m "$message"
echo "$message"

if [[ "${PUSH:-yes}" == yes ]]; then
  git push || { git pull --rebase --quiet && git push; }
fi
