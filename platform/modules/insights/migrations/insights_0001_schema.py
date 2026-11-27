"""Root revision of the `insights` schema; tables are added by the issue that implements the module, as `insights_0002` and later."""

from alembic import op

revision = "insights_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "insights"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')


def downgrade() -> None:
    """Nothing to drop: the schema holds the version table."""
