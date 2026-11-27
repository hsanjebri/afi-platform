"""Complete-file date on tender lots (#69): the commission's "complete file received", validated by a
person, starts the 20-day art. 72 opinion deadline.

Adds the column only when it is absent, so a database whose tables were created from the adapter's
definitions (older test helpers) upgrades cleanly.
"""
import sqlalchemy as sa
from alembic import op

revision = "proc_contracts_0003"
down_revision = "proc_contracts_0002"
branch_labels = None
depends_on = None

SCHEMA = "proc_contracts"
COLUMN = "commission_file_complete"


def _has_column() -> bool:
    columns = sa.inspect(op.get_bind()).get_columns("tender_lots", schema=SCHEMA)
    return any(c["name"] == COLUMN for c in columns)


def upgrade() -> None:
    if not _has_column():
        op.add_column("tender_lots", sa.Column(COLUMN, sa.DateTime), schema=SCHEMA)


def downgrade() -> None:
    if _has_column():
        op.drop_column("tender_lots", COLUMN, schema=SCHEMA)
