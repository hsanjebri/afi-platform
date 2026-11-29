from datetime import date, datetime, timezone

import pytest

from kernel import config
from kernel.clock import tunis_date


def test_utc_2259_sunday_is_still_sunday_in_tunis():
    assert tunis_date(datetime(2030, 7, 7, 22, 59, tzinfo=timezone.utc)) == date(2030, 7, 7)


def test_utc_2300_sunday_is_monday_in_tunis():
    assert tunis_date(datetime(2030, 7, 7, 23, 0, tzinfo=timezone.utc)) == date(2030, 7, 8)


def test_naive_datetime_is_refused():
    with pytest.raises(ValueError):
        tunis_date(datetime(2030, 7, 7, 12, 0))


def test_as_of_does_not_change_the_tunis_date(monkeypatch):
    moment = datetime(2030, 7, 7, 23, 0, tzinfo=timezone.utc)
    before = tunis_date(moment)
    monkeypatch.setenv("AS_OF", "2020-01-01")
    config.get_settings.cache_clear()
    try:
        assert config.get_settings().as_of == date(2020, 1, 1)
        assert tunis_date(moment) == before == date(2030, 7, 8)
    finally:
        config.get_settings.cache_clear()
