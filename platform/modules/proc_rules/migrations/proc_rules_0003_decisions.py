"""Decisions on internal rules (`proc_rules.rule_decisions`): append-only, with triggers that refuse UPDATE, DELETE
and TRUNCATE (the function proc_rules.refuse_change() comes from proc_rules_0002).

Frozen copy of the definitions in decisions_sql.py at the time of this revision; later changes need a new
proc_rules_000N.
"""
import sqlalchemy as sa
from alembic import op

revision = "proc_rules_0003"
down_revision = "proc_rules_0002"
branch_labels = None
depends_on = None

SCHEMA = "proc_rules"

_TRIGGERS = """
CREATE TRIGGER rule_decisions_append_only BEFORE UPDATE OR DELETE ON proc_rules.rule_decisions
  FOR EACH ROW EXECUTE FUNCTION proc_rules.refuse_change();
CREATE TRIGGER rule_decisions_no_truncate BEFORE TRUNCATE ON proc_rules.rule_decisions
  FOR EACH STATEMENT EXECUTE FUNCTION proc_rules.refuse_change();
"""


def upgrade() -> None:
    op.create_table(
        "rule_decisions",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("rule_id", sa.Text, nullable=False),
        sa.Column("action", sa.Text, nullable=False),
        sa.Column("kind_pinned", sa.Text, nullable=False),
        sa.Column("fingerprint", sa.Text, nullable=False),
        sa.Column("decided_by", sa.Text, nullable=False),
        sa.Column("role", sa.Text, nullable=False),
        sa.Column("note_ref", sa.Text),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("undoes", sa.BigInteger),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("action IN ('validate', 'deactivate', 'undo')", name="ck_rule_decisions_action"),
        schema=SCHEMA,
    )
    op.create_index("ix_rule_decisions_rule_id", "rule_decisions", ["rule_id"], schema=SCHEMA)
    op.execute(_TRIGGERS)


def downgrade() -> None:
    op.execute("DROP TRIGGER rule_decisions_no_truncate ON proc_rules.rule_decisions")
    op.execute("DROP TRIGGER rule_decisions_append_only ON proc_rules.rule_decisions")
    op.drop_table("rule_decisions", schema=SCHEMA)
