"""release_whole: a breakdown is released whole or not at all (#293)."""
from datetime import date

from modules.insights.contract import BreakdownRow
from modules.insights.projection import RESIDUAL_VALUE, release_whole

D1, D2 = date(2026, 11, 20), date(2026, 11, 21)
EV = "dalila_conversation.search_completed"


def r(sessions, dimension="zone_code", value="1", day=D1, event=EV):
    return BreakdownRow(day=day, event_name=event, dimension=dimension, value=value, n_events=sessions + 3,
                        n_sessions=sessions)


def values(rows):
    return [(x.dimension, x.value) for x in rows]


def test_5_5_5_releases_all():
    rows = [r(5, value="1"), r(5, value="2"), r(5, value="3")]
    assert values(release_whole(rows)) == [("zone_code", "1"), ("zone_code", "2"), ("zone_code", "3")]


def test_5_5_4_withholds_all():
    assert release_whole([r(5, value="1"), r(5, value="2"), r(4, value="3")]) == []


def test_boundary_exactly_5_kept_4_withheld():
    assert len(release_whole([r(5, value="1")])) == 1
    assert release_whole([r(4, value="1")]) == []


def test_residual_below_5_withholds_group():
    rows = [r(5, value="1"), r(5, value="2"), r(4, value=RESIDUAL_VALUE)]
    assert release_whole(rows) == []


def test_residual_at_5_is_released_never_shown():
    rows = [r(5, value="1"), r(5, value=RESIDUAL_VALUE)]
    assert values(release_whole(rows)) == [("zone_code", "1")]


def test_residual_absent_ok():
    assert len(release_whole([r(5, value="1"), r(7, value="2")])) == 2


def test_residual_without_any_session_counts_as_absent():
    rows = [r(5, value="1"), r(0, value=RESIDUAL_VALUE)]
    assert values(release_whole(rows)) == [("zone_code", "1")]


def test_groups_independent_per_day():
    rows = [r(5, value="1", day=D1), r(4, value="2", day=D1), r(5, value="1", day=D2), r(6, value="2", day=D2)]
    assert [(x.day, x.value) for x in release_whole(rows)] == [(D2, "1"), (D2, "2")]


def test_groups_independent_per_dimension():
    rows = [r(5, "zone_code", "1"), r(4, "zone_code", "2"), r(5, "outcome", "ok"), r(5, "outcome", "none")]
    assert values(release_whole(rows)) == [("outcome", "ok"), ("outcome", "none")]


def test_groups_independent_per_event():
    rows = [r(5, value="1"), r(4, value="2"), r(5, value="1", event="x.y"), r(5, value="2", event="x.y")]
    assert [x.event_name for x in release_whole(rows)] == ["x.y", "x.y"]


def test_all_row_kept_when_group_withheld():
    total = r(14, "all", "")
    assert release_whole([total, r(5, value="1"), r(5, value="2"), r(4, value="3")]) == [total]


def test_total_with_fewer_than_5_still_hidden():
    assert release_whole([r(4, "all", ""), r(5, value="1")]) == [r(5, value="1")]


def test_overlap_cannot_be_used_to_recover_a_cell():
    """A session in two cells: 5 + 5 > 6 total sessions, which is fine; the 4 stays hidden with its group."""
    rows = [r(6, "all", ""), r(5, value="1"), r(5, value="2"), r(4, value="3")]
    assert values(release_whole(rows)) == [("all", "")]
