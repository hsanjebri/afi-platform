"""Sign-in security: authenticator, lockout, sign-in challenges and the sign-in log.

Frozen copy of the definitions in adapters/sql.py at the time of this revision; later changes need a new
identity_000N. Sessions opened by a super administrator before this revision were opened without a code,
so they are deleted.
"""
import sqlalchemy as sa
from alembic import op

revision = "identity_0003"
down_revision = "identity_0002"
branch_labels = None
depends_on = None

SCHEMA = "identity"


def upgrade() -> None:
    op.add_column("users", sa.Column("totp_secret", sa.Text), schema=SCHEMA)
    op.add_column("users", sa.Column("totp_enrolled_at", sa.DateTime(timezone=True)), schema=SCHEMA)
    op.add_column("users", sa.Column("totp_last_step", sa.BigInteger), schema=SCHEMA)
    op.add_column("users", sa.Column("failed_sign_ins", sa.Integer, nullable=False, server_default="0"),
                  schema=SCHEMA)
    op.add_column("users", sa.Column("locked_until", sa.DateTime(timezone=True)), schema=SCHEMA)
    op.create_table(
        "sign_in_challenges",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(32), sa.ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("step", sa.String(8), nullable=False),
        sa.Column("totp_secret", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        schema=SCHEMA,
    )
    op.create_index("ix_identity_sign_in_challenges_user_id", "sign_in_challenges", ["user_id"], schema=SCHEMA)
    op.create_table(
        "sign_in_events",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_id", sa.String(32), sa.ForeignKey(f"{SCHEMA}.users.id")),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("account_locked", sa.Boolean, nullable=False, server_default=sa.false()),
        schema=SCHEMA,
    )
    op.create_index("ix_identity_sign_in_events_at", "sign_in_events", ["at"], schema=SCHEMA)
    op.create_index("ix_identity_sign_in_events_user_id", "sign_in_events", ["user_id"], schema=SCHEMA)
    op.execute(
        "DELETE FROM identity.sessions s USING identity.users u "
        "WHERE s.user_id = u.id AND u.roles @> '[\"super_admin\"]'::jsonb"
    )


def downgrade() -> None:
    op.drop_table("sign_in_events", schema=SCHEMA)
    op.drop_table("sign_in_challenges", schema=SCHEMA)
    for column in ("locked_until", "failed_sign_ins", "totp_last_step", "totp_enrolled_at", "totp_secret"):
        op.drop_column("users", column, schema=SCHEMA)
