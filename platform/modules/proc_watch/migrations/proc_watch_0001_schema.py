"""Root revision of the `proc_watch` schema; the tables are added by the units that need them."""

from alembic import op

revision = "proc_watch_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "proc_watch"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')


def downgrade() -> None:
    """Nothing to drop: the schema holds the version table."""
