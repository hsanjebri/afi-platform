"""#35 done when: "a synonym learned at night is understood the next day and can be undone".

Everything goes through the public contracts: real conversation turns (a typed word, then a zone button), the
real capture and guards scan, the night run with the Dalila probe, and `dalila_semantic.map_concepts` as the
consumer. This test lives in `app/tests` because it wires four modules, which a module's own tests may not do.

Stated limit: the guided flow (`dalila_conversation`) does not call `map_concepts` yet, so "understood" is proved
on that public consumer path, not on a visitor screen.
"""
import dataclasses
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.learning.probe import DalilaMappingProbe
from modules.dalila_conversation import contract as conversation
from modules.dalila_conversation import memory
from modules.dalila_conversation.contract import ConverseRequest
from modules.dalila_conversation.tests.conversation_helpers import DEVICE, stub_agent, using, world
from modules.dalila_learning import contract as learning
from modules.dalila_learning import store
from modules.dalila_ontology import service as ontology_service
from modules.dalila_ontology.abox import ZoneFacts
from modules.dalila_ontology.adapters.memory import MemoryStore
from modules.dalila_ontology.contract import ConsistencyReport
from modules.dalila_semantic import catalogue
from modules.dalila_semantic import contract as semantic
from modules.dalila_semantic import service as semantic_service
from modules.dalila_semantic.tests.fakes import FakeStateStore

TUNIS = ZoneInfo("Africa/Tunis")
ZONE_3 = learning.concept_for_zone(3)
FIRST_DAY = datetime(2026, 11, 20, 10, 0, tzinfo=TUNIS)
TONIGHT = datetime(2026, 11, 29, 3, 15, tzinfo=TUNIS)


class FakeReader:
    def import_run(self):
        return "run-fake"

    def zones(self):
        return [ZoneFacts(code=3, name_fr="Lac Deux", name_ar=None, amenities=(), service_categories=()),
                ZoneFacts(code=4, name_fr="Zone Bardo", name_ar=None, amenities=(), service_categories=())]


def consistent(graph):
    return ConsistencyReport(consistent=True, reasoner="hermit", seconds=0.0)


def rebuild() -> None:
    ontology_service.rebuild(store=ontology_service.store(), reader=FakeReader(), reasoner=consistent)
    catalogue.reset()


@pytest.fixture
def world_of_zones(monkeypatch):
    monkeypatch.setattr(ontology_service, "_memory_store", MemoryStore())     # isolated from the process-wide one
    store.reset()
    memory.reset()
    catalogue.reset()
    ports = dataclasses.replace(semantic_service.default_ports(), state=FakeStateStore(None))   # no index, no model
    monkeypatch.setattr("modules.dalila_semantic.service.default_ports", lambda: ports)
    stub_agent(monkeypatch)
    rebuild()
    yield
    store.reset()
    memory.reset()
    catalogue.reset()


def exact_zones(text: str) -> list[tuple[str, str]]:
    return [(found.iri, found.how) for found in semantic.map_concepts(text).matched]


def a_visitor_resolves(monkeypatch, term: str, when: datetime) -> None:
    """One conversation: a governorate, a typed word the flow does not know, then the zone button."""
    real = learning.capture
    monkeypatch.setattr(learning, "capture", lambda **kw: real(**kw, now=when))
    with using(world()):
        first = conversation.converse(ConverseRequest(device_id=DEVICE, choice="governorate:20"))
        cid = first.conversation_id
        assert conversation.converse(ConverseRequest(device_id=DEVICE, conversation_id=cid, text=term)
                                     ).outcome == "restate"
        assert conversation.converse(ConverseRequest(device_id=DEVICE, conversation_id=cid, choice="zone:3")
                                     ).step == "area"
    monkeypatch.setattr(learning, "capture", real)


def probe() -> DalilaMappingProbe:
    return DalilaMappingProbe(["lac deux", "zone bardo"])        # real `map_concepts`, questions the term cannot touch


def test_a_synonym_learned_at_night_is_understood_the_next_day_and_can_be_undone(world_of_zones, monkeypatch):
    assert exact_zones("lac2") == []                                           # unknown before the night
    for index in range(5):                                                     # five conversations, two Tunis days
        a_visitor_resolves(monkeypatch, "lac2", FIRST_DAY + timedelta(days=index % 2))
    assert exact_zones("lac2") == []                                           # evidence alone teaches nothing

    report = learning.run_night(evaluator=probe(), now=TONIGHT)
    assert (report.state, report.published) == ("completed", 1)

    assert exact_zones("lac2") == [(ZONE_3, "exact")]                          # understood the next day
    rebuild()
    assert exact_zones("lac2") == [(ZONE_3, "exact")]                          # the overlay survives a rebuild

    decision = learning.undo("lac2", by="chef de service")
    assert (decision.kind, decision.by) == ("withdrawn", "chef de service")
    assert exact_zones("lac2") == []                                           # undone at once, no rebuild needed
    rebuild()
    assert exact_zones("lac2") == []                                           # and a rebuild does not bring it back

    for index in range(2):                                                     # new evidence is ignored
        a_visitor_resolves(monkeypatch, "lac2", FIRST_DAY + timedelta(days=10 + index))
    later = learning.run_night(evaluator=probe(), now=TONIGHT + timedelta(days=1))
    assert (later.published, later.staged) == (0, 0)
    assert exact_zones("lac2") == []


def test_a_word_resolved_by_four_conversations_is_not_learned(world_of_zones, monkeypatch):
    for index in range(4):
        a_visitor_resolves(monkeypatch, "lac2", FIRST_DAY + timedelta(days=index % 2))
    assert learning.run_night(evaluator=probe(), now=TONIGHT).published == 0
    assert exact_zones("lac2") == []
