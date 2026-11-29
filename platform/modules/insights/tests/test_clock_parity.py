"""`kernel.clock` and the insights summary must agree on the Africa/Tunis calendar day (#280).

The insights store converts an instant to its summary day in SQL with `SUMMARY_TZ`; the facts date is
computed in Python by `kernel.clock`. Two definitions of the same zone: a drift here would put a deadline
one day off between the dashboard and the briefing.
"""
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest
from kernel import clock
from modules.insights.contract import SUMMARY_TZ

INSTANTS = [datetime(2026, 11, 29, 22, 59, tzinfo=UTC), datetime(2026, 11, 29, 23, 0, tzinfo=UTC),
            datetime(2026, 12, 31, 23, 30, tzinfo=UTC), datetime(2026, 1, 1, 0, 30, tzinfo=UTC)]


def test_kernel_and_insights_name_the_same_zone():
    assert clock.TUNIS_ZONE == SUMMARY_TZ


@pytest.mark.parametrize("moment", INSTANTS)
def test_same_calendar_day_on_every_instant(moment):
    assert clock.tunis_date(moment) == moment.astimezone(ZoneInfo(SUMMARY_TZ)).date()


def test_the_day_moves_at_23h_utc():
    assert clock.tunis_date(datetime(2026, 11, 29, 23, 0, tzinfo=UTC)) == date(2026, 11, 30)
