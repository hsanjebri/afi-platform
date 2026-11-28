"""Root revision of the `dalila_sources` schema; tables are added by the issue that implements the module, as `dalila_sources_0002` and later."""

from alembic import op

revision = "dalila_sources_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "dalila_sources"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')


def downgrade() -> None:
    """Nothing to drop: the schema holds the version table."""
