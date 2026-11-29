"""State of the dump-knowledge index (#177): one row, the same shape as `concept_index`.

`concepts` holds the number of knowledge entries indexed; `document_ids` lets the next sync withdraw the rows that left.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "dalila_semantic_0002"
down_revision = "dalila_semantic_0001"
branch_labels = None
depends_on = None

SCHEMA = "dalila_semantic"


def upgrade() -> None:
    op.create_table(
        "knowledge_index",
        sa.Column("id", sa.SmallInteger, primary_key=True),
        sa.Column("version", sa.Text, nullable=False),
        sa.Column("document_ids", JSONB, nullable=False),
        sa.Column("concepts", sa.Integer, nullable=False),
        sa.Column("documents", sa.Integer, nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_knowledge_index_single_row"),
        sa.CheckConstraint("concepts >= 0", name="ck_knowledge_index_concepts"),
        sa.CheckConstraint("documents >= 0", name="ck_knowledge_index_documents"),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table("knowledge_index", schema=SCHEMA)
