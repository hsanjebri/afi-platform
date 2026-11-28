from datetime import datetime, timezone
from decimal import Decimal

import pytest

from modules.dalila_data.contract import (
    GeoPoint, ImportReport, Lot, ServiceDistance, Zone, ZoneAmenity, ZoneDocument, ZoneIndicator, ZoneOutline,
)
from modules.dalila_tools import proximity, service, sheets
from modules.dalila_tools.config import load_config
from modules.dalila_tools.models import (
    MAX_LISTED_ROWS, LotSheetInput, RowRef, SubjectNotFound, ZoneProximityInput, ZoneSheet, ZoneSheetInput,
)

CONFIG, CONFIG_REF = load_config()
INSIDE = GeoPoint(lon=10.0, lat=34.0)
FINISHED = datetime(2026, 1, 1, tzinfo=timezone.utc)
ZONE = 7


def make_zone(code=ZONE, visible=True, **kw):
    base = dict(name_fr="Zone A", name_ar="منطقة", governorate_id=3, area_total=100, area_to_develop=80,
                regional_development=1, zone_type=2, unit_price=15, private_price=Decimal("2.50"),
                price_rate=Decimal("0.75"), created_year=1999, sanitation_year=2005, location=INSIDE)
    base.update(kw)
    return Zone(code=code, visible=visible, sanitized=True, location_status="ok", has_outline=True, **base)


def make_lot(lot_id, zone_code=ZONE, state=1, footprint="missing"):
    return Lot(lot_id=lot_id, zone_code_raw="" if zone_code is None else str(zone_code), zone_code=zone_code,
               state_code=state, footprint_status=footprint, centroid=INSIDE if footprint == "ok" else None)


def amenity(row_id, amenity_id, distance="12.5", unit="km", label_fr="Port A", label_ar=None, value=None):
    return ZoneAmenity(id=row_id, zone_code=ZONE, amenity_id=amenity_id, label_fr=label_fr, label_ar=label_ar,
                       distance=None if distance is None else Decimal(distance), unit=unit, value=value)


def svc(service_id, category="bank", kind="zone", subject_id=ZONE, geodesic=1234.5, recorded="3.2"):
    return ServiceDistance(
        subject_kind=kind, subject_id=subject_id, zone_code=ZONE, service_id=service_id, category=category,
        service_name=f"S{service_id}", recorded_km=None if recorded is None else Decimal(recorded), source="osm",
        manual=False, subject_point=INSIDE, subject_point_status="ok", service_point=INSIDE,
        service_point_status="ok", geodesic_m=geodesic)


class FakeReads:
    def __init__(self, zones=(), lots=(), amenities=(), services=(), lot_services=(), documents=(), outlines=(),
                 indicators=()):
        self.zones = {z.code: z for z in zones}
        self.lots = {x.lot_id: x for x in lots}
        self.amenities = list(amenities)
        self.services = list(services)
        self.lot_services = list(lot_services)
        self.documents = list(documents)
        self.outlines = {o.zone_code: o for o in outlines}
        self.indicators = {i.zone_code: i for i in indicators}
        self.service_calls = []

    def last_import(self):
        return ImportReport(run_id="r1", finished_at=FINISHED, content_sha256="d1", rows={}, issues={})

    def get_zone(self, code):
        return self.zones.get(code)

    def get_lot(self, lot_id):
        return self.lots.get(lot_id)

    def list_lots(self, zone_code=None, *, state_codes=None):
        return sorted((x for x in self.lots.values() if zone_code is None or x.zone_code == zone_code),
                      key=lambda x: x.lot_id)

    def zone_outline(self, code):
        return self.outlines.get(code)

    def zone_amenities(self, zone_code):
        return [a for a in self.amenities if a.zone_code == zone_code]

    def list_zone_amenities(self, zone_codes, amenity_ids=None):
        return [a for a in self.amenities if a.zone_code in zone_codes
                and (amenity_ids is None or a.amenity_id in amenity_ids)]

    def zone_documents(self, zone_code):
        return [d for d in self.documents if d.zone_code == zone_code]

    def zone_indicators(self, zone_code):
        return self.indicators.get(zone_code)

    def zone_service_distances(self, zone_codes, categories=None):
        self.service_calls.append(("zone", list(zone_codes), categories))
        return list(self.services)

    def lot_service_distances(self, lot_ids, categories=None):
        self.service_calls.append(("lot", list(lot_ids), categories))
        return list(self.lot_services)


def zone_sheet(fake, code=ZONE):
    with service.use_reads(fake), service.use_config(CONFIG, CONFIG_REF):
        return sheets.zone_sheet(ZoneSheetInput(zone_code=code))


def lot_sheet(fake, lot_id):
    with service.use_reads(fake), service.use_config(CONFIG, CONFIG_REF):
        return sheets.lot_sheet(LotSheetInput(lot_id=lot_id))


def citation(sheet, field):
    (found,) = [c for c in sheet.citations if c.field == field]
    return found.source


def rows_of(source):
    return [(r.table, r.column, r.value) for r in source.rows]


def full_fake(n_lots=3, **kw):
    return FakeReads(zones=[make_zone()], lots=[make_lot(100 + i) for i in range(n_lots)], **kw)


# ---- fields and citations ---------------------------------------------------------------------------------------

def test_zone_sheet_fields_as_stored():
    zone = make_zone()
    sheet = zone_sheet(FakeReads(zones=[zone], outlines=[ZoneOutline(zone_code=ZONE, status="ok")]))
    for name in ("code", "name_fr", "name_ar", "governorate_id", "area_total", "area_to_develop", "unit_price",
                 "private_price", "price_rate", "created_year", "sanitized", "sanitation_year", "zone_type",
                 "regional_development", "location_status"):
        assert getattr(sheet, name) == getattr(zone, name), name
    assert str(sheet.private_price) == "2.50" and sheet.has_outline is True
    assert sheet.code_meanings == "undocumented" and sheet.config == CONFIG_REF
    assert sheet.data_version.run_id == "r1"


def test_every_sheet_field_has_a_citation():
    expected = {n for n in ZoneSheet.model_fields if n not in sheets.NON_SCALAR_FIELDS}
    assert {"code", "has_outline", "direct_jobs", "lot_count", "outline_ok_count", "location_status"} <= expected
    sheet = zone_sheet(full_fake(outlines=[ZoneOutline(zone_code=ZONE, status="ok")],
                                 indicators=[ZoneIndicator(id=9, zone_code_raw="7", zone_code=ZONE, direct_jobs=40)]))
    fields = [c.field for c in sheet.citations]
    assert len(fields) == len(set(fields)) and set(fields) == expected
    for item in sheet.citations:
        assert bool(item.source.rows) != (item.source.aggregate is not None), item.field
    for name in expected - {"has_outline", "direct_jobs", "lot_count", "outline_ok_count"}:
        assert rows_of(citation(sheet, name)) == [("zones", "code", "7")], name
    assert rows_of(citation(sheet, "has_outline")) == [("zone_outlines", "zone_code", "7")]
    assert rows_of(citation(sheet, "direct_jobs")) == [("zone_indicators", "id", "9")]
    assert sheet.direct_jobs == 40


def test_a_scalar_field_without_a_citation_cannot_be_published(monkeypatch):
    monkeypatch.setattr(sheets, "SCALAR_FIELDS", (*sheets.SCALAR_FIELDS, "new_fact"))
    with pytest.raises(KeyError):
        zone_sheet(full_fake())


def test_absent_outline_and_indicator_cite_a_zero_aggregate():
    sheet = zone_sheet(full_fake())
    assert sheet.has_outline is False and sheet.direct_jobs is None
    for field, table in (("has_outline", "zone_outlines"), ("direct_jobs", "zone_indicators")):
        source = citation(sheet, field)
        assert source.rows == []
        assert source.aggregate.table == table and source.aggregate.count == 0
        assert "zone_code = 7" in source.aggregate.filter


def test_outline_row_cited_whatever_its_status():
    sheet = zone_sheet(full_fake(outlines=[ZoneOutline(zone_code=ZONE, status="invalid")]))
    assert sheet.has_outline is False
    assert rows_of(citation(sheet, "has_outline")) == [("zone_outlines", "zone_code", "7")]


def test_lot_count_lists_rows_up_to_fifty_then_aggregates():
    for n in (3, MAX_LISTED_ROWS):
        sheet = zone_sheet(full_fake(n_lots=n))
        source = citation(sheet, "lot_count")
        assert sheet.lot_count == n and len(source.rows) == n and source.aggregate is None
        assert {r.table for r in source.rows} == {"lots"}
    sheet = zone_sheet(full_fake(n_lots=MAX_LISTED_ROWS + 1))
    source = citation(sheet, "lot_count")
    assert sheet.lot_count == 51 and source.rows == [] and source.aggregate.count == 51
    assert source.aggregate.table == "lots"
    empty = zone_sheet(full_fake(n_lots=0))
    assert empty.lot_count == 0 and citation(empty, "lot_count").aggregate.count == 0


def test_outline_ok_count_cites_exactly_the_counted_outlines():
    lots = [make_lot(1, footprint="ok"), make_lot(2, footprint="ok"), make_lot(3, footprint="invalid"),
            make_lot(4, footprint="missing")]
    sheet = zone_sheet(FakeReads(zones=[make_zone()], lots=lots))
    source = citation(sheet, "outline_ok_count")
    assert sheet.outline_ok_count == 2
    assert rows_of(source) == [("lot_footprints", "lot_id", "1"), ("lot_footprints", "lot_id", "2")]
    none = zone_sheet(FakeReads(zones=[make_zone()], lots=lots[2:]))
    assert none.outline_ok_count == 0 and citation(none, "outline_ok_count").aggregate.count == 0
    many = zone_sheet(FakeReads(zones=[make_zone()], lots=[make_lot(i, footprint="ok") for i in range(60)]))
    assert citation(many, "outline_ok_count").aggregate.count == 60


def test_code_counts_cite_their_lots():
    lots = [make_lot(i, state=3) for i in range(1, 52)] + [make_lot(100, state=1), make_lot(101, state=None)]
    sheet = zone_sheet(FakeReads(zones=[make_zone()], lots=lots))
    by_code = {c.code: c for c in sheet.lots_by_state}
    assert rows_of(by_code[1].source) == [("lots", "lot_id", "100")]
    assert by_code[None].count == 1 and rows_of(by_code[None].source) == [("lots", "lot_id", "101")]
    big = by_code[3]
    assert big.count == 51 and big.source.rows == [] and big.source.aggregate.count == 51
    assert big.source.aggregate.table == "lots" and "state_code = 3" in big.source.aggregate.filter
    for item in sheet.lots_by_state:  # never the zone row alone
        assert all(r.table == "lots" for r in item.source.rows)


def test_lots_by_state_counts_and_none_last():
    lots = [make_lot(1, state=5), make_lot(2, state=None), make_lot(3, state=2), make_lot(4, state=5)]
    sheet = zone_sheet(FakeReads(zones=[make_zone()], lots=lots))
    assert [(c.code, c.count) for c in sheet.lots_by_state] == [(2, 1), (5, 2), (None, 1)]
    assert sum(c.count for c in sheet.lots_by_state) == sheet.lot_count == 4


# ---- lines ------------------------------------------------------------------------------------------------------

def test_services_with_recorded_and_geodesic_distances():
    rows = [svc(12, "zz_invented"), svc(11, "bank"), svc(10, "bank", geodesic=None)]
    sheet = zone_sheet(full_fake(services=rows))
    assert [(s.category, s.sources[0].value) for s in sheet.services] == [("bank", "10"), ("bank", "11"),
                                                                        ("zz_invented", "12")]
    known = sheet.services[1]
    assert known.known_category is True and sheet.services[2].known_category is False
    assert known.recorded.km == Decimal("3.2") and known.recorded.method == "as_recorded"
    assert known.straight_line.km == Decimal("1.23") and known.straight_line.method == "geodesic"
    assert known.straight_line.measured_from == "zone_location"
    assert sheet.services[0].straight_line.status == "unknown"
    assert sheet.services[0].recorded.km == Decimal("3.2")
    expected = proximity.service_facts(rows[1], CONFIG)
    assert (known.recorded, known.straight_line) == expected


def test_zone_services_are_read_in_one_call_from_the_zone():
    fake = full_fake(services=[svc(1)])
    zone_sheet(fake)
    assert fake.service_calls == [("zone", [ZONE], None)]


def test_amenities_kind_units_and_values_as_stored():
    rows = [amenity(20, 6, "5", " kVA/ha ", "Elec ", None, " 12 "), amenity(21, 7, None, "m3/j/ha", None, None, "3.0"),
            amenity(22, 8, None, None, None, None, "bar 4"), amenity(23, 10, None, None, None, None, "1"),
            amenity(24, 11, None, "paires", None, None, "200"), amenity(25, 12, None, None, None, None, "OK"),
            amenity(26, 99, "1", "x", "Z", None, "v")]
    sheet = zone_sheet(full_fake(amenities=rows))
    by_id = {a.amenity_id: a for a in sheet.amenities}
    assert [a.amenity_id for a in sheet.amenities] == [6, 7, 8, 10, 11, 12, 99]
    for amenity_id in (6, 7, 8, 10, 11, 12):
        assert by_id[amenity_id].kind == CONFIG.amenities.kinds[amenity_id]
    assert by_id[99].kind is None
    assert by_id[6].unit == " kVA/ha " and by_id[6].value == " 12 " and by_id[6].distance == Decimal("5")
    assert by_id[7].unit == "m3/j/ha" and by_id[7].value == "3.0" and by_id[7].distance is None
    assert by_id[8].unit is None and by_id[12].value == "OK"


def test_amenity_labels_trimmed_only():
    rows = [amenity(1, 2, label_fr="  Port de Radès  ", label_ar=" ميناء "), amenity(2, 2, label_fr="Port de Rades"),
            amenity(3, 2, label_fr="port de rades"), amenity(4, 2, label_fr="   ", label_ar="")]
    sheet = zone_sheet(full_fake(amenities=rows))
    assert [a.label_fr for a in sheet.amenities] == ["Port de Radès", "Port de Rades", "port de rades", None]
    assert sheet.amenities[0].label_ar == "ميناء" and sheet.amenities[3].label_ar is None
    assert [a.sources[0].value for a in sheet.amenities] == ["1", "2", "3", "4"]


def test_sheet_proximity_matches_zone_proximity():
    rows = [amenity(1, 2, "12"), amenity(2, 2, "5", label_fr="Port B"), amenity(3, 1, None), amenity(4, 6, "9")]
    fake = full_fake(amenities=rows)
    sheet = zone_sheet(fake)
    with service.use_reads(fake), service.use_config(CONFIG, CONFIG_REF):
        direct = proximity.zone_proximity(ZoneProximityInput(zone_code=ZONE))
    assert sheet.proximity == direct.kinds
    assert [k.kind for k in sheet.proximity] == ["port", "airport", "station"]
    station = sheet.proximity[2]  # no station row: a stated zero aggregate
    assert station.unknown_reason == "no_amenity_row" and station.absence_source.aggregate.count == 0
    assert station.absence_source.aggregate.filter == f"zone_amenities with zone_code = {ZONE} and amenity_id = 3"


def test_documents_hide_the_storage_file_name():
    docs = [ZoneDocument(id=5, zone_code=ZONE, doc_type="plan", file_name="/secret/path/a.pdf", original_name="a.pdf"),
            ZoneDocument(id=4, zone_code=ZONE, doc_type="cps", file_name="/secret/b.pdf", original_name=None)]
    sheet = zone_sheet(full_fake(documents=docs))
    assert [(d.doc_type, d.original_name, d.sources[0].value) for d in sheet.documents] == [
        ("cps", None, "4"), ("plan", "a.pdf", "5")]
    assert "secret" not in sheet.model_dump_json()
    assert not hasattr(sheet.documents[0], "file_name")


def test_every_line_cites_its_row():
    fake = full_fake(
        amenities=[amenity(1, 2), amenity(2, 6, None, None, None)],
        services=[svc(31), svc(32, "hotel")],
        documents=[ZoneDocument(id=8, zone_code=ZONE, doc_type="plan", file_name="f", original_name="o")])
    sheet = zone_sheet(fake)
    assert [s.sources for s in sheet.services] == [[RowRef(table="zone_services", column="id", value="31")],
                                                   [RowRef(table="zone_services", column="id", value="32")]]
    assert [a.sources for a in sheet.amenities] == [[RowRef(table="zone_amenities", column="id", value="1")],
                                                    [RowRef(table="zone_amenities", column="id", value="2")]]
    assert sheet.documents[0].sources == [RowRef(table="zone_documents", column="id", value="8")]
    for line in sheet.services:
        for fact in (line.recorded, line.straight_line):
            assert fact.sources


# ---- subjects ---------------------------------------------------------------------------------------------------

def test_hidden_withheld_and_unknown_subjects_refused():
    fake = FakeReads(zones=[make_zone(), make_zone(8, visible=False)],
                     lots=[make_lot(1), make_lot(2, zone_code=8), make_lot(3, zone_code=None),
                           make_lot(4, zone_code=99)])
    with pytest.raises(SubjectNotFound) as hidden:
        zone_sheet(fake, 8)
    assert hidden.value.reason == "zone_hidden"
    with pytest.raises(SubjectNotFound) as missing:
        zone_sheet(fake, 99)
    assert missing.value.reason == "not_found"
    for lot_id, reason in ((2, "zone_hidden"), (3, "zone_withheld"), (4, "zone_unknown"), (404, "not_found")):
        with pytest.raises(SubjectNotFound) as caught:
            lot_sheet(fake, lot_id)
        assert caught.value.reason == reason
    assert lot_sheet(fake, 1).lot.lot_id == 1


def test_lot_sheet_measures_services_from_the_lot_centroid():
    lot = make_lot(100, footprint="ok")
    zone_rows = [svc(1, geodesic=5000)]
    lot_rows = [svc(2, "bank", kind="lot", subject_id=100, geodesic=2000), svc(1, "bank", kind="lot", subject_id=100,
                                                                              geodesic=3000)]
    fake = FakeReads(zones=[make_zone()], lots=[lot], services=zone_rows, lot_services=lot_rows)
    sheet = lot_sheet(fake, 100)
    assert ("lot", [100], None) in fake.service_calls
    assert [s.sources[0].value for s in sheet.services] == ["1", "2"]
    assert [s.straight_line.km for s in sheet.services] == [Decimal("3.00"), Decimal("2.00")]
    assert {s.straight_line.measured_from for s in sheet.services} == {"lot_centroid"}
    assert sheet.zone.services[0].straight_line.measured_from == "zone_location"
    assert sheet.zone.services[0].straight_line.km == Decimal("5.00")
    assert sheet.lot.lot_id == 100 and sheet.lot.zone_code == ZONE
    assert sheet.zone.code == ZONE and sheet.data_version == sheet.zone.data_version
    cited = {(r.table, r.value) for r in sheet.services[0].straight_line.sources}
    assert ("lot_footprints", "100") in cited and ("lots", "100") in cited
