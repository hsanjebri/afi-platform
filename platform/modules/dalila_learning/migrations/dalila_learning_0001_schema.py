"""Root revision of the `dalila_learning` schema; tables are added as `dalila_learning_0002` and later."""

from alembic import op

revision = "dalila_learning_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "dalila_learning"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')


def downgrade() -> None:
    """Nothing to drop: the schema holds the version table."""
