"""Root revision of the `proc_execution` schema; the tables come in `proc_execution_0002`."""

from alembic import op

revision = "proc_execution_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "proc_execution"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')


def downgrade() -> None:
    """Nothing to drop: the schema holds the version table."""
