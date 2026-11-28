from datetime import timedelta

import pytest

from modules.insights.dashboard_timeline import build_watchlist
from modules.insights.tests.dashboard_helpers import AS_OF, context, lot, risk


def watch_at(day: int, **kw):
    """The single watchlist row of a lot opened `day` days before AS_OF."""
    of = lot(1, opening=-day, **kw)
    return build_watchlist(context([of], risks={of.id: risk(of, 1, 2, 3)})).rows[0]


def test_empty_portfolio():
    w = build_watchlist(context([]))
    assert w.heading.key == "watchlist.empty" and w.rows == [] and (w.total, w.shown) == (0, 0)


def test_undated_only():
    w = build_watchlist(context([lot(1, opening=None), lot(2)]))
    assert w.heading.key == "watchlist.onlyUndated" and w.heading.params == {"undated": 2}
    assert w.rows == [] and [u.lot_id for u in w.undated] == ["1", "2"]


@pytest.mark.parametrize("day,expected", [(0, 0.0), (60, 0.4959), (120, 0.9917), (121, 1.0), (130, 1.0)])
def test_dial_fraction_on_stated_days(day, expected):
    row = watch_at(day)
    assert row.dial_fraction == expected and row.elapsed_days == day and row.window_days == 121


def test_dial_fraction_before_opening_is_zero():
    assert watch_at(-5).dial_fraction == 0.0


def test_milestone_fractions():
    marks = watch_at(10).milestones
    assert [m.key for m in marks] == ["j60", "j120_minus_45", "j90", "j120"]
    assert [m.fraction for m in marks] == [0.5041, 0.6281, 0.7521, 1.0]
    assert marks[0].date == AS_OF - timedelta(days=10) + timedelta(days=61)


@pytest.mark.parametrize("day,band", [(59, "safe"), (60, "safe"), (61, "watch"), (90, "watch"),
                                      (91, "critical"), (121, "critical"), (122, "expired")])
def test_band_thresholds_on_the_j60_and_j90_days(day, band):
    assert watch_at(day).band == band


def test_next_milestone_on_its_own_day():
    assert watch_at(61).next_milestone.key == "j60"           # J60 is today
    assert watch_at(62).next_milestone.key == "j120_minus_45"
    assert watch_at(91).next_milestone.key == "j90"
    assert watch_at(121).next_milestone.key == "j120"
    assert watch_at(122).next_milestone is None


def test_expired_row_has_overrun_and_no_risk():
    row = watch_at(125)
    assert row.overrun_days == 4 and row.days_left == -4 and row.risk_status == "expired"
    assert row.risk is None and row.risk_label is None


def test_thirteen_dated_rows_show_twelve():
    lots = [lot(i, opening=-i) for i in range(1, 14)] + [lot(50, opening=None)]
    w = build_watchlist(context(lots, risks={x.id: risk(x, 1, 2, 3) for x in lots if x.opening}))
    assert (w.total, w.shown, len(w.rows)) == (13, 12, 12)
    assert w.heading.key == "watchlist.count" and w.heading.params == {"total": 13, "shown": 12, "undated": 1}
    assert [u.lot_id for u in w.undated] == ["50"] and w.undated[0].reason == "missing_dates"


def test_rows_follow_timeline_order():
    lots = [lot(1, opening=-10), lot(2, opening=-130), lot(3, opening=-50)]
    w = build_watchlist(context(lots, risks={x.id: risk(x, 1, 2, 3) for x in lots}))
    assert [r.lot_id for r in w.rows] == ["2", "3", "1"]


def test_risk_label_simulated_when_computed_and_null_when_restricted():
    of = lot(1, opening=-10)
    row = build_watchlist(context([of], risks={of.id: risk(of, 1, 2, 3)})).rows[0]
    assert row.risk_label == "simulé" and row.risk == 0.5 and row.risk_display == "50 % (simulé)"
    restricted = build_watchlist(context([of], include_risk=False)).rows[0]
    assert restricted.risk_status == "restricted" and restricted.risk_label is None
    assert restricted.risk is None and restricted.risk_display is None


def test_failed_simulation_row_has_no_risk_label():
    of = lot(1, opening=-10)
    row = build_watchlist(context([of], failures={of.id: "ValueError"})).rows[0]
    assert row.risk_status == "simulation_failed" and row.risk_label is None


def test_missing_checkpoints_are_unknown_not_a_crash():
    row = watch_at(10, blank=("j60", "j90", "j120_minus_45"))
    assert row.band == "unknown"
    by_key = {m.key: m for m in row.milestones}
    for key in ("j60", "j90", "j120_minus_45"):
        assert by_key[key].date is None and by_key[key].fraction is None
    assert by_key["j120"].fraction == 1.0
    assert row.next_milestone.key == "j120"


def test_j60_alone_missing_before_j90_is_unknown():
    assert watch_at(10, blank=("j60",)).band == "unknown"


def test_j90_alone_missing_after_j60_is_unknown():
    assert watch_at(70, blank=("j90",)).band == "unknown"


def test_j90_reached_is_critical_even_without_j60():
    assert watch_at(95, blank=("j60",)).band == "critical"


def test_blocking_step_only_on_computed_rows():
    ok, expired, failed = lot(1, opening=-10), lot(2, opening=-130), lot(3, opening=-10)
    steps = {x.id: "evaluation_report" for x in (ok, expired, failed)}
    ctx = context([ok, expired, failed], risks={ok.id: risk(ok, 1, 2, 3)}, failures={failed.id: "ValueError"},
                  steps=steps)
    rows = {r.lot_id: r for r in build_watchlist(ctx).rows}
    assert rows["1"].risk_status == "computed" and rows["1"].blocking_step == "evaluation_report"
    assert rows["2"].risk_status == "expired" and rows["2"].blocking_step is None
    assert rows["3"].risk_status == "simulation_failed" and rows["3"].blocking_step is None


def test_restricted_watch_rows_have_no_blocking_step():
    lots = [lot(1, opening=-10), lot(2, opening=-130)]
    ctx = context(lots, include_risk=False, steps={x.id: "board_date" for x in lots})
    rows = build_watchlist(ctx).rows
    assert rows and all(r.blocking_step is None for r in rows)
