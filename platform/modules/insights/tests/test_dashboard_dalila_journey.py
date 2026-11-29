"""Journey view: sessions per funnel step and day, continuation computed in code, nothing invented for a held cell."""
import pytest

from modules.insights import contract as insights
from modules.insights.tests.dalila_dashboard_helpers import D1, D2, DAY_FROM, DAY_TO, TURN, row, use_summary


def journey(monkeypatch, rows, **window):
    use_summary(monkeypatch, rows)
    return insights.dalila_phase_two(window.get("day_from", DAY_FROM), window.get("day_to", DAY_TO)).journey


def step(day, name, events=10, sessions=5):
    return row(day, TURN, "step", name, events=events, sessions=sessions)


def test_five_sessions_released_four_withholds_the_whole_day(monkeypatch):
    assert journey(monkeypatch, [step(D1, "governorate", sessions=5), step(D1, "zone", sessions=4)]) == []
    cells = journey(monkeypatch, [step(D1, "governorate", sessions=5), step(D1, "zone", sessions=5)])
    assert [(c.step, c.n_sessions) for c in cells] == [("governorate", 5), ("zone", 5)]


def test_missing_step_is_absent_not_zero(monkeypatch):
    cells = journey(monkeypatch, [step(D1, "governorate", sessions=6), step(D1, "ranked", sessions=5)])
    assert {c.step for c in cells} == {"governorate", "ranked"}
    assert all(c.n_sessions >= 5 for c in cells)


def test_no_cross_day_sum_two_days_of_three_sessions_stay_withheld(monkeypatch):
    cells = journey(monkeypatch, [step(D1, "zone", sessions=3), step(D2, "zone", sessions=3)])
    assert cells == []


def test_continuation_rate_is_exact(monkeypatch):
    cells = journey(monkeypatch, [step(D1, "governorate", sessions=10), step(D1, "zone", sessions=8)])
    assert cells[0].continuation is None            # first step has no predecessor
    assert cells[1].step == "zone" and cells[1].continuation == 8 / 10 == 0.8


def test_continuation_none_when_the_previous_step_is_withheld(monkeypatch):
    cells = journey(monkeypatch, [step(D1, "governorate", sessions=4), step(D1, "zone", sessions=5)])
    assert cells == []        # the zone cell is no longer released next to a withheld governorate cell


def test_continuation_is_judged_per_day(monkeypatch):
    cells = journey(monkeypatch, [
        step(D1, "governorate", sessions=10), step(D2, "zone", sessions=6), step(D1, "zone", sessions=5),
    ])
    by = {(c.day, c.step): c.continuation for c in cells}
    assert by[(D1, "zone")] == 0.5 and by[(D2, "zone")] is None


def test_cells_sorted_by_day_then_funnel_order(monkeypatch):
    cells = journey(monkeypatch, [step(D2, "governorate"), step(D1, "done"), step(D1, "governorate"), step(D1, "zone")])
    assert [(c.day, c.step) for c in cells] == [(D1, "governorate"), (D1, "zone"), (D1, "done"), (D2, "governorate")]


def test_unknown_step_value_is_ignored(monkeypatch):
    assert journey(monkeypatch, [step(D1, "secret_step")]) == []


def test_empty_range(monkeypatch):
    assert journey(monkeypatch, []) == []


def test_window_longer_than_366_days_is_refused(monkeypatch):
    use_summary(monkeypatch, [])
    with pytest.raises(ValueError):
        insights.dalila_phase_two(DAY_FROM.replace(year=2025), DAY_TO)


def test_zone_continuation_is_against_governorate_with_or_without_sector(monkeypatch):
    base = [step(D1, "governorate", sessions=10), step(D1, "zone", sessions=6)]
    with_sector = journey(monkeypatch, base + [step(D1, "sector", sessions=8)])
    by = {c.step: c.continuation for c in with_sector}
    assert by["zone"] == 0.6 and by["sector"] == 0.8
    without = journey(monkeypatch, base)
    assert {c.step: c.continuation for c in without}["zone"] == 0.6


def test_sector_cell_sorted_between_governorate_and_zone(monkeypatch):
    cells = journey(monkeypatch, [step(D1, "zone"), step(D1, "sector"), step(D1, "governorate")])
    assert [c.step for c in cells] == ["governorate", "sector", "zone"]
