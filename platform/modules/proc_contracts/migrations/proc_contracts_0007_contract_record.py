"""The nine-phase contract record (#56): bids, committee sessions, service orders, payment statements,
amendments, acceptances and guarantees of one contract, in one append-only table.

Each row is a fact a person confirmed after it happened (BF18). A correction is a new row that names the row it
replaces (`corrects`); nothing is updated or deleted, and a re-import of AFI's file never touches it. There is
no foreign key to `tender_lots` on purpose: the import deletes and re-inserts the lots, and `lot_id` comes from
row order, so the row keeps `n` and `lot_label` as they were when it was recorded. Amounts are NUMERIC(18,3):
never a float. Frozen copy of the definition in adapters/sql.py at the time of this revision.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "proc_contracts_0007"
down_revision = "proc_contracts_0006"
branch_labels = None
depends_on = None

SCHEMA = "proc_contracts"
_JSON = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "record_entries",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("lot_id", sa.String(16), nullable=False),
        sa.Column("n", sa.Integer, nullable=False),
        sa.Column("lot_label", sa.Text),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("subkind", sa.String(24)),
        sa.Column("phase", sa.String(24), nullable=False),
        sa.Column("on_date", sa.Date, nullable=False),
        sa.Column("amount", sa.Numeric(18, 3)),
        sa.Column("days_delta", sa.Integer),
        sa.Column("number", sa.Text),
        sa.Column("of_entry", sa.Integer),
        sa.Column("details", _JSON),
        sa.Column("trigger", sa.String(48)),
        sa.Column("label", sa.String(12), nullable=False),
        sa.Column("recorded_by", sa.Text, nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("correction", sa.Boolean, nullable=False),
        sa.Column("corrects", sa.Integer),
        sa.Column("note", sa.Text),
        sa.Column("flags", _JSON),
        schema=SCHEMA,
    )
    op.create_index("ix_proc_contracts_record_entries_lot_id", "record_entries", ["lot_id"], schema=SCHEMA)


def downgrade() -> None:
    op.drop_index("ix_proc_contracts_record_entries_lot_id", table_name="record_entries", schema=SCHEMA)
    op.drop_table("record_entries", schema=SCHEMA)
