"""R5: a day's sector breakdown is released whole, and only when nothing of that day is withheld anywhere."""
from datetime import date

import pytest

from modules.insights import projection
from modules.insights.contract import BreakdownRow

SEARCH = "dalila_conversation.search_completed"
UNMET = "dalila_conversation.search_unmet"
TURN = "dalila_conversation.turn_completed"
D1, D2 = date(2026, 11, 20), date(2026, 11, 21)


def row(day, event, dimension, value, events, sessions):
    return BreakdownRow(day=day, event_name=event, dimension=dimension, value=value,
                        n_events=events, n_sessions=sessions)


def clean_day(day):
    """Every Dalila row at 5 sessions or more; sector cells 6, 5, 5 sessions adding up to the `all` events."""
    return [
        row(day, SEARCH, "all", "", 20, 12),
        row(day, SEARCH, "governorate_id", "10", 20, 12),
        row(day, SEARCH, "zone_code", "1", 12, 7),
        row(day, SEARCH, "zone_code", "2", 8, 5),
        row(day, SEARCH, "area_band", "1000_4999", 20, 12),
        row(day, SEARCH, "outcome", "ranked", 20, 12),
        row(day, SEARCH, "sector", "sector_a", 8, 6),
        row(day, SEARCH, "sector", "sector_b", 6, 5),
        row(day, SEARCH, "sector", "sector_c", 6, 5),
        row(day, UNMET, "all", "", 6, 5),
        row(day, UNMET, "zone_code", "1", 6, 5),
        row(day, UNMET, "governorate_id", "10", 6, 5),
        row(day, UNMET, "area_band", "1000_4999", 6, 5),
        row(day, UNMET, "outcome", "none_found", 6, 5),
        row(day, TURN, "all", "", 40, 12),
        row(day, TURN, "step", "governorate", 12, 12),
        row(day, TURN, "step", "zone", 10, 10),
        row(day, TURN, "outcome", "question", 30, 12),
        row(day, TURN, "language", "fr", 30, 9),
        row(day, TURN, "language", "ar", 10, 5),
        row(day, TURN, "channel", "web", 40, 12),
    ]


def sector_rows(rows):
    return [r for r in rows if r.dimension == "sector"]


def replace(rows, event, dimension, value, events=None, sessions=None):
    out = []
    for r in rows:
        if (r.event_name, r.dimension, r.value) == (event, dimension, value):
            r = r.model_copy(update={k: v for k, v in (("n_events", events), ("n_sessions", sessions))
                                     if v is not None})
        out.append(r)
    return out


def test_whole_clean_day_released():
    out = projection.release_sector(clean_day(D1))
    assert [(r.value, r.n_sessions) for r in out] == [("sector_a", 6), ("sector_b", 5), ("sector_c", 5)]
    assert all(r.dimension == "sector" and r.event_name == SEARCH for r in out)


def test_every_cell_at_5_released():
    rows = replace(replace(clean_day(D1), SEARCH, "sector", "sector_a", sessions=5), SEARCH, "sector", "sector_a")
    assert len(projection.release_sector(rows)) == 3


def test_one_sector_cell_at_4_withholds_the_day():
    rows = replace(clean_day(D1), SEARCH, "sector", "sector_b", sessions=4)
    assert projection.release_sector(rows) == []


def test_round2_red_team_hidden_zone_withholds_the_day():
    rows = round2_rows(zone_b_sessions=4)
    assert projection.release_sector(rows) == []


def test_round2_red_team_control_zone_at_5_releases():
    out = projection.release_sector(round2_rows(zone_b_sessions=5))
    assert [(r.value, r.n_events, r.n_sessions) for r in out] == [("sector_a", 8, 8), ("sector_b", 8, 8)]


def round2_rows(zone_b_sessions):
    """One session key, every search unmet: search_completed and search_unmet carry the same rows."""
    rows = []
    for event in (SEARCH, UNMET):
        rows += [row(D1, event, "all", "", 16, 8), row(D1, event, "governorate_id", "10", 16, 8),
                 row(D1, event, "zone_code", "A", 9, 5), row(D1, event, "zone_code", "B", 7, zone_b_sessions)]
    rows += [row(D1, SEARCH, "sector", "sector_a", 8, 8), row(D1, SEARCH, "sector", "sector_b", 8, 8)]
    rows += [row(D1, TURN, "all", "", 40, 12), row(D1, TURN, "step", "zone", 10, 10),
             row(D1, TURN, "outcome", "question", 30, 12)]
    return rows


def test_round1_red_team_5_5_4_against_known_total_14_shows_nothing():
    rows = clean_day(D1)
    rows = [r for r in rows if r.dimension != "sector"]
    rows = replace(rows, SEARCH, "all", "", events=14, sessions=14)
    rows += [row(D1, SEARCH, "sector", "sector_a", 5, 5), row(D1, SEARCH, "sector", "sector_b", 5, 5),
             row(D1, SEARCH, "sector", "sector_c", 4, 4)]
    assert projection.release_sector(rows) == []


def test_round1_overlapping_memberships_withhold():
    # 20 sessions in sector_a; three sessions in both sector_b and sector_c: each holds 3, memberships sum to 6
    rows = [r for r in clean_day(D1) if r.dimension != "sector"]
    rows = replace(rows, SEARCH, "all", "", events=26, sessions=23)
    rows += [row(D1, SEARCH, "sector", "sector_a", 20, 20), row(D1, SEARCH, "sector", "sector_b", 3, 3),
             row(D1, SEARCH, "sector", "sector_c", 3, 3)]
    assert projection.release_sector(rows) == []


@pytest.mark.parametrize("event,dimension,value", [
    (SEARCH, "governorate_id", "10"),
    (SEARCH, "zone_code", "2"),
    (UNMET, "zone_code", "1"),
    (UNMET, "governorate_id", "10"),
    (UNMET, "area_band", "1000_4999"),
    (UNMET, "outcome", "none_found"),
    (UNMET, "all", ""),
])
def test_held_cell_in_another_view_withholds(event, dimension, value):
    rows = replace(clean_day(D1), event, dimension, value, sessions=4)
    assert projection.release_sector(rows) == []


def test_held_governorate_cell_withholds():
    test_held_cell_in_another_view_withholds(SEARCH, "governorate_id", "10")


def test_held_zone_cell_withholds():
    test_held_cell_in_another_view_withholds(SEARCH, "zone_code", "2")


def test_held_unmet_cell_withholds():
    for dimension, value in (("zone_code", "1"), ("governorate_id", "10"), ("area_band", "1000_4999"),
                             ("outcome", "none_found"), ("all", "")):
        assert projection.release_sector(replace(clean_day(D1), UNMET, dimension, value, sessions=4)) == []


def test_held_unanswered_or_turn_total_withholds():
    for dimension, value in (("outcome", "question"), ("all", "")):
        assert projection.release_sector(replace(clean_day(D1), TURN, dimension, value, sessions=4)) == []


def test_held_journey_step_withholds():
    assert projection.release_sector(replace(clean_day(D1), TURN, "step", "zone", sessions=4)) == []


def test_held_language_or_channel_withholds():
    assert projection.release_sector(replace(clean_day(D1), TURN, "language", "ar", sessions=4)) == []
    assert projection.release_sector(replace(clean_day(D1), TURN, "channel", "web", sessions=4)) == []


def test_held_search_area_band_or_outcome_withholds():
    assert projection.release_sector(replace(clean_day(D1), SEARCH, "area_band", "1000_4999", sessions=4)) == []
    assert projection.release_sector(replace(clean_day(D1), SEARCH, "outcome", "ranked", sessions=4)) == []


def test_duplicated_all_row_withholds():
    rows = clean_day(D1) + [row(D1, SEARCH, "all", "", 20, 12)]
    assert len([r for r in rows if (r.event_name, r.dimension) == (SEARCH, "all")]) == 2
    assert projection.release_sector(rows) == []


def test_search_all_row_at_4_withholds():
    # the sector cells still partition the `all` row (20 events); only its 4 sessions are held
    rows = replace(clean_day(D1), SEARCH, "all", "", events=20, sessions=4)
    assert sum(r.n_events for r in sector_rows(rows)) == 20
    assert projection.release_sector(rows) == []


def test_incomplete_partition_withholds():
    # events without a sector, as before the deploy: the sector cells add up to less than the `all` row
    rows = replace(clean_day(D1), SEARCH, "all", "", events=25)
    assert projection.release_sector(rows) == []
    rows = replace(clean_day(D1), SEARCH, "all", "", events=15)
    assert projection.release_sector(rows) == []


def test_missing_all_row_withholds():
    rows = [r for r in clean_day(D1) if not (r.event_name == SEARCH and r.dimension == "all")]
    assert projection.release_sector(rows) == []


def test_a_held_cell_on_another_day_does_not_withhold():
    held = replace(clean_day(D2), UNMET, "zone_code", "1", sessions=4)
    out = projection.release_sector(clean_day(D1) + held)
    assert {r.day for r in out} == {D1} and len(out) == 3


def test_rassed_rows_are_ignored():
    rassed = [row(D1, "proc_contracts.step_recorded", "step", "opened", 1, 1),
              row(D1, "proc_contracts.step_recorded", "all", "", 1, 1)]
    assert len(projection.release_sector(clean_day(D1) + rassed)) == 3
    assert projection.release_sector(rassed) == []


def test_release_does_not_depend_on_values_or_order():
    base = clean_day(D1)
    renamed = [r.model_copy(update={"value": {"sector_a": "zz", "sector_b": "aa", "sector_c": "mm"}.get(
        r.value, r.value)}) if r.dimension == "sector" else r for r in base]
    assert len(projection.release_sector(renamed)) == len(projection.release_sector(base)) == 3
    assert len(projection.release_sector(list(reversed(base)))) == 3
    held = replace(base, SEARCH, "sector", "sector_b", sessions=4)
    assert projection.release_sector(list(reversed(held))) == projection.release_sector(held) == []


def test_search_unmet_has_no_sector_dimension():
    assert "sector" not in projection.DIMENSIONS[UNMET]
    rows = clean_day(D1) + [row(D1, UNMET, "sector", "sector_a", 6, 5)]
    assert all(r.event_name == SEARCH for r in projection.release_sector(rows))


def test_released_rows_sorted_by_day_then_value():
    out = projection.release_sector(clean_day(D2) + clean_day(D1))
    assert [(r.day, r.value) for r in out] == sorted((r.day, r.value) for r in out)
