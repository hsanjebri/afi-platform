"""Per-tender document checklist: which pieces (art. 29) and clauses (art. 30) are present or missing (#59).

Each row records one piece or clause check recorded by a person. The check NEVER marks a file complete:
it reports `present` per item; only an authorised person may draw a conclusion. append-only: corrections
add a new row. Frozen copy of the definition in adapters/sql.py at the time of this revision.
"""
import sqlalchemy as sa
from alembic import op

revision = "proc_contracts_0006"
down_revision = "proc_contracts_0005"
branch_labels = None
depends_on = None

SCHEMA = "proc_contracts"


def upgrade() -> None:
    op.create_table(
        "tender_document_checks",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("n", sa.Integer, nullable=False),          # tender number
        sa.Column("item_id", sa.Text, nullable=False),        # e.g. "cahier_des_charges"
        sa.Column("article", sa.Text, nullable=False),        # "29" or "30"
        sa.Column("kind", sa.Text, nullable=False),           # "piece" or "clause"
        sa.Column("present", sa.Boolean, nullable=False),
        sa.Column("note", sa.Text),
        sa.Column("checked_by", sa.Text, nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_proc_contracts_tender_document_checks_n",
        "tender_document_checks", ["n"], schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_proc_contracts_tender_document_checks_n",
        table_name="tender_document_checks", schema=SCHEMA,
    )
    op.drop_table("tender_document_checks", schema=SCHEMA)
