"""The legal corpus: texts, immutable versions, per-language rows and articles, with triggers that refuse changes (row UPDATE and DELETE, statement TRUNCATE).

Frozen copy of the definitions in adapters/sql.py at the time of this revision; later changes need a new
proc_legal_000N.
"""
import sqlalchemy as sa
from alembic import op

revision = "proc_legal_0002"
down_revision = "proc_legal_0001"
branch_labels = None
depends_on = None

SCHEMA = "proc_legal"

_TRIGGERS = """
CREATE FUNCTION proc_legal.refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'proc_legal.% is immutable: % refused', TG_TABLE_NAME, TG_OP
    USING ERRCODE = 'insufficient_privilege';
END $$;
CREATE FUNCTION proc_legal.refuse_language_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.text_id, NEW.version, NEW.language, NEW.title, NEW.source_url, NEW.content_hash, NEW.imported_at)
     IS DISTINCT FROM
     (OLD.text_id, OLD.version, OLD.language, OLD.title, OLD.source_url, OLD.content_hash, OLD.imported_at) THEN
    RAISE EXCEPTION 'proc_legal.version_languages is immutable except indexing columns'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER texts_immutable BEFORE UPDATE OR DELETE ON proc_legal.texts
  FOR EACH ROW EXECUTE FUNCTION proc_legal.refuse_change();
CREATE TRIGGER versions_immutable BEFORE UPDATE OR DELETE ON proc_legal.versions
  FOR EACH ROW EXECUTE FUNCTION proc_legal.refuse_change();
CREATE TRIGGER articles_immutable BEFORE UPDATE OR DELETE ON proc_legal.articles
  FOR EACH ROW EXECUTE FUNCTION proc_legal.refuse_change();
CREATE TRIGGER version_languages_no_delete BEFORE DELETE ON proc_legal.version_languages
  FOR EACH ROW EXECUTE FUNCTION proc_legal.refuse_change();
CREATE TRIGGER version_languages_indexing_only BEFORE UPDATE ON proc_legal.version_languages
  FOR EACH ROW EXECUTE FUNCTION proc_legal.refuse_language_change();
CREATE TRIGGER texts_no_truncate BEFORE TRUNCATE ON proc_legal.texts
  FOR EACH STATEMENT EXECUTE FUNCTION proc_legal.refuse_change();
CREATE TRIGGER versions_no_truncate BEFORE TRUNCATE ON proc_legal.versions
  FOR EACH STATEMENT EXECUTE FUNCTION proc_legal.refuse_change();
CREATE TRIGGER version_languages_no_truncate BEFORE TRUNCATE ON proc_legal.version_languages
  FOR EACH STATEMENT EXECUTE FUNCTION proc_legal.refuse_change();
CREATE TRIGGER articles_no_truncate BEFORE TRUNCATE ON proc_legal.articles
  FOR EACH STATEMENT EXECUTE FUNCTION proc_legal.refuse_change();
"""


def upgrade() -> None:
    op.create_table(
        "texts",
        sa.Column("text_id", sa.Text, primary_key=True),
        sa.Column("rank", sa.Text, nullable=False),
        sa.CheckConstraint("rank IN ('law', 'decree', 'order', 'circular', 'guide')", name="ck_texts_rank"),
        schema=SCHEMA,
    )
    op.create_table(
        "versions",
        sa.Column("text_id", sa.Text, sa.ForeignKey("proc_legal.texts.text_id"), nullable=False),
        sa.Column("version", sa.Text, nullable=False),
        sa.Column("effective_date", sa.Date, nullable=False),
        sa.Column("published", sa.Date),
        sa.Column("label", sa.Text, nullable=False),
        sa.Column("fictitious", sa.Boolean, nullable=False),
        sa.PrimaryKeyConstraint("text_id", "version", name="pk_versions"),
        sa.UniqueConstraint("text_id", "effective_date", name="uq_versions_effective_date"),
        sa.CheckConstraint("label IN ('legal', 'internal', 'recommendation')", name="ck_versions_label"),
        schema=SCHEMA,
    )
    op.create_table(
        "version_languages",
        sa.Column("text_id", sa.Text, nullable=False),
        sa.Column("version", sa.Text, nullable=False),
        sa.Column("language", sa.Text, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("source_url", sa.Text),
        sa.Column("content_hash", sa.Text, nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("indexed_at", sa.DateTime(timezone=True)),
        sa.Column("index_model", sa.Text),
        sa.PrimaryKeyConstraint("text_id", "version", "language", name="pk_version_languages"),
        sa.ForeignKeyConstraint(["text_id", "version"], ["proc_legal.versions.text_id", "proc_legal.versions.version"],
                                name="fk_version_languages_version"),
        sa.CheckConstraint("language IN ('fr', 'ar')", name="ck_version_languages_language"),
        schema=SCHEMA,
    )
    op.create_table(
        "articles",
        sa.Column("text_id", sa.Text, nullable=False),
        sa.Column("version", sa.Text, nullable=False),
        sa.Column("language", sa.Text, nullable=False),
        sa.Column("key", sa.Text, nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("heading", sa.Text, nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.PrimaryKeyConstraint("text_id", "version", "language", "key", name="pk_articles"),
        sa.UniqueConstraint("text_id", "version", "language", "position", name="uq_articles_position"),
        sa.ForeignKeyConstraint(
            ["text_id", "version", "language"],
            ["proc_legal.version_languages.text_id", "proc_legal.version_languages.version",
             "proc_legal.version_languages.language"],
            name="fk_articles_language"),
        schema=SCHEMA,
    )
    op.execute(_TRIGGERS)


def downgrade() -> None:
    op.execute("DROP TRIGGER articles_no_truncate ON proc_legal.articles")
    op.execute("DROP TRIGGER version_languages_no_truncate ON proc_legal.version_languages")
    op.execute("DROP TRIGGER versions_no_truncate ON proc_legal.versions")
    op.execute("DROP TRIGGER texts_no_truncate ON proc_legal.texts")
    op.execute("DROP TRIGGER version_languages_indexing_only ON proc_legal.version_languages")
    op.execute("DROP TRIGGER version_languages_no_delete ON proc_legal.version_languages")
    op.execute("DROP TRIGGER articles_immutable ON proc_legal.articles")
    op.execute("DROP TRIGGER versions_immutable ON proc_legal.versions")
    op.execute("DROP TRIGGER texts_immutable ON proc_legal.texts")
    op.execute("DROP FUNCTION proc_legal.refuse_language_change()")
    op.execute("DROP FUNCTION proc_legal.refuse_change()")
    op.drop_table("articles", schema=SCHEMA)
    op.drop_table("version_languages", schema=SCHEMA)
    op.drop_table("versions", schema=SCHEMA)
    op.drop_table("texts", schema=SCHEMA)
