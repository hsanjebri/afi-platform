"""Typed tables of the AFI dump import: zones, lots, outlines, services, amenities, documents, indicators, chatbot
tables and the import bookkeeping. Geometry is PostGIS in SRID 4326; no foreign keys (references are kept as the source
states them and counted by the import).
"""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from alembic import op

revision = "dalila_data_0002"
down_revision = "dalila_data_0001"
branch_labels = None
depends_on = None

SCHEMA = "dalila_data"
STATUSES = "('ok', 'invalid', 'missing', 'unparsable')"
# (table, column, geometry type), in creation order
GEOMETRY_COLUMNS = (
    ("zones", "location", "Point"),
    ("zone_outlines", "outline", "MultiPolygon"),
    ("lot_footprints", "footprint", "Polygon"),
    ("lot_footprints", "centroid", "Point"),
    ("zone_services", "location", "Point"),
)
TABLES = (
    "zones", "zone_outlines", "lots", "lot_holders", "lot_footprints", "zone_services", "zone_amenities",
    "zone_documents", "zone_indicators", "chatbot_logs", "chatbot_needs", "chatbot_reports", "chatbot_knowledge",
    "chatbot_sources", "import_runs", "import_issues",
)

_TS = sa.DateTime(timezone=True)


def _status(table: str, name: str) -> sa.Column:
    return sa.Column(name, sa.Text, nullable=False)


def _check(table: str, column: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(f"{column} IN {STATUSES}", name=f"ck_{table}_{column}")


def _created_updated() -> list[sa.Column]:
    return [sa.Column("created_at", _TS), sa.Column("updated_at", _TS)]


def _id(type_=sa.BigInteger) -> sa.Column:
    return sa.Column("id", type_, primary_key=True, autoincrement=False)


def upgrade() -> None:
    op.create_table(
        "zones",
        sa.Column("code", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column("name_ar", sa.Text), sa.Column("name_fr", sa.Text),
        sa.Column("governorate_id", sa.Integer),
        sa.Column("area_total", sa.Integer), sa.Column("area_to_develop", sa.Integer),
        sa.Column("regional_development", sa.Integer),
        sa.Column("zone_type", sa.SmallInteger),
        sa.Column("level_id", sa.Integer), sa.Column("regional_directorate_id", sa.Integer),
        sa.Column("unit_price", sa.Integer),
        sa.Column("private_price", sa.Numeric(10, 3)), sa.Column("price_rate", sa.Numeric(5, 2)),
        sa.Column("created_year", sa.SmallInteger),
        sa.Column("visible", sa.Boolean, nullable=False), sa.Column("sanitized", sa.Boolean, nullable=False),
        sa.Column("sanitation_year", sa.SmallInteger),
        _status("zones", "location_status"), sa.Column("location_issue", sa.Text),
        _check("zones", "location_status"),
        schema=SCHEMA,
    )
    op.create_table(
        "zone_outlines",
        sa.Column("zone_code", sa.BigInteger, primary_key=True, autoincrement=False),
        _status("zone_outlines", "outline_status"), sa.Column("outline_issue", sa.Text),
        _check("zone_outlines", "outline_status"),
        schema=SCHEMA,
    )
    op.create_table(
        "lots",
        sa.Column("lot_id", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("zone_code_raw", sa.Text, nullable=False), sa.Column("zone_code", sa.BigInteger),
        sa.Column("lot_number", sa.Text),
        sa.Column("lot_count", sa.Integer),
        sa.Column("area_subdivided", sa.Integer), sa.Column("area_staked", sa.Integer),
        sa.Column("area_sold", sa.Integer),
        sa.Column("nature_code", sa.Integer), sa.Column("initial_state_code", sa.Integer),
        sa.Column("state_code", sa.Integer), sa.Column("valid_code", sa.Integer), sa.Column("step_code", sa.Integer),
        sa.Column("contract_date", sa.Date),
        sa.Column("release_granted", sa.Boolean), sa.Column("release_date", sa.Date),
        sa.Column("investment_id", sa.Integer),
        sa.Column("otc_number", sa.Text), sa.Column("otc_area", sa.Integer),
        sa.UniqueConstraint("zone_code_raw", "lot_number", name="uq_lots_zone_code_raw_lot_number"),
        schema=SCHEMA,
    )
    op.create_table(
        "lot_holders",
        sa.Column("lot_id", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("file_ref", sa.Text), sa.Column("contract_ref", sa.Text),
        sa.Column("promoter", sa.Text), sa.Column("project", sa.Text),
        schema=SCHEMA,
    )
    op.create_table(
        "lot_footprints",
        sa.Column("zone_code_raw", sa.Text, nullable=False), sa.Column("lot_number", sa.Text, nullable=False),
        sa.Column("zone_code", sa.BigInteger), sa.Column("lot_id", sa.Integer),
        _status("lot_footprints", "footprint_status"), sa.Column("footprint_issue", sa.Text),
        sa.PrimaryKeyConstraint("zone_code_raw", "lot_number", name="pk_lot_footprints"),
        _check("lot_footprints", "footprint_status"),
        schema=SCHEMA,
    )
    op.create_table(
        "zone_services",
        _id(),
        sa.Column("zone_code", sa.BigInteger, nullable=False), sa.Column("category", sa.Text, nullable=False),
        sa.Column("name", sa.Text),
        _status("zone_services", "location_status"), sa.Column("location_issue", sa.Text),
        sa.Column("distance_km", sa.Numeric(7, 2)),
        sa.Column("source", sa.Text, nullable=False), sa.Column("manual", sa.Boolean, nullable=False),
        *_created_updated(),
        sa.UniqueConstraint("zone_code", "category", name="uq_zone_services_zone_code_category"),
        _check("zone_services", "location_status"),
        schema=SCHEMA,
    )
    op.create_table(
        "zone_amenities",
        _id(sa.Integer),
        sa.Column("zone_code", sa.BigInteger, nullable=False), sa.Column("amenity_id", sa.Integer, nullable=False),
        sa.Column("label_ar", sa.Text), sa.Column("label_fr", sa.Text),
        sa.Column("distance", sa.Numeric(10, 2)), sa.Column("unit", sa.Text), sa.Column("value", sa.Text),
        *_created_updated(),
        schema=SCHEMA,
    )
    op.create_table(
        "zone_documents",
        _id(),
        sa.Column("zone_code", sa.BigInteger, nullable=False),
        sa.Column("doc_type", sa.Text, nullable=False), sa.Column("file_name", sa.Text, nullable=False),
        sa.Column("original_name", sa.Text),
        *_created_updated(),
        schema=SCHEMA,
    )
    op.create_table(
        "zone_indicators",
        _id(),
        sa.Column("zone_code_raw", sa.Text, nullable=False), sa.Column("zone_code", sa.BigInteger),
        sa.Column("direct_jobs", sa.BigInteger),
        *_created_updated(),
        sa.UniqueConstraint("zone_code_raw", name="uq_zone_indicators_zone_code_raw"),
        schema=SCHEMA,
    )
    op.create_table(
        "chatbot_logs",
        _id(),
        sa.Column("session_id", sa.Text), sa.Column("promoteur_id", sa.BigInteger),
        sa.Column("question", sa.Text, nullable=False), sa.Column("answer", sa.Text),
        sa.Column("lang", sa.Text, nullable=False), sa.Column("provider", sa.Text, nullable=False),
        sa.Column("success", sa.Boolean, nullable=False), sa.Column("flagged_as_incomplete", sa.Boolean, nullable=False),
        sa.Column("traite", sa.Boolean, nullable=False),
        sa.Column("avis", sa.SmallInteger), sa.Column("avis_commentaire", sa.Text), sa.Column("avis_le", _TS),
        *_created_updated(),
        schema=SCHEMA,
    )
    op.create_table(
        "chatbot_needs",
        _id(),
        sa.Column("session_id", sa.Text, nullable=False), sa.Column("promoteur_id", sa.BigInteger),
        sa.Column("nb_questions", sa.BigInteger, nullable=False),
        sa.Column("lieux", sa.Text), sa.Column("superficie", sa.BigInteger), sa.Column("secteurs", sa.Text),
        sa.Column("budget", sa.Numeric(16, 3)),
        sa.Column("questions", sa.Text), sa.Column("analyse", sa.Text),
        sa.Column("analyse_le", _TS), sa.Column("analyse_nb", sa.BigInteger),
        sa.Column("langue", sa.Text, nullable=False), sa.Column("derniere_activite", _TS),
        *_created_updated(),
        schema=SCHEMA,
    )
    op.create_table(
        "chatbot_reports",
        _id(),
        sa.Column("session_id", sa.Text, nullable=False), sa.Column("promoteur_id", sa.BigInteger),
        sa.Column("besoin", sa.Text), sa.Column("donnees", sa.Text), sa.Column("analyse", sa.Text),
        sa.Column("langue", sa.Text, nullable=False),
        *_created_updated(),
        schema=SCHEMA,
    )
    op.create_table(
        "chatbot_knowledge",
        _id(),
        sa.Column("question", sa.Text, nullable=False), sa.Column("reponse", sa.Text, nullable=False),
        sa.Column("mots_cles", sa.Text), sa.Column("lang", sa.Text, nullable=False),
        sa.Column("reponse_directe", sa.Boolean, nullable=False), sa.Column("actif", sa.Boolean, nullable=False),
        sa.Column("nb_utilisations", sa.BigInteger, nullable=False),
        sa.Column("source_log_id", sa.BigInteger), sa.Column("created_by", sa.BigInteger),
        *_created_updated(),
        schema=SCHEMA,
    )
    op.create_table(
        "chatbot_sources",
        _id(),
        sa.Column("source", sa.Text, nullable=False), sa.Column("url", sa.Text, nullable=False),
        sa.Column("titre", sa.Text), sa.Column("contenu", sa.Text),
        *_created_updated(),
        schema=SCHEMA,
    )
    op.create_table(
        "import_runs",
        sa.Column("run_id", sa.Text, primary_key=True),
        sa.Column("started_at", _TS, nullable=False), sa.Column("finished_at", _TS, nullable=False),
        sa.Column("source_sha256", sa.Text), sa.Column("content_sha256", sa.Text, nullable=False),
        sa.Column("rows", JSONB, nullable=False),
        sa.Column("issues", JSONB, nullable=False),
        schema=SCHEMA,
    )
    op.create_table(
        "import_issues",
        sa.Column("run_id", sa.Text, nullable=False), sa.Column("seq", sa.Integer, nullable=False),
        sa.Column("table_name", sa.Text, nullable=False), sa.Column("source_key", sa.Text),
        sa.Column("kind", sa.Text, nullable=False),
        sa.PrimaryKeyConstraint("run_id", "seq", name="pk_import_issues"),
        schema=SCHEMA,
    )

    for table, column, geometry_type in GEOMETRY_COLUMNS:
        op.execute(f"ALTER TABLE {SCHEMA}.{table} ADD COLUMN {column} public.geometry({geometry_type}, 4326)")

    for table, column in (("lot_footprints", "footprint"), ("lot_footprints", "centroid"), ("zones", "location"),
                          ("zone_services", "location")):
        op.create_index(f"ix_{table}_{column}", table, [column], schema=SCHEMA, postgresql_using="gist")
    for table, column in (("lots", "zone_code"), ("lot_footprints", "lot_id"), ("lot_footprints", "zone_code"),
                          ("zone_services", "zone_code"), ("zone_amenities", "zone_code"),
                          ("zone_documents", "zone_code")):
        op.create_index(f"ix_{table}_{column}", table, [column], schema=SCHEMA)


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table, schema=SCHEMA)
