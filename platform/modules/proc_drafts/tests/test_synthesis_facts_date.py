"""`dg_synthesis` reads the facts date (Africa/Tunis) of `now`, not the server's date (#280).

A draft made at 23:30 UTC on 20 June is already 21 June in Tunis (UTC+1, no DST): its date, its dedupe target and
the date handed to proc_or follow that day. Two clicks in the same Tunis day still dedupe."""
from datetime import UTC, date, datetime

import pytest

from modules.proc_drafts import synthesis
from modules.proc_drafts.tests.test_dg_synthesis import World, lot_risk, s, trail  # noqa: F401  (fixtures)

LATE_EVENING_UTC = datetime(2030, 6, 20, 23, 30, tzinfo=UTC)   # 00:30 on 21 June in Tunis
BEFORE_MIDNIGHT_TUNIS = datetime(2030, 6, 20, 22, 59, tzinfo=UTC)   # 23:59 on 20 June in Tunis
AFTER_MIDNIGHT_TUNIS = datetime(2030, 6, 20, 23, 0, tzinfo=UTC)     # 00:00 on 21 June in Tunis


@pytest.fixture
def world(monkeypatch):
    w = World(monkeypatch)
    w.risks = [lot_risk("1.1", risk=0.8)]
    w.dates: list = []
    original = w.save_all

    def save_all(threshold=0.5, settings=None, as_of=None):
        w.dates.append(as_of)
        return original(threshold, settings)

    monkeypatch.setattr(synthesis.or_contract, "save_all", save_all)
    return w


def test_as_of_follows_now_in_tunis(s, world):
    draft = synthesis.dg_synthesis(now=LATE_EVENING_UTC, store=s)
    assert draft.fields["as_of"] == "2030-06-21"
    assert draft.calculation.inputs["as_of"] == "2030-06-21"
    assert draft.target.startswith("portfolio:2030-06-21:")
    assert world.dates and set(world.dates) == {date(2030, 6, 21)}


def test_fingerprint_changes_across_tunis_midnight(s, world):
    before = synthesis.dg_synthesis(now=BEFORE_MIDNIGHT_TUNIS, store=s)
    after = synthesis.dg_synthesis(now=AFTER_MIDNIGHT_TUNIS, store=s)
    assert (before.fields["as_of"], after.fields["as_of"]) == ("2030-06-20", "2030-06-21")
    assert before.target != after.target and before.id != after.id


def test_same_day_dedupes(s, world):
    first = synthesis.dg_synthesis(now=datetime(2030, 6, 20, 8, 0, tzinfo=UTC), store=s)
    second = synthesis.dg_synthesis(now=datetime(2030, 6, 20, 21, 0, tzinfo=UTC), store=s)   # 22:00 in Tunis, same day
    assert first.id == second.id and first.target == second.target
