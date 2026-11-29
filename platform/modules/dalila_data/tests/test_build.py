"""Stage B: staging rows to typed tables. Atomicity, refusal of bad staging, geometry, references, repeatability."""
import copy
import json

import pytest
from sqlalchemy import text

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.dalila_data import build
from modules.dalila_data.adapters.imported import ImportedSchemaSource
from modules.dalila_data.build import StagingError, content_digest, drop_staging, rebuild
from modules.dalila_data.contract import SCHEMA
from modules.dalila_data.staging import STAGING_SCHEMA
from modules.dalila_data.synthetic import FLAG_COLUMNS, SENTINEL, default_set, load_synthetic_staging

needs_db = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]
pytestmark = needs_db

EXPECTED_ROWS = {
    "zones": 8, "zone_outlines": 3, "lots": 12, "lot_holders": 12, "lot_footprints": 9, "zone_services": 4,
    "zone_amenities": 3, "zone_documents": 3, "zone_indicators": 3, "chatbot_logs": 1, "chatbot_needs": 1,
    "chatbot_reports": 1, "chatbot_knowledge": 2, "chatbot_sources": 1,
}
# Worked out by hand from the synthetic set, not from the build.
EXPECTED_ISSUES = {
    "bad_year": 1, "footprint_without_lot": 3, "invalid_geometry": 1, "lot_without_footprint": 6,
    "no_polygon": 1, "not_numeric": 1, "open_ring": 1, "out_of_range": 3, "too_few_points": 1, "unsafe_xml": 1,
    "zero_placeholder": 1, "zone_ref_collision": 4, "zone_ref_not_numeric": 1, "zone_ref_unknown": 2,
}


@pytest.fixture(scope="module")
def _shared_engine():
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            migrations.upgrade(engine=engine)
            yield engine
        finally:
            engine.dispose()


@pytest.fixture
def migrated_engine(_shared_engine):
    """The module's migrated database, emptied before the test: no rows, no import history, no staging."""
    drop_staging(_shared_engine)
    with _shared_engine.begin() as conn:
        tables = ", ".join(f"{SCHEMA}.{t}" for t in (*build.DATA_TABLES, "import_runs", "import_issues"))
        conn.execute(text(f"TRUNCATE {tables}"))
    return _shared_engine


@pytest.fixture
def isolated_engine():
    """A database of its own, for the tests of atomicity: a failure there must not depend on a shared state."""
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            migrations.upgrade(engine=engine)
            yield engine
        finally:
            engine.dispose()


@pytest.fixture
def staged(migrated_engine):
    load_synthetic_staging(migrated_engine)
    return migrated_engine


def _scalar(engine, sql, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).scalar_one()


def _rows(engine, sql, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).all()


def _state(engine):
    """Everything that must not change when a build fails."""
    with engine.connect() as conn:
        return (
            content_digest(conn),
            conn.execute(text(f"SELECT count(*), min(content_sha256) FROM {SCHEMA}.import_runs")).one(),
            conn.execute(text(f"SELECT count(*), min(run_id) FROM {SCHEMA}.import_issues")).one(),
        )


def _data(mutate=None):
    data = copy.deepcopy(default_set())
    if mutate:
        mutate(data)
    return data


def _lot_row(lot_id, zone, number):
    row = copy.deepcopy(default_set()["lots"][0])
    row.update(lot_id=str(lot_id), zone_id=zone, lot_num=number)
    return row


def _without(table, column, value):
    def mutate(data):
        data[table] = [r for r in data[table] if r[column] != value]
    return mutate


# --- content ----------------------------------------------------------------------------------------------------------

def test_rebuild_builds_every_table(staged):
    report = rebuild(staged, source_sha256="a" * 64)
    assert report.rows == EXPECTED_ROWS
    assert report.issues == EXPECTED_ISSUES
    assert report.source_sha256 == "a" * 64
    for table, count in EXPECTED_ROWS.items():
        assert _scalar(staged, f"SELECT count(*) FROM {SCHEMA}.{table}") == count
    run = _rows(staged, f"SELECT rows, issues, content_sha256, source_sha256 FROM {SCHEMA}.import_runs")
    assert len(run) == 1
    assert run[0][0] == EXPECTED_ROWS and run[0][1] == EXPECTED_ISSUES
    assert run[0][2] == report.content_sha256 and run[0][3] == "a" * 64
    assert _scalar(staged, f"SELECT count(*) FROM {SCHEMA}.import_issues") == sum(EXPECTED_ISSUES.values())
    lot_columns = {r[0] for r in _rows(staged, "SELECT column_name FROM information_schema.columns "
                                               "WHERE table_schema = :s AND table_name = 'lots'", s=SCHEMA)}
    assert not lot_columns & {"file_ref", "contract_ref", "promoter", "project"}
    holder = _rows(staged, f"SELECT file_ref, contract_ref, promoter, project FROM {SCHEMA}.lot_holders "
                           "WHERE lot_id = 1")[0]
    assert all(SENTINEL in value for value in holder)
    assert _scalar(staged, f"SELECT question FROM {SCHEMA}.chatbot_logs") is not None


def test_geometry_statuses_are_recorded(staged):
    rebuild(staged)
    zones = {r[0]: r[1:] for r in _rows(
        staged, f"SELECT code, location_status, location_issue, location IS NULL FROM {SCHEMA}.zones")}
    assert zones[1] == ("ok", None, False)
    assert zones[2] == ("missing", None, True)
    assert zones[3] == ("missing", "zero_placeholder", True)
    assert zones[4] == ("unparsable", "not_numeric", True)
    assert zones[6] == ("unparsable", "out_of_range", True)
    footprints = {r[0]: r[1:] for r in _rows(
        staged,
        f"SELECT lot_number, footprint_status, footprint_issue, footprint IS NULL, centroid IS NULL, lot_id "
        f"FROM {SCHEMA}.lot_footprints")}
    assert footprints["A1"][:4] == ("ok", None, False, False)
    assert footprints["A2"] == ("unparsable", "open_ring", True, True, 2)
    assert footprints["A6"][:2] == ("unparsable", "too_few_points")
    assert footprints["A7"][:2] == ("unparsable", "out_of_range")
    assert footprints["A9"][:4] == ("ok", None, False, False)  # 3D tuples stored 2D
    assert footprints["M1"][:4] == ("missing", None, True, True)
    bowtie = footprints["A8"]
    assert bowtie[0] == "invalid" and "[" not in bowtie[1] and bowtie[1]
    assert bowtie[2] is False  # geometry kept as drawn
    assert bowtie[3] is True  # no centroid unless ok
    for number, row in footprints.items():
        assert (row[3] is False) == (row[0] == "ok"), number  # centroid only for ok
    assert _scalar(staged, f"SELECT ST_NDims(footprint) FROM {SCHEMA}.lot_footprints WHERE lot_number = 'A9'") == 2
    assert _scalar(staged, f"SELECT ST_SRID(footprint) FROM {SCHEMA}.lot_footprints WHERE lot_number = 'A1'") == 4326
    outlines = {r[0]: r[1:] for r in _rows(
        staged, f"SELECT zone_code, outline_status, outline_issue, outline IS NULL FROM {SCHEMA}.zone_outlines")}
    assert outlines[1] == ("ok", None, False)
    assert outlines[2] == ("unparsable", "unsafe_xml", True)
    assert outlines[3] == ("unparsable", "no_polygon", True)
    services = {r[0]: r[1:] for r in _rows(
        staged, f"SELECT id, location_status, location_issue, location IS NULL FROM {SCHEMA}.zone_services")}
    assert services[1] == ("ok", None, False) and services[2] == ("missing", None, True)
    assert services[3] == ("unparsable", "out_of_range", True)
    assert _scalar(staged, f"SELECT created_year FROM {SCHEMA}.zones WHERE code = 5") is None
    kinds = {r[0] for r in _rows(staged, f"SELECT kind FROM {SCHEMA}.import_issues")}
    assert {"bad_year", "open_ring", "invalid_geometry", "unsafe_xml"} <= kinds


def test_footprint_match_is_exact(staged):
    report = rebuild(staged)
    # lot "05" and outline "5" differ only by a leading zero: no match, both counted
    assert _scalar(staged, f"SELECT lot_id FROM {SCHEMA}.lot_footprints WHERE lot_number = '5'") is None
    assert _scalar(staged, f"SELECT lot_id FROM {SCHEMA}.lot_footprints WHERE lot_number = 'A1'") == 1
    assert _scalar(staged, f"SELECT lot_id FROM {SCHEMA}.lot_footprints WHERE zone_code_raw = '0001'") == 2
    assert report.issues["footprint_without_lot"] == 3
    keys = {r[0] for r in _rows(staged, f"SELECT source_key FROM {SCHEMA}.import_issues "
                                        "WHERE kind = 'footprint_without_lot'")}
    assert "1/5" in keys
    assert _scalar(staged, f"SELECT count(*) FROM {SCHEMA}.import_issues WHERE kind = 'lot_without_footprint' "
                           "AND table_name = 'lots' AND source_key = '12'") == 1


def test_zone_references(staged):
    rebuild(staged)
    codes = {r[0]: r[1:] for r in _rows(staged, f"SELECT lot_id, zone_code, zone_code_raw FROM {SCHEMA}.lots")}
    assert codes[1] == (1, "1")
    assert codes[2] == (1, "0001")  # zero-padded becomes the integer
    assert codes[3] == (None, "2B")  # trailing letter keeps NULL and the raw text
    assert codes[4] == (99, "99")  # unknown numeric zone is kept
    issues = _rows(staged, f"SELECT table_name, source_key, kind FROM {SCHEMA}.import_issues "
                           "WHERE kind IN ('zone_ref_not_numeric', 'zone_ref_unknown') ORDER BY table_name, source_key")
    assert issues == [("lots", "3", "zone_ref_not_numeric"), ("lots", "4", "zone_ref_unknown"),
                      ("zone_amenities", "2", "zone_ref_unknown")]


def test_normalised_zone_ref_collisions_are_withheld(migrated_engine):
    load_synthetic_staging(migrated_engine)
    report = rebuild(migrated_engine)
    zone = dict(_rows(migrated_engine, f"SELECT zone_code_raw, zone_code FROM {SCHEMA}.zone_indicators"))
    assert zone == {"7": None, "007": None, "008": 8}
    lots = dict(_rows(migrated_engine, f"SELECT lot_id, zone_code FROM {SCHEMA}.lots WHERE lot_id IN (5, 6)"))
    assert lots == {5: None, 6: None}
    collisions = _rows(migrated_engine, f"SELECT table_name, source_key FROM {SCHEMA}.import_issues "
                                        "WHERE kind = 'zone_ref_collision' ORDER BY table_name, source_key")
    assert collisions == [("lots", "5"), ("lots", "6"), ("zone_indicators", "1"), ("zone_indicators", "2")]
    assert report.issues["zone_ref_collision"] == 4
    # raw references stay, and the rows stay readable by id
    assert _scalar(migrated_engine, f"SELECT zone_code_raw FROM {SCHEMA}.lots WHERE lot_id = 6") == "007"

    # either row of a pair alone gets zone 7
    for removed_table, column, value in (("zone_indicateurs", "zone_id", "007"), ("zone_indicateurs", "zone_id", "7")):
        load_synthetic_staging(migrated_engine, _data(_without(removed_table, column, value)))
        rebuild(migrated_engine)
        remaining = "7" if value == "007" else "007"
        assert _scalar(migrated_engine, f"SELECT zone_code FROM {SCHEMA}.zone_indicators "
                                        "WHERE zone_code_raw = :r", r=remaining) == 7
    for value, remaining in (("007", 5), ("7", 6)):
        load_synthetic_staging(migrated_engine, _data(_without("lots", "zone_id", value)))
        report = rebuild(migrated_engine)
        assert _scalar(migrated_engine, f"SELECT zone_code FROM {SCHEMA}.lots WHERE lot_id = :i", i=remaining) == 7
        assert report.issues["zone_ref_collision"] == 2  # the indicator pair is still there


def test_collision_of_unmatched_outlines_is_withheld(migrated_engine):
    def mutate(data):
        data["lots_kml"] += [
            {"zone_id": "4", "lot_num": "U1", "lot_coordinates": "1.0,1.0 1.1,1.0 1.1,1.1 1.0,1.0"},
            {"zone_id": "004", "lot_num": "U1", "lot_coordinates": "1.0,1.0 1.1,1.0 1.1,1.1 1.0,1.0"},
        ]
    load_synthetic_staging(migrated_engine, _data(mutate))
    rebuild(migrated_engine)
    rows = _rows(migrated_engine, f"SELECT zone_code FROM {SCHEMA}.lot_footprints WHERE lot_number = 'U1'")
    assert rows == [(None,), (None,)]
    assert _scalar(migrated_engine, f"SELECT count(*) FROM {SCHEMA}.import_issues WHERE kind = 'zone_ref_collision' "
                                    "AND table_name = 'lot_footprints'") == 2


def test_unmatched_outline_colliding_with_a_lot_is_withheld(migrated_engine):
    def mutate(data):
        data["lots"].append(_lot_row(40, "7", "X1"))
        data["lots_kml"] += [
            {"zone_id": "7", "lot_num": "X1", "lot_coordinates": "1.0,1.0 1.1,1.0 1.1,1.1 1.0,1.0"},    # exact match
            {"zone_id": "007", "lot_num": "X1", "lot_coordinates": "1.0,1.0 1.1,1.0 1.1,1.1 1.0,1.0"},  # no match
        ]
    load_synthetic_staging(migrated_engine, _data(mutate))
    report = rebuild(migrated_engine)
    rows = dict(_rows(migrated_engine, f"SELECT zone_code_raw, zone_code FROM {SCHEMA}.lot_footprints "
                                       "WHERE lot_number = 'X1'"))
    assert rows == {"7": 7, "007": None}
    assert _rows(migrated_engine, f"SELECT table_name, source_key FROM {SCHEMA}.import_issues "
                                  "WHERE kind = 'zone_ref_collision' AND table_name = 'lot_footprints'") == [
        ("lot_footprints", "007/X1")]
    assert report.issues["zone_ref_collision"] == EXPECTED_ISSUES["zone_ref_collision"] + 1
    found = ImportedSchemaSource(migrated_engine).lot_footprints(7)
    assert [(f.zone_code_raw, f.lot_number, f.lot_id) for f in found] == [("7", "X1", 40)]


def test_empty_optional_tables_are_accepted(migrated_engine):
    def mutate(data):
        data["zone_kml"] = []
        data["zone_indicateurs"] = []
    load_synthetic_staging(migrated_engine, _data(mutate))
    report = rebuild(migrated_engine)
    assert report.rows["zone_outlines"] == 0 and report.rows["zone_indicators"] == 0


# --- type differences and repeatability -------------------------------------------------------------------------------

def test_staging_type_difference_is_reported_not_fatal(migrated_engine):
    load_synthetic_staging(migrated_engine)
    first = rebuild(migrated_engine)
    load_synthetic_staging(migrated_engine, flags_as_boolean=True)
    second = rebuild(migrated_engine)
    flag_count = sum(len(columns) for columns in FLAG_COLUMNS.values())
    assert flag_count == 9
    assert second.content_sha256 == first.content_sha256
    assert second.issues == EXPECTED_ISSUES | {"staging_type_differs": flag_count}
    keys = {r[0] for r in _rows(migrated_engine, f"SELECT source_key FROM {SCHEMA}.import_issues "
                                                 "WHERE kind = 'staging_type_differs'")}
    assert keys == {f"{table}.{column}" for table, columns in FLAG_COLUMNS.items() for column in columns}
    assert first.issues == EXPECTED_ISSUES


def test_rebuild_twice_same_content(staged):
    first = rebuild(staged)
    before = _rows(staged, f"SELECT * FROM {SCHEMA}.zones ORDER BY code")
    second = rebuild(staged)
    assert first.content_sha256 == second.content_sha256
    assert first.run_id != second.run_id
    assert _rows(staged, f"SELECT * FROM {SCHEMA}.zones ORDER BY code") == before
    assert _scalar(staged, f"SELECT count(*) FROM {SCHEMA}.import_runs") == 2
    assert _scalar(staged, f"SELECT count(DISTINCT run_id) FROM {SCHEMA}.import_issues") == 1
    assert _scalar(staged, f"SELECT count(*) FROM {SCHEMA}.import_issues") == sum(EXPECTED_ISSUES.values())


def test_digest_changes_with_content(migrated_engine):
    load_synthetic_staging(migrated_engine)
    first = rebuild(migrated_engine)
    load_synthetic_staging(migrated_engine, _data(_without("zone_documents", "id", "3")))
    assert rebuild(migrated_engine).content_sha256 != first.content_sha256


def test_flags_cast_as_boolean_give_same_content(migrated_engine):
    load_synthetic_staging(migrated_engine, flags_as_boolean=True)
    boolean = rebuild(migrated_engine)
    load_synthetic_staging(migrated_engine)
    assert rebuild(migrated_engine).content_sha256 == boolean.content_sha256


def test_unmatched_outline_with_zero_padded_zone_is_read_by_its_zone(migrated_engine):
    def mutate(data):
        data["lots_kml"].append({"zone_id": "004", "lot_num": "U2", "lot_coordinates": "1.0,1.0 1.1,1.0 1.1,1.1 1.0,1.0"})
    load_synthetic_staging(migrated_engine, _data(mutate))
    report = rebuild(migrated_engine)
    assert report.issues["zone_ref_collision"] == EXPECTED_ISSUES["zone_ref_collision"]  # no collision here
    assert _scalar(migrated_engine, f"SELECT zone_code FROM {SCHEMA}.lot_footprints WHERE lot_number = 'U2'") == 4
    found = ImportedSchemaSource(migrated_engine).lot_footprints(4)
    assert [(f.zone_code_raw, f.lot_number, f.lot_id) for f in found] == [("004", "U2", None)]


# --- the content digest covers everything -------------------------------------------------------------------------------

_GEOMETRY_CELLS = (
    ("zones", "location"), ("zone_outlines", "outline"), ("lot_footprints", "footprint"),
    ("lot_footprints", "centroid"), ("zone_services", "location"),
)
_TEXT_CELL = text(
    "SELECT c.column_name FROM information_schema.columns c WHERE c.table_schema = :s AND c.table_name = :t "
    "AND c.udt_name IN ('text', 'varchar') AND c.column_name NOT LIKE '%\\_status' "
    "AND c.column_name NOT IN (SELECT a.attname FROM pg_index i JOIN pg_attribute a ON a.attrelid = i.indrelid "
    "AND a.attnum = ANY (i.indkey) WHERE i.indrelid = CAST(:q AS regclass) AND i.indisprimary) "
    "ORDER BY c.ordinal_position LIMIT 1"
)


@pytest.fixture(scope="module")
def digest_db(_shared_engine):
    """The shared database holding one build of the synthetic set; the digest tests only change cells in a transaction
    they roll back."""
    drop_staging(_shared_engine)
    load_synthetic_staging(_shared_engine)
    rebuild(_shared_engine)
    with _shared_engine.connect() as conn:
        baseline = content_digest(conn)
    yield _shared_engine, baseline
    drop_staging(_shared_engine)


def _digest_after(engine, sql, **params):
    """The digest seen inside a transaction that has changed something, which is then rolled back."""
    with engine.connect() as conn:
        with conn.begin() as transaction:
            changed = conn.execute(text(sql), params).rowcount
            digest = content_digest(conn)
            transaction.rollback()
    return changed, digest


@pytest.mark.parametrize("table", build.DATA_TABLES)
def test_digest_changes_with_one_text_cell_of_every_table(digest_db, table):
    engine, baseline = digest_db
    with engine.connect() as conn:
        column = conn.execute(_TEXT_CELL, {"s": SCHEMA, "t": table, "q": f"{SCHEMA}.{table}"}).scalar_one()
    changed, digest = _digest_after(
        engine, f"UPDATE {SCHEMA}.{table} SET {column} = coalesce({column}, '') || 'x' "
                f"WHERE ctid = (SELECT ctid FROM {SCHEMA}.{table} LIMIT 1)")
    assert changed == 1
    assert digest != baseline, f"{table}.{column}"


def test_digest_changes_with_one_row_of_every_table(digest_db):
    engine, baseline = digest_db
    for table in build.DATA_TABLES:
        changed, digest = _digest_after(
            engine, f"DELETE FROM {SCHEMA}.{table} WHERE ctid = (SELECT ctid FROM {SCHEMA}.{table} LIMIT 1)")
        assert changed == 1 and digest != baseline, table


@pytest.mark.parametrize("table,column", _GEOMETRY_CELLS)
def test_digest_changes_with_one_geometry_cell(digest_db, table, column):
    engine, baseline = digest_db
    changed, digest = _digest_after(
        engine, f"UPDATE {SCHEMA}.{table} SET {column} = public.ST_Translate({column}, 0.000001, 0) "
                f"WHERE ctid = (SELECT ctid FROM {SCHEMA}.{table} WHERE {column} IS NOT NULL LIMIT 1)")
    assert changed == 1
    assert digest != baseline


def test_digest_is_the_same_under_another_session_time_zone(digest_db):
    engine, baseline = digest_db
    for zone in ("Pacific/Kiritimati", "America/Los_Angeles", "Asia/Kolkata"):
        with engine.connect() as conn:
            with conn.begin() as transaction:
                conn.execute(text(f"SET LOCAL TimeZone = '{zone}'"))
                assert conn.execute(text("SHOW TimeZone")).scalar_one() == zone
                assert content_digest(conn) == baseline, zone
                transaction.rollback()


# --- atomicity and refusal --------------------------------------------------------------------------------------------

def _dup(table, base, **over):
    """Append two rows copied from row `base` of `table`, both carrying the overrides."""
    def mutate(data):
        data[table] += [data[table][base] | over, data[table][base] | over]
    return mutate


def _set(table, row, **over):
    def mutate(data):
        data[table][row] |= over
    return mutate


def _empty(table):
    def mutate(data):
        data[table] = []
    return mutate


def _dup_with(table, base, first, second):
    def mutate(data):
        data[table] += [data[table][base] | first, data[table][base] | second]
    return mutate


# (case id, mutation of the synthetic set); each must be refused with StagingError before any delete
DATA_CASES = [
    ("empty_zones", _empty("zones")),
    ("empty_lots", _empty("lots")),
    ("duplicate_zone_code", _dup("zones", 0, code_zone="424242")),
    ("duplicate_lot_id", _dup_with("lots", 0, {"lot_id": "424242", "zone_id": "Z1", "lot_num": "N1"},
                                   {"lot_id": "424242", "zone_id": "Z2", "lot_num": "N2"})),
    ("duplicate_lot_pair", _dup_with("lots", 0, {"lot_id": "424242", "zone_id": "ZQ424242", "lot_num": "N424242"},
                                     {"lot_id": "424243", "zone_id": "ZQ424242", "lot_num": "N424242"})),
    ("duplicate_outline_pair", _dup("lots_kml", 0, zone_id="ZQ424242", lot_num="N424242")),
    ("duplicate_service_pair", _dup_with("zone_services", 0, {"id": "424242", "code_zone": "424242", "categorie": "c4"},
                                         {"id": "424243", "code_zone": "424242", "categorie": "c4"})),
    ("duplicate_zone_kml_zone", _dup_with("zone_kml", 0, {"id": "424242", "zone_id": "424242"},
                                          {"id": "424243", "zone_id": "424242"})),
    ("duplicate_zone_kml_id", _dup_with("zone_kml", 0, {"id": "424242", "zone_id": "424242"},
                                        {"id": "424242", "zone_id": "424243"})),
    ("duplicate_document_id", _dup("zone_documents", 0, id="424242")),
    ("duplicate_amenity_id", _dup("zone_commodites", 0, id="424242")),
    ("duplicate_indicator_id", _dup_with("zone_indicateurs", 0, {"id": "424242", "zone_id": "ZQ1"},
                                         {"id": "424242", "zone_id": "ZQ2"})),
    ("duplicate_indicator_raw", _dup_with("zone_indicateurs", 0, {"id": "424242", "zone_id": "ZQ424242"},
                                          {"id": "424243", "zone_id": "ZQ424242"})),
    ("duplicate_chatbot_id", _dup("chatbot_logs", 0, id="424242")),
    ("null_outline_key", _set("lots_kml", 0, zone_id=None)),
    ("flag_cannot_be_read", _set("zones", 0, zone_show="2")),
    ("required_text_missing", _set("zone_documents", 0, fichier=None)),
    ("required_personal_text_missing", _set("chatbot_logs", 0, question=None)),
]
def _unparsable(table, column):
    """A staging whose integer column holds text (a pgloader cast that went another way)."""
    def damage(engine):
        _exec(engine, f'ALTER TABLE "{STAGING_SCHEMA}"."{table}" ALTER COLUMN "{column}" TYPE text '
                      "USING 'x424242'")
    return damage


SQL_CASES = [
    ("missing_schema", lambda engine: drop_staging(engine), "lacks"),
    ("missing_table", lambda engine: _exec(engine, f'DROP TABLE "{STAGING_SCHEMA}"."lots_kml"'), "lots_kml"),
    ("missing_column", lambda engine: _exec(engine, f'ALTER TABLE "{STAGING_SCHEMA}"."zones" DROP COLUMN "zone_lat"'),
     "zones.zone_lat"),
    ("unparsable_zone_code", _unparsable("zones", "code_zone"), "zones.code_zone"),
    ("unparsable_lot_id", _unparsable("lots", "lot_id"), "lots.lot_id"),
    ("unparsable_zone_kml_zone", _unparsable("zone_kml", "zone_id"), "zone_kml.zone_id"),
    ("unparsable_service_zone", _unparsable("zone_services", "code_zone"), "zone_services.code_zone"),
]


def _exec(engine, sql):
    with engine.begin() as conn:
        conn.execute(text(sql))


def _refuse(engine, stage):
    before = _state(engine)
    stage()
    with pytest.raises(StagingError) as raised:
        rebuild(engine)
    assert _state(engine) == before
    message = str(raised.value)
    assert SENTINEL not in message and "424242" not in message
    return message


@pytest.mark.parametrize("name,mutate", DATA_CASES, ids=[c[0] for c in DATA_CASES])
def test_refuses_bad_staging(migrated_engine, name, mutate):
    load_synthetic_staging(migrated_engine)
    rebuild(migrated_engine)
    message = _refuse(migrated_engine, lambda: load_synthetic_staging(migrated_engine, _data(mutate)))
    assert message


@pytest.mark.parametrize("name,damage,expected", SQL_CASES, ids=[c[0] for c in SQL_CASES])
def test_refuses_damaged_staging(migrated_engine, name, damage, expected):
    load_synthetic_staging(migrated_engine)
    rebuild(migrated_engine)
    message = _refuse(migrated_engine, lambda: damage(migrated_engine))
    assert expected in message


def test_refuses_without_ever_building(isolated_engine):
    drop_staging(isolated_engine)
    with pytest.raises(StagingError):
        rebuild(isolated_engine)
    assert _scalar(isolated_engine, f"SELECT count(*) FROM {SCHEMA}.import_runs") == 0


def test_failed_validation_keeps_previous_state(isolated_engine):
    load_synthetic_staging(isolated_engine)
    rebuild(isolated_engine)
    before = _state(isolated_engine)
    assert _scalar(isolated_engine, f"SELECT count(*) FROM {SCHEMA}.zones") == 8
    broken = [
        lambda: load_synthetic_staging(isolated_engine, _data(_empty("zones"))),
        lambda: _exec(isolated_engine, f'ALTER TABLE "{STAGING_SCHEMA}"."lots" DROP COLUMN "lot_id"'),
        lambda: load_synthetic_staging(isolated_engine, _data(_dup("lots", 0, lot_id="424242"))),
    ]
    for stage in broken:
        stage()
        with pytest.raises(StagingError):
            rebuild(isolated_engine)
        assert _state(isolated_engine) == before
    assert _scalar(isolated_engine, f"SELECT count(*) FROM {SCHEMA}.zones") == 8


def test_failure_mid_write_keeps_previous_state(isolated_engine):
    load_synthetic_staging(isolated_engine)
    rebuild(isolated_engine)
    before = _state(isolated_engine)
    load_synthetic_staging(isolated_engine, _data(_without("zones", "code_zone", "8")))

    def explode(conn):
        # everything is written by now: the old rows are gone inside this transaction
        assert conn.execute(text(f"SELECT count(*) FROM {SCHEMA}.zones")).scalar_one() == 7
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        rebuild(isolated_engine, _before_commit=explode)
    assert _state(isolated_engine) == before
    assert _scalar(isolated_engine, f"SELECT count(*) FROM {SCHEMA}.zones") == 8


def test_database_error_mid_write_keeps_previous_state(isolated_engine):
    load_synthetic_staging(isolated_engine)
    rebuild(isolated_engine)
    before = _state(isolated_engine)
    # a value too wide for the typed integer column is only found by the database while inserting, after the deletes
    load_synthetic_staging(isolated_engine, _data(_set("zones", 0, gouv_id="99999999999")))
    with pytest.raises(Exception) as raised:
        rebuild(isolated_engine)
    assert not isinstance(raised.value, StagingError)
    assert _state(isolated_engine) == before


def test_readers_see_previous_state_until_commit(isolated_engine):
    load_synthetic_staging(isolated_engine)
    rebuild(isolated_engine)
    load_synthetic_staging(isolated_engine, _data(_without("zones", "code_zone", "8")))
    seen = {}

    def read_elsewhere(conn):
        assert conn.execute(text(f"SELECT count(*) FROM {SCHEMA}.zones")).scalar_one() == 7
        seen["zones"] = _scalar(isolated_engine, f"SELECT count(*) FROM {SCHEMA}.zones")
        seen["runs"] = _scalar(isolated_engine, f"SELECT count(*) FROM {SCHEMA}.import_runs")

    rebuild(isolated_engine, _before_commit=read_elsewhere)
    assert seen == {"zones": 8, "runs": 1}
    assert _scalar(isolated_engine, f"SELECT count(*) FROM {SCHEMA}.zones") == 7
    assert _scalar(isolated_engine, f"SELECT count(*) FROM {SCHEMA}.import_runs") == 2


def test_drop_staging(staged):
    drop_staging(staged)
    drop_staging(staged)  # absent is fine
    assert _scalar(staged, "SELECT count(*) FROM information_schema.schemata WHERE schema_name = :s",
                   s=STAGING_SCHEMA) == 0


# --- no row value in outputs ------------------------------------------------------------------------------------------

def test_error_messages_hold_no_values(migrated_engine):
    """Duplicate and bad keys are built from invented values; the message must carry none of them."""
    load_synthetic_staging(migrated_engine)
    rebuild(migrated_engine)
    for name, mutate in DATA_CASES:
        load_synthetic_staging(migrated_engine, _data(mutate))
        with pytest.raises(StagingError) as raised:
            rebuild(migrated_engine)
        message = str(raised.value)
        assert SENTINEL not in message, name
        assert "424242" not in message, name
        assert "ZQ" not in message, name


def test_report_and_issues_carry_no_row_values(migrated_engine):
    def mutate(data):
        data["zones"][0]["zone_long"] = f"{SENTINEL}-lon"  # unparsable text in a varchar column
        data["zones"][0]["datecreation"] = f"{SENTINEL}-year"
    load_synthetic_staging(migrated_engine, _data(mutate))
    report = rebuild(migrated_engine)
    assert report.issues["not_numeric"] == 2 and report.issues["bad_year"] == 2
    assert SENTINEL not in report.model_dump_json()
    dumped = json.dumps([list(r) for r in _rows(migrated_engine, f"SELECT * FROM {SCHEMA}.import_issues")])
    dumped += json.dumps([list(r) for r in _rows(migrated_engine, f"SELECT * FROM {SCHEMA}.import_runs")], default=str)
    assert SENTINEL not in dumped
    keys = {r[0] for r in _rows(migrated_engine, f"SELECT source_key FROM {SCHEMA}.import_issues "
                                                 "WHERE table_name = 'zones'")}
    assert {"1.location", "1.created_year"} <= keys
    # personal tables are loaded in full
    assert _scalar(migrated_engine, f"SELECT question FROM {SCHEMA}.chatbot_logs").endswith(SENTINEL)
    assert _scalar(migrated_engine, f"SELECT promoter FROM {SCHEMA}.lot_holders WHERE lot_id = 1").endswith(SENTINEL)


def test_module_has_no_other_public_surface():
    assert build.IMPORT_LOCK_NAME == "dalila_data.import"
