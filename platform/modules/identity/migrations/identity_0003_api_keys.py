"""Integrator API keys: `identity.api_keys`.

Frozen copy of the definition in adapters/sql.py at the time of this revision; later changes need a new
identity_000N. Only the SHA-256 of the secret is stored; the secret is never in the table.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "identity_0003"
down_revision = "identity_0002"
branch_labels = None
depends_on = None

SCHEMA = "identity"

_JSON = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "api_keys",
        sa.Column("id", sa.String(12), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("scopes", _JSON, nullable=False),
        sa.Column("domains", _JSON, nullable=False),
        sa.Column("allow_no_origin", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("rate_per_minute", sa.Integer, nullable=False),
        sa.Column("secret_hash", sa.String(64), nullable=False),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("issued_by", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_by", sa.String(120)),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table("api_keys", schema=SCHEMA)
