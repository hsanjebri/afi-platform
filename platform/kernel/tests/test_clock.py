"""The facts date: Africa/Tunis, not the server's UTC date (J120 moves by a day near 23h UTC)."""
from datetime import UTC, date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from kernel import clock, config

# Tunisia has had no daylight saving since 2009: UTC+1 all year, an independent reference for the zone.
UTC_PLUS_ONE = timezone(timedelta(hours=1))


def test_23h30_utc_is_next_day_in_tunis():
    assert clock.tunis_date(datetime(2026, 11, 29, 23, 30, tzinfo=UTC)) == date(2026, 11, 30)


def test_midnight_boundary_22h59_vs_23h00_utc():
    before = datetime(2026, 11, 29, 22, 59, tzinfo=UTC)
    at = datetime(2026, 11, 29, 23, 0, tzinfo=UTC)
    assert clock.tunis_date(before) == date(2026, 11, 29)
    assert clock.tunis_date(at) == date(2026, 11, 30)


@pytest.mark.parametrize("moment", [
    datetime(2026, 1, 1, 0, 0, tzinfo=UTC),
    datetime(2026, 3, 29, 23, 0, tzinfo=UTC),
    datetime(2026, 6, 30, 12, 0, tzinfo=UTC),
    datetime(2026, 10, 25, 22, 59, tzinfo=UTC),
    datetime(2026, 12, 31, 23, 30, tzinfo=UTC),
])
def test_tunis_date_is_the_calendar_day_at_utc_plus_one(moment):
    assert clock.tunis_date(moment) == moment.astimezone(UTC_PLUS_ONE).date()


def test_naive_instant_is_read_as_utc():
    assert clock.tunis_date(datetime(2026, 11, 29, 23, 30)) == date(2026, 11, 30)


def test_settings_as_of_override_wins(monkeypatch):
    pinned = date(2026, 11, 27)
    monkeypatch.setattr(config, "get_settings", lambda: SimpleNamespace(as_of=pinned))
    assert clock.facts_date(datetime(2026, 11, 29, 23, 30, tzinfo=UTC)) == pinned


def test_facts_date_follows_the_tunis_day_without_override(monkeypatch):
    monkeypatch.setattr(config, "get_settings", lambda: SimpleNamespace(as_of=None))
    assert clock.facts_date(datetime(2026, 11, 29, 23, 30, tzinfo=UTC)) == date(2026, 11, 30)
