"""Root revision of the `proc_legal` schema; tables are added by the issue that implements the module, as `proc_legal_0002` and later."""

from alembic import op

revision = "proc_legal_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "proc_legal"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')


def downgrade() -> None:
    """Nothing to drop: the schema holds the version table."""
