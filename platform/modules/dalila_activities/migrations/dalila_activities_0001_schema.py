"""Root revision of the `dalila_activities` schema; the tables come in the next revision."""

from alembic import op

revision = "dalila_activities_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "dalila_activities"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')


def downgrade() -> None:
    """Nothing to drop: the schema holds the version table."""
