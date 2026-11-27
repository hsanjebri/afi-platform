"""audit service on the memory store: ids, idempotence, BF18, isolation, bounds, failure logging, health."""
import logging
from datetime import UTC, datetime

import pytest

from modules.audit import contract
from modules.audit.adapters.memory import MemoryAuditStore
from modules.audit.contract import AuditEvent, AuditRejected, AuditWriteFailed, Calculation, SourceRef, Validation
from modules.audit import service

NOW = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)


def make(key="k1", **over) -> AuditEvent:
    data = dict(dedupe_key=key, at=NOW, actor="system", actor_kind="system", module="proc_contracts",
                action="proc_contracts.alert_raised", target="tender:1")
    data.update(over)
    return AuditEvent(**data)


def test_ids_are_decimal_strings_and_recorded_at_is_set():
    s = MemoryAuditStore()
    first = service.record(make("a"), store=s)
    second = service.record(make("b"), store=s)
    assert (first.id, second.id) == ("1", "2")
    assert first.recorded_at is not None and first.recorded_at.utcoffset() is not None


def test_same_key_returns_existing_entry():
    s = MemoryAuditStore()
    first = service.record(make("a", details={"x": 1}), store=s)
    again = service.record(make("a", details={"x": 2}, target="tender:9"), store=s)
    assert again == first
    assert len(service.list_events(store=s)) == 1
    assert service.existing_keys(["a"], store=s) == {"a"}


def test_bf18_action_without_validation_is_refused_and_not_stored():
    s = MemoryAuditStore()
    with pytest.raises(AuditRejected):
        service.record(make("a", action="proc_or.awarded"), store=s)
    assert service.list_events(store=s) == []
    assert service.existing_keys(["a"], store=s) == set()


def test_bf18_check_runs_before_key_lookup():
    s = MemoryAuditStore()
    service.record(make("k"), store=s)
    with pytest.raises(AuditRejected):
        service.record(make("k", action="proc_contracts.step_recorded", validation=None), store=s)
    assert len(service.list_events(store=s)) == 1


def test_bf18_action_with_rejected_validation_is_stored():
    s = MemoryAuditStore()
    stored = service.record(make("a", action="proc_contracts.step_recorded",
                                 validation=Validation(by="u1", at=NOW, decision="rejected")), store=s)
    assert stored.id
    assert service.get_event(stored.id, store=s) == stored


def test_actor_with_line_separator_is_stored_verbatim_and_rendered_on_one_line():
    s = MemoryAuditStore()
    actor = "ali\u2028bob"
    stored = service.record(make("a", actor=actor), store=s)
    assert service.get_event(stored.id, store=s).actor == actor
    line = contract.render_line(stored)
    assert "\u2028" not in line and "\n" not in line


def test_stored_history_survives_mutation_of_input_and_output():
    s = MemoryAuditStore()
    event = make("a", details={"nested": {"v": [1, 2]}},
                 calculation=Calculation(name="c", version="1", inputs={"i": [1]}),
                 sources=[SourceRef(kind="rule", ref="r1")])
    stored = service.record(event, store=s)
    event.details["nested"]["v"].append(99)
    event.details["new"] = 1

    def original(e):
        return (e.details == {"nested": {"v": [1, 2]}} and e.calculation.inputs == {"i": [1]}
                and e.sources[0].ref == "r1")

    assert original(service.get_event("1", store=s))
    assert original(service.list_events(store=s)[0])
    stored.details["nested"]["v"].append(5)
    stored.calculation.inputs["i"].append(5)
    stored.sources[0].ref = "changed"
    assert original(service.get_event("1", store=s))
    got = service.get_event("1", store=s)
    got.details["x"] = 1
    got.calculation.inputs["y"] = 1
    got.sources[0].ref = "changed"
    assert original(service.list_events(store=s)[0])
    listed = service.list_events(store=s)[0]
    listed.details.clear()
    assert original(service.get_event("1", store=s))


def test_list_order_filters_and_limit_bounds():
    s = MemoryAuditStore()
    service.record(make("a", target="tender:1", module="m1"), store=s)
    service.record(make("b", target="tender:2", module="m1"), store=s)
    service.record(make("c", target="tender:1", module="m2"), store=s)
    assert [e.dedupe_key for e in service.list_events(store=s)] == ["c", "b", "a"]
    assert [e.dedupe_key for e in service.list_events("tender:1", store=s)] == ["c", "a"]
    assert [e.dedupe_key for e in service.list_events(module="m1", store=s)] == ["b", "a"]
    assert [e.dedupe_key for e in service.list_events("tender:1", module="m1", store=s)] == ["a"]
    assert len(service.list_events(limit=2, store=s)) == 2
    for bad in (0, 1001, -1):
        with pytest.raises(ValueError):
            service.list_events(limit=bad, store=s)
    assert len(service.list_events(limit=1, store=s)) == 1
    assert len(service.list_events(limit=1000, store=s)) == 3


def test_get_event_bad_ids():
    s = MemoryAuditStore()
    service.record(make("a"), store=s)
    for bad in ("abc", "0", "-1", "", "01", "9223372036854775808"):
        assert service.get_event(bad, store=s) is None
    assert service.get_event("9223372036854775807", store=s) is None
    assert service.get_event("1", store=s).id == "1"


def test_existing_keys_empty_and_partial():
    s = MemoryAuditStore()
    service.record(make("a"), store=s)
    assert service.existing_keys([], store=s) == set()
    assert service.existing_keys(["a", "zz"], store=s) == {"a"}


class FailingStore(MemoryAuditStore):
    def append(self, event):
        raise RuntimeError("MARKER-7f3a actor=someone")

    def ping(self):
        raise RuntimeError("could not connect to postgresql://user:secret@host/db")


def test_store_failure_logs_and_raises_without_the_message(caplog):
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(AuditWriteFailed) as info:
            service.record(make("key-9"), store=FailingStore())
    exc = info.value
    assert "MARKER-7f3a" not in caplog.text and "MARKER-7f3a" not in str(exc)
    assert exc.__cause__ is None and exc.__suppress_context__ is True
    assert all(r.exc_info is None for r in caplog.records)
    for part in ("proc_contracts.alert_raised", "tender:1", "key-9", "RuntimeError"):
        assert part in caplog.text and part in str(exc)


def test_health_ok_in_memory():
    s = MemoryAuditStore()
    service.record(make("a"), store=s)
    h = service.health(store=s)
    assert h.status == "ok" and h.db_schema == "audit"
    assert h.details == {"store": "memory", "events": 1}


def test_health_down_reports_error_type_only():
    h = service.health(store=FailingStore())
    assert h.status == "down" and h.db_schema == "audit"
    assert h.details == {"store": "memory", "error": "RuntimeError"}
    assert "secret" not in h.model_dump_json()


def test_contract_goes_through_the_configured_store():
    stored = contract.record(make("a"))
    assert stored.id == "1"
    assert contract.get_event("1") == stored
    assert contract.list_events("tender:1") == [stored]
    assert contract.existing_keys(["a", "b"]) == {"a"}
    assert contract.health().details == {"store": "memory", "events": 1}
