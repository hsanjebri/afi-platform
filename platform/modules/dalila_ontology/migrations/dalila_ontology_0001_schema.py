"""Root revision of the `dalila_ontology` schema; the module keeps its graph in Fuseki and has no table."""

from alembic import op

revision = "dalila_ontology_0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "dalila_ontology"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')


def downgrade() -> None:
    """Nothing to drop: the schema holds the version table."""
