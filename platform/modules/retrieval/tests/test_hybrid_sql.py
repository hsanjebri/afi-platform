"""Hybrid search end to end on a migrated temporary PostgreSQL, with a deterministic fake embedder.

The corpus is synthetic and written here.
"""
import logging
import traceback

import pytest
from pydantic import ValidationError
from sqlalchemy import text

from kernel import migrations
from kernel.db import db_available
from kernel.testing import configured_database, guarded_engine, temporary_database
from modules.retrieval import contract, service
from modules.retrieval.adapters.sql import SqlStore, default_engine, make_engine
from modules.retrieval.contract import (
    CollectionChanged, Document, EmbeddingModelMismatch, StoreError,
)
from modules.retrieval.service import Retrieval
from modules.retrieval.tests.fakes import FakeEmbedder, concept_vector, fake_models

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

DIMS = 256
MARKER = "zq-marker-7431"
COLLECTION = "synthetic"


def doc(n, text, *, title="", level="public", collection=COLLECTION, citation=None, metadata=None, id=None):
    return Document(
        id=id or f"doc-{n}", collection=collection, source=f"synthetic://doc-{n}", title=title, text=text,
        level=level,
        citation=citation if citation is not None else {"article": str(n), "version": f"v{n}", "page": n},
        metadata=metadata or {},
    )


CORPUS = [
    doc(1, "Le délai de validité des offres est de cent vingt jours à compter de la date d'ouverture des plis.",
        title="Validité"),
    doc(2, "La caution provisoire est restituée au soumissionnaire non retenu après la notification du rejet.",
        title="Caution"),
    doc(3, "Les pénalités de retard sont plafonnées à un pourcentage fixe du montant du marché.",
        title="Pénalités"),
    doc(4, "يجب على المتعهد تقديم ضمان نهائي قبل توقيع العقد مع المؤسسة", title="الضمان"),
    doc(5, "تقدم الطعون إلى لجنة المراجعة خلال عشرة أيام من تاريخ الإعلام بالنتيجة", title="الطعون"),
    doc(6, "La commission d'évaluation se réunit pour analyser les offres techniques et financières.",
        title="Commission"),
]
QUESTIONS = [
    ("durée de validité des offres", CORPUS[0]),
    ("restitution de la caution provisoire", CORPUS[1]),
    ("pénalités de retard plafonnées", CORPUS[2]),
    ("ضمان نهائي قبل التوقيع", CORPUS[3]),
    ("الطعون لجنة المراجعة", CORPUS[4]),
    ("la commission d'évaluation", CORPUS[5]),
]


@pytest.fixture
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


@pytest.fixture
def store(engine):
    return SqlStore(engine)


def make(store, embedder=None, model_id="fake.bow", name="bow-v1", **kw):
    embedder = embedder or FakeEmbedder(model_id=model_id, dims=DIMS)
    return Retrieval(store=store, embed=embedder, list_models=lambda: fake_models(model_id, name), **kw), embedder


def rows(engine, sql="SELECT document_id, chunk_index FROM retrieval.chunks ORDER BY 1, 2", **p):
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(text(sql), p)]


def long_text(prefix, words=230):
    return " ".join(f"{prefix}{i:04d}" for i in range(words))


def assert_no_marker(error: BaseException):
    seen = []
    cur = error
    while cur is not None and cur not in seen:
        seen.append(cur)
        cur = cur.__cause__ or cur.__context__
    for e in seen:
        assert MARKER not in str(e) and MARKER not in repr(e) and MARKER not in repr(e.args)
    assert MARKER not in "".join(traceback.format_exception(error))


def test_question_returns_right_passage_with_source(store):
    r, _ = make(store)
    r.index(CORPUS)
    for question, expected in QUESTIONS:
        hits = r.search(question, COLLECTION, k=3)
        top = hits[0]
        assert top.document_id == expected.id
        assert top.excerpt == expected.text
        assert top.source == expected.source
        assert top.citation == expected.citation
        assert top.title == expected.title


def test_vector_only_match(store):
    concepts = {"voiture": "veh", "automobile": "veh"}
    embedder = FakeEmbedder(dims=DIMS, vector=lambda t, d: concept_vector(t, d, concepts))
    r, _ = make(store, embedder)
    docs = CORPUS[:5] + [doc(7, "L'automobile de service doit être assurée avant toute mission.")]
    r.index(docs)
    with store.snapshot(COLLECTION) as snap:
        assert snap.text_candidates("voiture", ("fake.bow", "bow-v1", DIMS), None, 20) == []
    hits = r.search("voiture", COLLECTION, k=3)
    assert hits[0].document_id == "doc-7"


def test_text_only_match(store):
    embedder = FakeEmbedder(dims=DIMS, vector=lambda t, d: [1.0] + [0.0] * (d - 1))
    r, _ = make(store, embedder)
    r.index(CORPUS)
    hits = r.search("plafonnées pourcentage", COLLECTION, k=3)
    assert hits[0].document_id == "doc-3"


def test_arabic_question_finds_arabic_passage(store):
    r, _ = make(store)
    r.index(CORPUS)
    with store.snapshot(COLLECTION) as snap:
        found = snap.text_candidates("الطعون المراجعة", ("fake.bow", "bow-v1", DIMS), None, 20)
    assert [c.document_id for c in found] == ["doc-5"]
    hits = r.search("الطعون المراجعة", COLLECTION, k=2)
    assert hits[0].document_id == "doc-5"
    assert hits[0].excerpt == CORPUS[4].text


def test_reindex_replaces_chunks(engine, store):
    r, _ = make(store)
    old = doc(1, long_text("ancien"), id="big")
    first = r.index([old, doc(2, "Texte voisin sans rapport.")])
    assert first.chunks == 4 and first.replaced_chunks == 0
    assert len(rows(engine, "SELECT 1 FROM retrieval.chunks WHERE document_id = 'big'")) == 3
    report = r.index([doc(1, "Nouveau texte court.", id="big")])
    assert report.replaced_chunks == 3 and report.chunks == 1
    assert rows(engine, "SELECT chunk_index FROM retrieval.chunks WHERE document_id = 'big'") == [(0,)]
    hits = r.search("ancien0000 ancien0100 ancien0229", COLLECTION, k=10)
    assert hits and all("ancien" not in hit.excerpt for hit in hits)


def test_reindex_twice_is_idempotent(engine, store):
    r, _ = make(store)
    docs = [doc(1, long_text("alpha")), doc(2, "Court texte.")]
    first = r.index(docs)
    snapshot = rows(engine, "SELECT document_id, chunk_index, excerpt, model_id, dimensions FROM retrieval.chunks"
                            " ORDER BY 1, 2")
    second = r.index(docs)
    assert second.chunks == first.chunks and second.replaced_chunks == first.chunks
    assert rows(engine, "SELECT document_id, chunk_index, excerpt, model_id, dimensions FROM retrieval.chunks"
                        " ORDER BY 1, 2") == snapshot


def test_failed_reindex_keeps_previous_chunks(engine, store):
    r, embedder = make(store)
    r.index([doc(1, long_text("alpha"), id="a")])
    before = rows(engine, "SELECT chunk_index, excerpt FROM retrieval.chunks ORDER BY 1")

    def boom(request):
        raise RuntimeError("embedder down")

    embedder.on_call = boom
    with pytest.raises(RuntimeError):
        r.index([doc(1, "Remplacement.", id="a")])
    assert rows(engine, "SELECT chunk_index, excerpt FROM retrieval.chunks ORDER BY 1") == before


def test_chunk_never_spans_documents(engine, store):
    r, _ = make(store)
    a, b = doc(1, long_text("aaa"), id="a"), doc(2, long_text("bbb"), id="b")
    r.index([a, b])
    texts = {"a": a.text, "b": b.text}
    stored = rows(engine, "SELECT document_id, excerpt FROM retrieval.chunks")
    assert len(stored) >= 4
    for document_id, excerpt in stored:
        other = "bbb" if document_id == "a" else "aaa"
        assert excerpt in texts[document_id]
        assert other not in excerpt


def test_citation_copied_verbatim_into_every_chunk_and_hit(engine, store):
    citation = {"article": "المادة ٥", "version": 2, "ratio": 0.5, "active": True, "note": None}
    r, _ = make(store)
    r.index([doc(1, long_text("alpha"), id="a", citation=citation, title="عنوان")])
    stored = rows(engine, "SELECT citation, source, title FROM retrieval.chunks")
    assert len(stored) >= 3
    for cit, source, title in stored:
        assert cit == citation and source == "synthetic://doc-1" and title == "عنوان"
        assert cit["active"] is True and cit["note"] is None and isinstance(cit["version"], int)
    hits = r.search("alpha0000 alpha0100 alpha0200", COLLECTION, k=5)
    assert len(hits) >= 3
    for hit in hits:
        assert hit.citation == citation
        assert hit.citation["active"] is True and hit.citation["note"] is None
        assert type(hit.citation["version"]) is int and type(hit.citation["ratio"]) is float
        assert hit.source == "synthetic://doc-1" and hit.title == "عنوان"


def test_second_model_refused_and_collection_unchanged(engine, store):
    r, _ = make(store)
    r.index(CORPUS[:2])
    before = rows(engine, "SELECT document_id, chunk_index, model_id FROM retrieval.chunks ORDER BY 1, 2")
    other, _ = make(store, model_id="fake.other", name="o-v1")
    with pytest.raises(EmbeddingModelMismatch):
        other.index([CORPUS[2]])
    assert rows(engine, "SELECT document_id, chunk_index, model_id FROM retrieval.chunks ORDER BY 1, 2") == before
    with pytest.raises(EmbeddingModelMismatch):
        other.search("pénalités", COLLECTION)


def test_reindexing_every_document_switches_model(engine, store):
    r, _ = make(store)
    r.index(CORPUS[:3])
    other, _ = make(store, model_id="fake.other", name="o-v1")
    with pytest.raises(EmbeddingModelMismatch):
        other.index(CORPUS[:2])
    report = other.index(CORPUS[:3])
    assert report.model.model_id == "fake.other"
    assert {r_[0] for r_ in rows(engine, "SELECT DISTINCT model_id FROM retrieval.chunks")} == {"fake.other"}
    hits = other.search("pénalités de retard", COLLECTION)
    assert hits[0].document_id == "doc-3" and hits[0].model.model_id == "fake.other"
    with pytest.raises(EmbeddingModelMismatch):
        r.search("pénalités de retard", COLLECTION)


def test_delete_documents_then_new_model(engine, store):
    r, _ = make(store)
    r.index(CORPUS[:3])
    other, _ = make(store, model_id="fake.other", name="o-v1")
    assert r.delete_documents(COLLECTION, ["doc-1"]) == 1
    with pytest.raises(EmbeddingModelMismatch):
        other.index([CORPUS[0]])
    assert r.delete_documents(COLLECTION, ["doc-2", "doc-3"]) == 2
    assert rows(engine) == []
    assert other.index(CORPUS[:2]).model.model_id == "fake.other"
    assert other.search("caution provisoire", COLLECTION)[0].document_id == "doc-2"


def test_reindex_committed_between_candidates_and_fetch_changes_nothing(engine, store):
    docs = [doc(n, c.text, metadata={"lang": "fr"}) for n, c in enumerate(CORPUS, 1)]
    r, _ = make(store)
    r.index(docs)
    baseline = r.search("durée de validité des offres", COLLECTION, k=3, filters={"lang": "fr"})
    assert baseline and baseline[0].document_id == "doc-1"
    ran = []

    def hook():
        ran.append(1)
        with engine.begin() as conn:
            conn.execute(text(
                "UPDATE retrieval.chunks SET model_name = 'changed', metadata = '{\"lang\": \"zz\"}'::jsonb "
                "WHERE document_id = 'doc-1'"))

    hooked, _ = make(store, _after_candidates=hook)
    hits = hooked.search("durée de validité des offres", COLLECTION, k=3, filters={"lang": "fr"})
    assert ran == [1]
    assert rows(engine, "SELECT model_name FROM retrieval.chunks WHERE document_id = 'doc-1'") == [("changed",)]
    assert hits == baseline
    for hit in hits:
        assert hit.model.model_name == "bow-v1"


def test_reindex_committed_between_embedding_and_snapshot_is_refused(engine, store):
    r, embedder = make(store)
    r.index(CORPUS)
    other, _ = make(store, model_id="fake.other", name="o-v1")

    def reindex_under_other_model(request):
        embedder.on_call = None
        other.index(CORPUS)

    embedder.on_call = reindex_under_other_model
    with pytest.raises(EmbeddingModelMismatch):
        r.search("durée de validité des offres", COLLECTION)
    assert {x[0] for x in rows(engine, "SELECT DISTINCT model_id FROM retrieval.chunks")} == {"fake.other"}


def test_confidential_reindex_between_profile_and_snapshot_is_refused(engine, store):
    r, embedder = make(store)
    r.index([doc(n, c.text, level="public") for n, c in enumerate(CORPUS, 1)])
    same_model, _ = make(store)

    def reindex_confidential(request):
        embedder.on_call = None
        same_model.index([doc(1, CORPUS[0].text, level="confidential")])

    embedder.on_call = reindex_confidential
    with pytest.raises(CollectionChanged) as e:
        r.search("durée de validité des offres", COLLECTION)
    assert e.value.embedded_level == "public" and e.value.current_level == "confidential"
    assert embedder.requests[0].level == "public"


def test_marker_never_reaches_error_or_logs(caplog):
    caplog.set_level(logging.DEBUG)
    with temporary_database() as url:  # never migrated: the table is missing
        eng = make_engine(url)
        try:
            r, _ = make(SqlStore(eng))
            with pytest.raises(StoreError) as e:
                r.index([doc(1, f"{MARKER} texte du document", title=MARKER)])
            assert_no_marker(e.value)
            with pytest.raises(StoreError) as e:
                r.search(MARKER, COLLECTION)
            assert_no_marker(e.value)
        finally:
            eng.dispose()
    with pytest.raises(ValidationError) as e:
        doc(1, f"{MARKER}\x00 texte")
    assert_no_marker(e.value)
    assert MARKER not in str(e.value.errors()) and MARKER not in e.value.json()
    assert MARKER not in caplog.text


def test_search_is_deterministic(store):
    r, _ = make(store)
    same = "Texte identique pour deux documents."
    r.index([doc(1, same, id="b-doc"), doc(2, same, id="a-doc"), *CORPUS[:3]])
    runs = [r.search("texte identique documents", COLLECTION, k=5) for _ in range(3)]
    assert runs[0] == runs[1] == runs[2]
    ids = [h.document_id for h in runs[0]]
    assert ids.index("a-doc") < ids.index("b-doc")
    assert ids[:2] == ["a-doc", "b-doc"]


def test_filters_exact_match(store):
    r, _ = make(store)
    r.index([
        doc(1, "Texte commun alpha.", id="fr-2024", metadata={"lang": "fr", "year": 2024}),
        doc(2, "Texte commun alpha.", id="fr-2023", metadata={"lang": "fr", "year": 2023}),
        doc(3, "Texte commun alpha.", id="ar-2024", metadata={"lang": "ar", "year": 2024}),
    ])
    ids = lambda f: [h.document_id for h in r.search("texte commun alpha", COLLECTION, k=10, filters=f)]  # noqa: E731
    assert ids(None) == ["ar-2024", "fr-2023", "fr-2024"]
    assert ids({"lang": "fr"}) == ["fr-2023", "fr-2024"]
    assert ids({"lang": "fr", "year": 2024}) == ["fr-2024"]
    assert ids({"lang": "fr", "year": 2025}) == []
    assert ids({"year": "2024"}) == []
    assert ids({"missing": "x"}) == []


def test_hit_level_is_document_level(store):
    r, embedder = make(store)
    r.index([
        doc(1, "Texte public alpha.", id="p", level="public"),
        doc(2, "Texte interne alpha.", id="i", level="internal"),
        doc(3, "Texte confidentiel alpha.", id="c", level="confidential"),
        doc(4, "Texte sans étiquette alpha.", id="u", level=None),
    ])
    hits = r.search("texte alpha", COLLECTION, k=10)
    assert {h.document_id: h.level for h in hits} == {
        "p": "public", "i": "internal", "c": "confidential", "u": "confidential"}
    assert embedder.requests[-1].level == "confidential"


def test_same_id_in_two_collections_is_two_documents(engine, store):
    r, _ = make(store)
    r.index([doc(1, "Texte du premier ensemble alpha.", id="same", collection="col_a")])
    r.index([doc(2, "Texte du second ensemble beta.", id="same", collection="col_b")])
    assert [h.excerpt for h in r.search("premier alpha", "col_a")] == ["Texte du premier ensemble alpha."]
    assert [h.excerpt for h in r.search("second beta", "col_b")] == ["Texte du second ensemble beta."]
    r.index([doc(3, "Remplacement du premier gamma.", id="same", collection="col_a")])
    assert len(rows(engine, "SELECT 1 FROM retrieval.chunks WHERE collection = 'col_b'")) == 1
    assert r.search("second beta", "col_b")[0].excerpt == "Texte du second ensemble beta."
    assert r.delete_documents("col_a", ["same"]) == 1
    assert len(rows(engine)) == 1


def test_contract_functions_use_configured_database(monkeypatch):
    embedder = FakeEmbedder(dims=DIMS)
    monkeypatch.setattr(service.inference, "embed", embedder)
    monkeypatch.setattr(service.inference, "list_models", lambda: fake_models())
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            with configured_database(url):
                try:
                    report = contract.index(CORPUS)
                    assert report.chunks == len(CORPUS)
                    hits = contract.search("pénalités de retard plafonnées", COLLECTION, k=2)
                    assert hits[0].document_id == "doc-3" and hits[0].source == "synthetic://doc-3"
                    assert contract.delete_documents(COLLECTION, ["doc-3"]) == 1
                finally:
                    default_engine().dispose()
            assert len(rows(eng)) == len(CORPUS) - 1
        finally:
            eng.dispose()
    assert embedder.calls >= 2


def test_punctuation_only_document_is_indexed_and_text_side_is_empty(engine, store):
    r, _ = make(store)
    punct = doc(8, "?! ... ; —", title="Ponctuation")
    r.index([CORPUS[2], punct])
    assert {d for d, _ in rows(engine)} == {CORPUS[2].id, punct.id}
    hits = r.search("pénalités de retard plafonnées", COLLECTION, k=3)
    assert hits[0].document_id == CORPUS[2].id
    with store.snapshot(COLLECTION) as snap:
        found = snap.text_candidates("pénalités de retard plafonnées", ("fake.bow", "bow-v1", DIMS), None, 20)
    assert punct.id not in {c.document_id for c in found}
    for hit in r.search("?! ...", COLLECTION, k=3):
        assert hit.source and hit.citation


def test_dimension_change_is_refused_end_to_end(engine, store):
    r, _ = make(store)
    r.index(CORPUS[:2])
    sql = "SELECT document_id, chunk_index, model_id FROM retrieval.chunks ORDER BY 1, 2"
    before = rows(engine, sql)
    assert before
    narrow, _ = make(store, FakeEmbedder(model_id="fake.bow", dims=128))
    with pytest.raises(EmbeddingModelMismatch):
        narrow.index([CORPUS[2]])
    assert rows(engine, sql) == before
    with pytest.raises(EmbeddingModelMismatch):
        narrow.search("pénalités", COLLECTION)
    assert rows(engine, sql) == before
