"""Root revision of the `dalila_api` schema; the module owns no table (keys belong to identity, dialogue state to dalila_conversation), the schema holds the version table."""

from alembic import op

revision = "dalila_api_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "dalila_api"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')


def downgrade() -> None:
    """Nothing to drop: the schema holds the version table."""
