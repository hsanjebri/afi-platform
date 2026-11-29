"""Integrity signals beside deadline alerts: a family and the typed evidence on `alerts`, and room for a
plan-line id in `lot_id`. No new table. Frozen copy of the definitions in adapters/sql.py at the time of this
revision; later changes need a new proc_contracts_000N.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "proc_contracts_0008"
down_revision = "proc_contracts_0007"
branch_labels = None
depends_on = None

SCHEMA = "proc_contracts"
_JSON = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column("alerts", sa.Column("family", sa.String(16), nullable=False, server_default="deadline"),
                  schema=SCHEMA)
    op.add_column("alerts", sa.Column("evidence", _JSON), schema=SCHEMA)
    op.alter_column("alerts", "lot_id", existing_type=sa.String(16), type_=sa.String(32), existing_nullable=False,
                    schema=SCHEMA)


def downgrade() -> None:
    # integrity rows cannot live in the older shape: they go, with their history
    op.execute(f"DELETE FROM {SCHEMA}.alert_history WHERE alert_id IN "
               f"(SELECT id FROM {SCHEMA}.alerts WHERE family = 'integrity')")
    op.execute(f"DELETE FROM {SCHEMA}.alerts WHERE family = 'integrity'")
    op.alter_column("alerts", "lot_id", existing_type=sa.String(32), type_=sa.String(16), existing_nullable=False,
                    schema=SCHEMA)
    op.drop_column("alerts", "evidence", schema=SCHEMA)
    op.drop_column("alerts", "family", schema=SCHEMA)
