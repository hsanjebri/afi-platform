"""The map reads of #198 on invented rows: visibility, centre, footprints, refusals and citations."""
from datetime import datetime

import pytest

from modules.dalila_data.contract import EXPOSED_TABLES, ZoneOutline
from modules.dalila_tools import map_views
from modules.dalila_tools import models as m
from modules.dalila_tools.models import DataChanged, DataNotImported, LotDetail, RowRef, SubjectNotFound, ZoneLots
from modules.dalila_tools.tests.map_helpers import INSIDE, SQUARE, fake_reads, fake_world, make_lot, make_zone

ZONE = 1
HIDDEN = 2
UNKNOWN = 99
LOT = 10


def _walk(value, path=""):
    yield path, value
    if isinstance(value, m.BaseModel):
        for name in type(value).model_fields:
            yield from _walk(getattr(value, name), f"{path}.{name}")
    elif isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            yield from _walk(item, f"{path}[{i}]")


def _cited_tables(result) -> set[str]:
    return {value.table for _path, value in _walk(result) if isinstance(value, RowRef)}


# ---- markers ----------------------------------------------------------------------------------------------------

def test_zone_markers_lists_visible_zones_only():
    with fake_reads(zones=[make_zone(3), make_zone(1), make_zone(HIDDEN, visible=False)]) as fake:
        markers = map_views.zone_markers()
    assert [marker.code for marker in markers.zones] == [1, 3]
    assert markers.data_version.run_id == "r1"
    assert fake.list_zones_calls == [True]
    for marker in markers.zones:
        assert [(ref.table, ref.column, ref.value) for ref in marker.sources] == [("zones", "code", str(marker.code))]


@pytest.mark.parametrize("status", ["ok", "invalid", "missing", "unparsable"])
def test_centre_only_when_location_status_ok(status):
    with fake_reads(zones=[make_zone(1, location=INSIDE, location_status=status)]):
        marker = map_views.zone_markers().zones[0]
    assert marker.centre_status == status
    assert (marker.centre == INSIDE) is (status == "ok")


def test_centre_none_when_status_ok_but_point_missing():
    with fake_reads(zones=[make_zone(1, location=None, location_status="ok")]):
        marker = map_views.zone_markers().zones[0]
    assert marker.centre is None and marker.centre_status == "ok"


# ---- one zone ---------------------------------------------------------------------------------------------------

def test_zone_map_hidden_zone_refused():
    with fake_reads(**fake_world()) as fake:
        with pytest.raises(SubjectNotFound) as error:
            map_views.zone_map(HIDDEN)
    assert error.value.reason == "zone_hidden"
    assert fake.outline_calls == [] and fake.footprint_calls == []  # nothing is read before the visibility check


def test_zone_map_unknown_zone_refused():
    with fake_reads(**fake_world()):
        with pytest.raises(SubjectNotFound) as error:
            map_views.zone_map(UNKNOWN)
    assert error.value.reason == "not_found"


def test_zone_lots_hidden_zone_refused():
    with fake_reads(**fake_world()) as fake:
        with pytest.raises(SubjectNotFound) as error:
            map_views.zone_lots(HIDDEN)
    assert error.value.reason == "zone_hidden"
    assert fake.footprint_calls == []


def test_zone_lots_unknown_zone_refused():
    with fake_reads(**fake_world()):
        with pytest.raises(SubjectNotFound) as error:
            map_views.zone_lots(UNKNOWN)
    assert error.value.reason == "not_found"


def test_zone_map_carries_the_outline_sheet_and_one_version():
    with fake_reads(**fake_world()):
        zone_map = map_views.zone_map(ZONE)
    assert zone_map.outline.status == "ok" and zone_map.outline.geometry == SQUARE
    assert zone_map.outline.sources[0].table == "zone_outlines"
    assert zone_map.sheet.code == ZONE and zone_map.sheet.data_version == zone_map.data_version
    assert zone_map.data_version.run_id == "r1"
    assert zone_map.sheet.lot_count == 2  # lots 10 and 11; 13 has no zone, 12 is in zone 2


def test_zone_map_outline_none_and_statuses():
    with fake_reads(zones=[make_zone(1)], lots=[]):
        assert map_views.zone_map(ZONE).outline is None
    outline = ZoneOutline(zone_code=ZONE, status="unparsable", geometry=SQUARE)  # a geometry for a bad status
    with fake_reads(zones=[make_zone(1)], lots=[], outlines=[outline]):
        shape = map_views.zone_map(ZONE).outline
    assert shape.status == "unparsable" and shape.geometry is None


# ---- lots of a zone ---------------------------------------------------------------------------------------------

def test_zone_lots_footprint_join():
    with fake_reads(**fake_world()):
        result = map_views.zone_lots(ZONE)
    assert isinstance(result, ZoneLots) and result.zone_code == ZONE
    assert [lot.lot_id for lot in result.lots] == [10, 11]  # lot 12 sits in another zone, lot 13 has none
    assert [len(lot.footprints) for lot in result.lots] == [2, 1]
    assert all(footprint.geometry == SQUARE for lot in result.lots for footprint in lot.footprints)
    assert [footprint.sources[0].value for footprint in result.lots[0].footprints] == ["A1", "A2"]
    assert len(result.unmatched_footprints) == 1
    assert result.unmatched_footprints[0].sources[0].value == "5"
    # every footprint of the zone is accounted for, once
    assert sum(len(lot.footprints) for lot in result.lots) + len(result.unmatched_footprints) == 4
    assert result.data_version.run_id == "r1"


def test_zone_lots_state_code_stays_raw():
    with fake_reads(zones=[make_zone(1)], lots=[make_lot(10, number="A1", state=7, footprint="ok")]):
        lot = map_views.zone_lots(ZONE).lots[0]
    assert lot.state_code == 7 and lot.code_meanings == "undocumented"
    assert [(ref.table, ref.column, ref.value) for ref in lot.sources] == [("lots", "lot_id", "10")]


# ---- one lot ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("lot_id", "reason"), [
    (999, "not_found"), (13, "zone_withheld"), (14, "zone_unknown"), (12, "zone_hidden"),
])
def test_lot_detail_refusals(lot_id, reason):
    with fake_reads(**fake_world()):
        with pytest.raises(SubjectNotFound) as error:
            map_views.lot_detail(lot_id)
    assert error.value.reason == reason


def test_lot_detail_proximity_scope_is_zone():
    with fake_reads(**fake_world()):
        detail = map_views.lot_detail(LOT)
    assert isinstance(detail, LotDetail)
    assert detail.sheet.lot.lot_id == LOT
    assert detail.proximity.subject_kind == "lot" and detail.proximity.subject_id == LOT
    assert detail.proximity.zone_code == ZONE and detail.proximity.scope == "zone"
    assert detail.sheet.data_version == detail.proximity.data_version == detail.data_version
    assert detail.data_version.run_id == "r1"


def test_lot_detail_retries_once_when_the_versions_differ():
    # each attempt reads the version twice per sheet: sheet "s" then proximity "p"; the second attempt agrees on "q"
    with fake_reads(**fake_world(), run_ids=["s", "s", "p", "p", "q", "q", "q", "q"]) as fake:
        detail = map_views.lot_detail(LOT)
    assert detail.sheet.data_version.run_id == detail.proximity.data_version.run_id == "q"
    assert detail.data_version.run_id == "q"
    assert fake.import_calls == 8  # two version reads for the sheet and two for proximity, on two attempts


def test_lot_detail_raises_data_changed_when_the_versions_differ_twice():
    with fake_reads(**fake_world(), run_ids=["s", "s", "p", "p", "q", "q", "r", "r"]) as fake:
        with pytest.raises(DataChanged):
            map_views.lot_detail(LOT)
    assert fake.import_calls == 8  # exactly one retry, never a third attempt


def test_lot_detail_never_walks_a_hidden_zone():
    with fake_reads(**fake_world()) as fake:
        with pytest.raises(SubjectNotFound):
            map_views.lot_detail(12)
    assert fake.footprint_calls == [] and fake.services == []


# ---- version and citations --------------------------------------------------------------------------------------

MAP_READS = {
    "zone_markers": lambda: map_views.zone_markers(),
    "zone_map": lambda: map_views.zone_map(ZONE),
    "zone_lots": lambda: map_views.zone_lots(ZONE),
    "lot_detail": lambda: map_views.lot_detail(LOT),
}


@pytest.mark.parametrize("name", sorted(MAP_READS))
def test_every_map_read_raises_data_not_imported(name):
    with fake_reads(imported=False, zones=[], lots=[]):
        with pytest.raises(DataNotImported):
            MAP_READS[name]()


@pytest.mark.parametrize("name", sorted(MAP_READS))
def test_map_sources_cite_exposed_tables_only(name):
    with fake_reads(**fake_world()):
        result = MAP_READS[name]()
    tables = _cited_tables(result)
    assert tables and tables <= EXPOSED_TABLES, (name, tables)
    assert isinstance(result.data_version.finished_at, datetime)
