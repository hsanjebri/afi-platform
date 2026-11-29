"""Knowledge edits (the admin console overlay) and the outbox of their audit events.

The definitions are a frozen copy of `adapters/knowledge_edit_sql.py`: a later change adds a new revision.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "dalila_data_0003"
down_revision = "dalila_data_0002"
branch_labels = None
depends_on = None

SCHEMA = "dalila_data"
_TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "knowledge_edits",
        sa.Column("edit_id", sa.String(32), primary_key=True),
        sa.Column("entry_id", sa.String(20), nullable=False),
        sa.Column("question", sa.Text, nullable=False),
        sa.Column("answer", sa.Text, nullable=False),
        sa.Column("keywords", JSONB, nullable=False),
        sa.Column("edited_by", sa.String(100), nullable=False),
        sa.Column("edited_at", _TS, nullable=False),
        sa.Column("undone", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("undone_by", sa.String(100)),
        sa.Column("undone_at", _TS),
        sa.Column("seq", sa.BigInteger, sa.Identity(), nullable=False, unique=True),
        sa.CheckConstraint("(undone) = (undone_by IS NOT NULL AND undone_at IS NOT NULL)", name="ck_knowledge_edits_undone"),
        schema=SCHEMA,
    )
    op.create_index("ix_dalila_data_knowledge_edits_entry", "knowledge_edits", ["entry_id"], schema=SCHEMA)
    op.create_table(
        "knowledge_edit_audit",
        sa.Column("dedupe_key", sa.String(200), primary_key=True),
        sa.Column("seq", sa.BigInteger, sa.Identity(), nullable=False, unique=True),
        sa.Column("action", sa.String(80), nullable=False),
        sa.Column("at", _TS, nullable=False),
        sa.Column("actor", sa.String(100), nullable=False),
        sa.Column("target", sa.String(80), nullable=False),
        sa.Column("details", JSONB, nullable=False),
        sa.Column("audited", sa.Boolean, nullable=False, server_default=sa.false()),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table("knowledge_edit_audit", schema=SCHEMA)
    op.drop_table("knowledge_edits", schema=SCHEMA)
