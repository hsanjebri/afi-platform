"""Delivery dates recorded by people (#58): `proc_execution.deliveries`, one row per recording, the latest counts.

Frozen copy of the definitions in adapters/sql.py at the time of this revision; later changes need a new
proc_execution_000N.
"""
import sqlalchemy as sa
from alembic import op

revision = "proc_execution_0002"
down_revision = "proc_execution_0001"
branch_labels = None
depends_on = None

SCHEMA = "proc_execution"


def upgrade() -> None:
    op.create_table(
        "deliveries",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("contract_ref", sa.Text, nullable=False),
        sa.Column("delivered", sa.Date, nullable=False),
        sa.Column("recorded_by", sa.Text, nullable=False),
        sa.Column("recorded_by_name", sa.Text, nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.Text),
        schema=SCHEMA,
    )
    op.create_index("ix_deliveries_contract_ref_id", "deliveries", ["contract_ref", "id"], schema=SCHEMA)


def downgrade() -> None:
    op.drop_table("deliveries", schema=SCHEMA)
