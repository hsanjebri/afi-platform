"""Retrieval through the real inference path (registry, gate, adapter), on a migrated temporary database.

Synthetic documents only; the adapter is a deterministic bag-of-words embedder, so no network and no model.
"""
import pytest

from kernel import migrations
from kernel.config import InferenceSettings, Settings
from kernel.db import db_available
from kernel.testing import configured_database, guarded_engine, temporary_database
from modules.inference.adapters.base import EmbedCall, EmbedReply
from modules.inference.contract import PolicyBlocked
from modules.inference.runtime import build_runtime, shutdown, use_runtime
from modules.inference.tests.helpers import fake_model, write_registry
from modules.retrieval import contract as retrieval
from modules.retrieval.contract import Document, EmbeddingModelMismatch
from modules.retrieval.tests.fakes import bow_vector

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

DIMS = 64
TASKS = [{"task": "retrieval.embed", "operation": "embed", "priority": "background", "model": "fake.embed"}]

PASSAGE = "alpha delay of validity applies to every offer submitted for the tender"
OTHER = "beta penalty for late delivery is capped for each contract"


class BowAdapter:
    """Inference adapter protocol: embeds with the hashed bag of words and records `require_local`."""

    def __init__(self):
        self.embed_calls: list[EmbedCall] = []

    def embed(self, call: EmbedCall, budget) -> EmbedReply:
        self.embed_calls.append(call)
        return EmbedReply(vectors=[bow_vector(t, call.dimensions) for t in call.texts], input_tokens=len(call.texts))

    def chat(self, call, budget):
        raise AssertionError("retrieval must never generate")

    def chat_stream(self, call, budget, *, stream_deadline):
        raise AssertionError("retrieval must never generate")

    def close(self) -> None:
        return None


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
def runtimes(tmp_path):
    built = []

    def make(models=None, name="bow-v1", subdir="r"):
        directory = tmp_path / subdir
        directory.mkdir(exist_ok=True)
        path = write_registry(directory, models or [fake_model("fake.embed", name=name, operations=("embed",),
                                                               dimensions=DIMS)], TASKS)
        settings = Settings(_env_file=None, inference=InferenceSettings(
            _env_file=None, meter="memory", cache_enabled=False, registry_file=path, allow_fake=True))
        adapter = BowAdapter()
        rt = build_runtime(settings, adapters={"fake": adapter})
        built.append(rt)
        return rt, adapter

    yield make
    for rt in built:
        shutdown(rt, timeout_s=0.5)


def doc(id, text, *, level="public", collection="legal", **citation):
    return Document(id=id, collection=collection, source=f"source-{id}", title="", text=text, level=level,
                    citation=citation)


def test_question_returns_right_passage_through_inference(database, runtimes):
    rt, _ = runtimes()
    with use_runtime(rt):
        retrieval.index([doc("a1", PASSAGE, article="12", version="v1"), doc("a2", OTHER, article="13", version="v1")])
        hits = retrieval.search("validity of every offer", "legal", k=2)
    assert hits[0].document_id == "a1"
    assert hits[0].excerpt == PASSAGE
    assert hits[0].source == "source-a1"
    assert hits[0].citation == {"article": "12", "version": "v1"}


def test_confidential_query_requires_local_destination(database, runtimes):
    rt, adapter = runtimes()
    with use_runtime(rt):
        retrieval.index([doc("u1", PASSAGE, level=None, collection="private")])
        retrieval.index([doc("p1", PASSAGE, level="public", collection="open")])
        adapter.embed_calls.clear()
        retrieval.search("validity of every offer", "private")
        assert [c.require_local for c in adapter.embed_calls] == [True]
        adapter.embed_calls.clear()
        retrieval.search("validity of every offer", "open")
        assert [c.require_local for c in adapter.embed_calls] == [False]


def test_confidential_document_never_reaches_an_external_model(database, runtimes):
    external = [fake_model("fake.embed", clearance="internal", operations=("embed",), dimensions=DIMS)]
    rt, adapter = runtimes(models=external)
    with use_runtime(rt):
        with pytest.raises(PolicyBlocked):
            retrieval.index([doc("u1", PASSAGE, level=None)])
        assert adapter.embed_calls == []
        assert retrieval.search("validity of every offer", "legal") == []   # empty collection: nothing stored
        assert adapter.embed_calls == []


def test_model_reference_read_through_inference(database, runtimes):
    rt, _ = runtimes()
    with use_runtime(rt):
        report = retrieval.index([doc("a1", PASSAGE), doc("a2", OTHER)])
        hits = retrieval.search("validity of every offer", "legal")
    expected = ("fake.embed", "bow-v1", DIMS)
    assert (report.model.model_id, report.model.model_name, report.model.dimensions) == expected
    assert hits and all((h.model.model_id, h.model.model_name, h.model.dimensions) == expected for h in hits)

    renamed, _ = runtimes(name="bow-v2", subdir="r2")
    with use_runtime(renamed):
        with pytest.raises(EmbeddingModelMismatch):
            retrieval.search("validity of every offer", "legal")
