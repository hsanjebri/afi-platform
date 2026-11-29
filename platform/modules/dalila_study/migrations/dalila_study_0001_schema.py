"""Root revision of the `dalila_study` schema; the module owns no table, so the schema only holds the version table."""

from alembic import op

revision = "dalila_study_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "dalila_study"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')


def downgrade() -> None:
    """Nothing to drop: the schema holds the version table."""
