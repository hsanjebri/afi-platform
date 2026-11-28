"""Lot search and distance queries of the imported-schema source, over invented rows (no import run)."""
from decimal import Decimal

import pytest
from sqlalchemy import event, text

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.dalila_data import contract
from modules.dalila_data.adapters.imported import ImportedSchemaSource
from modules.dalila_data.contract import SCHEMA, LotFilter

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

SQUARE = "POLYGON((10 0,10.001 0,10.001 0.001,10 0.001,10 0))"

# zones: (code, governorate, visible, status, lon, lat); zone 5 does not exist, zone 2 holds a stored but invalid point
ZONES = ((1, 10, True, "ok", 10.0, 0.0), (2, 10, True, "invalid", 10.0, 0.0), (3, 20, False, "ok", 10.0, 0.0),
         (4, 20, True, "ok", 10.0, 0.0), (6, 30, True, "missing", None, None))
# lots: (id, zone, number, state, nature, step, area_subdivided, area_staked, area_sold)
LOTS = ((101, 1, "A1", 1, 1, 1, 500, 400, None), (102, 1, "A2", 2, 1, 2, 1000, None, 900),
        (103, 1, "B1", 1, 2, 1, None, 100, 50), (104, 2, "A1", 1, 1, 1, 600, 600, 600),
        (105, 3, "A1", 1, 1, 1, 700, None, None), (106, 4, "A1", 3, 2, 3, 800, 700, None),
        (107, 99, "A1", 1, 1, 1, 500, None, None), (108, None, "A1", 1, 1, 1, 500, None, None),
        (109, 98, "A1", 2, 1, 1, 500, None, None), (110, None, "A2", 2, 1, 1, 500, None, None),
        (111, 6, "A1", 1, 1, 1, 500, None, None), (112, 6, "A1", 9, 1, 1, None, None, None))
# footprints: (lot id, status); the stored centroid is the point (10 0) whatever the status except unparsable
FOOTPRINTS = ((101, "ok"), (102, "invalid"), (104, "ok"), (106, "unparsable"), (105, "ok"), (111, "ok"))
# services: (id, zone, category, status, lon, lat, distance_km)
SERVICES = ((1, 1, "airport", "ok", 11.0, 0.0, "12.50"), (2, 1, "bank", "ok", 10.0, 1.0, "3.00"),
            (3, 1, "school", "missing", None, None, "0.00"), (7, 1, "hospital", "ok", 10.0, 0.0, None),
            (4, 2, "bank", "ok", 10.0, 1.0, "7.50"), (5, 4, "bank", "ok", 10.0, 1.0, None),
            (6, 3, "bank", "ok", 10.0, 1.0, "1.00"), (8, 1, "pharmacy", "invalid", 10.0, 1.0, "4.00"))
# amenities: (id, zone, amenity id, label)
AMENITIES = ((9, 2, 1, "  Port B  "), (3, 1, 3, "x"), (1, 1, 3, "y"), (2, 1, 1, "z"), (4, 1, 2, "w"), (5, 4, 1, "v"))


def _fill(conn):
    for code, gov, visible, status, lon, lat in ZONES:
        wkt = f"POINT({lon} {lat})" if lon is not None else None
        conn.execute(text(f"""INSERT INTO {SCHEMA}.zones (code, governorate_id, visible, sanitized, location_status,
                                                          location)
                              VALUES (:c, :g, :v, false, :s, CASE WHEN CAST(:w AS text) IS NULL THEN NULL
                                      ELSE ST_GeomFromText(CAST(:w AS text), 4326) END)"""),
                     dict(c=code, g=gov, v=visible, s=status, w=wkt))
    for lot_id, zone, number, state, nature, step, sub, staked, sold in LOTS:
        conn.execute(text(f"""INSERT INTO {SCHEMA}.lots (lot_id, zone_code_raw, zone_code, lot_number, state_code,
                                  nature_code, step_code, area_subdivided, area_staked, area_sold)
                              VALUES (:i, :r, :z, :n, :st, :na, :se, :a, :b, :c)"""),
                     dict(i=lot_id, r=str(lot_id), z=zone, n=number, st=state, na=nature, se=step, a=sub, b=staked,
                          c=sold))
        conn.execute(text(f"INSERT INTO {SCHEMA}.lot_holders (lot_id, promoter, project) VALUES (:i, 'p', 'p')"),
                     dict(i=lot_id))
    for lot_id, status in FOOTPRINTS:
        zone = next(z for i, z, *_ in LOTS if i == lot_id)
        stored = status in ("ok", "invalid")
        conn.execute(text(f"""INSERT INTO {SCHEMA}.lot_footprints
                                (zone_code_raw, lot_number, zone_code, lot_id, footprint_status, footprint, centroid)
                              VALUES (:r, 'N', :z, :i, :s, CASE WHEN :ok THEN ST_GeomFromText(:w, 4326) END,
                                      CASE WHEN :ok THEN ST_GeomFromText('POINT(10 0)', 4326) END)"""),
                     dict(r=str(lot_id), z=zone, i=lot_id, s=status, ok=stored, w=SQUARE))
    for sid, zone, category, status, lon, lat, km in SERVICES:
        conn.execute(text(f"""INSERT INTO {SCHEMA}.zone_services (id, zone_code, category, name, location_status,
                                  location, distance_km, source, manual)
                              VALUES (:i, :z, :c, :c, :s, CASE WHEN CAST(:lon AS float8) IS NULL THEN NULL
                                      ELSE ST_GeomFromText('POINT(' || CAST(:lon AS text) || ' ' || CAST(:lat AS text)
                                                           || ')', 4326) END, :km, 'osm', false)"""),
                     dict(i=sid, z=zone, c=category, s=status, lon=lon, lat=lat, km=km))
    for aid, zone, amenity, label in AMENITIES:
        conn.execute(text(f"""INSERT INTO {SCHEMA}.zone_amenities (id, zone_code, amenity_id, label_fr, distance, unit)
                              VALUES (:i, :z, :a, :l, 2.50, 'km')"""), dict(i=aid, z=zone, a=amenity, l=label))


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


def _ids(search):
    return [lot.lot_id for lot in search.lots]


# every lot of a visible, known zone: 101 102 103 104 106 111 112 (105 hidden zone 3, 107/109 unknown, 108/110 withheld)
SERVED = [101, 102, 103, 104, 106, 111, 112]


@pytest.mark.parametrize("filter_, expected", [
    (LotFilter(), SERVED),
    (LotFilter(state_codes=[1]), [101, 103, 104, 111]),
    (LotFilter(state_codes=[1, 3]), [101, 103, 104, 106, 111]),
    (LotFilter(nature_codes=[2]), [103, 106]),
    (LotFilter(step_codes=[2, 3]), [102, 106]),
    (LotFilter(zone_codes=[1]), [101, 102, 103]),
    (LotFilter(zone_codes=[2, 4, 3]), [104, 106]),
    (LotFilter(governorate_ids=[10]), [101, 102, 103, 104]),
    (LotFilter(governorate_ids=[20]), [106]),
    (LotFilter(with_footprint_only=True), [101, 104, 111]),
    (LotFilter(state_codes=[9]), [112]),
    (LotFilter(state_codes=[1], nature_codes=[1], zone_codes=[1, 2], with_footprint_only=True), [101, 104]),
    (LotFilter(state_codes=[77]), []),
])
def test_search_filters_each_criterion(src, filter_, expected):
    assert _ids(src.search_lots(filter_)) == expected


def test_search_area_bounds_inclusive(src):
    def ids(**kw):
        return _ids(src.search_lots(LotFilter(zone_codes=[1, 2], **kw)))

    assert ids(min_area=500) == [101, 102, 104]  # equal to the bound is in, NULL (103) is out
    assert ids(min_area=501) == [102, 104]
    assert ids(max_area=600) == [101, 104]
    assert ids(max_area=599) == [101]
    assert ids(min_area=500, max_area=500) == [101]
    assert ids(min_area=0) == [101, 102, 104]  # a NULL area fails even a bound of zero
    assert ids() == [101, 102, 103, 104]  # and passes when no bound is set
    assert ids(area_column="area_staked", min_area=100, max_area=400) == [101, 103]
    assert ids(area_column="area_sold", min_area=50) == [102, 103, 104]
    assert ids(area_column="area_sold", max_area=50) == [103]


def test_search_empty_list_matches_nothing_and_none_means_all(src):
    for field in ("zone_codes", "governorate_ids", "state_codes", "nature_codes", "step_codes"):
        found = src.search_lots(LotFilter(**{field: []}))
        assert found.lots == [] and found.total == 0, field
    assert _ids(src.search_lots(LotFilter(zone_codes=None, state_codes=None))) == SERVED


def test_search_exclusions(src):
    # no zone filter: withheld (108, 110), unknown (107, 109) and hidden (105) are all counted
    found = src.search_lots(LotFilter())
    assert found.excluded == {"zone_withheld": 2, "zone_unknown": 2, "zone_hidden": 1}
    assert found.total == len(SERVED)
    # the exclusions follow the non-zone filters
    assert src.search_lots(LotFilter(state_codes=[2])).excluded == {"zone_withheld": 1, "zone_unknown": 1}
    assert src.search_lots(LotFilter(state_codes=[77])).excluded == {}
    # zone_codes: withheld is not counted; unknown only for a listed code; hidden only for a listed zone
    listed = src.search_lots(LotFilter(zone_codes=[1, 99]))
    assert _ids(listed) == [101, 102, 103] and listed.excluded == {"zone_unknown": 1}
    assert src.search_lots(LotFilter(zone_codes=[3])).excluded == {"zone_hidden": 1}
    assert src.search_lots(LotFilter(zone_codes=[1])).excluded == {}
    assert src.search_lots(LotFilter(zone_codes=[])).excluded == {}
    # governorate_ids: unknown and withheld are not counted; hidden counts when its governorate is asked for
    assert src.search_lots(LotFilter(governorate_ids=[20])).excluded == {"zone_hidden": 1}
    assert src.search_lots(LotFilter(governorate_ids=[10])).excluded == {}
    assert src.search_lots(LotFilter(governorate_ids=[20], zone_codes=[3, 4])).excluded == {"zone_hidden": 1}
    assert src.search_lots(LotFilter(governorate_ids=[10], zone_codes=[3])).excluded == {}
    # the footprint filter applies before counting
    assert src.search_lots(LotFilter(with_footprint_only=True)).excluded == {"zone_hidden": 1}
    # hidden zones are served on request; the other reasons stay
    everyone = src.search_lots(LotFilter(visible_zones_only=False))
    assert _ids(everyone) == [101, 102, 103, 104, 105, 106, 111, 112]
    assert everyone.excluded == {"zone_withheld": 2, "zone_unknown": 2}
    assert _ids(src.search_lots(LotFilter(visible_zones_only=False, zone_codes=[3]))) == [105]


def test_search_order_total_and_limit(src):
    found = src.search_lots(LotFilter())
    assert _ids(found) == SERVED  # zone_code, lot_number, lot_id: lots 111 and 112 share zone and number
    limited = src.search_lots(LotFilter(), limit=2)
    assert _ids(limited) == [101, 102] and limited.total == 7
    assert limited.excluded == found.excluded  # the exclusions do not depend on the limit
    assert src.search_lots(LotFilter(), limit=1000).total == 7
    assert src.search_lots(LotFilter(state_codes=[77]), limit=1).total == 0
    # equal zone and lot number: lot id breaks the tie
    assert _ids(src.search_lots(LotFilter(zone_codes=[6]))) == [111, 112]
    assert _ids(src.search_lots(LotFilter(zone_codes=[1, 2, 4]))) == [101, 102, 103, 104, 106]
    one = src.search_lots(LotFilter(zone_codes=[1]), limit=1).lots[0]
    assert one.lot_id == 101 and one.area_subdivided == 500 and one.centroid.lon == 10.0
    assert one.footprint_status == "ok"
    assert [lot.footprint_status for lot in src.search_lots(LotFilter(zone_codes=[1, 2, 4])).lots] == [
        "ok", "invalid", "missing", "ok", "unparsable"]


def test_search_rejects_bad_filter(src, statements):
    for bad in (LotFilter(min_area=10, max_area=9), LotFilter(min_area=-1), LotFilter(max_area=-1)):
        with pytest.raises(ValueError):
            src.search_lots(bad)
    for limit in (0, -3):
        with pytest.raises(ValueError):
            src.search_lots(LotFilter(), limit=limit)
    assert statements == []  # nothing was read
    assert src.search_lots(LotFilter(min_area=9, max_area=9), limit=1).total == 0  # equal bounds are accepted


def test_search_is_parameterised(src, statements):
    src.search_lots(LotFilter(zone_codes=[424242], governorate_ids=[515151], state_codes=[626262],
                              nature_codes=[737373], step_codes=[848484], min_area=959595, max_area=969696), limit=171717)
    src.list_zone_amenities([181818], [191919])
    src.zone_service_distances([202020], ["cat-212121"])
    src.lot_service_distances([232323], ["cat-242424"])
    sent = " ".join(s for s, _ in statements)
    for value in ("424242", "515151", "626262", "737373", "848484", "959595", "969696", "171717", "181818", "191919",
                  "202020", "212121", "232323", "242424"):
        assert value not in sent
    assert any("424242" in str(p) for _, p in statements)
    hostile = "x'); DROP TABLE dalila_data.zones; --"
    assert src.zone_service_distances([1], [hostile]) == []
    assert src.zone_service_distances([1], ["bank"])


def test_wrappers_use_the_configured_source(monkeypatch, src):
    monkeypatch.setattr("modules.dalila_data.service.source", lambda: src)
    assert _ids(contract.search_lots(LotFilter(zone_codes=[1]), limit=2)) == [101, 102]
    assert [a.id for a in contract.list_zone_amenities([4])] == [5]
    assert [d.service_id for d in contract.zone_service_distances([4])] == [5]
    assert [d.service_id for d in contract.lot_service_distances([106])] == [5]


def _by_category(distances):
    return {d.category: d for d in distances}


def test_geodesic_distance_on_the_ellipsoid(src):
    got = _by_category(src.zone_service_distances([1]))
    assert got["airport"].geodesic_m == pytest.approx(111319.49, abs=0.5)  # one degree of longitude at the equator
    assert got["bank"].geodesic_m == pytest.approx(110574.39, abs=0.5)  # one degree of latitude at the equator
    assert got["hospital"].geodesic_m == 0  # identical points
    assert got["airport"].subject_point.lon == 10.0 and got["airport"].service_point.lon == 11.0
    # a lot centroid on the same point gives the same figures
    lot = _by_category(src.lot_service_distances([101]))
    assert lot["airport"].geodesic_m == pytest.approx(111319.49, abs=0.5)
    assert lot["hospital"].geodesic_m == 0


def test_recorded_distance_is_returned_as_recorded(src):
    got = _by_category(src.zone_service_distances([1]))
    assert got["airport"].recorded_km == Decimal("12.50") and got["bank"].recorded_km == Decimal("3.00")
    assert got["school"].recorded_km == Decimal("0.00")  # zero is kept
    assert got["hospital"].recorded_km is None  # absent stays absent; the straight line does not stand in for it
    assert got["hospital"].geodesic_m == 0
    # the geodesic figure is its own field and never replaces or rescales the recorded one
    assert got["airport"].geodesic_m / 1000 != float(got["airport"].recorded_km)
    one = got["airport"]
    assert (one.service_id, one.service_name, one.source, one.manual, one.zone_code, one.subject_id,
            one.subject_kind) == (1, "airport", "osm", False, 1, 1, "zone")


def test_geodesic_needs_two_ok_points(src):
    zone = _by_category(src.zone_service_distances([2]))  # zone point invalid, though a point is stored
    bank = zone["bank"]
    assert bank.geodesic_m is None and bank.recorded_km == Decimal("7.50")
    assert bank.subject_point is None and bank.subject_point_status == "invalid"
    assert bank.service_point is not None and bank.service_point_status == "ok"
    missing_zone = src.zone_service_distances([6])
    assert missing_zone == []  # zone 6 has no service row
    services = _by_category(src.zone_service_distances([1]))
    assert services["school"].geodesic_m is None and services["school"].recorded_km == Decimal("0.00")  # service missing
    assert services["school"].service_point is None and services["school"].service_point_status == "missing"
    assert services["pharmacy"].geodesic_m is None and services["pharmacy"].recorded_km == Decimal("4.00")
    assert services["pharmacy"].service_point is None and services["pharmacy"].service_point_status == "invalid"
    assert services["bank"].subject_point_status == "ok"
    # lots: invalid outline, no outline, unparsable outline
    for lot_id, status in ((102, "invalid"), (103, "missing"), (106, "unparsable")):
        for d in src.lot_service_distances([lot_id]):
            assert d.geodesic_m is None and d.subject_point is None and d.subject_point_status == status, lot_id
    assert _by_category(src.lot_service_distances([102]))["bank"].recorded_km == Decimal("3.00")
    assert _by_category(src.lot_service_distances([106]))["bank"].recorded_km is None
    # a lot with a good centroid but a service without point
    assert _by_category(src.lot_service_distances([101]))["school"].geodesic_m is None
    assert _by_category(src.lot_service_distances([101]))["bank"].geodesic_m == pytest.approx(110574.39, abs=0.5)
    # a zone whose point is ok and a service whose point is ok, in a zone with no recorded value
    assert src.zone_service_distances([4])[0].geodesic_m == pytest.approx(110574.39, abs=0.5)


def test_lot_distances_use_the_centroid(src):
    d = src.lot_service_distances([101], ["bank"])[0]
    assert (d.subject_kind, d.subject_id, d.zone_code) == ("lot", 101, 1)
    assert d.subject_point.lon == 10.0 and d.subject_point.lat == 0.0 and d.subject_point_status == "ok"
    assert d.service_point.lat == 1.0
    assert d.geodesic_m == pytest.approx(110574.39, abs=0.5)
    assert d.recorded_km == Decimal("3.00")


def test_lot_distances_skip_withheld_unknown_and_missing_lots(src):
    # 108 and 110: zone withheld; 107, 109: zone unknown; 424242: no such lot; 111: zone without services
    assert src.lot_service_distances([107, 108, 109, 110, 111, 424242]) == []
    got = src.lot_service_distances([108, 101, 424242, 104])
    assert {d.subject_id for d in got} == {101, 104}
    # a lot of a hidden zone is not filtered here: callers pass the subjects they already filtered
    assert [d.service_id for d in src.lot_service_distances([105])] == [6]


def test_categories_filter_none_means_all_and_order(src):
    everything = src.zone_service_distances([4, 1, 2])
    assert [(d.subject_id, d.category, d.service_id) for d in everything] == [
        (1, "airport", 1), (1, "bank", 2), (1, "hospital", 7), (1, "pharmacy", 8), (1, "school", 3),
        (2, "bank", 4), (4, "bank", 5)]
    assert [d.service_id for d in src.zone_service_distances([1, 2], ["bank", "school"])] == [2, 3, 4]
    assert src.zone_service_distances([1], []) == []  # an empty list matches nothing
    assert src.zone_service_distances([1], ["nothing"]) == []
    assert [d.service_id for d in src.zone_service_distances([1, 1, 2], ["bank"])] == [2, 4]  # duplicates collapse
    lots = src.lot_service_distances([104, 102, 101], ["bank", "airport"])
    assert [(d.subject_id, d.category) for d in lots] == [
        (101, "airport"), (101, "bank"), (102, "airport"), (102, "bank"), (104, "bank")]
    assert src.lot_service_distances([101], []) == []
    assert src.zone_service_distances([1]) == src.zone_service_distances([1, 1])


def test_empty_subject_list_returns_nothing(src, statements):
    assert src.zone_service_distances([]) == []
    assert src.lot_service_distances([]) == []
    assert src.list_zone_amenities([]) == []
    assert src.list_zone_amenities(set(), [1]) == []
    assert statements == []
    assert src.zone_service_distances([555]) == []  # an unknown zone gives no row


def test_zone_amenities_batch(src):
    got = src.list_zone_amenities([4, 2, 1])
    assert [(a.zone_code, a.amenity_id, a.id) for a in got] == [
        (1, 1, 2), (1, 2, 4), (1, 3, 1), (1, 3, 3), (2, 1, 9), (4, 1, 5)]  # two rows of the same zone and id kept
    assert [a.id for a in src.list_zone_amenities([1, 2], [3])] == [1, 3]
    assert [a.id for a in src.list_zone_amenities([1, 2], [1, 2])] == [2, 4, 9]
    assert src.list_zone_amenities([1], []) == []
    assert [a.id for a in src.list_zone_amenities([1, 2, 4], None)] == [2, 4, 1, 3, 9, 5]
    assert src.list_zone_amenities([1], [99]) == []
    assert src.list_zone_amenities([404]) == []
    assert [a.label_fr for a in src.list_zone_amenities([2])] == ["  Port B  "]  # as stored, not trimmed
    assert src.list_zone_amenities([1])[0].distance == Decimal("2.50")
    assert src.list_zone_amenities([1, 4, 2]) == [a for z in (1, 2, 4) for a in src.list_zone_amenities([z])]


# lots built so that the id order disagrees with the zone order and with the lot-number order
# (id, zone, number): the search order is zone_code, lot_number, lot_id
ORDER_LOTS = ((601, 8, "A1"), (602, 7, "B2"), (603, 7, "A1"), (604, 7, "A1"))


@pytest.fixture(scope="module")
def order_src():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            with eng.begin() as conn:
                for code in (7, 8):
                    conn.execute(text(f"""INSERT INTO {SCHEMA}.zones (code, governorate_id, visible, sanitized,
                                              location_status) VALUES (:c, 10, true, false, 'missing')"""), dict(c=code))
                for lot_id, zone, number in ORDER_LOTS:
                    conn.execute(text(f"""INSERT INTO {SCHEMA}.lots (lot_id, zone_code_raw, zone_code, lot_number,
                                              state_code, nature_code, step_code, area_subdivided)
                                          VALUES (:i, :r, :z, :n, 1, 1, 1, 500)"""),
                                 dict(i=lot_id, r=str(lot_id), z=zone, n=number))
                    conn.execute(text(f"INSERT INTO {SCHEMA}.lot_holders (lot_id, promoter, project) VALUES (:i, 'p', 'p')"),
                                 dict(i=lot_id))
            yield ImportedSchemaSource(eng)
        finally:
            eng.dispose()


def test_search_order_is_zone_then_lot_number_then_lot_id(order_src):
    # id order would give 601 602 603 604; zone first puts zone 7 before 601, lot number puts 603/604 before 602,
    # and the lot id breaks the tie between 603 and 604
    assert _ids(order_src.search_lots(LotFilter())) == [603, 604, 602, 601]
    assert _ids(order_src.search_lots(LotFilter(zone_codes=[7, 8]), limit=3)) == [603, 604, 602]


def test_service_and_subject_points_only_when_status_is_ok(src):
    # the stored geometry exists in both rows (the fixture inserts a point whatever the status)
    pharmacy = _by_category(src.zone_service_distances([1]))["pharmacy"]
    assert pharmacy.service_point_status == "invalid" and pharmacy.service_point is None
    zone_row = _by_category(src.zone_service_distances([2]))["bank"]
    assert zone_row.subject_point_status == "invalid" and zone_row.subject_point is None
    assert zone_row.service_point_status == "ok" and zone_row.service_point is not None
    for d in src.lot_service_distances([102]):  # invalid footprint with a stored centroid
        assert d.subject_point_status == "invalid" and d.subject_point is None
