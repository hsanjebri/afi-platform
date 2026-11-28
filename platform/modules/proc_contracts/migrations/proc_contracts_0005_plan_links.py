"""Which annual-plan line a tracked tender carries out, as decided by a person (#52).

Code proposes links (same purchase type, compatible zone, closest title); a person confirms one, picks
another, or says the tender has no plan line (`plan_n` NULL). `plan_links` is append-only: the latest row
of a tender is its decision, earlier rows are its history, and a re-import never touches it. Frozen copy of
the definition in adapters/sql.py at the time of this revision.
"""
import sqlalchemy as sa
from alembic import op

revision = "proc_contracts_0005"
down_revision = "proc_contracts_0004"
branch_labels = None
depends_on = None

SCHEMA = "proc_contracts"


def upgrade() -> None:
    op.create_table(
        "plan_links",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("n", sa.Integer, nullable=False),
        sa.Column("plan_n", sa.Integer),
        sa.Column("proposed_plan_n", sa.Integer),
        sa.Column("decided_by", sa.Text, nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.Text),
        schema=SCHEMA,
    )
    op.create_index("ix_proc_contracts_plan_links_n", "plan_links", ["n"], schema=SCHEMA)


def downgrade() -> None:
    op.drop_index("ix_proc_contracts_plan_links_n", table_name="plan_links", schema=SCHEMA)
    op.drop_table("plan_links", schema=SCHEMA)
