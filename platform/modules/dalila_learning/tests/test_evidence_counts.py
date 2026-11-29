from datetime import timedelta

from modules.dalila_learning import store
from modules.dalila_learning.tests.learning_helpers import DAY1, DAY2, TUNIS, typed


def test_two_dates_are_counted():
    typed("lac2", 3, "c1", DAY1)
    typed("lac2", 3, "c2", DAY2)
    counts = store.store().counts(["lac2"])["lac2"]
    assert (counts.conversations, counts.dates) == (2, 2)


def test_the_tunis_date_not_the_utc_date_is_counted():
    from datetime import datetime
    late = datetime(2026, 11, 20, 23, 30, tzinfo=TUNIS)     # 22:30 UTC, still the 20th in Tunis
    early = late + timedelta(hours=2)                       # 01:30 on the 21st in Tunis
    typed("lac2", 3, "c1", late)
    typed("lac2", 3, "c2", early)
    assert store.store().counts(["lac2"])["lac2"].dates == 2


def test_counts_split_by_concept():
    typed("lac2", 3, "c1")
    typed("lac2", 3, "c2")
    typed("lac2", 4, "c3")
    counts = store.store().counts(["lac2", "unknown"])
    assert counts["lac2"].per_concept == {"https://afi-platform.invalid/dalila/id/zone/3": 2,
                                          "https://afi-platform.invalid/dalila/id/zone/4": 1}
    assert counts["lac2"].conversations == 3 and "unknown" not in counts


def test_purge_deletes_only_strictly_older_evidence():
    from modules.dalila_learning.contract import EVIDENCE_RETENTION_DAYS
    today = DAY1.date() + timedelta(days=200)
    typed("lac2", 3, "old", DAY1)
    cutoff = today - timedelta(days=EVIDENCE_RETENTION_DAYS)
    typed("lac2", 3, "edge", DAY1.replace(year=cutoff.year, month=cutoff.month, day=cutoff.day))
    assert store.store().purge_evidence(cutoff) == 1
    assert store.store().counts(["lac2"])["lac2"].conversations == 1
