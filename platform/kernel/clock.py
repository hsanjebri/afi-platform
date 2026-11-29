"""Wall clock in Africa/Tunis. It never reads AS_OF: that only pins the date of the facts."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

TUNIS = ZoneInfo("Africa/Tunis")


def tunis_date(moment: datetime) -> date:
    """The calendar date of an aware moment in Africa/Tunis."""
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("tunis_date needs a timezone-aware datetime")
    return moment.astimezone(TUNIS).date()
