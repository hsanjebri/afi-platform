"""Model-written summaries of watch items, in their own write-once table, and the summary counters of a run.

The `items` table and its triggers are untouched: a summary is added beside an item, never inside it.

Frozen copy of the definitions in adapters/sql.py at the time of this revision; later changes need a new
proc_watch_000N.
"""
import sqlalchemy as sa
from alembic import op

revision = "proc_watch_0003"
down_revision = "proc_watch_0002"
branch_labels = None
depends_on = None

SCHEMA = "proc_watch"

_COUNTERS = ("summaries_kept", "summaries_refused", "summaries_unavailable", "summaries_skipped")

_TRIGGERS = """
CREATE TRIGGER summaries_immutable BEFORE UPDATE OR DELETE ON proc_watch.summaries
  FOR EACH ROW EXECUTE FUNCTION proc_watch.refuse_change();
CREATE TRIGGER summaries_no_truncate BEFORE TRUNCATE ON proc_watch.summaries
  FOR EACH STATEMENT EXECUTE FUNCTION proc_watch.refuse_change();
"""


def upgrade() -> None:
    op.create_table(
        "summaries",
        sa.Column("item_id", sa.BigInteger, sa.ForeignKey("proc_watch.items.id"), primary_key=True),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("char_length(text) BETWEEN 1 AND 600", name="ck_summaries_text"),
        schema=SCHEMA,
    )
    for name in _COUNTERS:
        op.add_column("runs", sa.Column(name, sa.Integer, nullable=False, server_default="0"), schema=SCHEMA)
        op.create_check_constraint(f"ck_runs_{name}", "runs", f"{name} >= 0", schema=SCHEMA)
    op.execute(_TRIGGERS)


def downgrade() -> None:
    op.execute("DROP TRIGGER summaries_no_truncate ON proc_watch.summaries")
    op.execute("DROP TRIGGER summaries_immutable ON proc_watch.summaries")
    for name in _COUNTERS:
        op.drop_constraint(f"ck_runs_{name}", "runs", schema=SCHEMA)
        op.drop_column("runs", name, schema=SCHEMA)
    op.drop_table("summaries", schema=SCHEMA)
