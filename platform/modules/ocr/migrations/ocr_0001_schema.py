"""Root revision of the `ocr` schema; the module owns no table, the schema holds the version table."""

from alembic import op

revision = "ocr_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "ocr"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')


def downgrade() -> None:
    """Nothing to drop: the schema holds the version table."""
