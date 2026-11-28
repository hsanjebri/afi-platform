"""Where a tender is, as validated by a person (#51).

AFI's files have no zone or directorate column: code proposes the zone and governorate read from the
tender's object, and a person validates or corrects them. `tender_locations` is append-only: every
validation is a new row, the latest row of a tender is its location, earlier rows are its history. A
re-import never touches it. Frozen copy of the definition in adapters/sql.py at the time of this revision.
"""
import sqlalchemy as sa
from alembic import op

revision = "proc_contracts_0004"
down_revision = "proc_contracts_0003"
branch_labels = None
depends_on = None

SCHEMA = "proc_contracts"


def upgrade() -> None:
    op.create_table(
        "tender_locations",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("n", sa.Integer, nullable=False),
        sa.Column("zone", sa.Text),
        sa.Column("governorate", sa.Text),
        sa.Column("directorate", sa.Text),
        sa.Column("proposed_zone", sa.Text),
        sa.Column("proposed_governorate", sa.Text),
        sa.Column("validated_by", sa.Text, nullable=False),
        sa.Column("validated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.Text),
        schema=SCHEMA,
    )
    op.create_index("ix_proc_contracts_tender_locations_n", "tender_locations", ["n"], schema=SCHEMA)


def downgrade() -> None:
    op.drop_index("ix_proc_contracts_tender_locations_n", table_name="tender_locations", schema=SCHEMA)
    op.drop_table("tender_locations", schema=SCHEMA)
