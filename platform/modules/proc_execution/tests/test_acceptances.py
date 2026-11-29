"""Phase « acceptances » (#68): provisional, then final, each once, never going back in time."""
import pytest

from modules.proc_execution import service
from modules.proc_execution.contract import Acceptance, PhaseRejected
from modules.proc_execution.tests.phase_helpers import REF, day, known_lots, record, store, trail  # noqa: F401


def acceptance(kind, offset, reserves=False) -> Acceptance:
    return Acceptance(contract_ref=REF, kind=kind, on=day(offset), with_reserves=reserves)


def test_final_on_the_provisional_day_accepted_boundary(store):
    record(acceptance("provisional", -5, reserves=True), store)
    assert record(acceptance("final", -5), store).on == day(-5)
    got = service.phase_history("acceptances", REF, store=store)
    assert [(a.kind, a.with_reserves) for a in got] == [("provisional", True), ("final", False)]


def test_final_without_provisional_rejected_boundary(store):
    with pytest.raises(PhaseRejected, match="suppose une réception provisoire"):
        record(acceptance("final", -1), store)
    assert store.history("acceptances", REF) == []
    assert record(acceptance("provisional", -1), store).kind == "provisional"        # a provisional alone is fine


def test_final_before_provisional_rejected_boundary(store):
    record(acceptance("provisional", -5), store)
    with pytest.raises(PhaseRejected, match="précède la provisoire"):
        record(acceptance("final", -6), store)                                        # one day before


def test_second_provisional_rejected_boundary(store):
    record(acceptance("provisional", -5), store)
    with pytest.raises(PhaseRejected, match="provisoire est déjà"):
        record(acceptance("provisional", -4), store)


def test_second_final_rejected_boundary(store):
    record(acceptance("provisional", -5), store)
    record(acceptance("final", -4), store)
    with pytest.raises(PhaseRejected, match="définitive est déjà"):
        record(acceptance("final", -3), store)
    assert len(store.history("acceptances", REF)) == 2
