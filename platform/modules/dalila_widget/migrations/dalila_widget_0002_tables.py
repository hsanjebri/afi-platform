"""Site keys (hash only) and their allowed origins; one active key per origin.

The definitions are a frozen copy of `adapters/sql.py`: a later change to that file adds a new revision.
"""
import sqlalchemy as sa
from alembic import op

revision = "dalila_widget_0002"
down_revision = "dalila_widget_0001"
branch_labels = None
depends_on = None

SCHEMA = "dalila_widget"
_TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "site_keys",
        sa.Column("key_id", sa.Text, primary_key=True),
        sa.Column("site", sa.Text, nullable=False),
        sa.Column("secret_sha256", sa.Text, nullable=False),
        sa.Column("rate_limit_per_minute", sa.Integer, nullable=False),
        sa.Column("legacy_origin_only", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("legacy_origin_rate_limit_per_minute", sa.Integer),
        sa.Column("issued_at", _TS, nullable=False),
        sa.Column("issued_by", sa.Text, nullable=False),
        sa.Column("revoked_at", _TS),
        sa.Column("revoked_by", sa.Text),
        schema=SCHEMA,
    )
    op.create_table(
        "site_key_origins",
        sa.Column("key_id", sa.Text, sa.ForeignKey(f"{SCHEMA}.site_keys.key_id"), nullable=False),
        sa.Column("origin", sa.Text, nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("active", sa.Boolean, nullable=False),
        sa.PrimaryKeyConstraint("key_id", "origin", name="pk_site_key_origins"),
        schema=SCHEMA,
    )
    op.create_index("uq_site_key_origins_one_active", "site_key_origins", ["origin"], unique=True, schema=SCHEMA,
                    postgresql_where=sa.text("active"))


def downgrade() -> None:
    op.drop_table("site_key_origins", schema=SCHEMA)
    op.drop_table("site_keys", schema=SCHEMA)
