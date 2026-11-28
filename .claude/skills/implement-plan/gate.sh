#!/usr/bin/env bash
# gate.sh <worktree>: files changed, lint-imports, then the full test suite with skip reasons and totals.
# Uses the throwaway services below when they are up; tests that need them skip cleanly otherwise.
# Exit status is pytest's.
WT="$1"; V="$HOME/.cache/afi-venvs/$(basename "$WT")"
echo "--- changed:"; git -C "$WT" status --porcelain | sed 's/^/  /'
cd "$WT/platform" || exit 1
"$V/bin/lint-imports" 2>&1 | tail -1
DATABASE_URL=${GATE_DATABASE_URL:-postgresql+psycopg://afi:afi_local@localhost:5460/afi} REDIS_URL=redis://localhost:6390/0 \
  "$V/bin/pytest" -rs -p no:cacheprovider > /tmp/gate-$(basename "$WT").log 2>&1; rc=$?
grep -E "^SKIPPED" /tmp/gate-$(basename "$WT").log | sed -E 's/^SKIPPED \[[0-9]+\] [^ ]+ //' | sort | uniq -c
grep -E "^(FAILED|ERROR)" /tmp/gate-$(basename "$WT").log
tail -1 /tmp/gate-$(basename "$WT").log; exit $rc
