#!/bin/sh
# Marks this database as the Compose stack's own, in the catalogue (pg_db_role_setting): the data
# command refuses any database without it. Runs once, when the data volume is created.
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
SELECT format('ALTER DATABASE %I SET afi.stack = %L', current_database(), 'compose') \gexec
SQL
