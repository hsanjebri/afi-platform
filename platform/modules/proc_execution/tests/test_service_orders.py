"""Phase « service_orders » (#68): start, then stop and resume in turn, dates never going back."""
import pytest

from modules.proc_execution import service
from modules.proc_execution.contract import PhaseRejected, ServiceOrder
from modules.proc_execution.tests.phase_helpers import REF, day, known_lots, record, store, trail  # noqa: F401


def order(kind, offset) -> ServiceOrder:
    return ServiceOrder(contract_ref=REF, kind=kind, issued_on=day(offset))


def kinds(store):
    return [o.kind for o in service.phase_history("service_orders", REF, store=store)]


def test_sequence_start_stop_resume_boundary(store):
    record(order("start", -10), store)
    record(order("stop", -5), store)
    record(order("resume", -5), store)                                  # same-day stop and resume are fine
    record(order("stop", -5), store)
    assert kinds(store) == ["start", "stop", "resume", "stop"]


def test_first_order_must_be_start_boundary(store):
    for kind in ("stop", "resume"):
        with pytest.raises(PhaseRejected, match="premier ordre"):
            record(order(kind, -1), store)
    assert kinds(store) == []
    assert record(order("start", -1), store).kind == "start"


def test_second_start_rejected_boundary(store):
    record(order("start", -10), store)
    with pytest.raises(PhaseRejected, match="déjà un ordre de démarrage"):
        record(order("start", -9), store)
    record(order("stop", -8), store)
    with pytest.raises(PhaseRejected, match="déjà un ordre de démarrage"):
        record(order("start", -7), store)                              # not after a stop either: that is a resume
    assert kinds(store) == ["start", "stop"]


def test_stop_while_stopped_rejected_boundary(store):
    record(order("start", -10), store)
    record(order("stop", -9), store)
    with pytest.raises(PhaseRejected, match="déjà à l'arrêt"):
        record(order("stop", -8), store)


def test_resume_while_running_rejected_boundary(store):
    record(order("start", -10), store)
    with pytest.raises(PhaseRejected, match="rien à reprendre"):
        record(order("resume", -9), store)
    record(order("stop", -8), store)
    record(order("resume", -7), store)
    with pytest.raises(PhaseRejected, match="rien à reprendre"):
        record(order("resume", -6), store)


def test_order_date_not_before_previous_boundary(store):
    record(order("start", -10), store)
    with pytest.raises(PhaseRejected, match="avant le précédent"):
        record(order("stop", -11), store)                              # one day before the start
    assert record(order("stop", -10), store).issued_on == day(-10)     # the same day is accepted
