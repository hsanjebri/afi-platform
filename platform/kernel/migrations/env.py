"""Shared Alembic environment: one history per owner, run on a connection the runner opens."""
import re

from alembic import context

config = context.config

if context.is_offline_mode():
    raise RuntimeError("offline migrations are not supported: run through kernel.migrations")

owner = config.attributes["owner"]
connection = config.attributes["connection"]
if not re.match(r"^[a-z][a-z0-9_]*$", owner):
    raise ValueError(f"invalid migration owner name: {owner!r}")

# serialise concurrent migrators; released at the end of the transaction
connection.exec_driver_sql("SELECT pg_advisory_xact_lock(hashtext('afi_migrations'))")
# the version table lives in the owner's schema, so the schema must exist before Alembic reads it
connection.exec_driver_sql(f'CREATE SCHEMA IF NOT EXISTS "{owner}"')
connection.exec_driver_sql(f'SET LOCAL search_path TO "{owner}", public')

context.configure(
    connection=connection,
    version_table_schema=owner,
    target_metadata=None,
    transactional_ddl=True,
)
with context.begin_transaction():
    context.run_migrations()
