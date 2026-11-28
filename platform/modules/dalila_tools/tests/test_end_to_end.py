"""Every tool on the synthetic Dalila data in a migrated temporary database; no SQL here."""
import pytest

from kernel import migrations
from kernel.db import db_available
from kernel.testing import configured_database, guarded_engine, temporary_database
from modules.dalila_data import contract as data
from modules.dalila_tools import contract, service
from modules.dalila_tools import models as m

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

HOLDER_WORDS = {"holder", "promoter", "project", "file_ref", "contract_ref", "session_id", "promoteur_id", "question",
                "answer", "file_name", "lot_holders"}
ZONE = 1
LOT = 1


@pytest.fixture(scope="module")
def world():
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            migrations.upgrade(engine=engine)
            report = data.load_synthetic(engine)
        finally:
            engine.dispose()
        cfg, ref = service.config()
        services = cfg.services.model_copy(update={
            "categories": sorted({*cfg.services.categories, "school", "hospital", "port"}),
            "plausibility_box": cfg.services.plausibility_box.model_copy(
                update={"min_lon": -1.0, "max_lon": 3.0, "min_lat": -1.0, "max_lat": 3.0})})
        with configured_database(url), service.use_config(cfg.model_copy(update={"services": services}), ref):
            yield report


def _calls():
    return {
        "search_lots": lambda: contract.search_lots(),
        "group_lots": lambda: contract.group_lots(by="zone"),
        "zone_proximity": lambda: contract.zone_proximity(zone_code=ZONE),
        "lot_proximity": lambda: contract.lot_proximity(lot_id=LOT),
        "rank_lots": lambda: contract.rank_lots(zone_code=ZONE, requested_area=400),
        "zone_sheet": lambda: contract.zone_sheet(zone_code=ZONE),
        "lot_sheet": lambda: contract.lot_sheet(lot_id=LOT),
        "check_incentives": lambda: contract.check_incentives(zone_code=ZONE),
        "qualify_project": lambda: contract.qualify_project(zone_code=ZONE),
    }


def _walk(value, path=""):
    """Every (path, value) of a result, models, lists and dicts included."""
    yield path, value
    if isinstance(value, m.BaseModel):
        for name in type(value).model_fields:
            yield from _walk(getattr(value, name), f"{path}.{name}")
    elif isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            yield from _walk(item, f"{path}[{i}]")


def _cited(result) -> int:
    count = 0
    for _path, value in _walk(result):
        if isinstance(value, m.RowRef):
            count += 1
        elif isinstance(value, m.AggregateRef):
            count += 1
    return count


def test_every_tool_runs_on_the_synthetic_data(world):
    cfg_ref = service.config()[1]
    assert {t.name for t in contract.TOOLS} == set(_calls())
    for tool in contract.TOOLS:
        result = _calls()[tool.name]()
        assert isinstance(result, tool.output_model), tool.name
        version = result.data_version
        assert version is not None, tool.name
        assert version.run_id == world.run_id and version.content_digest == world.content_sha256 and version.finished_at == world.finished_at, tool.name
        if hasattr(result, "config"):
            assert result.config == cfg_ref, tool.name
        else:  # the catalogue tools carry the reference of the catalogue file instead
            assert isinstance(result.catalogue, m.ConfigRef), tool.name
        assert _cited(result) > 0, tool.name


def test_no_result_carries_a_holder_or_conversation_field(world):
    for tool in contract.TOOLS:
        result = _calls()[tool.name]()
        for path, _value in _walk(result):
            last = path.rsplit(".", 1)[-1].split("[")[0].lower()
            assert last not in HOLDER_WORDS and "holder" not in last and "chatbot" not in last, (tool.name, path)
        text = result.model_dump_json()
        assert '"lot_holders"' not in text and "chatbot" not in text, tool.name


def test_search_and_grouping_agree_and_cite_lots(world):
    found = contract.search_lots()
    grouping = contract.group_lots(by="zone")
    assert found.total >= 1 and found.returned == len(found.lots)
    assert grouping.total_lots == found.total
    assert sum(g.lot_count for g in grouping.groups) == found.total
    for lot in found.lots:
        assert lot.sources and all(r.table in ("lots", "zones", "lot_footprints") for r in lot.sources)
    for group in grouping.groups:
        assert group.source.rows or group.source.aggregate is not None


def test_zone_proximity_on_the_zone_with_airport_and_station_rows(world):
    result = contract.zone_proximity(zone_code=ZONE)
    kinds = {k.kind: k for k in result.kinds}
    assert [k.kind for k in result.kinds] == ["port", "airport", "station"]
    for kind in ("airport", "station"):
        facility = kinds[kind].facilities[0]
        assert facility.distance.status == "known" and facility.distance.method == "as_recorded"
        assert facility.distance.sources and kinds[kind].sources
        assert kinds[kind].nearest_km == facility.distance.km
    assert kinds["port"].facilities == [] and kinds["port"].unknown_reason == "no_amenity_row"
    assert result.scope == "zone"
    lot_result = contract.lot_proximity(lot_id=LOT)
    assert lot_result.zone_code == ZONE and lot_result.scope == "zone" and lot_result.subject_kind == "lot"


def test_zone_sheet_has_a_known_geodesic_fact(world):
    sheet = contract.zone_sheet(zone_code=ZONE)
    geodesic = [line.straight_line for line in sheet.services if line.straight_line.status == "known"]
    assert geodesic and all(f.method == "geodesic" and f.measured_from == "zone_location" for f in geodesic)
    assert all(f.sources for f in geodesic)
    assert {c.field for c in sheet.citations}
    assert all(c.source.rows or c.source.aggregate is not None for c in sheet.citations)


def test_catalogue_tools_say_no_written_source(world):
    for result in (contract.check_incentives(zone_code=ZONE), contract.qualify_project(zone_code=ZONE)):
        assert result.empty_reason == "no_written_source" and result.evaluations == []
        assert result.sources and result.data_version is not None


def test_map_reads_on_synthetic_data(world):
    markers = contract.zone_markers()
    assert [marker.code for marker in markers.zones] == [1, 3, 4, 5, 7, 8]  # zones 2 and 6 are hidden
    by_code = {marker.code: marker for marker in markers.zones}
    assert by_code[1].centre is not None and by_code[1].centre_status == "ok"
    assert (by_code[3].centre, by_code[3].centre_status) == (None, "missing")
    assert (by_code[4].centre, by_code[4].centre_status) == (None, "unparsable")
    assert markers.data_version.run_id == world.run_id

    zone_map = contract.zone_map(zone_code=ZONE)
    assert zone_map.outline is not None and zone_map.outline.status == "ok"
    assert zone_map.outline.geometry["type"] == "MultiPolygon"
    assert zone_map.sheet.code == ZONE and zone_map.sheet.data_version == zone_map.data_version

    lots = contract.zone_lots(zone_code=ZONE)
    by_lot = {lot.lot_id: lot for lot in lots.lots}
    assert len(by_lot) == 8  # lots 1, 2, 7, 8, 9, 10, 11, 12
    assert [len(by_lot[lot_id].footprints) for lot_id in (1, 2, 11, 12)] == [1, 1, 0, 0]
    assert [lot.state_code for lot in lots.lots] == [2] * 8
    assert all(lot.code_meanings == "undocumented" for lot in lots.lots)
    assert [shape.sources[0].value for shape in lots.unmatched_footprints] == ["5"]
    assert sum(len(lot.footprints) for lot in lots.lots) + len(lots.unmatched_footprints) == 7

    empty = contract.zone_lots(zone_code=3)
    assert empty.lots == []
    assert [shape.sources[0].value for shape in empty.unmatched_footprints] == ["Z9"]

    detail = contract.lot_detail(lot_id=LOT)
    assert detail.proximity.scope == "zone" and detail.proximity.zone_code == ZONE
    assert detail.data_version == detail.sheet.data_version == detail.proximity.data_version
    assert detail.data_version.run_id == world.run_id
