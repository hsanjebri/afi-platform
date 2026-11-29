"""The typed tables of schema `dalila_data` after migration: inventory, geometry columns, status checks, downgrade."""
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.dalila_data.contract import OVERLAY_TABLE_LEVELS, SCHEMA, TABLE_LEVELS

needs_db = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]
pytestmark = needs_db

EXPECTED_GEOMETRY = {
    ("zones", "location"): "POINT",
    ("zone_outlines", "outline"): "MULTIPOLYGON",
    ("lot_footprints", "footprint"): "POLYGON",
    ("lot_footprints", "centroid"): "POINT",
    ("zone_services", "location"): "POINT",
}


def _owner():
    return [o for o in migrations.owners() if o.name == SCHEMA]


@pytest.fixture
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


def _tables(engine) -> set[str]:
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT table_name FROM information_schema.tables WHERE table_schema = :s"),
                            {"s": SCHEMA})
        return {r[0] for r in rows}


def test_tables_match_levels(engine):
    assert _tables(engine) - {"alembic_version"} == set(TABLE_LEVELS) | set(OVERLAY_TABLE_LEVELS)


def test_geometry_columns(engine):
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT f_table_name, f_geometry_column, type, srid FROM public.geometry_columns "
            "WHERE f_table_schema = :s"), {"s": SCHEMA}).all()
    assert {(t, c): (ty, srid) for t, c, ty, srid in rows} == {k: (v, 4326) for k, v in EXPECTED_GEOMETRY.items()}


def test_status_check_rejects_unknown_value(engine):
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO dalila_data.lot_footprints (zone_code_raw, lot_number, footprint_status) "
                          "VALUES ('1', '1', 'ok')"))
    for table, column, extra in (("lot_footprints", "footprint_status", "zone_code_raw, lot_number"),
                                 ("zone_outlines", "outline_status", "zone_code"),
                                 ("zones", "location_status", "code, visible, sanitized")):
        values = {"zone_code_raw, lot_number": "'2', '2'", "zone_code": "2",
                  "code, visible, sanitized": "2, true, true"}[extra]
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.execute(text(f"INSERT INTO dalila_data.{table} ({extra}, {column}) VALUES ({values}, 'guessed')"))
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO dalila_data.zone_services (id, zone_code, category, location_status, source, "
                          "manual) VALUES (1, 1, 'a', 'missing', 'osm', false)"))
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO dalila_data.zone_services (id, zone_code, category, location_status, "
                              "source, manual) VALUES (2, 1, 'b', 'guessed', 'osm', false)"))


def test_unique_keys_hold(engine):
    insert = ("INSERT INTO dalila_data.lots (lot_id, zone_code_raw, lot_number) VALUES (:i, '7', 'A')")
    with engine.begin() as conn:
        conn.execute(text(insert), {"i": 1})
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(text(insert), {"i": 2})


def test_downgrade_then_upgrade(engine):
    migrations.downgrade(owners_=_owner(), engine=engine)
    assert _tables(engine) <= {"alembic_version"}
    migrations.upgrade(owners_=_owner(), engine=engine)
    assert _tables(engine) - {"alembic_version"} == set(TABLE_LEVELS) | set(OVERLAY_TABLE_LEVELS)
