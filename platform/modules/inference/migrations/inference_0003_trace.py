"""Langfuse export bookkeeping (#20): which meter rows were delivered, and the short-lived redacted text.

`calls` is not touched: it never holds text. `trace_payloads` is a second, separate and temporary store
of text that already passed the trace gate; it is purged on delivery and by TTL. `trace_deliveries`
records a call id only after Langfuse answered 2xx, so a row that commits late is still picked up.
"""
import sqlalchemy as sa
from alembic import op

revision = "inference_0003"
down_revision = "inference_0002"
branch_labels = None
depends_on = None

SCHEMA = "inference"


def upgrade() -> None:
    op.create_table(
        "trace_deliveries",
        sa.Column("call_id", sa.BigInteger, sa.ForeignKey(f"{SCHEMA}.calls.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema=SCHEMA,
    )
    op.create_table(
        "trace_payloads",
        sa.Column("call_id", sa.BigInteger, sa.ForeignKey(f"{SCHEMA}.calls.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("input_text", sa.Text),
        sa.Column("output_text", sa.Text),
        sa.Column("text_status", sa.String(24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema=SCHEMA,
    )
    op.create_index("ix_inference_trace_payloads_created_at", "trace_payloads", ["created_at"], schema=SCHEMA)


def downgrade() -> None:
    op.drop_index("ix_inference_trace_payloads_created_at", table_name="trace_payloads", schema=SCHEMA)
    op.drop_table("trace_payloads", schema=SCHEMA)
    op.drop_table("trace_deliveries", schema=SCHEMA)
