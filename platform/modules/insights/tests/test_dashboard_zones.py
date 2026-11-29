"""Zone progress by governorate: status buckets, location status, lots with no location, filters."""
from modules.insights.contract import UNSET, DashboardFilters
from modules.insights.dashboard_phase2 import zones_from
from modules.insights.tests.dashboard_helpers import AS_OF, lot

NO_FILTERS = DashboardFilters()
BIZERTE = "بنزرت"
TUNIS = "تونس"


def build(lots, filters=NO_FILTERS):
    return zones_from(lots, filters, AS_OF)


def by_name(chart, governorate):
    return next(entry for entry in chart.governorates if entry.governorate == governorate)


def test_validated_and_proposed_counted():
    chart = build([
        lot(1, "opened", opening=-10, zone="Z1", governorate=BIZERTE, location_status="validated"),
        lot(2, "opened", opening=-10, zone="Z1", governorate=BIZERTE, location_status="proposed"),
        lot(3, "opened", opening=-10, zone="Z1", governorate=BIZERTE, location_status="proposed"),
    ])
    entry = by_name(chart, BIZERTE)
    assert (entry.lots, entry.validated, entry.proposed) == (3, 1, 2)
    assert (entry.zones[0].zone, entry.zones[0].lots, entry.zones[0].validated, entry.zones[0].proposed) == ("Z1", 3, 1, 2)
    assert (chart.validated, chart.proposed) == (1, 2)
    assert (chart.heading.key, chart.heading.params) == ("zones.progress", {"zones": 1, "signed": 0, "lots": 3})


def test_zone_none_with_governorate_goes_to_unset_zone():
    chart = build([lot(1, "opened", opening=-10, zone=None, governorate=TUNIS, location_status="proposed")])
    assert [(z.zone, z.lots) for z in by_name(chart, TUNIS).zones] == [(UNSET, 1)]
    assert chart.unlocated == 0


def test_zone_without_governorate_is_grouped_under_none():
    chart = build([lot(1, "opened", opening=-10, zone="Z9")])
    entry = by_name(chart, None)
    assert (entry.lots, [z.zone for z in entry.zones]) == (1, ["Z9"])
    assert chart.unlocated == 0


def test_no_location_counted_unlocated():
    chart = build([lot(1, "opened", opening=-10), lot(2, "opened", opening=-10, zone="Z1", governorate=TUNIS)])
    assert chart.unlocated == 1
    assert [entry.governorate for entry in chart.governorates] == [TUNIS]


def test_unset_filter_keeps_only_lots_without_zone():
    lots = [lot(1, "opened", opening=-10, zone=None, governorate=TUNIS),
            lot(2, "opened", opening=-10, zone="Z1", governorate=TUNIS),
            lot(3, "opened", opening=-10)]
    chart = build(lots, DashboardFilters(zone=UNSET))
    assert chart.applied.lots_selected == 2 and chart.applied.lots_total == 3
    assert chart.unlocated == 1
    assert by_name(chart, TUNIS).lots == 1


def test_expired_after_j120_not_on_j120_day():
    chart = build([lot(1, "opened", opening=-121, zone="Z1", governorate=TUNIS),    # J120 = as_of
                   lot(2, "opened", opening=-122, zone="Z1", governorate=TUNIS)])   # J120 = as_of - 1
    entry = by_name(chart, TUNIS)
    assert (entry.open, entry.expired) == (1, 1)


def test_signed_never_expired():
    chart = build([lot(1, "signed", opening=-300, zone="Z1", governorate=TUNIS)])
    entry = by_name(chart, TUNIS)
    assert (entry.signed, entry.expired, entry.open) == (1, 0, 0)
    assert chart.heading.params["signed"] == 1


def test_unsuccessful_bucket():
    chart = build([lot(1, "unsuccessful", opening=-300, zone="Z1", governorate=TUNIS)])
    entry = by_name(chart, TUNIS)
    assert (entry.unsuccessful, entry.expired, entry.open, entry.signed) == (1, 0, 0, 0)


def test_bucket_sum_equals_lots():
    lots = [lot(1, "signed", opening=-300, zone="Z1", governorate=TUNIS),
            lot(2, "unsuccessful", opening=-50, zone="Z1", governorate=TUNIS),
            lot(3, "opened", opening=-200, zone="Z2", governorate=TUNIS),
            lot(4, "opened", opening=-10, zone="Z2", governorate=TUNIS),
            lot(5, "under_evaluation", opening=-30, zone="Z3", governorate=BIZERTE),
            lot(6, "opened", zone="Z4", governorate=BIZERTE)]       # no dates at all: open, never expired
    chart = build(lots)
    for entry in chart.governorates:
        assert entry.lots == entry.signed + entry.open + entry.expired + entry.unsuccessful
        assert entry.lots == sum(z.lots for z in entry.zones)
        for zone in entry.zones:
            assert zone.lots == zone.signed + zone.open + zone.expired + zone.unsuccessful
    assert sum(entry.lots for entry in chart.governorates) == 6
    assert [entry.governorate for entry in chart.governorates] == [TUNIS, BIZERTE]   # sorted by -lots
    assert [z.zone for z in by_name(chart, TUNIS).zones] == ["Z1", "Z2"]           # tie broken by zone name


def test_period_filter_reaches_zones():
    lots = [lot(1, "opened", opening=-10, zone="Z1", governorate=TUNIS),        # opened 2026-11-17
            lot(2, "opened", opening=-100, zone="Z1", governorate=TUNIS)]       # opened 2026-08-19
    chart = build(lots, DashboardFilters(start="2026-11", end="2026-11"))
    assert by_name(chart, TUNIS).lots == 1
    assert (chart.applied.lots_total, chart.applied.lots_selected, chart.applied.start) == (2, 1, "2026-11")


def test_empty_selection_gives_empty_heading():
    chart = build([])
    assert chart.governorates == [] and chart.heading.key == "zones.empty"
    assert chart.basis == "tracking"
