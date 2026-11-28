"""Root revision of the `dalila_conversation` schema; tables are added by a later issue as `dalila_conversation_0002` and later.

Dialogue state lives in Redis (`afi:dalila_conversation:v1:` prefix, idle expiry), not in Postgres, so this
revision creates only the schema that holds the version table.
"""

from alembic import op

revision = "dalila_conversation_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "dalila_conversation"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')


def downgrade() -> None:
    """Nothing to drop: the schema holds the version table."""
