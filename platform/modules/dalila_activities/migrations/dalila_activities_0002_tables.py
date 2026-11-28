"""Zone locks, read documents and pages, draft rows, confirmation attempts and their frozen row snapshots.

The definitions are a frozen copy of `adapters/sql.py`: a later change to that file adds a new revision.
"""
import sqlalchemy as sa
from alembic import op

revision = "dalila_activities_0002"
down_revision = "dalila_activities_0001"
branch_labels = None
depends_on = None

SCHEMA = "dalila_activities"
_TS = sa.DateTime(timezone=True)


def _row_columns() -> list[sa.Column]:
    """The fields a draft row and its frozen copy share."""
    return [
        sa.Column("zone_code", sa.BigInteger, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("activity_id", sa.Text, nullable=False),
        sa.Column("other_activity_id", sa.Text),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("condition", sa.Text),
        sa.Column("document_id", sa.BigInteger, sa.ForeignKey(f"{SCHEMA}.documents.id"), nullable=False),
        sa.Column("page", sa.Integer, nullable=False),
        sa.Column("quote", sa.Text, nullable=False),
        sa.Column("proposed_by", sa.Text, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("created_at", _TS, nullable=False),
        sa.Column("updated_at", _TS, nullable=False),
    ]


def _row_checks(suffix: str) -> list[sa.CheckConstraint]:
    return [
        sa.CheckConstraint("kind IN ('activity', 'adjacency')", name=f"ck_{suffix}_kind"),
        sa.CheckConstraint("status IN ('allowed', 'forbidden', 'conditional')", name=f"ck_{suffix}_status"),
        sa.CheckConstraint("proposed_by IN ('pattern', 'person')", name=f"ck_{suffix}_proposed_by"),
        sa.CheckConstraint("(status = 'conditional') = (condition IS NOT NULL)", name=f"ck_{suffix}_condition"),
        sa.CheckConstraint("NOT (kind = 'adjacency' AND status = 'allowed')", name=f"ck_{suffix}_adjacency"),
    ]


def upgrade() -> None:
    op.create_table(
        "zone_locks",
        sa.Column("zone_code", sa.BigInteger, primary_key=True, autoincrement=False),
        schema=SCHEMA,
    )
    op.create_table(
        "documents",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("zone_code", sa.BigInteger, nullable=False),
        sa.Column("zone_document_id", sa.BigInteger, nullable=False),
        sa.Column("file_name", sa.Text, nullable=False),
        sa.Column("sha256", sa.Text, nullable=False),
        sa.Column("page_count", sa.Integer, nullable=False),
        sa.Column("read_at", _TS, nullable=False),
        sa.Column("last_read_at", _TS, nullable=False),
        sa.Column("current", sa.Boolean, nullable=False),
        schema=SCHEMA,
    )
    op.create_index("uq_documents_zone_document_sha", "documents", ["zone_document_id", "sha256"], unique=True,
                    schema=SCHEMA)
    op.create_index("uq_documents_one_current", "documents", ["zone_document_id"], unique=True, schema=SCHEMA,
                    postgresql_where=sa.text("current"))
    op.create_index("ix_documents_zone_code", "documents", ["zone_code", "id"], schema=SCHEMA)
    op.create_table(
        "pages",
        sa.Column("document_id", sa.BigInteger, sa.ForeignKey(f"{SCHEMA}.documents.id"), nullable=False),
        sa.Column("number", sa.Integer, nullable=False),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.PrimaryKeyConstraint("document_id", "number"),
        sa.CheckConstraint("source IN ('text_layer', 'ocr', 'unread')", name="ck_pages_source"),
        schema=SCHEMA,
    )
    op.create_table(
        "activity_rows",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        *_row_columns(),
        sa.Column("state", sa.Text, nullable=False),
        sa.CheckConstraint("state IN ('pending', 'confirmed', 'rejected')", name="ck_activity_rows_state"),
        *_row_checks("activity_rows"),
        schema=SCHEMA,
    )
    op.create_index("ix_activity_rows_zone_code", "activity_rows", ["zone_code", "id"], schema=SCHEMA)
    op.create_table(
        "confirmations",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("zone_code", sa.BigInteger, nullable=False),
        sa.Column("state", sa.Text, nullable=False),
        sa.Column("fingerprint", sa.Text, nullable=False),
        sa.Column("vocabulary_fingerprint", sa.Text, nullable=False),
        sa.Column("vocabulary_status", sa.Text, nullable=False),
        sa.Column("row_count", sa.Integer, nullable=False),
        sa.Column("accepted_incomplete", sa.Boolean, nullable=False),
        sa.Column("unread_pages", sa.Integer, nullable=False),
        sa.Column("unread_documents", sa.Integer, nullable=False),
        sa.Column("confirmed_by_id", sa.Text, nullable=False),
        sa.Column("confirmed_by_name", sa.Text, nullable=False),
        sa.Column("confirmed_at", _TS, nullable=False),
        sa.Column("nonce", sa.Text, nullable=False),
        sa.Column("audit_key", sa.Text, nullable=False),
        sa.CheckConstraint(
            "state IN ('pending_audit', 'active', 'superseded', 'abandoned', 'already_confirmed', 'audit_failed')",
            name="ck_confirmations_state"),
        schema=SCHEMA,
    )
    op.create_index("uq_confirmations_nonce", "confirmations", ["nonce"], unique=True, schema=SCHEMA)
    op.create_index("uq_confirmations_one_active", "confirmations", ["zone_code"], unique=True, schema=SCHEMA,
                    postgresql_where=sa.text("state = 'active'"))
    op.create_index("ix_confirmations_zone_code", "confirmations", ["zone_code", "id"], schema=SCHEMA)
    op.create_table(
        "confirmed_rows",
        sa.Column("confirmation_id", sa.BigInteger, sa.ForeignKey(f"{SCHEMA}.confirmations.id"), nullable=False),
        sa.Column("row_id", sa.BigInteger, nullable=False),
        *_row_columns(),
        sa.PrimaryKeyConstraint("confirmation_id", "row_id"),
        *_row_checks("confirmed_rows"),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table("confirmed_rows", schema=SCHEMA)
    op.drop_table("confirmations", schema=SCHEMA)
    op.drop_table("activity_rows", schema=SCHEMA)
    op.drop_table("pages", schema=SCHEMA)
    op.drop_table("documents", schema=SCHEMA)
    op.drop_table("zone_locks", schema=SCHEMA)
