"""Root revision of the `proc_conversation` schema; the module holds no table (the state lives in Redis), so the schema holds only the version table."""

from alembic import op

revision = "proc_conversation_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "proc_conversation"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')


def downgrade() -> None:
    """Nothing to drop: the schema holds the version table."""
