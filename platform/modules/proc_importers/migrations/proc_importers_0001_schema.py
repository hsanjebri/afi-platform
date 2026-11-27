"""Root revision of the `proc_importers` schema; tables are added by the issue that implements the module, as `proc_importers_0002` and later."""

from alembic import op

revision = "proc_importers_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "proc_importers"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')


def downgrade() -> None:
    """Nothing to drop: the schema holds the version table."""
