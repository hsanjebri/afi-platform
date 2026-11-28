"""proc_legal through the real retrieval module, on a migrated temporary database.

Invented (fictitious) texts only. The embedder is the deterministic bag of words of retrieval's own tests, served
through the real inference path (registry, gate, adapter): no network and no model.
"""
import os
from datetime import date
from pathlib import Path

import pytest

from kernel import migrations
from kernel.config import InferenceSettings, Settings, get_settings
from kernel.db import db_available
from kernel.testing import configured_database, guarded_engine, temporary_database
from modules.inference.adapters.base import EmbedCall, EmbedReply
from modules.inference.runtime import build_runtime, shutdown, use_runtime
from modules.inference.tests.helpers import fake_model, write_registry
from modules.proc_legal import contract as legal
from modules.proc_legal import service
from modules.retrieval import contract as retrieval
from modules.retrieval.tests.fakes import bow_vector

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

DIMS = 64
FIXTURES = Path(__file__).resolve().parents[2] / "modules" / "proc_legal" / "tests" / "fixtures"
EMBED_TASKS = [{"task": "retrieval.embed", "operation": "embed", "priority": "background", "model": "fake.embed"}]
GENERATE_ONLY_TASKS = [{"task": "other.generate", "operation": "generate", "priority": "background",
                        "model": "fake.chat"}]
DECREE = "fictif-decret-achats"


class BowAdapter:
    def embed(self, call: EmbedCall, budget) -> EmbedReply:
        return EmbedReply(vectors=[bow_vector(t, call.dimensions) for t in call.texts], input_tokens=len(call.texts))

    def chat(self, call, budget):
        raise AssertionError("the legal corpus must never generate")

    def chat_stream(self, call, budget, *, stream_deadline):
        raise AssertionError("the legal corpus must never generate")

    def close(self) -> None:
        return None


@pytest.fixture
def database():
    """A migrated temporary database, with the legal store pointed at it (conftest forces memory otherwise)."""
    previous = os.environ.get("LEGAL_STORE")
    os.environ["LEGAL_STORE"] = "db"
    get_settings.cache_clear()
    try:
        with temporary_database() as url:
            eng = guarded_engine(url)
            try:
                migrations.upgrade(engine=eng)
                with configured_database(url):
                    assert get_settings().legal_store == "db"
                    yield url
            finally:
                eng.dispose()
    finally:
        if previous is None:
            os.environ.pop("LEGAL_STORE", None)
        else:
            os.environ["LEGAL_STORE"] = previous
        get_settings.cache_clear()


@pytest.fixture
def runtimes(tmp_path):
    built = []

    def make(*, embedder=True, subdir="r"):
        directory = tmp_path / subdir
        directory.mkdir(exist_ok=True)
        if embedder:
            models = [fake_model("fake.embed", name="bow-v1", operations=("embed",), dimensions=DIMS)]
            tasks = EMBED_TASKS
        else:
            models = [fake_model("fake.chat", operations=("generate",))]
            tasks = GENERATE_ONLY_TASKS
        path = write_registry(directory, models, tasks)
        settings = Settings(_env_file=None, inference=InferenceSettings(
            _env_file=None, meter="memory", cache_enabled=False, registry_file=path, allow_fake=True))
        rt = build_runtime(settings, adapters={"fake": BowAdapter()})
        built.append(rt)
        return rt

    yield make
    for rt in built:
        shutdown(rt, timeout_s=0.5)


def load(name: str):
    return legal.load_source_file(FIXTURES / name)


def import_fixtures(*names: str) -> list[legal.ImportReport]:
    return [legal.import_source(*load(n)) for n in names]


def stored_chunks() -> int:
    """Chunks of the legal collection seen through retrieval's own search (every chunk is a candidate)."""
    return len(retrieval.search("fictif", legal.COLLECTION, k=retrieval.MAX_K))


def test_hits_are_verbatim_and_cited(database, runtimes):
    with use_runtime(runtimes()):
        reports = import_fixtures("fictif_decret_v1_fr.yaml", "fictif_decret_v1_ar.yaml")
        assert [r.indexed for r in reports] == [True, True]
        for query, language, article in [("zorbilon", "fr", "1"), ("quindolep", "fr", "50"),
                                         ("زوربيلون", "ar", "1"), ("كويندولب", "ar", "50")]:
            hits = legal.search(query, k=3, language=language)
            assert hits, query
            assert (hits[0].article, hits[0].language, hits[0].version) == (article, language, "v1")
            assert hits[0].fictitious is True
            for hit in hits:
                lookup = legal.get_article(hit.text_id, hit.article, version=hit.version)
                cited = getattr(lookup, hit.language)
                assert cited is not None
                assert hit.excerpt.strip() and hit.excerpt in cited.text


def test_reimport_does_not_duplicate_chunks(database, runtimes):
    with use_runtime(runtimes()):
        import_fixtures("fictif_decret_v1_fr.yaml", "fictif_decret_v1_ar.yaml")
        first = stored_chunks()
        assert first == 8
        again = import_fixtures("fictif_decret_v1_fr.yaml", "fictif_decret_v1_ar.yaml")
        assert [r.status for r in again] == ["unchanged", "unchanged"]
        assert stored_chunks() == first
        service.sync_index(DECREE, "fr")  # a forced rebuild replaces chunks, it does not add
        assert stored_chunks() == first


def test_no_embedder_keeps_version_unindexed(database, runtimes):
    with use_runtime(runtimes(embedder=False, subdir="none")):
        report, = import_fixtures("fictif_decret_v1_fr.yaml")
        assert report.status == "imported"
        assert report.indexed is False and report.index_error
        assert legal.get_article(DECREE, "50").fr.text.endswith("trois jours.")
        with pytest.raises(legal.SearchUnavailable) as caught:
            legal.search("quindolep")
        assert caught.value.error_class == "index_incomplete"
    with use_runtime(runtimes(subdir="with")):
        report, = import_fixtures("fictif_decret_v1_fr.yaml")
        assert (report.status, report.indexed, report.index_error) == ("unchanged", True, None)
        assert legal.search("quindolep", k=1)[0].article == "50"


def test_new_version_search_defaults_to_latest(database, runtimes):
    with use_runtime(runtimes()):
        import_fixtures("fictif_decret_v1_fr.yaml", "fictif_decret_v2_fr.yaml")
        latest = legal.search("quindolep", k=5, language="fr")
        assert {h.version for h in latest} == {"v2"}
        assert latest[0].article == "50" and "cinq jours" in latest[0].excerpt
        every = legal.search("quindolep", k=5, language="fr", all_versions=True)
        assert {h.version for h in every} == {"v1", "v2"}
        old = next(h for h in every if h.version == "v1" and h.article == "50")
        assert "trois jours" in old.excerpt


def test_current_version_not_crowded_out_by_history(database, runtimes):
    text = "Ceci est une phrase inventée (texte fictif) : le zorbilon désigne un objet imaginaire."
    with use_runtime(runtimes()):
        for number in range(1, 6):
            source = legal.LegalSource(
                text_id="fictif-histoire", title="Texte fictif à cinq versions", rank="decree", label="legal",
                version=f"v{number}", effective_date=date(2014 + number, 1, 1), language="fr", fictitious=True,
                articles=[legal.SourceArticle(key="1", heading="Article premier", text=text)])
            assert legal.import_source(source).indexed is True
        top = legal.search("zorbilon", k=1)
        assert [(h.version, h.article) for h in top] == [("v5", "1")]
        history = legal.search("zorbilon", k=5, all_versions=True)
        assert sorted(h.version for h in history) == ["v1", "v2", "v3", "v4", "v5"]
