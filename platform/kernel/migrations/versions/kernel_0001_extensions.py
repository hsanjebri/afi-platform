"""PostgreSQL extensions shared by every module (in public, not in the kernel schema)."""
from alembic import op

revision = "kernel_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis WITH SCHEMA public")


def downgrade() -> None:
    # no CASCADE: a downgrade must not silently drop module columns that use these types
    op.execute("DROP EXTENSION IF EXISTS postgis")
    op.execute("DROP EXTENSION IF EXISTS vector")
