"""Incentive awareness is not collected: the view says so, never shows 0, and the guard below forces an update."""
from modules.insights import contract as insights
from modules.insights import projection
from modules.insights.tests.dalila_dashboard_helpers import DAY_FROM, DAY_TO, TURN, row, use_summary


def view(monkeypatch, rows=()):
    use_summary(monkeypatch, list(rows))
    return insights.dalila_phase_two(DAY_FROM, DAY_TO).incentives


def test_not_collected_with_no_cells(monkeypatch):
    v = view(monkeypatch)
    assert v.status == "not_collected" and v.cells == []


def test_busy_days_do_not_make_up_incentive_cells(monkeypatch):
    v = view(monkeypatch, [row(DAY_FROM, TURN, "all", events=500, sessions=90),
                           row(DAY_FROM, TURN, "incentive", "seen", events=40, sessions=30)])
    assert v.status == "not_collected" and v.cells == []


def test_allowlist_has_no_incentive_event_yet():
    """Fails the day someone adds an incentive code to `ALLOWLIST` or `DIMENSIONS`: then `build_incentives` must read
    it (status "ok", released cells) instead of staying "not_collected", and this guard is updated with it."""
    names = [*projection.ALLOWLIST, *projection.DIMENSIONS]
    attrs = [a for _, _, specs in projection.ALLOWLIST.values() for a in specs]
    dims = [d for dims in projection.DIMENSIONS.values() for d in dims]
    assert not [n for n in [*names, *attrs, *dims] if "incentive" in n.lower()]
