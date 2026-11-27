"""Baseline: the proc_contracts tables that were created at runtime before migrations existed.

The table definitions below are a frozen copy of adapters/sql.py at the time of this revision.
Later changes to the adapter need a new proc_contracts_000N migration; this file never changes.
Existing databases keep their tables and data: creation is skipped for tables already present.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "proc_contracts_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "proc_contracts"

metadata = sa.MetaData(schema=SCHEMA)

_DATES = ("plan_month", "tuneps_insertion", "opening", "sent_for_evaluation", "evaluation_report",
          "commission_submission", "board_date", "signature_date", "registration_date",
          "j60", "j90", "j120", "j120_minus_45")
_TEXTS = ("lot", "reference", "kind", "nature", "commission_number", "commission_opinion",
          "board_number", "board_opinion", "awardee", "status")

sa.Table(
    "tender_lots", metadata,
    sa.Column("id", sa.String(16), primary_key=True),
    sa.Column("n", sa.Integer, nullable=False, index=True),
    sa.Column("lot_index", sa.Integer),
    sa.Column("row", sa.Integer),
    sa.Column("object", sa.Text),
    sa.Column("contract_days", sa.Integer),
    sa.Column("amount_tnd", sa.Float),
    sa.Column("evaluation_days", sa.Integer),
    sa.Column("days_left_to_j120", sa.Integer),
    sa.Column("dg_authorization_needed", sa.Boolean),
    sa.Column("board_after_j120", sa.Boolean, nullable=False),
    *[sa.Column(c, sa.DateTime) for c in _DATES],
    *[sa.Column(c, sa.Text) for c in _TEXTS],
)

sa.Table(
    "plan_items", metadata,
    sa.Column("id", sa.String(32), primary_key=True),
    sa.Column("n", sa.Integer, nullable=False),
    sa.Column("kind", sa.String(16), nullable=False),
    sa.Column("object", sa.Text, nullable=False),
    sa.Column("estimated_cost_kdt", sa.Float),
    sa.Column("duration_days", sa.Integer),
    sa.Column("method", sa.Text),
    sa.Column("procedure", sa.Text),
    sa.Column("funding", sa.Text),
    sa.Column("planned", sa.JSON().with_variant(JSONB(), "postgresql")),
)

sa.Table(
    "lifecycle_events", metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("lot_id", sa.String(16), nullable=False, index=True),
    sa.Column("step", sa.String(32), nullable=False),
    sa.Column("on_date", sa.Date, nullable=False),
    sa.Column("previous", sa.Date),
    sa.Column("recorded_by", sa.Text, nullable=False),
    sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("correction", sa.Boolean, nullable=False),
    sa.Column("note", sa.Text),
    sa.Column("status_before", sa.Text, nullable=False),
    sa.Column("status_after", sa.Text, nullable=False),
    sa.Column("flags", sa.JSON().with_variant(JSONB(), "postgresql")),
)


def upgrade() -> None:
    metadata.create_all(op.get_bind(), checkfirst=True)


def downgrade() -> None:
    metadata.drop_all(op.get_bind(), checkfirst=True)
