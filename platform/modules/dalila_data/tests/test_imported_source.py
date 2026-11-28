"""The imported-schema source: contract queries over typed tables filled here with invented rows (no import run)."""
import ast
import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import event, text

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.dalila_data import adapters, service
from modules.dalila_data.adapters.imported import ImportedSchemaSource
from modules.dalila_data.contract import EXPOSED_TABLES, SCHEMA, TABLE_LEVELS, DalilaSource, LotFilter

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

ADAPTER_FILE = Path(adapters.__file__).with_name("imported.py")
SENTINEL = "SENTINEL-HOLDER-ZXQ"
SQUARE = "POLYGON((10 35,10.001 35,10.001 35.001,10 35.001,10 35))"
OUTLINE = "MULTIPOLYGON(((10 35,10.01 35,10.01 35.01,10 35.01,10 35)),((11 36,11.01 36,11.01 36.01,11 36.01,11 36)))"
T1 = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def _run(conn, sql, **params):
    conn.execute(text(sql), params)


def _fill(conn):
    for code, visible, status, lon, lat in ((3, False, "missing", None, None), (1, True, "ok", 10.5, 35.5),
                                             (2, True, "unparsable", None, None), (4, True, "invalid", 12.0, 37.0)):
        wkt = f"POINT({lon} {lat})" if lon is not None else None
        _run(conn, f"""INSERT INTO {SCHEMA}.zones (code, name_fr, visible, sanitized, location_status, location,
                                                    private_price, area_total)
                       VALUES (:c, :n, :v, false, :s, CASE WHEN CAST(:w AS text) IS NULL THEN NULL
                               ELSE ST_GeomFromText(CAST(:w AS text), 4326) END, 12.345, 100)""",
             c=code, n=f"zone {code}", v=visible, s=status, w=wkt)
    # zone 1 has an ok outline, zone 2 an invalid one, zone 4 an unparsable one
    for code, status, wkt in ((1, "ok", OUTLINE), (2, "invalid", OUTLINE), (4, "unparsable", None)):
        _run(conn, f"""INSERT INTO {SCHEMA}.zone_outlines (zone_code, outline_status, outline) VALUES
                       (:c, :s, CASE WHEN CAST(:w AS text) IS NULL THEN NULL ELSE ST_GeomFromText(CAST(:w AS text), 4326) END)""",
             c=code, s=status, w=wkt)
    # lots: (id, raw, zone, number, state)
    lots = ((12, "1", 1, "B2", 5), (11, "1", 1, "A1", 5), (13, "1", 1, "A1b", 7), (14, "1", 1, "C", None),
            (21, "2", 2, "A1", 5), (31, "007", None, "A1", 5), (32, "7", None, "A1x", 5), (41, "x", None, "Z", 5))
    for lot_id, raw, zone, number, state in lots:
        _run(conn, f"""INSERT INTO {SCHEMA}.lots (lot_id, zone_code_raw, zone_code, lot_number, state_code)
                       VALUES (:i, :r, :z, :n, :s)""", i=lot_id, r=raw, z=zone, n=number, s=state)
        _run(conn, f"INSERT INTO {SCHEMA}.lot_holders (lot_id, promoter, project) VALUES (:i, :p, :p)",
             i=lot_id, p=SENTINEL)
    # footprints: (raw, number, zone, lot_id, status)
    fps = (("1", "A1", 1, 11, "ok"), ("1", "B2", 1, 12, "invalid"), ("1", "A1b", 1, 13, "unparsable"),
           ("2", "A1", 2, 21, "ok"), ("1", "ORPHAN", 1, None, "ok"), ("9", "ORPHAN", 9, None, "ok"),
           ("007", "A1", None, 31, "ok"), ("007", "LOST", None, None, "ok"))
    for raw, number, zone, lot_id, status in fps:
        ok = status in ("ok", "invalid")
        _run(conn, f"""INSERT INTO {SCHEMA}.lot_footprints
                         (zone_code_raw, lot_number, zone_code, lot_id, footprint_status, footprint, centroid)
                       VALUES (:r, :n, :z, :i, :s, CASE WHEN :ok THEN ST_GeomFromText(:w, 4326) END,
                               CASE WHEN :ok THEN ST_GeomFromText('POINT(10.0005 35.0005)', 4326) END)""",
             r=raw, n=number, z=zone, i=lot_id, s=status, ok=ok, w=SQUARE)
    # services for zone 1 (insert out of order), one with a bad point
    for sid, cat, status, lon in ((22, "school", "ok", 9.5), (21, "port", "missing", None), (23, "airport", "ok", 9.75)):
        _run(conn, f"""INSERT INTO {SCHEMA}.zone_services (id, zone_code, category, name, location_status, location,
                                                           distance_km, source, manual, created_at)
                       VALUES (:i, 1, :c, :c, :s, CASE WHEN CAST(:lon AS float8) IS NULL THEN NULL
                               ELSE ST_GeomFromText('POINT(' || CAST(:lon AS text) || ' 34.5)', 4326) END,
                               1.25, 'osm', false, :t)""", i=sid, c=cat, s=status, lon=lon, t=T1)
    _run(conn, f"""INSERT INTO {SCHEMA}.zone_services (id, zone_code, category, location_status, source, manual)
                   VALUES (24, 2, 'school', 'missing', 'osm', true)""")
    for aid, zone, amenity in ((7, 1, 9), (5, 1, 3), (6, 1, 3), (8, 2, 1)):
        _run(conn, f"""INSERT INTO {SCHEMA}.zone_amenities (id, zone_code, amenity_id, label_fr, distance, unit)
                       VALUES (:i, :z, :a, 'x', 2.50, 'km')""", i=aid, z=zone, a=amenity)
    for did, zone, kind in ((3, 1, "plan"), (2, 1, "plan"), (4, 1, "cahier"), (5, 2, "plan")):
        _run(conn, f"""INSERT INTO {SCHEMA}.zone_documents (id, zone_code, doc_type, file_name)
                       VALUES (:i, :z, :k, 'f.pdf')""", i=did, z=zone, k=kind)
    _run(conn, f"""INSERT INTO {SCHEMA}.zone_indicators (id, zone_code_raw, zone_code, direct_jobs) VALUES
                   (1, '1', 1, 40), (2, '7', NULL, 5), (3, '007', NULL, 6)""")


@pytest.fixture(scope="module")
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            with eng.begin() as conn:
                _fill(conn)
            yield eng
        finally:
            eng.dispose()


@pytest.fixture
def src(engine):
    return ImportedSchemaSource(engine)


@pytest.fixture
def statements(engine):
    seen: list[tuple[str, object]] = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        seen.append((statement, parameters))

    event.listen(engine, "before_cursor_execute", capture)
    yield seen
    event.remove(engine, "before_cursor_execute", capture)


def test_satisfies_protocol(src):
    source: DalilaSource = src
    assert source is src


def test_list_zones_and_get_zone(src):
    zones = src.list_zones()
    assert [z.code for z in zones] == [1, 2, 3, 4]
    assert [z.code for z in src.list_zones(visible_only=True)] == [1, 2, 4]
    one = src.get_zone(1)
    assert one.location.lon == 10.5 and one.location.lat == 35.5 and one.has_outline is True
    assert one.private_price == Decimal("12.345") and one.name_fr == "zone 1"
    assert src.get_zone(3).location is None and src.get_zone(3).location_status == "missing"
    assert src.get_zone(3).visible is False
    assert src.get_zone(2).location is None and src.get_zone(2).location_status == "unparsable"
    # invalid status keeps a stored point in the table but no geometry is returned
    assert src.get_zone(4).location is None and src.get_zone(4).location_status == "invalid"
    # an outline that is not ok does not count as an outline
    assert [z.has_outline for z in zones] == [True, False, False, False]
    assert src.get_zone(999) is None


def test_list_lots_filters_and_order(src):
    assert [l.lot_id for l in src.list_lots(1)] == [11, 13, 12, 14]  # lot_number text order: A1, A1b, B2, C
    assert [l.lot_id for l in src.list_lots(2)] == [21]
    everything = [l.lot_id for l in src.list_lots()]
    assert everything == [11, 13, 12, 14, 21, 31, 32, 41]  # zone_code NULL last, then lot_number
    assert [l.lot_id for l in src.list_lots(1, state_codes=[5])] == [11, 12]
    assert [l.lot_id for l in src.list_lots(1, state_codes={5, 7})] == [11, 13, 12]
    assert [l.lot_id for l in src.list_lots(state_codes=(7,))] == [13]
    assert src.list_lots(1, state_codes=[]) == []  # an empty filter matches nothing
    assert src.list_lots(1, state_codes=[99]) == []
    assert src.list_lots(777) == []
    assert src.get_lot(777) is None


def test_lot_geometry_fields(src):
    ok, invalid, unparsable, none = (src.get_lot(i) for i in (11, 12, 13, 14))
    assert ok.footprint_status == "ok" and ok.centroid.lon == 10.0005 and ok.centroid.lat == 35.0005
    assert invalid.footprint_status == "invalid" and invalid.centroid is None
    assert unparsable.footprint_status == "unparsable" and unparsable.centroid is None
    assert none.footprint_status == "missing" and none.centroid is None
    assert ok.state_code == 5 and ok.zone_code_raw == "1" and ok.zone_code == 1


def test_withheld_zone_code_is_not_in_zone_scoped_lookups(src):
    # lots 31 and 32 (raw "007" and "7") and indicators "7"/"007" lost their zone code after a key collision
    assert all(l.lot_id not in (31, 32, 41) for z in (1, 2, 7, 31, 32, 41) for l in src.list_lots(z))
    assert src.get_lot(31).zone_code is None and src.get_lot(31).zone_code_raw == "007"
    assert src.zone_indicators(7) is None
    assert [f.zone_code_raw for f in src.lot_footprints(7)] == []
    assert [f.lot_number for f in src.lot_footprints(1)] == ["A1", "A1b", "B2", "ORPHAN"]
    assert src.list_lots(zone_code=None)[-3].zone_code is None  # only the unscoped call lists them


def test_lot_footprints_includes_unmatched_outlines_of_the_zone(src):
    prints = src.lot_footprints(1)
    assert [(f.zone_code_raw, f.lot_number, f.lot_id) for f in prints] == [
        ("1", "A1", 11), ("1", "A1b", 13), ("1", "B2", 12), ("1", "ORPHAN", None)]
    assert [(f.lot_number, f.lot_id) for f in src.lot_footprints(2)] == [("A1", 21)]
    assert [(f.lot_number, f.lot_id) for f in src.lot_footprints(9)] == [("ORPHAN", None)]
    assert src.lot_footprints(404) == []


def test_geojson_shapes(src):
    prints = {f.lot_number: f for f in src.lot_footprints(1)}
    poly = prints["A1"].geometry
    assert poly["type"] == "Polygon" and poly["coordinates"][0][0] == [10.0, 35.0]
    assert poly["coordinates"][0][0] == poly["coordinates"][0][-1] and len(poly["coordinates"][0]) == 5
    outline = src.zone_outline(1)
    assert outline.status == "ok" and outline.geometry["type"] == "MultiPolygon"
    assert len(outline.geometry["coordinates"]) == 2
    assert outline.geometry["coordinates"][1][0][0] == [11.0, 36.0]


def test_non_ok_status_returns_no_geometry(src):
    prints = {f.lot_number: f for f in src.lot_footprints(1)}
    assert prints["B2"].status == "invalid" and prints["B2"].geometry is None  # geometry is stored, not returned
    assert prints["A1b"].status == "unparsable" and prints["A1b"].geometry is None
    invalid_outline = src.zone_outline(2)
    assert invalid_outline.status == "invalid" and invalid_outline.geometry is None
    assert src.zone_outline(4).status == "unparsable" and src.zone_outline(4).geometry is None
    assert src.zone_outline(3) is None and src.zone_outline(999) is None


def test_services_amenities_documents_indicators(src):
    services = src.zone_services(1)
    assert [s.category for s in services] == ["airport", "port", "school"]
    assert services[0].location.lon == 9.75 and services[0].location.lat == 34.5
    assert services[1].location is None and services[1].location_status == "missing"
    assert services[2].distance_km == Decimal("1.25") and services[2].created_at == T1 and services[2].manual is False
    assert [s.id for s in src.zone_services(2)] == [24] and src.zone_services(2)[0].manual is True
    assert src.zone_services(404) == []
    assert [(a.amenity_id, a.id) for a in src.zone_amenities(1)] == [(3, 5), (3, 6), (9, 7)]
    assert src.zone_amenities(1)[0].distance == Decimal("2.50") and src.zone_amenities(404) == []
    assert [(d.doc_type, d.id) for d in src.zone_documents(1)] == [("cahier", 4), ("plan", 2), ("plan", 3)]
    assert src.zone_documents(404) == []
    ind = src.zone_indicators(1)
    assert ind.direct_jobs == 40 and ind.zone_code == 1 and ind.zone_code_raw == "1"
    assert src.zone_indicators(404) is None


def test_last_import_none_then_latest():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            source = ImportedSchemaSource(eng)
            assert source.last_import() is None
            with eng.begin() as conn:
                for run, finished in (("run-a", datetime(2026, 1, 1, tzinfo=UTC)),
                                      ("run-c", datetime(2026, 3, 1, tzinfo=UTC)),
                                      ("run-b", datetime(2026, 2, 1, tzinfo=UTC))):
                    _run(conn, f"""INSERT INTO {SCHEMA}.import_runs
                                     (run_id, started_at, finished_at, source_sha256, content_sha256, rows, issues)
                                   VALUES (:r, :f, :f, NULL, 'abc', CAST('{{"zones": 4}}' AS jsonb),
                                           CAST('{{"zone_ref_unknown": 2}}' AS jsonb))""", r=run, f=finished)
            report = source.last_import()
            assert report.run_id == "run-c" and report.source_sha256 is None and report.content_sha256 == "abc"
            assert report.rows == {"zones": 4} and report.issues == {"zone_ref_unknown": 2}
        finally:
            eng.dispose()


def test_unmigrated_database_raises_clear_error():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            source = ImportedSchemaSource(eng)
            for call in (source.list_zones, source.list_lots, source.last_import,
                         lambda: source.zone_services(1), lambda: source.get_lot(1)):
                with pytest.raises(RuntimeError, match="schema dalila_data is not migrated"):
                    call()
        finally:
            eng.dispose()


def test_adapter_reads_only_exposed_tables(statements, src):
    # static: every table name in the adapter's string literals is exposed or the import report
    allowed = EXPOSED_TABLES | {"import_runs"}
    tree = ast.parse(ADAPTER_FILE.read_text())
    literals = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    for name in TABLE_LEVELS:
        if name in allowed:
            continue
        for literal in literals:
            assert not re.search(rf"\b{name}\b", literal), f"{name} is named in the adapter"
    assert not re.search(r"\b(promoter|chatbot_\w+|lot_holders)\b", "\n".join(literals))
    # dynamic: run every method and read the tables from the statements actually sent
    src.list_zones(); src.get_zone(1); src.list_lots(1, state_codes=[5]); src.get_lot(11)
    src.lot_footprints(1); src.zone_outline(1); src.zone_services(1); src.zone_amenities(1)
    src.zone_documents(1); src.zone_indicators(1); src.last_import()
    src.search_lots(LotFilter()); src.list_zone_amenities([1]); src.zone_service_distances([1])
    src.lot_service_distances([11])
    touched = set()
    for statement, _ in statements:
        touched |= set(re.findall(rf"(?:FROM|JOIN)\s+{SCHEMA}\.(\w+)", statement))
        assert not re.search(r"(?:FROM|JOIN)\s+(?!dalila_data\.|LATERAL|\()", statement.replace("\n", " "))
    assert touched and touched <= allowed
    assert touched >= EXPOSED_TABLES | {"import_runs"}


def test_no_holder_field_in_any_returned_model(src):
    searched = src.search_lots(LotFilter())
    models = [*src.list_zones(), *src.list_lots(), *src.lot_footprints(1), src.zone_outline(1),
              *src.zone_services(1), *src.zone_amenities(1), *src.zone_documents(1), src.zone_indicators(1),
              searched, *searched.lots, *src.list_zone_amenities([1]), *src.zone_service_distances([1]),
              *src.lot_service_distances([11])]
    assert models
    blob = " ".join(m.model_dump_json() for m in models)
    assert SENTINEL not in blob
    fields = {name for m in models for name in type(m).model_fields}
    assert not fields & {"promoter", "project", "file_ref", "contract_ref", "promoteur_id", "question", "answer"}


def test_every_query_is_parameterised(src, statements):
    src.get_zone(424242); src.list_lots(515151, state_codes=[626262]); src.get_lot(737373)
    src.lot_footprints(848484); src.zone_outline(959595); src.zone_services(161616)
    src.zone_amenities(272727); src.zone_documents(383838); src.zone_indicators(494949)
    src.search_lots(LotFilter(zone_codes=[515152], state_codes=[626263], min_area=737374), limit=848485)
    src.list_zone_amenities([959596]); src.zone_service_distances([161617]); src.lot_service_distances([272728])
    sent = " ".join(s for s, _ in statements)
    for value in ("424242", "515151", "626262", "737373", "848484", "959595", "161616", "272727", "383838", "494949",
                  "515152", "626263", "737374", "848485", "959596", "161617", "272728"):
        assert value not in sent
    assert any(value in str(p) for _, p in statements for value in ("424242", "626262"))
    # a hostile value is only ever data
    assert src.list_lots(1, state_codes=[5]) and src.zone_outline(1)
    with pytest.raises(Exception):
        src.get_zone("1; DROP TABLE dalila_data.zones")  # type: ignore[arg-type]
    assert src.get_zone(1) is not None


def test_service_selects_imported_source():
    assert isinstance(service.source(), ImportedSchemaSource)


def test_without_engine_uses_the_configured_database(monkeypatch, engine):
    monkeypatch.setattr("modules.dalila_data.adapters.imported.get_engine", lambda: guarded_engine(
        engine.url.render_as_string(hide_password=False)))
    assert [z.code for z in ImportedSchemaSource().list_zones()] == [1, 2, 3, 4]
