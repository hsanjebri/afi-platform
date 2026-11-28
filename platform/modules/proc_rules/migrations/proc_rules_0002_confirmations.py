"""Rule confirmations (`proc_rules.rule_confirmations`): append-only, with triggers that refuse UPDATE, DELETE and TRUNCATE.

Frozen copy of the definitions in adapters/confirmations_sql.py at the time of this revision; later changes need a
new proc_rules_000N.
"""
import sqlalchemy as sa
from alembic import op

revision = "proc_rules_0002"
down_revision = "proc_rules_0001"
branch_labels = None
depends_on = None

SCHEMA = "proc_rules"

_TRIGGERS = """
CREATE FUNCTION proc_rules.refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'proc_rules.% is append-only: % refused', TG_TABLE_NAME, TG_OP
    USING ERRCODE = 'insufficient_privilege';
END $$;
CREATE TRIGGER rule_confirmations_append_only BEFORE UPDATE OR DELETE ON proc_rules.rule_confirmations
  FOR EACH ROW EXECUTE FUNCTION proc_rules.refuse_change();
CREATE TRIGGER rule_confirmations_no_truncate BEFORE TRUNCATE ON proc_rules.rule_confirmations
  FOR EACH STATEMENT EXECUTE FUNCTION proc_rules.refuse_change();
"""


def upgrade() -> None:
    op.create_table(
        "rule_confirmations",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("rule_id", sa.Text, nullable=False),
        sa.Column("fingerprint", sa.Text, nullable=False),
        sa.Column("text_id", sa.Text, nullable=False),
        sa.Column("article", sa.Text, nullable=False),
        sa.Column("version", sa.Text, nullable=False),
        sa.Column("confirmed_by", sa.Text, nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("rule_id", "fingerprint", "text_id", "article", "version", "confirmed_by",
                            name="uq_rule_confirmations_key"),
        schema=SCHEMA,
    )
    op.create_index("ix_rule_confirmations_rule_id", "rule_confirmations", ["rule_id"], schema=SCHEMA)
    op.execute(_TRIGGERS)


def downgrade() -> None:
    op.execute("DROP TRIGGER rule_confirmations_no_truncate ON proc_rules.rule_confirmations")
    op.execute("DROP TRIGGER rule_confirmations_append_only ON proc_rules.rule_confirmations")
    op.execute("DROP FUNCTION proc_rules.refuse_change()")
    op.drop_table("rule_confirmations", schema=SCHEMA)
