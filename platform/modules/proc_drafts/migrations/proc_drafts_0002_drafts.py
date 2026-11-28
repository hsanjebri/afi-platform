"""The trust gate's tables (#50): `proc_drafts.drafts` and `proc_drafts.draft_events`.

Frozen copy of the definitions in adapters/sql.py at the time of this revision; later changes need a new
proc_drafts_000N.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "proc_drafts_0002"
down_revision = "proc_drafts_0001"
branch_labels = None
depends_on = None

SCHEMA = "proc_drafts"


def upgrade() -> None:
    op.create_table(
        "drafts",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("target", sa.Text, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("fields", JSONB, nullable=False),
        sa.Column("calculation", JSONB),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("label", sa.Text, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("created_by", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_by", sa.Text),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("decision_note", sa.Text),
        sa.CheckConstraint("status IN ('pending', 'validated', 'discarded')", name="ck_drafts_status"),
        sa.CheckConstraint("kind IN ('reminder_letter', 'penalty_letter')", name="ck_drafts_kind"),
        schema=SCHEMA,
    )
    op.create_index("ix_drafts_status_id", "drafts", ["status", "id"], schema=SCHEMA)
    op.create_index("ix_drafts_target", "drafts", ["target"], schema=SCHEMA)
    op.create_index("uq_drafts_one_pending", "drafts", ["kind", "target"], unique=True, schema=SCHEMA,
                    postgresql_where=sa.text("status = 'pending'"))
    op.create_table(
        "draft_events",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("draft_id", sa.BigInteger, sa.ForeignKey(f"{SCHEMA}.drafts.id"), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("action", sa.Text, nullable=False),
        sa.Column("actor", sa.Text),
        sa.Column("note", sa.Text),
        sa.Column("version", sa.Integer, nullable=False),
        sa.CheckConstraint("action IN ('created', 'edited', 'validated', 'discarded')",
                           name="ck_draft_events_action"),
        schema=SCHEMA,
    )
    op.create_index("ix_draft_events_draft_id", "draft_events", ["draft_id", "id"], schema=SCHEMA)


def downgrade() -> None:
    op.drop_table("draft_events", schema=SCHEMA)
    op.drop_table("drafts", schema=SCHEMA)
