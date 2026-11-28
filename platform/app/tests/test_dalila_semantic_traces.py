"""The three Dalila request traces end to end: real inference runtime, real retrieval on a migrated temporary database,
real guarded SPARQL on the in-memory ontology store. Only the model providers and the facts reader are scripted.

Invented values only. The embedder is a deterministic bag of concept buckets; the decide model answers a scripted pick
over the options it receives. Both record everything they are given, so the privacy assertions look at the real
boundary of the inference runtime.
"""
import math
import re

import pytest

from kernel import migrations
from kernel.config import InferenceSettings, Settings
from kernel.db import db_available
from kernel.testing import configured_database, guarded_engine, temporary_database
from modules.dalila_ontology import contract as ontology
from modules.dalila_ontology import service as ontology_service
from modules.dalila_ontology.abox import AmenityFacts, ZoneFacts
from modules.dalila_ontology.adapters.memory import MemoryStore
from modules.dalila_ontology.contract import INDIVIDUALS, NAMESPACE, ConsistencyReport
from modules.dalila_semantic import catalogue
from modules.dalila_semantic import contract as semantic
from modules.dalila_semantic.contract import NONE_OPTION
from modules.dalila_tools import contract as tools
from modules.guards import contract as guards
from modules.inference.adapters.base import ChatReply, EmbedReply, ProviderError
from modules.inference.runtime import build_runtime, shutdown, use_runtime
from modules.inference.tests.helpers import fake_model, write_registry
from modules.retrieval import contract as retrieval
from modules.retrieval.contract import Document
from modules.retrieval.tests.fakes import concept_vector

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

DIMS = 64
EMAIL = "invented.person@example.invalid"
PHONE = "+216 99 000 000"
PHONE_TAIL = "99 000 000"
LOT = NAMESPACE + "Lot"
PORT = INDIVIDUALS + "kind/port"
AIRPORT = INDIVIDUALS + "kind/airport"
GAMMA_ZONE = INDIVIDUALS + "zone/3"
ARABIZI = "nheb 9at3a 9rib mina"

# words the embedder puts in the same bucket: different words that are neighbours in meaning
BUCKETS = {
    "avion": "aéroport", "aéronef": "aérodrome", "pilote": "gamma", "fictif": "fake",
    "requested": "request", "apply": "request", "licence": "permit", "construction": "building",
    "authorisation": "permit", "tariffs": "tariff", "prices": "tariff",
}
TASKS = [
    {"task": "retrieval.embed", "operation": "embed", "priority": "background", "model": "fake.embed"},
    {"task": "dalila.concept_decide", "operation": "decide", "priority": "live", "model": "fake.decide",
     "fallbacks": []},
]
OPTION_LINE = re.compile(r"^\[([A-Z])\] (.*)$", re.MULTILINE)

PASSAGES = [
    ("permit", "https://example.invalid/permit", "A building permit is requested at the regional office for an "
                                                   "industrial plot"),
    ("tariff", "https://example.invalid/tariff", "Electricity connection tariffs are published every year by the "
                                                   "operator"),
]


class ScriptedProvider:
    """One inference adapter for both fake models. Records every text it embeds and every decide message and option."""

    def __init__(self):
        self.embed_texts: list[str] = []
        self.decide_messages: list[str] = []
        self.decide_options: list[str] = []
        self.decide_calls = 0
        self.decide_option_lists: list[list[str]] = []
        self.pick: str | None = None       # substring of the option to pick; None picks NONE_OPTION
        self.probability = 0.8
        self.fail_decide = False
        self.fail_embed = False

    def embed(self, call, budget) -> EmbedReply:
        if self.fail_embed:
            raise ProviderError("client")
        self.embed_texts.extend(call.texts)
        return EmbedReply(vectors=[concept_vector(t, call.dimensions, BUCKETS) for t in call.texts],
                          input_tokens=len(call.texts))

    def chat(self, call, budget) -> ChatReply:
        self.decide_calls += 1
        self.decide_messages.extend(m.content for m in call.messages)
        if self.fail_decide:
            raise ProviderError("client")
        found = OPTION_LINE.findall(call.messages[-1].content)
        labels = [label for label, _ in found]
        options = [text for _, text in found]
        self.decide_options.extend(options)
        self.decide_option_lists.append(options)
        index = len(options) - 1
        if self.pick is not None:
            index = next((i for i, text in enumerate(options) if self.pick in text), len(options) - 1)
        rest = (1.0 - self.probability) / (len(options) - 1)
        top = [{label: math.log(self.probability if i == index else rest) for i, label in enumerate(labels)}]
        return ChatReply(text=labels[index], input_tokens=len(call.messages), output_tokens=1, top_logprobs=top)

    def chat_stream(self, call, budget, *, stream_deadline):
        raise AssertionError("the module never streams")

    def close(self) -> None:
        return None


class FakeReader:
    """Three invented zones: two with the port amenity, one with the airport amenity and a name holding personal data.

    The port amenity of the first zone carries three labels that are harmless alone and a phone number once joined.
    """

    def __init__(self, beta="Zone Fake Beta"):
        kinds = {kind: amenity_id for amenity_id, kind in tools.amenity_kinds().items()}
        self.port, self.airport = kinds["port"], kinds["airport"]
        self.beta = beta

    def import_run(self):
        return "run-fake"

    def zones(self):
        split = tuple(AmenityFacts(amenity_id=self.port, label_fr=part, label_ar=None)
                      for part in ("25", "555", "777"))
        return [
            ZoneFacts(code=1, name_fr="Zone Fake Alpha", name_ar=None, amenities=split, service_categories=()),
            ZoneFacts(code=2, name_fr=self.beta, name_ar=None,
                      amenities=(AmenityFacts(amenity_id=self.port, label_fr=None, label_ar=None),),
                      service_categories=()),
            ZoneFacts(code=3, name_fr=f"Zone Fake Gamma {EMAIL} {PHONE}", name_ar=None,
                      amenities=(AmenityFacts(amenity_id=self.airport, label_fr=None, label_ar=None),),
                      service_categories=()),
        ]


def _consistent(graph):
    return ConsistencyReport(consistent=True, reasoner="hermit", seconds=0.0)


class World:
    def __init__(self, provider, load):
        self.provider = provider
        self.load = load


@pytest.fixture(autouse=True)
def _fresh_catalogue():
    catalogue.reset()
    yield
    catalogue.reset()


@pytest.fixture
def database():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            with configured_database(url):
                yield url
        finally:
            eng.dispose()


@pytest.fixture
def world(database, tmp_path, monkeypatch):
    monkeypatch.setattr(ontology_service, "_memory_store", MemoryStore())

    def load(beta="Zone Fake Beta"):
        ontology_service.rebuild(reader=FakeReader(beta), reasoner=_consistent)

    load()
    path = write_registry(tmp_path, [
        fake_model("fake.embed", name="bucket-v1", operations=("embed",), dimensions=DIMS),
        fake_model("fake.decide", operations=("decide",), decide_mode="logprobs"),
    ], TASKS)
    settings = Settings(_env_file=None, inference=InferenceSettings(
        _env_file=None, meter="memory", cache_enabled=False, registry_file=path, allow_fake=True))
    provider = ScriptedProvider()
    runtime = build_runtime(settings, adapters={"fake": provider})
    try:
        with use_runtime(runtime):
            retrieval.index([
                Document(id=doc_id, collection="dalila_sources", source=url, title=doc_id, text=text, level="public",
                         citation={"url": url})
                for doc_id, url, text in PASSAGES])
            report = semantic.sync_concepts()
            assert report.status == "indexed"
            yield World(provider, load)
    finally:
        shutdown(runtime, timeout_s=0.5)


def _iris(mapping):
    return {c.iri for c in mapping.matched}


def _by_iri(mapping):
    return {c.iri: c for c in mapping.matched}


def test_sync_indexes_the_loaded_version(world):
    version = ontology.version()
    assert version is not None
    again = semantic.sync_concepts()
    assert again.status == "up_to_date" and again.version == version.sha256
    forced = semantic.sync_concepts(force=True)
    assert forced.status == "indexed" and forced.version == version.sha256
    assert forced.documents > 0 and forced.concepts > 0
    assert semantic.health().status == "ok"


def test_trace_one_lot_near_a_port_in_arabizi(world):
    mapping = semantic.map_concepts(ARABIZI, variety="aeb-Latn")
    found = _by_iri(mapping)
    assert {LOT, PORT} <= set(found)
    assert found[LOT].how == "exact" and found[PORT].how == "exact"
    assert found[PORT].tool_kind == "port"
    assert mapping.version == ontology.version().sha256
    zones = semantic.zones_for([PORT])
    assert zones.zone_codes == [1, 2]
    assert zones.truncated is False
    assert zones.version == mapping.version
    assert semantic.zones_for([AIRPORT]).zone_codes == [3]
    assert semantic.zones_for([PORT, AIRPORT]).zone_codes == []


@pytest.mark.parametrize("text, variety", [
    ("terrain près du port", "fr"),
    ("أَرْض قرب ميناء", "ar"),
    ("plot near the port", "en"),
])
def test_trace_one_other_languages_reach_the_same_concepts(world, text, variety):
    found = _by_iri(semantic.map_concepts(text, variety=variety))
    assert {LOT, PORT} <= set(found)
    assert found[LOT].how == "exact" and found[PORT].how == "exact"
    assert found[PORT].tool_kind == "port"
    assert semantic.zones_for([PORT]).zone_codes == [1, 2]


def test_trace_two_reformulation_is_decided(world):
    world.provider.pick = "aéroport"
    mapping = semantic.map_concepts("avion aéronef pilote fictif", variety="fr")
    assert world.provider.decide_calls >= 1
    first = world.provider.decide_option_lists[0]
    assert any(option.startswith("aéroport") for option in first)
    assert any("Zone Fake Gamma" in option for option in first), first
    assert first[-1] == NONE_OPTION
    found = _by_iri(mapping)
    assert found[AIRPORT].how == "decided"
    assert found[AIRPORT].probability == pytest.approx(0.8)
    assert found[AIRPORT].tool_kind == "airport"
    assert GAMMA_ZONE not in found
    assert mapping.status == "ok" and mapping.reasons == []
    assert mapping.suggestions == []


def test_trace_two_decision_model_down_gives_suggestions(world):
    world.provider.fail_decide = True
    mapping = semantic.map_concepts("avion aéronef pilote fictif", variety="fr")
    assert mapping.status == "degraded"
    assert mapping.reasons == ["decision_unavailable"]
    assert mapping.matched == []
    assert AIRPORT in {s.iri for s in mapping.suggestions}
    assert len(mapping.suggestions) <= semantic.MAX_SUGGESTIONS


def test_trace_two_low_probability_is_uncertain(world):
    world.provider.pick = "aéroport"
    world.provider.probability = 0.4
    mapping = semantic.map_concepts("avion aéronef pilote fictif", variety="fr")
    assert mapping.status == "degraded"
    assert mapping.reasons == ["decision_uncertain"]
    assert mapping.matched == []
    assert AIRPORT in {s.iri for s in mapping.suggestions}


def test_trace_three_knowledge_question_and_its_reformulation(world):
    first = semantic.search_knowledge("how to request a building permit")
    reworded = semantic.search_knowledge("where can I apply for a construction licence")
    assert first.status == "ok" and reworded.status == "ok"
    assert first.passages[0].document_id == reworded.passages[0].document_id == "permit"
    assert first.passages[0].source == reworded.passages[0].source == "https://example.invalid/permit"
    assert first.passages[0].collection == "dalila_sources"


def test_trace_three_embedding_model_down(world):
    world.provider.fail_embed = True
    result = semantic.search_knowledge("how to request a building permit")
    assert result.status == "unavailable"
    assert result.reasons == ["embedding_unavailable"]
    assert result.passages == []
    mapping = semantic.map_concepts(ARABIZI, variety="aeb-Latn")
    assert {LOT, PORT} <= _iris(mapping)
    assert mapping.status == "degraded" and "embedding_unavailable" in mapping.reasons


def test_stale_index_keeps_exact_matches_and_skips_the_decision(world):
    old = ontology.version().sha256
    world.load("Zone Fake Delta")
    assert ontology.version().sha256 != old
    calls = world.provider.decide_calls
    mapping = semantic.map_concepts(ARABIZI, variety="aeb-Latn")
    assert {LOT, PORT} <= _iris(mapping)
    assert "concept_index_stale" in mapping.reasons
    assert mapping.status == "degraded"
    assert world.provider.decide_calls == calls
    report = semantic.sync_concepts()
    assert report.status == "indexed" and report.version == ontology.version().sha256
    fresh = semantic.map_concepts(ARABIZI, variety="aeb-Latn")
    assert "concept_index_stale" not in fresh.reasons


def test_personal_values_never_reach_a_model(world):
    provider = world.provider
    provider.pick = "aéroport"
    semantic.map_concepts("avion aéronef pilote fictif", variety="fr")
    provider.pick = None
    semantic.map_concepts(ARABIZI, variety="aeb-Latn")
    semantic.search_knowledge("how to request a building permit")
    semantic.search_knowledge("where can I apply for a construction licence")
    provider.fail_decide = True
    semantic.map_concepts("avion aéronef pilote fictif", variety="fr")
    provider.fail_decide = False
    provider.pick = "aéroport"
    semantic.map_concepts(f"avion aéronef pilote fictif {EMAIL} {PHONE}", variety="fr")
    semantic.search_knowledge(f"how to request a building permit, call {EMAIL} or {PHONE}")
    semantic.sync_concepts(force=True)

    sent = [*provider.embed_texts, *provider.decide_messages, *provider.decide_options]
    assert provider.embed_texts and provider.decide_messages and provider.decide_options
    for text in sent:
        assert EMAIL not in text
        assert PHONE not in text
        assert PHONE_TAIL not in text
        assert not re.search(r"25\W+555\W+777", text)
        assert not re.search(r"555\W+777", text)
    placeholders = "\n".join(sent)
    assert "[EMAIL]" in placeholders and "[PHONE]" in placeholders
    # the zone label (concept text at sync) and the queries both came through redacted
    assert any("Zone Fake Gamma [EMAIL] [PHONE]" in text for text in provider.embed_texts)
    assert any(text.startswith("avion aéronef pilote fictif [EMAIL] [PHONE]") for text in provider.embed_texts)
    assert any("Zone Fake Gamma [EMAIL] [PHONE]" in option for option in provider.decide_options)
    # the split labels (25 / 555 / 777 on the port concept) reached the embedder only as the redacted whole
    assert any("[PHONE]" in text and "maritime" in text
               for text in provider.embed_texts)
    for text in provider.embed_texts:
        assert guards.redact_personal_data(text).text == text
