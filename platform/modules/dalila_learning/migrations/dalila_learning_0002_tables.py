"""Evidence, synonym records, the decisions outbox, run history and the one night lock of the learning loop.

The definitions are a frozen copy of `adapters/sql.py`: a later change to that file adds a new revision.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "dalila_learning_0002"
down_revision = "dalila_learning_0001"
branch_labels = None
depends_on = None

SCHEMA = "dalila_learning"


def _ts() -> sa.types.TypeEngine:
    return sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "evidence",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("term", sa.String(40), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("code", sa.Integer, nullable=False),
        sa.Column("conversation_ref", sa.CHAR(32), nullable=False),
        sa.Column("observed_at", _ts(), nullable=False),
        sa.Column("observed_on", sa.Date, nullable=False),
        sa.CheckConstraint("kind IN ('governorate', 'zone')", name="ck_evidence_kind"),
        sa.CheckConstraint("code > 0", name="ck_evidence_code"),
        sa.UniqueConstraint("term", "conversation_ref", name="uq_evidence_term_conversation"),
        schema=SCHEMA,
    )
    op.create_index("ix_dalila_learning_evidence_observed_at", "evidence", ["observed_at"], schema=SCHEMA)
    op.create_table(
        "synonyms",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("term", sa.String(40), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("code", sa.Integer, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(64), nullable=True),
        sa.Column("conversations", sa.Integer, nullable=False),
        sa.Column("dates", sa.Integer, nullable=False),
        sa.Column("consistency", sa.String(16), nullable=False),
        sa.Column("run_date", sa.Date, nullable=False),
        sa.Column("run_id", sa.BigInteger, nullable=True),
        sa.Column("token", sa.BigInteger, nullable=True),
        sa.Column("published_on", sa.Date, nullable=True),
        sa.Column("decided_at", _ts(), nullable=True),
        sa.Column("withdrawn_at", _ts(), nullable=True),
        sa.Column("withdrawn_by", sa.String(100), nullable=True),
        sa.CheckConstraint("kind IN ('governorate', 'zone')", name="ck_synonyms_kind"),
        sa.CheckConstraint("code > 0", name="ck_synonyms_code"),
        sa.CheckConstraint("status IN ('staged', 'published', 'rejected', 'withdrawn')", name="ck_synonyms_status"),
        sa.CheckConstraint("(status = 'withdrawn') = (withdrawn_at IS NOT NULL AND withdrawn_by IS NOT NULL)",
                           name="ck_synonyms_withdrawn"),
        sa.CheckConstraint("(status = 'staged') = (run_id IS NOT NULL AND token IS NOT NULL)",
                           name="ck_synonyms_staged"),
        sa.UniqueConstraint("term", "kind", "code", name="uq_synonyms_term_concept"),
        schema=SCHEMA,
    )
    op.create_index("uq_dalila_learning_synonyms_live_term", "synonyms", ["term"], unique=True, schema=SCHEMA,
                    postgresql_where=sa.text("status IN ('staged', 'published')"))
    op.create_index("ix_dalila_learning_synonyms_published_on", "synonyms", ["published_on"], schema=SCHEMA)
    op.create_table(
        "decisions",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("target", sa.String(64), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("at", _ts(), nullable=False),
        sa.Column("actor", sa.String(100), nullable=False),
        sa.Column("actor_kind", sa.String(16), nullable=False),
        sa.Column("details", JSONB, nullable=False),
        sa.Column("dedupe_key", sa.String(200), nullable=False),
        sa.Column("audited", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("dedupe_key", name="uq_decisions_dedupe_key"),
        schema=SCHEMA,
    )
    op.create_table(
        "runs",
        sa.Column("run_id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("run_date", sa.Date, nullable=False),
        sa.Column("token", sa.BigInteger, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("started_at", _ts(), nullable=False),
        sa.Column("finished_at", _ts(), nullable=True),
        sa.Column("baseline", sa.String(32), nullable=True),
        sa.Column("report", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.CheckConstraint("status IN ('running', 'deferred', 'completed', 'failed')", name="ck_runs_status"),
        schema=SCHEMA,
    )
    op.create_index("uq_dalila_learning_runs_completed_date", "runs", ["run_date"], unique=True, schema=SCHEMA,
                    postgresql_where=sa.text("status = 'completed'"))
    op.create_table(
        "night_lock",
        sa.Column("id", sa.SmallInteger, primary_key=True, autoincrement=False),
        sa.Column("run_id", sa.BigInteger, nullable=True),
        sa.Column("token", sa.BigInteger, nullable=False, server_default="0"),
        sa.Column("claimed_at", _ts(), nullable=True),
        sa.CheckConstraint("id = 1", name="ck_night_lock_single_row"),
        schema=SCHEMA,
    )
    op.execute(f'INSERT INTO "{SCHEMA}".night_lock (id, run_id, token, claimed_at) VALUES (1, NULL, 0, NULL)')


def downgrade() -> None:
    op.drop_table("night_lock", schema=SCHEMA)
    op.drop_table("runs", schema=SCHEMA)
    op.drop_table("decisions", schema=SCHEMA)
    op.drop_table("synonyms", schema=SCHEMA)
    op.drop_table("evidence", schema=SCHEMA)
