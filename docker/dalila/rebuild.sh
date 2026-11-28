#!/bin/sh
# One command for the Dalila dump import: sh docker/dalila/rebuild.sh (from anywhere).
# Exit status: 0 new data committed; 1 failed, Dalila tables unchanged; 3 another import holds the lock.
# pgloader's own log may quote a rejected row: never paste its output into an issue.
set -eu
cd "$(dirname "$0")/../.."

PROJECT=${COMPOSE_PROJECT_NAME:-$(basename "$PWD")}
LOCK=${TMPDIR:-/tmp}/afi-dalila-import-$PROJECT.lock
IMPORT_STATUS=

# 1. Lock first: nothing is started, dropped or touched when another import runs.
if ! mkdir "$LOCK" 2>/dev/null; then
  if [ -d "$LOCK" ]; then
    other=$(cat "$LOCK/pid" 2>/dev/null || true)
    echo "another Dalila import is running (lock $LOCK, pid ${other:-unknown})" >&2
    if [ -z "$other" ] || ! kill -0 "$other" 2>/dev/null; then
      echo "stale: remove $LOCK if no import is running" >&2
    fi
    exit 3
  fi
  echo "cannot create lock $LOCK" >&2
  exit 1
fi
echo $$ > "$LOCK/pid"

drop_staging() {
  docker compose --profile dalila-import run --rm --no-deps dalila-import \
    python -m modules.dalila_data drop-staging
}

cleanup() {
  rc=$?
  set +e
  if [ -n "$IMPORT_STATUS" ]; then
    rc=$IMPORT_STATUS
  fi
  docker compose --profile dalila-import rm --stop --force -v dalila-mariadb dalila-pgloader \
    || echo "warning: removing the stage A containers failed; the next run cleans it up" >&2
  drop_staging \
    || echo "warning: dropping staging failed; the next run cleans it up" >&2
  rm -rf "$LOCK"
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# 2. Image, PostgreSQL, leftovers of a previous run.
docker compose --profile dalila-import build dalila-import
docker compose up -d --wait postgres
drop_staging

# 3. Stage A and stage B; the status is kept.
set +e
docker compose --profile dalila-import run --rm dalila-import
IMPORT_STATUS=$?
set -e

# 4. The trap cleans up and exits with IMPORT_STATUS.
exit "$IMPORT_STATUS"
