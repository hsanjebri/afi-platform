"""The facts date: the calendar day of Africa/Tunis, never the server's own date.

Every deadline and risk figure is computed against one date: the day a person reads the data, in the
agency's timezone. `tunis_date` converts one instant; `facts_date` adds the `AS_OF` replay override so a
demo or a test can pin the day. Modules read the facts date here instead of `date.today()`.
"""
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from kernel import config

TUNIS_ZONE = "Africa/Tunis"
_TUNIS = ZoneInfo(TUNIS_ZONE)


def tunis_date(now: datetime | None = None) -> date:
    """The Africa/Tunis calendar date of `now` (default: the current instant); a naive `now` is UTC."""
    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(_TUNIS).date()


def facts_date(now: datetime | None = None) -> date:
    """The date the facts are read at: the pinned `AS_OF` day when set, else the Africa/Tunis date of `now`."""
    return config.get_settings().as_of or tunis_date(now)
