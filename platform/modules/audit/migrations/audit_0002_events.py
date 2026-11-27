"""The append-only trail: `audit.events` and the triggers that refuse UPDATE, DELETE and TRUNCATE.

Frozen copy of the definitions in adapters/sql.py at the time of this revision; later changes need a new
audit_000N.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "audit_0002"
down_revision = "audit_0001"
branch_labels = None
depends_on = None

SCHEMA = "audit"

_TRIGGERS = """
CREATE FUNCTION audit.refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'audit.events is append-only: % refused', TG_OP USING ERRCODE = 'insufficient_privilege';
END $$;
CREATE TRIGGER events_no_update_delete BEFORE UPDATE OR DELETE ON audit.events
  FOR EACH STATEMENT EXECUTE FUNCTION audit.refuse_change();
CREATE TRIGGER events_no_truncate BEFORE TRUNCATE ON audit.events
  FOR EACH STATEMENT EXECUTE FUNCTION audit.refuse_change();
"""


def upgrade() -> None:
    op.create_table(
        "events",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("dedupe_key", sa.Text, nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.Text, nullable=False),
        sa.Column("actor_kind", sa.Text, nullable=False),
        sa.Column("module", sa.Text, nullable=False),
        sa.Column("action", sa.Text, nullable=False),
        sa.Column("target", sa.Text, nullable=False),
        sa.Column("sources", JSONB, nullable=False),
        sa.Column("calculation", JSONB),
        sa.Column("validation", JSONB),
        sa.Column("details", JSONB, nullable=False),
        sa.UniqueConstraint("dedupe_key", name="uq_audit_events_dedupe_key"),
        sa.CheckConstraint("actor_kind IN ('user', 'agent', 'api_client', 'system')",
                           name="ck_audit_events_actor_kind"),
        schema=SCHEMA,
    )
    op.create_index("ix_audit_events_target_id", "events", ["target", "id"], schema=SCHEMA)
    op.create_index("ix_audit_events_module_id", "events", ["module", "id"], schema=SCHEMA)
    op.execute(_TRIGGERS)


def downgrade() -> None:
    op.drop_table("events", schema=SCHEMA)  # drops its triggers too
    op.execute("DROP FUNCTION audit.refuse_change()")
