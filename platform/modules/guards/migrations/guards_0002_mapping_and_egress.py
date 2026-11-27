"""Pseudonym mapping, issued written forms, egress log (append-only, no payload) and the digest key.

The digest key is generated here with `os.urandom(32)` as a bound parameter: it is in no file and no
setting, only in the `guards` schema beside the mapping.
"""
import os

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "guards_0002"
down_revision = "guards_0001"
branch_labels = None
depends_on = None

SCHEMA = "guards"
_NOW = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "pseudonym_scopes",
        sa.Column("mapping_id", UUID(as_uuid=False), primary_key=True),
        sa.Column("scope", sa.Text, nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=_NOW),
        schema=SCHEMA,
    )
    op.create_table(
        "pseudonym_entries",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("mapping_id", UUID(as_uuid=False), sa.ForeignKey(f"{SCHEMA}.pseudonym_scopes.mapping_id"),
                  nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("placeholder", sa.Text, nullable=False),
        sa.Column("value_key", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=_NOW),
        sa.CheckConstraint("kind IN ('bidder', 'person', 'amount', 'reference')",
                           name="ck_pseudonym_entries_kind"),
        sa.UniqueConstraint("mapping_id", "placeholder", name="uq_pseudonym_entries_placeholder"),
        sa.UniqueConstraint("mapping_id", "kind", "value_key", name="uq_pseudonym_entries_value_key"),
        schema=SCHEMA,
    )
    op.create_table(
        "pseudonym_issues",
        sa.Column("issue_id", UUID(as_uuid=False), primary_key=True),
        sa.Column("mapping_id", UUID(as_uuid=False), sa.ForeignKey(f"{SCHEMA}.pseudonym_scopes.mapping_id"),
                  nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=_NOW),
        schema=SCHEMA,
    )
    op.create_index("ix_guards_pseudonym_issues_mapping_id", "pseudonym_issues", ["mapping_id"], schema=SCHEMA)
    op.create_table(
        "pseudonym_issue_entries",
        sa.Column("issue_id", UUID(as_uuid=False), sa.ForeignKey(f"{SCHEMA}.pseudonym_issues.issue_id"),
                  nullable=False),
        sa.Column("placeholder", sa.Text, nullable=False),
        sa.Column("original", sa.Text, nullable=False),
        sa.PrimaryKeyConstraint("issue_id", "placeholder"),
        schema=SCHEMA,
    )
    op.create_table(
        "egress_log",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("task", sa.Text, nullable=False),
        sa.Column("provider", sa.Text, nullable=False),
        sa.Column("model", sa.Text, nullable=False),
        sa.Column("level", sa.Text, nullable=False),
        sa.Column("mapping_id", UUID(as_uuid=False), nullable=True),
        sa.Column("findings", JSONB, nullable=False),
        sa.Column("replaced", sa.Integer, nullable=False),
        sa.Column("blocked", sa.Boolean, nullable=False),
        sa.Column("payload_digest", sa.CHAR(64), nullable=False),
        sa.CheckConstraint("level IN ('public', 'internal', 'confidential', 'personal')",
                           name="ck_egress_log_level"),
        sa.CheckConstraint("replaced >= 0", name="ck_egress_log_replaced"),
        sa.CheckConstraint("payload_digest ~ '^[0-9a-f]{64}$'", name="ck_egress_log_payload_digest"),
        schema=SCHEMA,
    )
    op.create_index("ix_guards_egress_log_at", "egress_log", ["at"], schema=SCHEMA)
    op.execute(
        "CREATE FUNCTION guards.egress_log_append_only() RETURNS trigger LANGUAGE plpgsql AS $$ "
        "BEGIN RAISE EXCEPTION 'guards.egress_log is append-only'; END $$"
    )
    op.execute(
        "CREATE TRIGGER egress_log_append_only BEFORE UPDATE OR DELETE ON guards.egress_log "
        "FOR EACH ROW EXECUTE FUNCTION guards.egress_log_append_only()"
    )
    op.execute(
        "CREATE TRIGGER egress_log_no_truncate BEFORE TRUNCATE ON guards.egress_log "
        "FOR EACH STATEMENT EXECUTE FUNCTION guards.egress_log_append_only()"
    )
    op.create_table(
        "digest_key",
        sa.Column("id", sa.SmallInteger, primary_key=True, autoincrement=False),
        sa.Column("key", sa.LargeBinary, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=_NOW),
        sa.CheckConstraint("id = 1", name="ck_digest_key_single_row"),
        sa.CheckConstraint("length(key) = 32", name="ck_digest_key_length"),
        schema=SCHEMA,
    )
    op.get_bind().execute(
        sa.text("INSERT INTO guards.digest_key (id, key) VALUES (1, :key)"), {"key": os.urandom(32)}
    )


def downgrade() -> None:
    op.drop_table("digest_key", schema=SCHEMA)
    op.execute("DROP TRIGGER egress_log_no_truncate ON guards.egress_log")
    op.execute("DROP TRIGGER egress_log_append_only ON guards.egress_log")
    op.execute("DROP FUNCTION guards.egress_log_append_only()")
    op.drop_index("ix_guards_egress_log_at", table_name="egress_log", schema=SCHEMA)
    op.drop_table("egress_log", schema=SCHEMA)
    op.drop_table("pseudonym_issue_entries", schema=SCHEMA)
    op.drop_index("ix_guards_pseudonym_issues_mapping_id", table_name="pseudonym_issues", schema=SCHEMA)
    op.drop_table("pseudonym_issues", schema=SCHEMA)
    op.drop_table("pseudonym_entries", schema=SCHEMA)
    op.drop_table("pseudonym_scopes", schema=SCHEMA)
