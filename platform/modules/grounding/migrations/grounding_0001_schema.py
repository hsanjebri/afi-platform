"""Root revision of the `grounding` schema; the module holds no table, the schema exists only for the one-root-per-module rule."""

from alembic import op

revision = "grounding_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "grounding"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')


def downgrade() -> None:
    """Nothing to drop: the schema holds the version table."""
