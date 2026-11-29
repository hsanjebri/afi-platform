"""Root revision for the stateless admin console module."""

from alembic import op

revision = "admin_console_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "admin_console"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')


def downgrade() -> None:
    """The schema holds its Alembic version table."""
