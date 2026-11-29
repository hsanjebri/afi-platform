"""Offers and committee sessions, two of the nine phases of the specification (#68).

`bids` holds one row per offer received on a lot (an opaque offer code and an amount, confidential); `committee_sessions`
one row per session of a committee, with the lots it examined. Both are append-only, and a re-import of the tracking
sheet never touches them. Frozen copy of the definitions in adapters/sql.py at the time of this revision.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "proc_contracts_0006"
down_revision = "proc_contracts_0005"
branch_labels = None
depends_on = None

SCHEMA = "proc_contracts"


def upgrade() -> None:
    op.create_table(
        "bids",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("lot_id", sa.Text, nullable=False),
        sa.Column("bidder_ref", sa.Text, nullable=False),
        sa.Column("received_on", sa.Date, nullable=False),
        sa.Column("amount_tnd", sa.Numeric(14, 3)),
        sa.Column("recorded_by", sa.Text, nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.Text),
        schema=SCHEMA,
    )
    op.create_index("ix_proc_contracts_bids_lot_id", "bids", ["lot_id"], schema=SCHEMA)
    op.create_table(
        "committee_sessions",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("number", sa.Text, nullable=False),
        sa.Column("held_on", sa.Date, nullable=False),
        sa.Column("lot_ids", postgresql.ARRAY(sa.Text), nullable=False),
        sa.Column("recorded_by", sa.Text, nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.Text),
        schema=SCHEMA,
    )
    op.create_index("ux_proc_contracts_committee_sessions_body_number", "committee_sessions", ["body", "number"],
                    unique=True, schema=SCHEMA)


def downgrade() -> None:
    op.drop_index("ux_proc_contracts_committee_sessions_body_number", table_name="committee_sessions", schema=SCHEMA)
    op.drop_table("committee_sessions", schema=SCHEMA)
    op.drop_index("ix_proc_contracts_bids_lot_id", table_name="bids", schema=SCHEMA)
    op.drop_table("bids", schema=SCHEMA)
