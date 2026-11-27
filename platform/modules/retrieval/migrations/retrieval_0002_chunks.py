"""Chunk table of the retrieval module: one row per passage, with its embedding and model reference.

The vector column has no fixed dimension, so models of different sizes share the table; the `dimensions`
column must equal the stored vector's length. Frozen copy of the definitions in adapters/sql.py at the
time of this revision; later changes need a new retrieval_000N.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.types import UserDefinedType

revision = "retrieval_0002"
down_revision = "retrieval_0001"
branch_labels = None
depends_on = None

SCHEMA = "retrieval"


class Vector(UserDefinedType):
    """pgvector `vector` without a fixed dimension (the extension lives in `public`, see kernel_0001)."""

    cache_ok = True

    def get_col_spec(self, **kw) -> str:
        return "public.vector"


def upgrade() -> None:
    op.create_table(
        "chunks",
        sa.Column("collection", sa.Text, nullable=False),
        sa.Column("document_id", sa.Text, nullable=False),
        sa.Column("chunk_index", sa.Integer, nullable=False),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("level", sa.Text, nullable=False),
        sa.Column("citation", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("metadata", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("excerpt", sa.Text, nullable=False),
        sa.Column("embedding", Vector(), nullable=False),
        sa.Column("model_id", sa.Text, nullable=False),
        sa.Column("model_name", sa.Text, nullable=False),
        sa.Column("dimensions", sa.Integer, nullable=False),
        sa.Column(
            "tsv", TSVECTOR,
            sa.Computed("to_tsvector('simple'::regconfig, title || ' ' || excerpt)", persisted=True),
        ),
        sa.PrimaryKeyConstraint("collection", "document_id", "chunk_index", name="pk_chunks"),
        sa.CheckConstraint("chunk_index >= 0", name="ck_chunks_chunk_index"),
        sa.CheckConstraint("btrim(source) <> ''", name="ck_chunks_source"),
        sa.CheckConstraint("level IN ('public', 'internal', 'confidential')", name="ck_chunks_level"),
        sa.CheckConstraint("dimensions > 0", name="ck_chunks_dimensions_positive"),
        sa.CheckConstraint("dimensions = vector_dims(embedding)", name="ck_chunks_dimensions_match"),
        schema=SCHEMA,
    )
    op.create_index("ix_retrieval_chunks_tsv", "chunks", ["tsv"], postgresql_using="gin", schema=SCHEMA)
    op.create_index(
        "ix_retrieval_chunks_model", "chunks", ["collection", "model_id", "model_name", "dimensions"],
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table("chunks", schema=SCHEMA)
