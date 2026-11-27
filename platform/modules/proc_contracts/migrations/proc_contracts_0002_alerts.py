"""Stored alerts with recipients, status and history (#47, #66).

`alerts` holds one row per (lot, milestone): the level moves inside the row (reminder -> due ->
overdue -> escalation) and every change is written to `alert_history`. Frozen copy of the definitions
in adapters/sql.py at the time of this revision; later changes need a new proc_contracts_000N.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "proc_contracts_0002"
down_revision = "proc_contracts_0001"
branch_labels = None
depends_on = None

SCHEMA = "proc_contracts"
_JSON = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "alerts",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("alert_key", sa.String(64), nullable=False),
        sa.Column("lot_id", sa.String(16), nullable=False),
        sa.Column("n", sa.Integer, nullable=False),
        sa.Column("milestone", sa.String(40), nullable=False),
        sa.Column("level", sa.String(16), nullable=False),
        sa.Column("due", sa.Date, nullable=False),
        sa.Column("days_left", sa.Integer, nullable=False),
        sa.Column("rule_id", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("rule_status", sa.String(16), nullable=False),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("message", sa.Text, nullable=False),
        sa.Column("audience", _JSON, nullable=False),
        sa.Column("flags", _JSON, nullable=False),
        sa.Column("legal_reference", _JSON),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("first_raised_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        schema=SCHEMA,
    )
    op.create_index("ix_proc_contracts_alerts_alert_key", "alerts", ["alert_key"], unique=True, schema=SCHEMA)
    op.create_index("ix_proc_contracts_alerts_lot_id", "alerts", ["lot_id"], schema=SCHEMA)
    op.create_index("ix_proc_contracts_alerts_status", "alerts", ["status"], schema=SCHEMA)
    op.create_table(
        "alert_history",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("alert_id", sa.Integer, sa.ForeignKey(f"{SCHEMA}.alerts.id"), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("by", sa.Text),
        sa.Column("note", sa.Text),
        schema=SCHEMA,
    )
    op.create_index("ix_proc_contracts_alert_history_alert_id", "alert_history", ["alert_id"], schema=SCHEMA)


def downgrade() -> None:
    op.drop_table("alert_history", schema=SCHEMA)
    op.drop_table("alerts", schema=SCHEMA)
