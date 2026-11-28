"""Root revision of the `proc_legal_assistant` schema; the module holds no table, so the schema holds only the version table."""

from alembic import op

revision = "proc_legal_assistant_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "proc_legal_assistant"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')


def downgrade() -> None:
    """Nothing to drop: the schema holds the version table."""
