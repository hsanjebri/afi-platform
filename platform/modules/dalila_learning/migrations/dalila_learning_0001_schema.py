"""Root revision of the `dalila_learning` schema: evidence, overlay synonyms, blocked terms, runs, claim, decisions."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "dalila_learning_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "dalila_learning"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')
    op.create_table(
        "evidence",
        sa.Column("term_normalized", sa.Text, nullable=False),
        sa.Column("concept_iri", sa.Text, nullable=False),
        sa.Column("conversation_id", sa.Text, nullable=False),
        sa.Column("typed_date", sa.Date, nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("term_normalized", "conversation_id", name="pk_evidence"),
        schema=SCHEMA,
    )
    op.create_index("ix_evidence_typed_date", "evidence", ["typed_date"], schema=SCHEMA)
    op.create_table(
        "synonyms",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("term_normalized", sa.Text, nullable=False),
        sa.Column("concept_iri", sa.Text, nullable=False),
        sa.Column("state", sa.Text, nullable=False),
        sa.Column("run_id", sa.Text, nullable=True),
        sa.Column("token", sa.BigInteger, nullable=True),
        sa.Column("conversations", sa.Integer, nullable=False),
        sa.Column("dates", sa.Integer, nullable=False),
        sa.Column("staged_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", sa.Text, nullable=True),
        sa.Column("reason", sa.Text, nullable=True),
        sa.Column("run_date", sa.Date, nullable=True),
        sa.UniqueConstraint("term_normalized", name="uq_synonyms_term"),
        sa.CheckConstraint("state IN ('staged', 'published', 'rejected', 'withdrawn')", name="ck_synonyms_state"),
        schema=SCHEMA,
    )
    op.create_index("ix_synonyms_state", "synonyms", ["state"], schema=SCHEMA)
    op.create_table(
        "blocked_terms",
        sa.Column("term_normalized", sa.Text, primary_key=True),
        sa.Column("blocked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("by", sa.Text, nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        schema=SCHEMA,
    )
    op.create_table(
        "runs",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("run_date", sa.Date, nullable=False),
        sa.Column("token", sa.BigInteger, nullable=False),
        sa.Column("state", sa.Text, nullable=False),
        sa.Column("baseline_score", sa.Integer, nullable=False),
        sa.Column("baseline_total", sa.Integer, nullable=False),
        sa.Column("baseline_snapshot", JSONB, nullable=False),
        sa.Column("staged", sa.Integer, nullable=False, server_default="0"),
        sa.Column("published", sa.Integer, nullable=False, server_default="0"),
        sa.Column("rejected", sa.Integer, nullable=False, server_default="0"),
        sa.Column("deferred_reason", sa.Text, nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("run_date", name="uq_runs_run_date"),
        sa.CheckConstraint("state IN ('staged', 'completed', 'deferred')", name="ck_runs_state"),
        schema=SCHEMA,
    )
    op.create_table(
        "claim",
        sa.Column("id", sa.SmallInteger, primary_key=True),
        sa.Column("token", sa.BigInteger, nullable=False),
        sa.Column("run_date", sa.Date, nullable=False),
        sa.CheckConstraint("id = 1", name="ck_claim_single_row"),
        schema=SCHEMA,
    )
    op.create_table(
        "decisions",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("term_normalized", sa.Text, nullable=False),
        sa.Column("concept_iri", sa.Text, nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("by", sa.Text, nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("conversations", sa.Integer, nullable=False),
        sa.Column("dates", sa.Integer, nullable=False),
        sa.Column("audited", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.CheckConstraint("kind IN ('published', 'rejected', 'withdrawn')", name="ck_decisions_kind"),
        schema=SCHEMA,
    )
    op.create_index("ix_decisions_unaudited", "decisions", ["id"], schema=SCHEMA, postgresql_where=sa.text("NOT audited"))


def downgrade() -> None:
    for table in ("decisions", "claim", "runs", "blocked_terms", "synonyms", "evidence"):
        op.drop_table(table, schema=SCHEMA)
