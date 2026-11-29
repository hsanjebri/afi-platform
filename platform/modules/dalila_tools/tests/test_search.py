from datetime import datetime, timezone

import pytest

from modules.dalila_data.contract import GeoPoint, ImportReport, Lot, LotFilter, LotSearch, Zone
from modules.dalila_tools import search, service
from modules.dalila_tools.models import (
    GROUP_BY_VALUES, MAX_LISTED_ROWS, DataChanged, LotGroupInput, LotSearchInput, RankingInput,
)

FINISHED = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _zone(code, visible=True, governorate_id=None, name=None):
    return Zone(code=code, name_fr=name or f"Zone {code}", name_ar=f"م {code}", governorate_id=governorate_id,
                visible=visible, sanitized=False, location_status="missing", has_outline=False)


def _lot(lot_id, zone_code, **kw):
    kw.setdefault("footprint_status", "missing")
    return Lot(lot_id=lot_id, zone_code_raw=str(zone_code), zone_code=zone_code, **kw)


class FakeReads:
    """A small in-memory dalila_data: honours the zone rules of the real search and records every call."""

    def __init__(self, lots, zones):
        self.lots, self.zones = lots, zones
        self.filters, self.limits, self.calls = [], [], []

    def last_import(self):
        self.calls.append("last_import")
        return ImportReport(run_id="run-1", finished_at=FINISHED, content_sha256="digest-1", rows={}, issues={})

    def list_zones(self, *, visible_only=False):
        self.calls.append("list_zones")
        return [z for z in self.zones if z.visible or not visible_only]

    def search_lots(self, filter: LotFilter, *, limit=None):
        self.calls.append("search_lots")
        self.filters.append(filter)
        self.limits.append(limit)
        by_code = {z.code: z for z in self.zones}
        column = filter.area_column
        base = []
        for lot in self.lots:
            for name, value in (("state_codes", lot.state_code), ("nature_codes", lot.nature_code),
                                ("step_codes", lot.step_code)):
                allowed = getattr(filter, name)
                if allowed is not None and value not in allowed:
                    break
            else:
                area = getattr(lot, column)
                if filter.min_area is not None and (area is None or area < filter.min_area):
                    continue
                if filter.max_area is not None and (area is None or area > filter.max_area):
                    continue
                base.append(lot)
        excluded, kept = {}, []
        for lot in base:
            zone = by_code.get(lot.zone_code)
            if lot.zone_code is None:
                if filter.zone_codes is None and filter.governorate_ids is None:
                    excluded["zone_withheld"] = excluded.get("zone_withheld", 0) + 1
                continue
            if zone is None:
                if filter.governorate_ids is None and (filter.zone_codes is None or lot.zone_code in filter.zone_codes):
                    excluded["zone_unknown"] = excluded.get("zone_unknown", 0) + 1
                continue
            passes_zone = ((filter.zone_codes is None or zone.code in filter.zone_codes)
                           and (filter.governorate_ids is None or zone.governorate_id in filter.governorate_ids))
            if not passes_zone:
                continue
            if not zone.visible and filter.visible_zones_only:
                excluded["zone_hidden"] = excluded.get("zone_hidden", 0) + 1
                continue
            kept.append(lot)
        kept.sort(key=lambda lot: (lot.zone_code, lot.lot_number or "", lot.lot_id))
        return LotSearch(lots=kept[:limit] if limit else kept, total=len(kept), excluded=excluded)


@pytest.fixture
def cfg():
    return service.config()


def _use(fake):
    return service.use_reads(fake)


def _basic():
    zones = [_zone(1, governorate_id=10), _zone(2, governorate_id=10), _zone(3, governorate_id=20),
             _zone(4, visible=False, governorate_id=10)]
    lots = [
        _lot(1, 1, lot_number="A", area_subdivided=100, state_code=5, nature_code=2, step_code=7),
        _lot(2, 1, lot_number="B", area_subdivided=None, state_code=5, nature_code=3, step_code=7,
             footprint_status="ok", centroid=GeoPoint(lon=10.0, lat=35.0)),
        _lot(3, 2, lot_number="A", area_subdivided=50, state_code=None, nature_code=2, step_code=8),
        _lot(4, 3, lot_number="A", area_subdivided=70, state_code=6, nature_code=None, step_code=None),
        _lot(5, 4, lot_number="A", area_subdivided=999, state_code=5),   # hidden zone
        _lot(6, 99, lot_number="A", area_subdivided=999, state_code=5),  # unknown zone
        _lot(7, None, lot_number="A", area_subdivided=999, state_code=5),  # withheld
    ]
    return FakeReads(lots, zones)


def test_filter_passed_to_data_module(cfg):
    fake = _basic()
    query = LotSearchInput(zone_code=1, governorate_id=10, state_code=5, nature_code=2, step_code=7, min_area=10,
                           max_area=500)
    with _use(fake):
        search.search_lots(query)
        search.search_lots(query.model_copy(update={"limit": 5}))
    first = fake.filters[0]
    assert (first.zone_codes, first.governorate_ids, first.state_codes) == ([1], [10], [5])
    assert (first.nature_codes, first.step_codes, first.min_area, first.max_area) == ([2], [7], 10, 500)
    assert first.visible_zones_only is True
    assert first.area_column == cfg[0].lots.area_column
    assert fake.limits == [cfg[0].search.default_limit, 5]
    with _use(fake):
        search.search_lots(LotSearchInput())
    assert fake.filters[-1].zone_codes is None and fake.filters[-1].state_codes is None


def test_group_and_ranking_inputs_use_the_same_filter(cfg):
    fake = _basic()
    with _use(fake):
        search.group_lots(LotGroupInput(zone_code=1, step_code=7, by="zone"))
        search.candidates(RankingInput(zone_code=1, state_code=5), cfg[0], limit=None)
    assert fake.filters[0].step_codes == [7] and fake.limits[0] is None
    assert fake.filters[1].step_codes is None and fake.filters[1].state_codes == [5]
    assert fake.filters[1].visible_zones_only is True


def test_limit_above_max_rejected(cfg):
    fake = _basic()
    top = cfg[0].search.max_limit
    with _use(fake):
        assert search.search_lots(LotSearchInput(limit=top)).returned == 4
        with pytest.raises(ValueError):
            search.search_lots(LotSearchInput(limit=top + 1))
    assert fake.calls.count("search_lots") == 1


@pytest.mark.parametrize("query", [
    LotSearchInput(min_area=10, max_area=9), LotSearchInput(min_area=-1), LotSearchInput(max_area=-1),
])
def test_bad_bounds_refused_before_any_read(query):
    fake = _basic()
    with _use(fake), pytest.raises(ValueError):
        search.search_lots(query)
    assert fake.calls == []


def test_equal_bounds_are_accepted():
    fake = _basic()
    with _use(fake):
        assert search.search_lots(LotSearchInput(min_area=100, max_area=100)).total == 1


def test_group_refused_before_any_read():
    fake = _basic()
    with _use(fake):
        with pytest.raises(ValueError):
            search.group_lots(LotGroupInput.model_construct(by="colour"))
        with pytest.raises(ValueError):
            search.group_lots(LotGroupInput(by="zone", min_area=5, max_area=4))
    assert fake.calls == []


def test_every_lot_cites_its_rows():
    with _use(_basic()):
        result = search.search_lots(LotSearchInput())
    by_id = {lot.lot_id: lot for lot in result.lots}
    for lot in result.lots:
        refs = {(r.table, r.column, r.value) for r in lot.sources}
        assert ("lots", "lot_id", str(lot.lot_id)) in refs
        assert ("zones", "code", str(lot.zone_code)) in refs
    assert ("lot_footprints", "lot_id", "2") in {(r.table, r.column, r.value) for r in by_id[2].sources}
    assert all(r.table != "lot_footprints" for r in by_id[1].sources)
    assert by_id[2].centroid == GeoPoint(lon=10.0, lat=35.0)


def test_counts_cite_their_rows():
    fake = _basic()
    with _use(fake):
        result = search.search_lots(LotSearchInput())
        assert result.total == 4
        assert [(r.table, r.column, r.value) for r in result.total_source.rows] == [("lots", "lot_id", str(i))
                                                                                  for i in (1, 2, 3, 4)]
        assert result.total_source.aggregate is None
        limited = search.search_lots(LotSearchInput(limit=2))
    # only 2 of 4 matching lots were returned: the rows counted are not all known, so an aggregate is cited
    assert limited.total == 4 and limited.returned == 2
    assert limited.total_source.rows == [] and limited.total_source.aggregate.count == 4
    assert limited.total_source.aggregate.table == "lots"
    assert limited.total_source.aggregate.filter == "lots matching no filter"
    with _use(fake):
        narrowed = search.search_lots(LotSearchInput(state_code=5, limit=1))
    assert narrowed.total_source.aggregate.filter == "lots matching state_code = 5"

    for ex in result.excluded:
        assert ex.source.rows == [] and ex.source.aggregate.table == "lots"
        assert ex.source.aggregate.count == ex.count
        assert ex.source.aggregate.filter == f"lots left out as {ex.reason}, matching no filter"
    with _use(fake):
        filtered_out = search.search_lots(LotSearchInput(state_code=5))
    assert [e.source.aggregate.filter for e in filtered_out.excluded] == [
        f"lots left out as {e.reason}, matching state_code = 5" for e in filtered_out.excluded] and filtered_out.excluded

    many = FakeReads([_lot(i, 1, lot_number=str(i)) for i in range(1, MAX_LISTED_ROWS + 2)], [_zone(1)])
    with _use(many):
        big = search.search_lots(LotSearchInput(limit=200))
    assert big.total == MAX_LISTED_ROWS + 1
    assert big.total_source.rows == [] and big.total_source.aggregate.count == MAX_LISTED_ROWS + 1
    exactly = FakeReads([_lot(i, 1, lot_number=str(i)) for i in range(1, MAX_LISTED_ROWS + 1)], [_zone(1)])
    with _use(exactly):
        edge = search.search_lots(LotSearchInput(limit=200))
    assert len(edge.total_source.rows) == MAX_LISTED_ROWS and edge.total_source.aggregate is None

    empty = FakeReads([], [_zone(1)])
    with _use(empty):
        none = search.search_lots(LotSearchInput())
    assert none.total == 0 and none.total_source.aggregate.count == 0 and none.total_source.rows == []

    with _use(fake):
        grouping = search.group_lots(LotGroupInput(by="zone"))
    group_one = next(g for g in grouping.groups if g.key == 1)
    assert [r.value for r in group_one.source.rows] == ["1", "2"] and group_one.lot_ids == [1, 2]


def test_group_with_more_than_the_listed_maximum_cites_an_aggregate():
    big = FakeReads([_lot(i, 1, lot_number=str(i)) for i in range(1, MAX_LISTED_ROWS + 2)], [_zone(1)])
    with _use(big):
        grouping = search.group_lots(LotGroupInput(by="zone"))
    group = grouping.groups[0]
    assert group.source.rows == [] and group.source.aggregate.count == MAX_LISTED_ROWS + 1
    assert len(group.lot_ids) == MAX_LISTED_ROWS + 1


def test_codes_pass_through_unchanged():
    lots = [_lot(1, 1, state_code=0, nature_code=-3, step_code=9999, valid_code=12)]
    with _use(FakeReads(lots, [_zone(1)])):
        result = search.search_lots(LotSearchInput())
        grouping = search.group_lots(LotGroupInput(by="state_code"))
    lot = result.lots[0]
    assert (lot.state_code, lot.nature_code, lot.step_code, lot.valid_code) == (0, -3, 9999, 12)
    assert result.code_meanings == "undocumented" and grouping.code_meanings == "undocumented"
    assert [g.key for g in grouping.groups] == [0]
    dumped = result.model_dump_json()
    assert "meaning" not in dumped.replace("code_meanings", "")


def test_exclusions_counted():
    fake = _basic()
    with _use(fake):
        result = search.search_lots(LotSearchInput())
    assert fake.filters[0].visible_zones_only is True
    assert {lot.lot_id for lot in result.lots} == {1, 2, 3, 4}  # hidden, unknown and withheld lots are not served
    assert [(e.reason, e.count) for e in result.excluded] == [("zone_hidden", 1), ("zone_unknown", 1),
                                                              ("zone_withheld", 1)]
    assert result.total == 4

    with _use(fake):
        grouping = search.group_lots(LotGroupInput(by="zone"))
        filtered = search.search_lots(LotSearchInput(zone_code=1))
    assert [(e.reason, e.count) for e in grouping.excluded] == [("zone_hidden", 1), ("zone_unknown", 1),
                                                                ("zone_withheld", 1)]
    grouped = sorted(i for g in grouping.groups for i in g.lot_ids)
    assert grouped == [1, 2, 3, 4]  # lots 5, 6 and 7 (hidden, unknown, withheld) are in no group
    assert filtered.excluded == []  # a zone filter attributes no unknown or withheld lot to the zone asked for


def test_lot_of_a_zone_not_visible_is_never_served():
    class Drifting(FakeReads):
        def search_lots(self, filter, *, limit=None):
            return LotSearch(lots=[_lot(5, 4)], total=1, excluded={})

    with _use(Drifting([], [_zone(1), _zone(4, visible=False)])), pytest.raises(LookupError):
        search.search_lots(LotSearchInput())


def test_zone_vanishing_between_reads_reruns_the_search():
    class Moving(FakeReads):
        """The first pass sees the import run 1 and a zone list without the lot's zone; the data then moves to run 2."""

        def __init__(self):
            super().__init__([_lot(1, 1, lot_number="A")], [_zone(1)])
            self.runs = ["run-1", "run-2", "run-2", "run-2"]
            self.zone_reads = 0

        def last_import(self):
            run_id = self.runs.pop(0)
            return ImportReport(run_id=run_id, finished_at=FINISHED, content_sha256=f"d-{run_id}", rows={}, issues={})

        def list_zones(self, *, visible_only=False):
            self.zone_reads += 1
            return [] if self.zone_reads == 1 else super().list_zones(visible_only=visible_only)

    fake = Moving()
    with _use(fake):
        result = search.search_lots(LotSearchInput())
    assert [lot.lot_id for lot in result.lots] == [1] and result.data_version.run_id == "run-2"
    assert fake.zone_reads == 2

    class Unsettled(Moving):
        def __init__(self):
            super().__init__()
            self.runs = ["run-1", "run-2", "run-2", "run-3"]

        def list_zones(self, *, visible_only=False):
            return []

    with _use(Unsettled()), pytest.raises(DataChanged):
        search.search_lots(LotSearchInput())


@pytest.mark.parametrize("by,expected", [
    ("zone", [(1, 2, 100, 1), (2, 1, 50, 0), (3, 1, 70, 0)]),
    ("governorate", [(10, 3, 150, 1), (20, 1, 70, 0)]),
    ("state_code", [(5, 2, 100, 1), (6, 1, 70, 0), (None, 1, 50, 0)]),
    ("nature_code", [(2, 2, 150, 0), (3, 1, 0, 1), (None, 1, 70, 0)]),
    ("step_code", [(7, 2, 100, 1), (8, 1, 50, 0), (None, 1, 70, 0)]),
])
def test_group_by_each_key(by, expected):
    assert by in GROUP_BY_VALUES
    with _use(_basic()):
        grouping = search.group_lots(LotGroupInput(by=by))
    assert grouping.by == by and grouping.total_lots == 4
    assert [(g.key, g.lot_count, g.area_sum, g.area_missing) for g in grouping.groups] == expected
    assert sum(g.lot_count for g in grouping.groups) == grouping.total_lots
    assert sorted(i for g in grouping.groups for i in g.lot_ids) == [1, 2, 3, 4]
    assert grouping.groups[-1].key == expected[-1][0]  # the None key, when present, is last
    for group in grouping.groups:
        assert len(group.source.rows) == group.lot_count
        if by == "zone":
            assert group.zone_name_fr == f"Zone {group.key}" and group.zone_name_ar == f"م {group.key}"
            assert (group.zone_source.table, group.zone_source.column, group.zone_source.value) == (
                "zones", "code", str(group.key))
        else:
            assert group.zone_name_fr is None and group.zone_name_ar is None and group.zone_source is None


def test_group_sums_only_known_areas():
    lots = [_lot(1, 1, area_subdivided=None, area_staked=7), _lot(2, 1, area_subdivided=None, area_staked=9),
            _lot(3, 1, area_subdivided=0, area_staked=1)]
    with _use(FakeReads(lots, [_zone(1)])):
        grouping = search.group_lots(LotGroupInput(by="zone"))
    group = grouping.groups[0]
    assert (group.area_sum, group.area_missing, group.lot_count) == (0, 2, 3)  # a zero area is known, not missing
    with service.use_config(*_staked()), _use(FakeReads(lots, [_zone(1)])):
        grouping = search.group_lots(LotGroupInput(by="zone"))
        result = search.search_lots(LotSearchInput())
    assert (grouping.groups[0].area_sum, grouping.groups[0].area_missing) == (17, 0)
    assert result.lots[0].area == 7 and result.lots[0].area_column == "area_staked"


def _staked():
    cfg, ref = service.config()
    lots = cfg.lots.model_copy(update={"area_column": "area_staked"})
    return cfg.model_copy(update={"lots": lots}), ref


def test_results_are_deterministic():
    with _use(_basic()):
        first = search.search_lots(LotSearchInput())
        second = search.search_lots(LotSearchInput())
        g1, g2 = search.group_lots(LotGroupInput(by="state_code")), search.group_lots(LotGroupInput(by="state_code"))
    assert first == second and g1 == g2
    assert [(lot.zone_code, lot.lot_number, lot.lot_id) for lot in first.lots] == [(1, "A", 1), (1, "B", 2),
                                                                                  (2, "A", 3), (3, "A", 4)]


def test_results_carry_data_version_and_config(cfg):
    fake = _basic()
    with _use(fake):
        result = search.search_lots(LotSearchInput())
        grouping = search.group_lots(LotGroupInput(by="zone"))
    for answer in (result, grouping):
        assert (answer.data_version.run_id, answer.data_version.content_digest) == ("run-1", "digest-1")
        assert answer.data_version.finished_at == FINISHED
        assert answer.config == cfg[1] and answer.config.status == "to_confirm"
    assert fake.calls[0] == "last_import" and fake.calls[-1] == "last_import"
