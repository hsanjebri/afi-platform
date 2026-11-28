"""The regulatory watch tables: items, their change notes and the runs, with triggers that refuse deletes, truncates and
changes to a decided item.

Frozen copy of the definitions in adapters/sql.py at the time of this revision; later changes need a new
proc_watch_000N.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "proc_watch_0002"
down_revision = "proc_watch_0001"
branch_labels = None
depends_on = None

SCHEMA = "proc_watch"

_TRIGGERS = """
CREATE FUNCTION proc_watch.refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'proc_watch.% refuses %', TG_TABLE_NAME, TG_OP
    USING ERRCODE = 'insufficient_privilege';
END $$;
CREATE FUNCTION proc_watch.refuse_item_update() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status <> 'pending' THEN
    RAISE EXCEPTION 'proc_watch.items: a decided item is immutable'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF (NEW.id, NEW.link, NEW.title, NEW.reference, NEW.published_on_text, NEW.published_on, NEW.excerpt,
      NEW.first_seen_at, NEW.run_id)
     IS DISTINCT FROM
     (OLD.id, OLD.link, OLD.title, OLD.reference, OLD.published_on_text, OLD.published_on, OLD.excerpt,
      OLD.first_seen_at, OLD.run_id) THEN
    RAISE EXCEPTION 'proc_watch.items: the data fields are immutable'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN NEW;
END $$;
CREATE FUNCTION proc_watch.refuse_run_update() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status <> 'running' THEN
    RAISE EXCEPTION 'proc_watch.runs: a finished run is immutable'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER items_update_guard BEFORE UPDATE ON proc_watch.items
  FOR EACH ROW EXECUTE FUNCTION proc_watch.refuse_item_update();
CREATE TRIGGER items_no_delete BEFORE DELETE ON proc_watch.items
  FOR EACH ROW EXECUTE FUNCTION proc_watch.refuse_change();
CREATE TRIGGER items_no_truncate BEFORE TRUNCATE ON proc_watch.items
  FOR EACH STATEMENT EXECUTE FUNCTION proc_watch.refuse_change();
CREATE TRIGGER item_changes_immutable BEFORE UPDATE OR DELETE ON proc_watch.item_changes
  FOR EACH ROW EXECUTE FUNCTION proc_watch.refuse_change();
CREATE TRIGGER item_changes_no_truncate BEFORE TRUNCATE ON proc_watch.item_changes
  FOR EACH STATEMENT EXECUTE FUNCTION proc_watch.refuse_change();
CREATE TRIGGER runs_update_guard BEFORE UPDATE ON proc_watch.runs
  FOR EACH ROW EXECUTE FUNCTION proc_watch.refuse_run_update();
CREATE TRIGGER runs_no_delete BEFORE DELETE ON proc_watch.runs
  FOR EACH ROW EXECUTE FUNCTION proc_watch.refuse_change();
CREATE TRIGGER runs_no_truncate BEFORE TRUNCATE ON proc_watch.runs
  FOR EACH STATEMENT EXECUTE FUNCTION proc_watch.refuse_change();
"""


def upgrade() -> None:
    op.create_table(
        "runs",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("pages_planned", sa.Integer, nullable=False),
        sa.Column("pages_read", sa.Integer, nullable=False),
        sa.Column("rows_seen", sa.Integer, nullable=False),
        sa.Column("items_new", sa.Integer, nullable=False),
        sa.Column("items_known", sa.Integer, nullable=False),
        sa.Column("items_failed", sa.Integer, nullable=False),
        sa.Column("changes_noted", sa.Integer, nullable=False),
        sa.Column("failures", JSONB, nullable=False),
        sa.CheckConstraint("status IN ('running', 'ok', 'partial', 'failed', 'disabled', 'busy')",
                           name="ck_runs_status"),
        schema=SCHEMA,
    )
    op.create_table(
        "items",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("link", sa.Text, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("reference", sa.Text),
        sa.Column("published_on_text", sa.Text),
        sa.Column("published_on", sa.Date),
        sa.Column("excerpt", sa.Text),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("run_id", sa.BigInteger, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("decided_by_id", sa.Text),
        sa.Column("decided_by_name", sa.Text),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("decision_note", sa.Text),
        sa.UniqueConstraint("link", name="uq_items_link"),
        sa.CheckConstraint("status IN ('pending', 'accepted', 'rejected')", name="ck_items_status"),
        sa.CheckConstraint("(status = 'pending') = (decided_at IS NULL AND decided_by_id IS NULL)",
                           name="ck_items_decision"),
        sa.Index("ix_items_status_id", "status", "id"),
        sa.Index("ix_items_run_id", "run_id"),
        schema=SCHEMA,
    )
    op.create_table(
        "item_changes",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("item_id", sa.BigInteger, sa.ForeignKey("proc_watch.items.id"), nullable=False),
        sa.Column("run_id", sa.BigInteger, nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("field", sa.Text, nullable=False),
        sa.Column("value", sa.Text),
        sa.CheckConstraint("field IN ('reference', 'published_on_text', 'title')", name="ck_item_changes_field"),
        sa.Index("ix_item_changes_item_id", "item_id", "id"),
        schema=SCHEMA,
    )
    op.execute(_TRIGGERS)


def downgrade() -> None:
    op.execute("DROP TRIGGER runs_no_truncate ON proc_watch.runs")
    op.execute("DROP TRIGGER runs_no_delete ON proc_watch.runs")
    op.execute("DROP TRIGGER runs_update_guard ON proc_watch.runs")
    op.execute("DROP TRIGGER item_changes_no_truncate ON proc_watch.item_changes")
    op.execute("DROP TRIGGER item_changes_immutable ON proc_watch.item_changes")
    op.execute("DROP TRIGGER items_no_truncate ON proc_watch.items")
    op.execute("DROP TRIGGER items_no_delete ON proc_watch.items")
    op.execute("DROP TRIGGER items_update_guard ON proc_watch.items")
    op.execute("DROP FUNCTION proc_watch.refuse_run_update()")
    op.execute("DROP FUNCTION proc_watch.refuse_item_update()")
    op.execute("DROP FUNCTION proc_watch.refuse_change()")
    op.drop_table("item_changes", schema=SCHEMA)
    op.drop_table("items", schema=SCHEMA)
    op.drop_table("runs", schema=SCHEMA)
