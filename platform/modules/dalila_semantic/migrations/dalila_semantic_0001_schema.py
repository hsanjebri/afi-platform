"""Root revision of the `dalila_semantic` schema: the single-row state of the concept index."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "dalila_semantic_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "dalila_semantic"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')
    op.create_table(
        "concept_index",
        sa.Column("id", sa.SmallInteger, primary_key=True),
        sa.Column("version", sa.Text, nullable=False),
        sa.Column("document_ids", JSONB, nullable=False),
        sa.Column("concepts", sa.Integer, nullable=False),
        sa.Column("documents", sa.Integer, nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_concept_index_single_row"),
        sa.CheckConstraint("concepts >= 0", name="ck_concept_index_concepts"),
        sa.CheckConstraint("documents >= 0", name="ck_concept_index_documents"),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table("concept_index", schema=SCHEMA)
