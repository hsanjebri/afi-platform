"""The seven phases of a contract's life after the award (#68): one append-only table each.

`signed_contracts`, `service_orders`, `payment_statements`, `amendments`, `acceptances`, `guarantees` and
`final_settlements` hold what a person confirmed (BF18), TND to the millime. A signed contract and a final settlement
are unique per contract reference. Frozen copy of the definitions in adapters/sql.py at the time of this revision;
later changes need a new proc_execution_000N.
"""
import sqlalchemy as sa
from alembic import op

revision = "proc_execution_0003"
down_revision = "proc_execution_0002"
branch_labels = None
depends_on = None

SCHEMA = "proc_execution"


def _money(name: str) -> sa.Column:
    return sa.Column(name, sa.Numeric(14, 3), nullable=False)


def _table(name: str, *columns: sa.Column, unique_ref: bool = False) -> None:
    op.create_table(
        name,
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("contract_ref", sa.Text, nullable=False),
        *columns,
        sa.Column("recorded_by", sa.Text, nullable=False),
        sa.Column("recorded_by_name", sa.Text, nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.Text),
        schema=SCHEMA,
    )
    if unique_ref:
        op.create_index(f"ux_{name}_contract_ref", name, ["contract_ref"], unique=True, schema=SCHEMA)
    else:
        op.create_index(f"ix_{name}_contract_ref_id", name, ["contract_ref", "id"], schema=SCHEMA)


def upgrade() -> None:
    _table("signed_contracts", sa.Column("lot_id", sa.Text), sa.Column("signed_on", sa.Date, nullable=False),
           _money("amount_excl_vat"), sa.Column("duration_days", sa.Integer, nullable=False),
           sa.Column("daily_rate", sa.Text, nullable=False), unique_ref=True)
    _table("service_orders", sa.Column("kind", sa.Text, nullable=False), sa.Column("issued_on", sa.Date, nullable=False))
    _table("payment_statements", sa.Column("kind", sa.Text, nullable=False), _money("amount_excl_vat"),
           sa.Column("submitted_on", sa.Date, nullable=False), sa.Column("paid_on", sa.Date))
    _table("amendments", sa.Column("signed_on", sa.Date, nullable=False), _money("amount_delta"),
           sa.Column("days_delta", sa.Integer, nullable=False))
    _table("acceptances", sa.Column("kind", sa.Text, nullable=False), sa.Column("on_date", sa.Date, nullable=False),
           sa.Column("with_reserves", sa.Boolean, nullable=False))
    _table("guarantees", sa.Column("kind", sa.Text, nullable=False), _money("amount"),
           sa.Column("issued_on", sa.Date, nullable=False), sa.Column("released_on", sa.Date))
    _table("final_settlements", sa.Column("settled_on", sa.Date, nullable=False), _money("balance_excl_vat"),
           _money("penalties_withheld"), unique_ref=True)


def downgrade() -> None:
    for name in ("final_settlements", "guarantees", "acceptances", "amendments", "payment_statements",
                 "service_orders", "signed_contracts"):
        op.drop_table(name, schema=SCHEMA)
