"""Root revision of the `dalila_data` schema; the tables come in `dalila_data_0002`."""

from alembic import op

revision = "dalila_data_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "dalila_data"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')


def downgrade() -> None:
    """Nothing to drop: the schema holds the version table."""
