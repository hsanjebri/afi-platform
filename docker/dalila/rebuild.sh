#!/bin/sh
# One command for the Dalila dump import: sh docker/dalila/rebuild.sh (from anywhere).
# Exit status: 0 new data committed; 1 failed (or refused), Dalila tables unchanged; 3 another import holds the lock.
# Environment read: DALILA_DUMP_FILE (default ./data/dalila/afi.sql, must be readable by others), DALILA_MARIADB_PASSWORD
# (letters and digits only; generated for each run when empty or unset, never printed), COMPOSE_PROJECT_NAME, TMPDIR.
# pgloader's own log may quote a rejected row: never paste its output into an issue.
set -eu
cd "$(dirname "$0")/../.."

PROJECT=${COMPOSE_PROJECT_NAME:-$(basename "$PWD")}
LOCK=${TMPDIR:-/tmp}/afi-dalila-import-$PROJECT.lock
IMPORT_STATUS=
DUMP=${DALILA_DUMP_FILE:-./data/dalila/afi.sql}

# Stage A lives in its own Compose file, invisible to a plain `docker compose up`; every call names both files.
dc() {
  docker compose -f docker-compose.yml -f docker/dalila/import.compose.yml "$@"
}

# 0. Checks that touch nothing: before the lock and before any docker call.
case "${DALILA_MARIADB_PASSWORD:-}" in
  *[!A-Za-z0-9]*)
    echo "DALILA_MARIADB_PASSWORD must contain letters and digits only (it goes into a URL)" >&2
    exit 1 ;;
esac
if [ ! -f "$DUMP" ]; then
  echo "dump not found: $DUMP" >&2
  exit 1
fi
if [ -z "$(find "$DUMP" -prune -perm -0004 2>/dev/null)" ]; then
  echo "the dump must be readable by uid 10001 (the image's user) and by MariaDB: chmod o+r $DUMP" >&2
  exit 1
fi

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

# The throwaway MariaDB password: kept when given, else one per run. Never printed.
if [ -z "${DALILA_MARIADB_PASSWORD:-}" ]; then
  DALILA_MARIADB_PASSWORD=$(od -An -tx1 -N16 /dev/urandom | tr -d ' \n')
fi
export DALILA_MARIADB_PASSWORD

drop_staging() {
  dc run --rm --no-deps dalila-import \
    python -m modules.dalila_data drop-staging
}

cleanup() {
  rc=$?
  set +e
  if [ -n "$IMPORT_STATUS" ]; then
    rc=$IMPORT_STATUS
  fi
  dc rm --stop --force -v dalila-mariadb dalila-pgloader \
    || echo "warning: removing the stage A containers failed; the next run cleans it up" >&2
  drop_staging \
    || echo "warning: dropping staging failed; the next run cleans it up" >&2
  rm -rf "$LOCK"
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# 2. Image, PostgreSQL, leftovers of a previous run. The platform image is built by the api service only
#    (the others use pull_policy: never), so dalila-import has no build of its own.
dc build api
dc up -d --wait postgres
drop_staging

# 3. Stage A and stage B; the status is kept.
set +e
dc run --rm dalila-import
IMPORT_STATUS=$?
set -e

# 4. Ontology: only after a validated import, while the lock is still held. A failure here only warns: the import
#    stays committed and its exit status is kept. The concept index follows the ontology, with the same rule.
if [ "$IMPORT_STATUS" -eq 0 ]; then
  if ! { dc up -d --wait fuseki \
    && dc run --rm --no-deps -T api python -m modules.dalila_ontology rebuild; }; then
    echo "import validé ; ontologie non chargée : relancer docker compose run --rm api python -m modules.dalila_ontology rebuild" >&2
  else
    # Concept index: only after the ontology rebuild succeeded. A failure here only warns, like the ontology step.
    if ! dc run --rm --no-deps -T api python -m modules.dalila_semantic sync; then
      echo "ontologie chargée ; index des concepts non mis à jour : relancer docker compose run --rm api python -m modules.dalila_semantic sync" >&2
    fi
  fi
fi

# 5. The trap cleans up and exits with IMPORT_STATUS.
exit "$IMPORT_STATUS"
