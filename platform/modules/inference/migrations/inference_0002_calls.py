"""The meter table: one row per model-call attempt, with no column that can hold a prompt, a reply, an
option, a payload or a key. Frozen copy of the definition in meter.py at the time of this revision; later
changes need a new inference_000N.
"""
import sqlalchemy as sa
from alembic import op

revision = "inference_0002"
down_revision = "inference_0001"
branch_labels = None
depends_on = None

SCHEMA = "inference"


def upgrade() -> None:
    op.create_table(
        "calls",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("trace_id", sa.String(32), nullable=False),
        sa.Column("task", sa.String(100), nullable=False),
        sa.Column("operation", sa.String(16), nullable=False),
        sa.Column("priority", sa.String(16), nullable=False),
        sa.Column("data_level", sa.String(16), nullable=False),
        sa.Column("provider", sa.String(16)),
        sa.Column("model", sa.String(100)),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("error_kind", sa.String(32)),
        sa.Column("attempt", sa.Integer, nullable=False),
        sa.Column("input_tokens", sa.Integer, nullable=False),
        sa.Column("output_tokens", sa.Integer, nullable=False),
        sa.Column("latency_ms", sa.Integer, nullable=False),
        sa.Column("cost_usd", sa.Numeric(14, 6), nullable=False),
        sa.Column("fallback_used", sa.Boolean, nullable=False),
        schema=SCHEMA,
    )
    op.create_index("ix_inference_calls_task_model_recorded_at", "calls", ["task", "model", "recorded_at"],
                    schema=SCHEMA)


def downgrade() -> None:
    op.drop_index("ix_inference_calls_task_model_recorded_at", table_name="calls", schema=SCHEMA)
    op.drop_table("calls", schema=SCHEMA)
