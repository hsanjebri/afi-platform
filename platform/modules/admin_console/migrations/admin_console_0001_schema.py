"""Root revision of the `admin_console` schema; the module holds no table, the schema exists only for the one-root-per-module rule."""

from alembic import op

revision = "admin_console_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "admin_console"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')


def downgrade() -> None:
    """Nothing to drop: the schema holds the version table."""
