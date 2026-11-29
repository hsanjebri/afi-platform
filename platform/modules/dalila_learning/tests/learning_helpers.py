"""Shared fixtures of the learning tests: evidence goes in through the real `capture`, never by insertion."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from modules.dalila_learning import contract
from modules.dalila_learning.contract import concept_for_zone

TUNIS = ZoneInfo("Africa/Tunis")
DAY1 = datetime(2026, 11, 20, 10, 0, tzinfo=TUNIS)
DAY2 = DAY1 + timedelta(days=1)
TONIGHT = datetime(2026, 11, 29, 3, 15, tzinfo=TUNIS)


def typed(term: str, zone: int, conversation: str, when: datetime = DAY1) -> contract.CaptureResult:
    return contract.capture(term_raw=term, concept_iri=concept_for_zone(zone), conversation_id=conversation,
                            typed=True, now=when)


def feed(term: str, zone: int, conversations: int, *, dates: int = 2, prefix: str | None = None) -> None:
    """`conversations` distinct conversations for the term, spread over `dates` Tunis days."""
    prefix = prefix or f"{term}-{zone}"
    for index in range(conversations):
        result = typed(term, zone, f"{prefix}-{index}", DAY1 + timedelta(days=index % dates))
        assert result.stored, result.reason
