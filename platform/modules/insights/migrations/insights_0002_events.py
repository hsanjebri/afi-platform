"""The captured events and the daily summary of insights.

Frozen copy of the definitions in store.py at the time of this revision; later changes need a new
insights_000N.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "insights_0002"
down_revision = "insights_0001"
branch_labels = None
depends_on = None

SCHEMA = "insights"


def upgrade() -> None:
    op.create_table(
        "events",
        sa.Column("event_id", sa.Text, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("module", sa.Text, nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("target_id", sa.Text),
        sa.Column("session_ref", sa.CHAR(64)),
        sa.Column("session_key_fp", sa.CHAR(8)),
        sa.Column("actor_kind", sa.Text, nullable=False),
        sa.Column("attrs", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("char_length(event_id) BETWEEN 1 AND 64", name="ck_insights_events_event_id"),
        sa.CheckConstraint("(session_ref IS NULL) = (session_key_fp IS NULL)",
                           name="ck_insights_events_session_pair"),
        schema=SCHEMA,
    )
    op.create_index("ix_insights_events_name_at", "events", ["name", "at"], schema=SCHEMA)
    op.create_table(
        "daily_summary",
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("event_name", sa.Text, nullable=False),
        sa.Column("dimension", sa.Text, nullable=False),
        sa.Column("value", sa.Text, nullable=False),
        sa.Column("n_events", sa.Integer, nullable=False),
        sa.Column("n_sessions", sa.Integer, nullable=False),
        sa.PrimaryKeyConstraint("day", "event_name", "dimension", "value", name="pk_insights_daily_summary"),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table("daily_summary", schema=SCHEMA)
    op.drop_table("events", schema=SCHEMA)
