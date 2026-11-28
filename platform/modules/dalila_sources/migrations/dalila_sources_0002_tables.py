"""Sources, fetched documents, human decisions and run history of the sources reader.

The definitions are a frozen copy of `adapters/sql.py`: a later change to that file adds a new revision.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "dalila_sources_0002"
down_revision = "dalila_sources_0001"
branch_labels = None
depends_on = None

SCHEMA = "dalila_sources"


def _ts() -> sa.types.TypeEngine:
    return sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "sources",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("level", sa.Text, nullable=False),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("current_document_id", UUID(as_uuid=False), nullable=True),
        sa.Column("retrieval_state", sa.Text, nullable=False, server_default="absent"),
        sa.Column("indexed_fingerprint", sa.CHAR(64), nullable=True),
        sa.Column("indexed_document_id", UUID(as_uuid=False), nullable=True),
        sa.Column("indexed_at", _ts(), nullable=True),
        sa.Column("blocked_fingerprint", sa.CHAR(64), nullable=True),
        sa.Column("last_outcome", sa.Text, nullable=True),
        sa.Column("last_reason", sa.Text, nullable=True),
        sa.Column("last_retrieval", sa.Text, nullable=True),
        sa.Column("last_http_status", sa.Integer, nullable=True),
        sa.Column("last_run_at", _ts(), nullable=True),
        sa.Column("last_success_at", _ts(), nullable=True),
        sa.Column("consecutive_failures", sa.Integer, nullable=False, server_default="0"),
        sa.Column("updated_at", _ts(), nullable=False),
        sa.CheckConstraint("kind IN ('html', 'pdf')", name="ck_sources_kind"),
        sa.CheckConstraint("level IN ('public', 'internal')", name="ck_sources_level"),
        sa.CheckConstraint("retrieval_state IN ('absent', 'present', 'withdrawal_pending')",
                           name="ck_sources_retrieval_state"),
        schema=SCHEMA,
    )
    op.create_table(
        "documents",
        sa.Column("id", UUID(as_uuid=False), primary_key=True),
        sa.Column("source_id", sa.Text, sa.ForeignKey(f"{SCHEMA}.sources.id"), nullable=False),
        sa.Column("fetched_url", sa.Text, nullable=False),
        sa.Column("fetched_url_sha256", sa.CHAR(64), nullable=False),
        sa.Column("body_sha256", sa.CHAR(64), nullable=False),
        sa.Column("content_sha256", sa.CHAR(64), nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("source_text", sa.Text, nullable=True),
        sa.Column("char_count", sa.Integer, nullable=False),
        sa.Column("fetched_at", _ts(), nullable=False),
        sa.Column("final_url", sa.Text, nullable=False),
        sa.Column("gate_version", sa.Text, nullable=False),
        sa.Column("findings", JSONB, nullable=False),
        sa.Column("state", sa.Text, nullable=False),
        sa.Column("review_round", sa.Integer, nullable=False, server_default="1"),
        sa.Column("open_findings", JSONB, nullable=False),
        sa.CheckConstraint("state IN ('ready', 'flagged', 'rejected')", name="ck_documents_state"),
        sa.UniqueConstraint("source_id", "fetched_url_sha256", "body_sha256", name="uq_documents_source_url_body"),
        schema=SCHEMA,
    )
    op.create_index("ix_dalila_sources_documents_state", "documents", ["state", "fetched_at"], schema=SCHEMA)
    op.create_table(
        "decisions",
        sa.Column("id", UUID(as_uuid=False), primary_key=True),
        sa.Column("document_id", UUID(as_uuid=False), sa.ForeignKey(f"{SCHEMA}.documents.id"), nullable=False),
        sa.Column("review_round", sa.Integer, nullable=False),
        sa.Column("decision", sa.Text, nullable=False),
        sa.Column("findings", JSONB, nullable=False),
        sa.Column("decided_by", sa.Text, nullable=False),
        sa.Column("decided_at", _ts(), nullable=False),
        sa.Column("audit_event_id", sa.Text, nullable=False),
        sa.CheckConstraint("decision IN ('confirmed', 'rejected')", name="ck_decisions_decision"),
        sa.UniqueConstraint("document_id", "review_round", name="uq_decisions_document_round"),
        schema=SCHEMA,
    )
    op.create_table(
        "runs",
        sa.Column("id", UUID(as_uuid=False), primary_key=True),
        sa.Column("trigger", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("error", sa.Text, nullable=True),
        sa.Column("started_at", _ts(), nullable=False),
        sa.Column("finished_at", _ts(), nullable=True),
        sa.Column("counts", JSONB, nullable=False),
        sa.CheckConstraint("trigger IN ('schedule', 'manual')", name="ck_runs_trigger"),
        sa.CheckConstraint("status IN ('completed', 'failed', 'skipped')", name="ck_runs_status"),
        schema=SCHEMA,
    )
    op.create_index("ix_dalila_sources_runs_started_at", "runs", ["started_at"], schema=SCHEMA)
    op.create_table(
        "run_items",
        sa.Column("run_id", UUID(as_uuid=False), sa.ForeignKey(f"{SCHEMA}.runs.id"), nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("source_id", sa.Text, nullable=False),
        sa.Column("outcome", sa.Text, nullable=True),
        sa.Column("reason", sa.Text, nullable=True),
        sa.Column("retrieval", sa.Text, nullable=False),
        sa.Column("http_status", sa.Integer, nullable=True),
        sa.Column("bytes_read", sa.Integer, nullable=False),
        sa.Column("document_id", UUID(as_uuid=False), nullable=True),
        sa.Column("duration_ms", sa.Integer, nullable=False),
        sa.Column("error_type", sa.Text, nullable=True),
        sa.PrimaryKeyConstraint("run_id", "position"),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table("run_items", schema=SCHEMA)
    op.drop_table("runs", schema=SCHEMA)
    op.drop_table("decisions", schema=SCHEMA)
    op.drop_table("documents", schema=SCHEMA)
    op.drop_table("sources", schema=SCHEMA)
