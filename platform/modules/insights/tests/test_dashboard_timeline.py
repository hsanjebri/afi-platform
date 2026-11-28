from datetime import timedelta

import pytest

from modules.insights.contract import DashboardFilters
from modules.insights.dashboard_timeline import build_summary, build_timeline
from modules.insights.tests.dashboard_helpers import AS_OF, at, context, lot, risk
from modules.proc_contracts.contract import Alert


def alert(of, level: str) -> Alert:
    return Alert(
        lot_id=of.id, n=of.n, lot_label=f"AO {of.n}", milestone="j120", due=AS_OF, days_left=0, level=level,
        rule_id="r", kind="internal", rule_status="active", source="test", audience=[], message="m")


def computed(of, p10, p50, p90):
    return {of.id: risk(of, p10, p50, p90)}


def one_row(of, **kw):
    return build_timeline(context([of], **kw)).rows[0]


# ---- empty and undated ------------------------------------------------------------------------

def test_empty_portfolio():
    ctx = context([])
    timeline, summary = build_timeline(ctx), build_summary(ctx)
    assert timeline.heading.key == "timeline.empty" and timeline.heading.params == {}
    assert timeline.rows == [] and timeline.undated == []
    assert timeline.domain_start is None and timeline.domain_end is None
    assert timeline.today == AS_OF
    assert summary.model_dump() == {
        "lots": 0, "in_progress": 0, "under_evaluation": 0, "alerts": 0, "urgent": 0, "j120_expired": 0,
        "missing_dates": 0, "risk_not_computed": 0}


def test_undated_only():
    ctx = context([lot(1, opening=None), lot(2)])
    timeline = build_timeline(ctx)
    assert timeline.rows == []
    assert [u.lot_id for u in timeline.undated] == ["1", "2"]
    assert timeline.undated[0].reason == "missing_dates"
    assert timeline.heading.key == "timeline.onlyUndated" and timeline.heading.params == {"undated": 2}
    assert timeline.domain_start is None and timeline.domain_end is None
    summary = build_summary(ctx)
    assert summary.missing_dates == 2 and summary.risk_not_computed == 2


def test_lot_outside_timeline_statuses_is_not_listed():
    ctx = context([lot(1, status="signed", opening=-10), lot(2, status="not_launched")])
    timeline = build_timeline(ctx)
    assert timeline.rows == [] and timeline.undated == []


def test_one_lot():
    of = lot(1, opening=-10)
    row = one_row(of, risks=computed(of, 5, 20, 40))
    assert row.days_left == 111 and not row.expired and row.overrun_days == 0
    assert row.risk_status == "computed" and row.risk == 0.5 and row.risk_display == "50 % (simulé)"
    assert row.opening == AS_OF - timedelta(days=10) and row.j120 == AS_OF + timedelta(days=111)


# ---- expiry boundary --------------------------------------------------------------------------

def test_lot_on_j120_day_is_not_expired():
    of = lot(1, opening=-121)
    row = one_row(of, risks=computed(of, 0, 0, 0))
    assert row.j120 == AS_OF and row.days_left == 0
    assert row.expired is False and row.overrun_days == 0 and row.risk_status == "computed"


def test_lot_one_day_past_j120_is_expired_with_overrun_1():
    row = one_row(lot(1, opening=-122))
    assert row.days_left == -1 and row.expired is True and row.overrun_days == 1
    assert row.risk_status == "expired" and row.band is None and row.risk is None and row.risk_display is None


def test_expired_rows_first_by_overrun_then_by_j120():
    lots = [lot(1, opening=-10), lot(2, opening=-125), lot(3, opening=-130), lot(4, opening=-20),
            lot(5, opening=-123)]
    rows = build_timeline(context(lots, risks={x.id: risk(x, 1, 2, 3) for x in lots})).rows
    assert [r.lot_id for r in rows] == ["3", "2", "5", "4", "1"]
    assert [r.overrun_days for r in rows] == [9, 4, 2, 0, 0]


def test_ties_are_ordered_by_lot_id():
    lots = [lot(9, opening=-10), lot(2, opening=-10)]
    rows = build_timeline(context(lots, risks={x.id: risk(x, 1, 2, 3) for x in lots})).rows
    assert [r.lot_id for r in rows] == ["2", "9"]


# ---- band geometry ----------------------------------------------------------------------------

def test_band_fully_before_j120():
    of = lot(1, opening=-10)
    j120 = of.j120.date()
    band = one_row(of, risks=computed(of, 5, 10, j120)).band
    assert (band.before_j120.start, band.before_j120.end) == (AS_OF + timedelta(days=5), j120)
    assert band.after_j120 is None


def test_band_straddling_j120():
    of = lot(1, opening=-10)
    j120 = of.j120.date()
    nxt = j120 + timedelta(days=1)
    band = one_row(of, risks=computed(of, 5, 10, nxt)).band
    assert (band.before_j120.start, band.before_j120.end) == (AS_OF + timedelta(days=5), j120)
    assert (band.after_j120.start, band.after_j120.end) == (nxt, nxt)


def test_band_fully_after_j120():
    of = lot(1, opening=-10)
    j120 = of.j120.date()
    p10, p90 = j120 + timedelta(days=3), j120 + timedelta(days=9)
    band = one_row(of, risks=computed(of, p10, p10, p90)).band
    assert band.before_j120 is None
    assert (band.after_j120.start, band.after_j120.end) == (p10, p90)


def test_band_spans_are_never_inverted():
    of = lot(1, opening=-10)
    j120 = of.j120.date()
    for a in range(-5, 6):
        for b in range(a, 6):
            band = one_row(of, risks=computed(of, j120 + timedelta(days=a), j120 + timedelta(days=a),
                                              j120 + timedelta(days=b))).band
            for span in (band.before_j120, band.after_j120):
                if span is not None:
                    assert span.start <= span.end
            assert band.before_j120 or band.after_j120
            covered = sum((s.end - s.start).days + 1 for s in (band.before_j120, band.after_j120) if s)
            assert covered == b - a + 1


def test_every_band_is_labelled_simulated():
    lots = [lot(1, opening=-10), lot(2, opening=-50)]
    rows = build_timeline(context(lots, risks={x.id: risk(x, 1, 2, 200) for x in lots})).rows
    assert rows and all(r.band is not None and r.band.label == "simulé" for r in rows)


# ---- domain -----------------------------------------------------------------------------------

def test_future_only_openings_domain_starts_today():
    of = lot(1, opening=20)
    timeline = build_timeline(context([of], risks=computed(of, 30, 40, 50)))
    assert timeline.domain_start == AS_OF


def test_domain_starts_at_earliest_opening():
    timeline = build_timeline(context([lot(1, opening=-30)], risks={}))
    assert timeline.domain_start == AS_OF - timedelta(days=30)


def test_domain_end_is_one_day_past_latest_of_today_j120_and_p90():
    of = lot(1, opening=-10)
    j120 = of.j120.date()
    far = j120 + timedelta(days=30)
    assert build_timeline(context([of], risks=computed(of, 5, 10, far))).domain_end == far + timedelta(days=1)
    assert build_timeline(context([of], risks=computed(of, 5, 10, 20))).domain_end == j120 + timedelta(days=1)
    expired = lot(2, opening=-200)
    assert build_timeline(context([expired])).domain_end == AS_OF + timedelta(days=1)


# ---- risk status ------------------------------------------------------------------------------

def test_failed_simulation_is_kept_and_counted():
    ok, bad, gone = lot(1, opening=-10), lot(2, opening=-10), lot(3, opening=-10)
    ctx = context([ok, bad, gone], risks=computed(ok, 5, 10, 20), failures={bad.id: "ValueError"})
    timeline = build_timeline(ctx)
    by_id = {r.lot_id: r for r in timeline.rows}
    assert by_id["1"].risk_status == "computed"
    assert by_id["2"].risk_status == "simulation_failed" and by_id["2"].band is None
    assert by_id["3"].risk_status == "simulation_failed"
    assert timeline.heading.key == "timeline.noneExpired" and timeline.heading.params == {"total": 3}
    assert build_summary(ctx).risk_not_computed == 2


def test_restricted_rows_have_no_band_or_risk():
    lots = [lot(1, opening=-10), lot(2, opening=-20)]
    ctx = context(lots, include_risk=False)
    timeline, summary = build_timeline(ctx), build_summary(ctx)
    assert all(r.risk_status == "restricted" and r.band is None and r.risk is None and r.risk_display is None
               for r in timeline.rows)
    assert timeline.heading.key == "timeline.noneExpired"
    assert summary.risk_not_computed is None


def test_restricted_with_expired_lot_keeps_expired_status():
    ctx = context([lot(1, opening=-130)], include_risk=False)
    row = build_timeline(ctx).rows[0]
    assert row.risk_status == "expired"
    assert build_timeline(ctx).heading.key == "timeline.expired"


def test_band_is_the_same_with_and_without_filter():
    a, b = lot(1, opening=-10, zone="Nord"), lot(2, opening=-20, zone="Sud")
    risks = {a.id: risk(a, 5, 30, 60), b.id: risk(b, 8, 40, 70)}
    full = {r.lot_id: r for r in build_timeline(context([a, b], risks=risks)).rows}
    filtered = build_timeline(context([a, b], risks=risks, filters=DashboardFilters(zone="Nord"))).rows
    assert [r.lot_id for r in filtered] == ["1"]
    assert filtered[0].band == full["1"].band and filtered[0].risk == full["1"].risk


# ---- headings ---------------------------------------------------------------------------------

def test_heading_expired():
    lots = [lot(1, opening=-130), lot(2, opening=-10), lot(3, opening=-125)]
    h = build_timeline(context(lots, risks={"2": risk(lots[1], 5, 10, 20)})).heading
    assert h.key == "timeline.expired" and h.params == {"expired": 2, "total": 3}


def test_heading_at_risk():
    a, b = lot(1, opening=-10), lot(2, opening=-10)
    risks = {a.id: risk(a, 5, 10, 200), b.id: risk(b, 5, 10, 20)}
    h = build_timeline(context([a, b], risks=risks)).heading
    assert h.key == "timeline.atRisk" and h.params == {"atRisk": 1, "total": 2}


def test_heading_all_within():
    a, b = lot(1, opening=-10), lot(2, opening=-10)
    risks = {a.id: risk(a, 5, 10, 20), b.id: risk(b, 5, 10, 30)}
    h = build_timeline(context([a, b], risks=risks)).heading
    assert h.key == "timeline.allWithin" and h.params == {"total": 2}


# ---- summary ----------------------------------------------------------------------------------

def test_j120_expired_equals_expired_row_count():
    lots = [lot(1, opening=-130), lot(2, opening=-122), lot(3, opening=-121), lot(4, opening=-5)]
    ctx = context(lots, risks={x.id: risk(x, 1, 2, 3) for x in lots})
    assert build_summary(ctx).j120_expired == sum(r.expired for r in build_timeline(ctx).rows) == 2


def test_summary_counts_by_status():
    lots = [lot(1, status="not_launched"), lot(2, status="signed"), lot(3, status="unsuccessful"),
            lot(4, status="under_evaluation", opening=-5), lot(5, status="published", opening=-5)]
    summary = build_summary(context(lots, include_risk=False))
    assert (summary.lots, summary.in_progress, summary.under_evaluation) == (5, 2, 1)


def test_urgent_counts_escalation_and_overdue_only():
    a, b, c, d = (lot(i, opening=-5) for i in (1, 2, 3, 4))
    alerts = (alert(a, "escalation"), alert(b, "overdue"), alert(c, "due"), alert(d, "reminder"))
    summary = build_summary(context([a, b, c, d], alerts=alerts, include_risk=False))
    assert summary.alerts == 4 and summary.urgent == 2


def test_alerts_of_unselected_lots_are_not_counted():
    a, b = lot(1, opening=-5, zone="Nord"), lot(2, opening=-5, zone="Sud")
    ctx = context([a, b], alerts=(alert(a, "overdue"), alert(b, "overdue")),
                  filters=DashboardFilters(zone="Nord"), include_risk=False)
    summary = build_summary(ctx)
    assert (summary.lots, summary.alerts, summary.urgent) == (1, 1, 1)


def test_dates_are_naive_midnight_days():
    assert at(0).date() == AS_OF
