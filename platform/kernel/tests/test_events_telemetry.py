from kernel.events import Event, EventBus
from kernel.health import ModuleHealth, stub_health
from kernel.telemetry import timed


def test_publish_reaches_exact_and_wildcard_subscribers():
    bus, seen = EventBus(), []
    bus.subscribe("proc_contracts.alert_raised", lambda e: seen.append(("exact", e.payload["lot"])))
    bus.subscribe("*", lambda e: seen.append(("any", e.name)))
    assert bus.publish(Event("proc_contracts.alert_raised", {"lot": "12"}, "proc_contracts")) == 2
    assert seen == [("exact", "12"), ("any", "proc_contracts.alert_raised")]


def test_failing_handler_does_not_stop_others():
    bus, seen = EventBus(), []

    def boom(_):
        raise RuntimeError("x")

    bus.subscribe("a", boom)
    bus.subscribe("a", lambda e: seen.append(e.name))
    assert bus.publish(Event("a", {}, "test")) == 1 and seen == ["a"]
    bus.unsubscribe("a", boom)
    assert bus.publish(Event("a", {}, "test")) == 1


def test_timed_records_duration():
    with timed("unit") as t:
        sum(range(1000))
    assert t["ms"] >= 0


def test_health_models():
    h = stub_health("voice", None, ["transcribe"])
    assert h == ModuleHealth(module="voice", status="stub", details={"planned": ["transcribe"]})
