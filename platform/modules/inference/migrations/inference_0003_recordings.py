"""The recordings table: one row per successful, non-cached model call, holding redacted text only.

Frozen copy of the definition in recording_store.py at the time of this revision; later changes need a
new inference_000N. `inference.calls` (inference_0002) is untouched.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "inference_0003"
down_revision = "inference_0002"
branch_labels = None
depends_on = None

SCHEMA = "inference"


def upgrade() -> None:
    op.create_table(
        "recordings",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("trace_id", sa.String(32), nullable=False, unique=True),
        sa.Column("task", sa.String(100), nullable=False),
        sa.Column("operation", sa.String(16), nullable=False),
        sa.Column("level", sa.String(16), nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("request", JSONB, nullable=False),
        sa.Column("options", JSONB, nullable=False),
        sa.Column("max_tokens", sa.Integer, nullable=False),
        sa.Column("temperature", sa.Float, nullable=False),
        sa.Column("reply", sa.Text, nullable=False),
        sa.Column("provider", sa.String(16), nullable=False),
        sa.Column("input_tokens", sa.Integer, nullable=False),
        sa.Column("output_tokens", sa.Integer, nullable=False),
        sa.Column("cost_usd", sa.Numeric(14, 6), nullable=False),
        sa.Column("latency_ms", sa.Integer, nullable=False),
        sa.Column("fallback_used", sa.Boolean, nullable=False),
        sa.UniqueConstraint("trace_id", name="uq_inference_recordings_trace_id"),
        schema=SCHEMA,
    )
    op.create_index("ix_inference_recordings_task_model_recorded_at", "recordings",
                    ["task", "model", "recorded_at"], schema=SCHEMA)


def downgrade() -> None:
    op.drop_index("ix_inference_recordings_task_model_recorded_at", table_name="recordings", schema=SCHEMA)
    op.drop_table("recordings", schema=SCHEMA)
