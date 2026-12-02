"""Internal notes and amendment links (`proc_legal.internal_notes`, `proc_legal.amendment_links`): append-only,
with triggers that refuse UPDATE, DELETE and TRUNCATE.

Frozen copy of the definitions in adapters/notes_sql.py at the time of this revision; later changes need a new
proc_legal_000N.
"""
import sqlalchemy as sa
from alembic import op

revision = "proc_legal_0003"
down_revision = "proc_legal_0002"
branch_labels = None
depends_on = None

SCHEMA = "proc_legal"

_TRIGGERS = """
CREATE TRIGGER internal_notes_append_only BEFORE UPDATE OR DELETE ON proc_legal.internal_notes
  FOR EACH ROW EXECUTE FUNCTION proc_legal.refuse_change();
CREATE TRIGGER amendment_links_append_only BEFORE UPDATE OR DELETE ON proc_legal.amendment_links
  FOR EACH ROW EXECUTE FUNCTION proc_legal.refuse_change();
CREATE TRIGGER internal_notes_no_truncate BEFORE TRUNCATE ON proc_legal.internal_notes
  FOR EACH STATEMENT EXECUTE FUNCTION proc_legal.refuse_change();
CREATE TRIGGER amendment_links_no_truncate BEFORE TRUNCATE ON proc_legal.amendment_links
  FOR EACH STATEMENT EXECUTE FUNCTION proc_legal.refuse_change();
"""


def upgrade() -> None:
    op.create_table(
        "internal_notes",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("note_id", sa.Text, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("received_on", sa.Date),
        sa.Column("text_ref", sa.Text),
        sa.Column("text_hash", sa.Text),
        sa.Column("recorded_by", sa.Text, nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema=SCHEMA,
    )
    op.create_index("ix_internal_notes_note_id", "internal_notes", ["note_id"], schema=SCHEMA)
    op.create_table(
        "amendment_links",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("text_id", sa.Text, nullable=False),
        sa.Column("from_version", sa.Text, nullable=False),
        sa.Column("to_version", sa.Text, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("recorded_by", sa.Text, nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("kind IN ('amends', 'repeals', 'supersedes')", name="ck_amendment_links_kind"),
        schema=SCHEMA,
    )
    op.create_index("ix_amendment_links_text_id", "amendment_links", ["text_id"], schema=SCHEMA)
    op.execute(_TRIGGERS)


def downgrade() -> None:
    op.execute("DROP TRIGGER amendment_links_no_truncate ON proc_legal.amendment_links")
    op.execute("DROP TRIGGER internal_notes_no_truncate ON proc_legal.internal_notes")
    op.execute("DROP TRIGGER amendment_links_append_only ON proc_legal.amendment_links")
    op.execute("DROP TRIGGER internal_notes_append_only ON proc_legal.internal_notes")
    op.drop_table("amendment_links", schema=SCHEMA)
    op.drop_table("internal_notes", schema=SCHEMA)
