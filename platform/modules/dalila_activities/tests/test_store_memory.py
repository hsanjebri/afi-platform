"""The shared store cases on the memory store, plus what only the memory store can show: the per-zone lock."""
import threading

import pytest

from modules.dalila_activities.contract import NewRow
from modules.dalila_activities.store import MemoryStore
from modules.dalila_activities.tests import store_cases as cases


def _bind(case):
    def run():
        case(MemoryStore)
    run.__name__ = run.__qualname__ = case.__name__
    return run


for _case in cases.ALL_CASES:
    globals()[_case.__name__] = _bind(_case)


def test_memory_store_takes_no_arguments():
    assert MemoryStore().ping() is True
    with pytest.raises(TypeError):
        MemoryStore(1)  # type: ignore[call-arg]


def _writes(store, document):
    """Every write, as a zero-argument call on a prepared store."""
    attempt = cases.begin(store, nonce="w")
    return {
        "save_extraction": lambda: cases.extract(store, sha="9" * 64, zone_document_id=3),
        "make_current": lambda: store.make_current(document.id, cases.T0),
        "insert_row": lambda: store.insert_row(NewRow(
            kind="activity", zone_code=cases.ZONE, activity_id="glass", status="forbidden", document_id=document.id,
            page=1, quote="Le verre est interdit ici."), "person"),
        "save_row": lambda: store.save_row(store.get_row(1), 1),
        "begin_confirmation": lambda: cases.begin(store, nonce="x"),
        "activate_confirmation": lambda: cases.activate(store, attempt),
        "fail_confirmation": lambda: store.fail_confirmation(attempt.id),
    }


@pytest.mark.parametrize("name", ["save_extraction", "make_current", "insert_row", "save_row", "begin_confirmation",
                                  "activate_confirmation", "fail_confirmation"])
def test_every_zone_write_waits_for_the_zone_lock(name):
    store = MemoryStore()
    document = cases.extract(store)
    call = _writes(store, document)[name]
    done = threading.Event()
    with store._zone_lock(cases.ZONE):
        thread = threading.Thread(target=lambda: (call(), done.set()), daemon=True)
        thread.start()
        assert not done.wait(0.3), f"{name} wrote while another writer held the zone lock"
    assert done.wait(5)
    thread.join(5)


def test_a_write_in_another_zone_does_not_wait():
    store = MemoryStore()
    cases.extract(store)
    done = threading.Event()
    with store._zone_lock(cases.ZONE):
        thread = threading.Thread(
            target=lambda: (cases.extract(store, sha="e" * 64, zone=cases.ZONE + 1, zone_document_id=9), done.set()),
            daemon=True)
        thread.start()
        assert done.wait(5)
    thread.join(5)


def test_two_threads_activating_one_fingerprint_leave_one_active():
    store = MemoryStore()
    cases.extract(store)
    attempts = [cases.begin(store, cases.ALICE, nonce="a"), cases.begin(store, cases.BOB, nonce="b")]
    results = []
    threads = [threading.Thread(target=lambda a=a: results.append(cases.activate(store, a)[0])) for a in attempts]
    [t.start() for t in threads]
    [t.join(5) for t in threads]
    assert sorted(results) == ["activated", "already_confirmed"]
    active = [store.get_confirmation(a.id) for a in attempts if store.get_confirmation(a.id).state == "active"]
    assert len(active) == 1 and store.active_confirmation(cases.ZONE).id == active[0].id
