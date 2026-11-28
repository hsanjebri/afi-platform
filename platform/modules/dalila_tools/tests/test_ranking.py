import itertools
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from modules.dalila_data.contract import ImportReport, Lot, LotSearch, Zone, ZoneAmenity
from modules.dalila_tools import proximity, ranking, search, service
from modules.dalila_tools.config import ToolsConfig
from modules.dalila_tools.models import MAX_LISTED_ROWS, KindProximity, RankingInput

D = Decimal
FINISHED = datetime(2026, 1, 1, tzinfo=timezone.utc)
AIRPORT, PORT, STATION = 1, 2, 3  # the shipped mapping, checked below


def _zone(code, visible=True):
    return Zone(code=code, name_fr=f"Zone {code}", name_ar=f"م {code}", visible=visible, sanitized=False,
                location_status="missing", has_outline=False)


def _lot(lot_id, zone_code, lot_number="A", area=100):
    return Lot(lot_id=lot_id, zone_code_raw=str(zone_code), zone_code=zone_code, lot_number=lot_number,
               area_subdivided=area, footprint_status="missing")


def _row(row_id, zone_code, amenity_id, distance, unit="km"):
    return ZoneAmenity(id=row_id, zone_code=zone_code, amenity_id=amenity_id, label_fr=f"Site {row_id}",
                       distance=None if distance is None else D(str(distance)), unit=unit)


class FakeReads:
    """In-memory dalila_data: returns the lots in reverse order (the tool must sort), counts amenity reads."""

    def __init__(self, lots, zones, amenities=(), excluded=None):
        self.lots, self.zones, self.amenities, self.excluded = lots, zones, list(amenities), excluded or {}
        self.amenity_calls = []

    def last_import(self):
        return ImportReport(run_id="run-1", finished_at=FINISHED, content_sha256="digest-1", rows={}, issues={})

    def list_zones(self, *, visible_only=False):
        return [z for z in self.zones if z.visible or not visible_only]

    def search_lots(self, filter, *, limit=None):
        visible = {z.code for z in self.zones if z.visible}
        kept = [lot for lot in self.lots if lot.zone_code in visible
                and (filter.zone_codes is None or lot.zone_code in filter.zone_codes)]
        return LotSearch(lots=list(reversed(kept)), total=len(kept), excluded=self.excluded)

    def list_zone_amenities(self, zone_codes, amenity_ids=None):
        self.amenity_calls.append((list(zone_codes), None if amenity_ids is None else list(amenity_ids)))
        return [r for r in self.amenities if r.zone_code in zone_codes
                and (amenity_ids is None or r.amenity_id in amenity_ids)]


@pytest.fixture
def cfg():
    return service.config()[0]


def _config_with(weights, base=None):
    """The shipped configuration with other weights (strings: the loader refuses floats)."""
    base = base or service.config()[0]
    data = base.model_dump(mode="json")
    for name, weight in zip(("area_fit", "port", "airport", "station"), weights):
        data["ranking"]["criteria"][name]["weight"] = weight
    return ToolsConfig.model_validate(data)


def _facts(cfg, area=100, lot_id=1, zone_code=1):
    return search.lot_facts(_lot(lot_id, zone_code, area=area), _zone(zone_code), cfg)


def _kinds(cfg, rows):
    return {k: proximity.kind_proximity(rows, k, cfg, zone_code=1) for k in ("port", "airport", "station")}


def _part(parts, name):
    return next(p for p in parts if p.criterion == name)


def test_shipped_mapping_is_the_one_these_tests_assume(cfg):
    assert (cfg.amenities.amenity_id_for("airport"), cfg.amenities.amenity_id_for("port"),
            cfg.amenities.amenity_id_for("station")) == (AIRPORT, PORT, STATION)


# ---- criteria ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("lot_area, expected", [
    (100, D("1")), (200, D("0.5")), (50, D("0.5")), (300, D("0.3333")), (10, D("0.1")), (1, D("0.01")),
])
def test_area_fit_boundaries(cfg, lot_area, expected):
    _, _, parts = ranking.score(_facts(cfg, area=lot_area), {}, 100, cfg)
    part = _part(parts, "area_fit")
    assert (part.status, part.sub_score) == ("scored", expected)
    assert part.raw_value == D(lot_area)
    assert part.contribution == expected * cfg.ranking.criteria.area_fit.weight


def test_area_fit_rounds_down_not_to_nearest(cfg):
    # 2/3 is 0.66666...: rounding to nearest would give 0.6667
    _, _, parts = ranking.score(_facts(cfg, area=3), {}, 2, cfg)
    assert _part(parts, "area_fit").sub_score == D("0.6666")


@pytest.mark.parametrize("lot_area", [None, 0])
def test_area_fit_unknown_without_a_usable_lot_area(cfg, lot_area):
    total, maximum, parts = ranking.score(_facts(cfg, area=lot_area), {}, 100, cfg)
    part = _part(parts, "area_fit")
    assert (part.status, part.sub_score, part.contribution) == ("unknown", 0, 0)
    assert part.raw_value is None
    assert [(s.table, s.column, s.value) for s in part.sources] == [("lots", "lot_id", "1")]
    assert part.weight == cfg.ranking.criteria.area_fit.weight
    assert maximum == D("1.0")  # an unknown criterion stays in max_score


def test_area_fit_not_requested_is_out_of_max_score(cfg):
    total, maximum, parts = ranking.score(_facts(cfg), {}, None, cfg)
    part = _part(parts, "area_fit")
    assert (part.status, part.contribution, part.sources) == ("not_requested", 0, [])
    assert maximum == D("0.6")  # 0.2 x 3 distance criteria


def test_non_positive_requested_area_refused(cfg):
    with pytest.raises(ValueError):
        ranking.score(_facts(cfg), {}, 0, cfg)


@pytest.mark.parametrize("name, amenity_id, max_km", [("port", PORT, "100"), ("airport", AIRPORT, "150"),
                                                       ("station", STATION, "50")])
@pytest.mark.parametrize("fraction, expected", [
    (D("0"), D("1")), (D("1"), D("0")), (D("1.5"), D("0")), (D("0.25"), D("0.75")), (D("1") / D("3"), D("0.6666")),
])
def test_distance_boundaries(cfg, name, amenity_id, max_km, fraction, expected):
    assert getattr(cfg.ranking.criteria, name).max_km == D(max_km)
    km = D(max_km) * fraction
    rows = [_row(1, 1, amenity_id, km)]
    _, _, parts = ranking.score(_facts(cfg), _kinds(cfg, rows), None, cfg)
    part = _part(parts, name)
    assert (part.status, part.sub_score, part.raw_value, part.distance_method) == (
        "scored", expected, km, "as_recorded")


def test_nearest_known_facility_is_used(cfg):
    rows = [_row(10, 1, AIRPORT, 80), _row(11, 1, AIRPORT, 30), _row(12, 1, AIRPORT, 5, unit="m")]
    _, _, parts = ranking.score(_facts(cfg), _kinds(cfg, rows), None, cfg)
    part = _part(parts, "airport")
    assert part.raw_value == D("30") and part.distance_method == "as_recorded"
    assert [(r.table, r.value) for r in part.sources] == [("zone_amenities", "11")]
    only_bad = [_row(20, 1, AIRPORT, 5, unit="m")]
    _, _, parts = ranking.score(_facts(cfg), _kinds(cfg, only_bad), None, cfg)
    part = _part(parts, "airport")
    assert (part.status, part.raw_value, part.distance_method, part.contribution) == ("unknown", None, None, 0)


def test_unknown_contributes_zero(cfg):
    rows = [_row(1, 1, PORT, 0)]  # port known and perfect; airport and station have no row
    total, maximum, parts = ranking.score(_facts(cfg, area=None), _kinds(cfg, rows), 10, cfg)
    assert [p.status for p in parts] == ["unknown", "scored", "unknown", "unknown"]
    assert [p.contribution for p in parts] == [0, D("0.2"), 0, 0]
    assert total == D("0.2") and maximum == D("1.0")  # the weight of unknown criteria is not renormalised away


def test_weight_zero_is_not_requested(cfg):
    weighted = _config_with(["0.4", "0", "0.2", "0.2"])
    rows = [_row(1, 1, PORT, 0)]
    total, maximum, parts = ranking.score(_facts(weighted), _kinds(weighted, rows), 100, weighted)
    part = _part(parts, "port")
    assert (part.status, part.contribution, part.sources) == ("not_requested", 0, [])
    assert maximum == D("0.8")
    zero_area = _config_with(["0", "0.4", "0.2", "0.2"])
    _, _, parts = ranking.score(_facts(zero_area), {}, 100, zero_area)
    assert _part(parts, "area_fit").status == "not_requested"


# ---- arithmetic -------------------------------------------------------------------------------------------------

def test_score_is_sum_of_contributions(cfg):
    weighted = _config_with(["0.3333", "0.3333", "0.3333", "0.0001"])
    # area 6666/10000 -> 0.6666; port d = 100/3 -> 0.6666; airport d = 0.5 * 150 -> 0.5; station unknown
    rows = [_row(1, 1, PORT, D(100) / D(3)), _row(2, 1, AIRPORT, 75)]
    total, _, parts = ranking.score(_facts(weighted, area=10000), _kinds(weighted, rows), 6666, weighted)
    assert parts[0].contribution == D("0.6666") * D("0.3333") == D("0.22217778")  # not rounded
    assert parts[2].contribution == D("0.5") * D("0.3333")
    assert total == sum((p.contribution for p in parts), D(0))
    assert total == D("0.22217778") + D("0.22217778") + D("0.16665")


def test_score_never_exceeds_max_score_at_boundary_weights(cfg):
    weighted = _config_with(["0.3333", "0.3333", "0.3333", "0.0001"])
    perfect = [_row(1, 1, PORT, 0), _row(2, 1, AIRPORT, 0), _row(3, 1, STATION, 0)]
    total, maximum, _ = ranking.score(_facts(weighted, area=500), _kinds(weighted, perfect), 500, weighted)
    assert total == maximum == D("1.0000")
    # sub-scores 0.9999: area 9999/10000, distances 0.01 km of 100/150/50
    near = [_row(1, 1, PORT, "0.01"), _row(2, 1, AIRPORT, "0.015"), _row(3, 1, STATION, "0.005")]
    total, maximum, parts = ranking.score(_facts(weighted, area=10000), _kinds(weighted, near), 9999, weighted)
    assert [p.sub_score for p in parts] == [D("0.9999")] * 4
    assert total < maximum and maximum == D("1.0000")


_GRID = [D(s) for s in ("0", "0.3333", "0.6666", "0.9999", "1")]


def _rows_for(cfg, subs):
    """Rows whose recorded distance gives each sub-score exactly (d = max_km x (1 - sub))."""
    rows = []
    for i, (name, amenity_id) in enumerate((("port", PORT), ("airport", AIRPORT), ("station", STATION)), start=1):
        max_km = getattr(cfg.ranking.criteria, name).max_km
        rows.append(_row(i, 1, amenity_id, max_km * (1 - subs[i])))
    return rows


@pytest.mark.parametrize("weights", [
    ["0.4", "0.2", "0.2", "0.2"], ["0.3333", "0.3333", "0.3333", "0.0001"], ["0.0001", "0.0001", "0.0001", "0.9997"],
])
def test_score_never_exceeds_max_score_over_a_grid(cfg, weights):
    weighted = _config_with(weights)
    seen = 0
    for subs in itertools.product(_GRID, repeat=4):
        area = 10 ** 6 if subs[0] == 0 else 10000
        requested = 1 if subs[0] == 0 else int(subs[0] * 10000)
        total, maximum, parts = ranking.score(_facts(weighted, area=area), _kinds(weighted, _rows_for(weighted, subs)),
                                              requested, weighted)
        assert [p.sub_score for p in parts] == list(subs)
        assert total <= maximum
        assert total == sum((p.contribution for p in parts), D(0))
        seen += 1
    assert seen == 625


# ---- the tool ---------------------------------------------------------------------------------------------------

def _run(fake, **query):
    with service.use_reads(fake):
        return ranking.rank_lots(RankingInput(**query))


def test_amenities_read_once_for_all_candidates(cfg):
    zones = [_zone(1), _zone(2), _zone(3)]
    lots = [_lot(i, 1 + i % 3) for i in range(1, 10)]
    fake = FakeReads(lots, zones, [_row(1, 1, PORT, 10), _row(2, 3, AIRPORT, 20)])
    _run(fake)
    assert len(fake.amenity_calls) == 1  # one call for all candidates
    codes, ids = fake.amenity_calls[0]
    assert (codes, sorted(ids)) == ([1, 2, 3], [AIRPORT, PORT, STATION])  # distinct zones, the three ids


def test_no_candidates_reads_no_amenities(cfg):
    fake = FakeReads([], [_zone(1)])
    result = _run(fake)
    assert (result.ranked, result.candidates, fake.amenity_calls) == ([], 0, [])
    assert result.candidates_source.aggregate.count == 0


def test_ties_broken_by_zone_lot_number_lot_id(cfg):
    zones = [_zone(1), _zone(2)]
    lots = [_lot(5, 2, "A"), _lot(9, 1, None), _lot(3, 1, "B"), _lot(8, 1, "A"), _lot(7, 1, "A"),
            _lot(11, 1, "10"), _lot(12, 1, "9")]
    result = _run(FakeReads(lots, zones), top=20)
    assert {r.score for r in result.ranked} == {D(0)}  # every score is equal
    assert [r.lot.lot_id for r in result.ranked] == [11, 12, 7, 8, 3, 9, 5]
    assert [r.rank for r in result.ranked] == [1, 2, 3, 4, 5, 6, 7]


def test_better_score_ranks_first_whatever_the_zone(cfg):
    zones = [_zone(1), _zone(2)]
    fake = FakeReads([_lot(1, 1), _lot(2, 2)], zones, [_row(1, 2, PORT, 0)])
    result = _run(fake)
    assert [r.lot.lot_id for r in result.ranked] == [2, 1]
    assert result.ranked[0].score > result.ranked[1].score


def test_same_input_same_output(cfg):
    zones = [_zone(1), _zone(2)]
    lots = [_lot(i, 1 + i % 2, str(i), area=50 * i) for i in range(1, 8)]
    amenities = [_row(1, 1, PORT, 30), _row(2, 2, STATION, 12), _row(3, 2, AIRPORT, 99)]
    one = _run(FakeReads(lots, zones, amenities), requested_area=200, top=5)
    two = _run(FakeReads(lots, zones, amenities), requested_area=200, top=5)
    assert one == two


def test_top_default_max_and_bounds(cfg):
    zones = [_zone(1)]
    lots = [_lot(i, 1, str(i)) for i in range(1, 40)]
    assert len(_run(FakeReads(lots, zones)).ranked) == cfg.ranking.default_top
    assert len(_run(FakeReads(lots, zones), top=cfg.ranking.max_top).ranked) == cfg.ranking.max_top
    assert len(_run(FakeReads(lots[:2], zones), top=cfg.ranking.max_top).ranked) == 2
    fake = FakeReads(lots, zones)
    for bad in (cfg.ranking.max_top + 1, 0, -1):
        with pytest.raises(ValueError):
            _run(fake, top=bad) if bad > 0 else ranking_with(fake, RankingInput.model_construct(top=bad))
    assert fake.amenity_calls == []  # refused before any read


def ranking_with(fake, query):
    with service.use_reads(fake):
        return ranking.rank_lots(query)


def test_bad_inputs_refused_before_reading(cfg):
    fake = FakeReads([_lot(1, 1)], [_zone(1)])
    for query in (RankingInput.model_construct(requested_area=0), RankingInput(min_area=5, max_area=1)):
        with pytest.raises(ValueError):
            ranking_with(fake, query)
    assert fake.amenity_calls == []


def test_each_part_cites_its_rows(cfg):
    zones = [_zone(1), _zone(2)]
    fake = FakeReads([_lot(1, 1, area=100), _lot(2, 2, area=100)], zones,
                     [_row(10, 1, PORT, 20), _row(11, 1, PORT, 5), _row(12, 2, AIRPORT, 5, unit="m")])
    by_lot = {r.lot.lot_id: r for r in _run(fake, requested_area=100, top=5).ranked}
    refs = lambda part: [(s.table, s.column, s.value) for s in part.sources]  # noqa: E731
    first = by_lot[1]
    assert refs(_part(first.parts, "area_fit")) == [("lots", "lot_id", "1")]
    assert refs(_part(first.parts, "port")) == [("zone_amenities", "id", "11")]  # the row whose distance was used
    airport = _part(first.parts, "airport")  # no row for it: the stated zero aggregate, not the zone row
    assert refs(airport) == [] and airport.absence_source.aggregate.count == 0
    assert airport.absence_source.aggregate.filter == f"zone_amenities with zone_code = 1 and amenity_id = {AIRPORT}"
    assert _part(first.parts, "port").absence_source is None
    second = by_lot[2]
    assert refs(_part(second.parts, "airport")) == [("zone_amenities", "id", "12")]  # unknown unit: the row examined
    for ranked in by_lot.values():
        for part in ranked.parts:
            assert part.sources or part.absence_source, part.criterion  # every requested criterion cites something


def test_unknown_distance_without_mapping_cites_nothing(cfg):
    no_port = ToolsConfig.model_validate({
        **cfg.model_dump(mode="json"),
        "amenities": {**cfg.model_dump(mode="json")["amenities"],
                      "kinds": {k: v for k, v in cfg.amenities.kinds.items() if v != "port"}}})
    fake = FakeReads([_lot(1, 1)], [_zone(1)])
    with service.use_reads(fake), service.use_config(no_port, service.config()[1]):
        result = ranking.rank_lots(RankingInput(requested_area=100))
    port = _part(result.ranked[0].parts, "port")
    assert port.status == "unknown" and port.sources == [] and port.absence_source is None


def test_candidates_cite_their_rows(cfg):
    zones = [_zone(1)]
    few = _run(FakeReads([_lot(i, 1, str(i)) for i in (4, 5, 6)], zones, excluded={"zone_hidden": 2}))
    assert few.candidates == 3
    assert sorted(r.value for r in few.candidates_source.rows) == ["4", "5", "6"]
    assert few.candidates_source.aggregate is None
    assert [(e.reason, e.count, e.source.aggregate.count) for e in few.excluded] == [("zone_hidden", 2, 2)]
    edge = _run(FakeReads([_lot(i, 1, str(i)) for i in range(MAX_LISTED_ROWS)], zones))
    assert len(edge.candidates_source.rows) == MAX_LISTED_ROWS
    many = _run(FakeReads([_lot(i, 1, str(i)) for i in range(MAX_LISTED_ROWS + 1)], zones))
    assert many.candidates == MAX_LISTED_ROWS + 1
    assert many.candidates_source.rows == []
    assert many.candidates_source.aggregate.count == MAX_LISTED_ROWS + 1
    assert many.candidates_source.aggregate.table == "lots"
    assert many.candidates_source.aggregate.filter == "lots matching no filter"
    filtered = _run(FakeReads([_lot(i, 1, str(i)) for i in range(MAX_LISTED_ROWS + 1)], zones), zone_code=1, min_area=5)
    assert filtered.candidates_source.aggregate.filter == "lots matching zone_code = 1 and min_area = 5"


def test_config_ref_marks_to_confirm(cfg):
    result = _run(FakeReads([_lot(1, 1)], [_zone(1)]))
    assert result.config == service.config()[1]
    assert result.config.status == "to_confirm"
    assert result.data_version.run_id == "run-1"
    assert result.code_meanings == "undocumented"
    assert result.tie_break == ranking.TIE_BREAK


def test_score_never_exceeds_max_score_through_the_tool(cfg):
    zones = [_zone(1)]
    fake = FakeReads([_lot(1, 1, area=7), _lot(2, 1, "B", area=100)], zones,
                     [_row(1, 1, PORT, "0.01"), _row(2, 1, AIRPORT, 0), _row(3, 1, STATION, 49.9)])
    for ranked in _run(fake, requested_area=100).ranked:
        assert ranked.score <= ranked.max_score
        assert ranked.score == sum((p.contribution for p in ranked.parts), D(0))
        assert [p.criterion for p in ranked.parts] == ["area_fit", "port", "airport", "station"]
