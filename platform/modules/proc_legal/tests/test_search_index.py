"""Search index adapters: documents sent to retrieval, hit mapping, error mapping, in-memory twin (fictitious texts)."""
from datetime import date

import pytest

from modules.proc_legal import search_index
from modules.proc_legal.contract import COLLECTION, SearchUnavailable
from modules.proc_legal.search_index import MemoryIndex, RetrievalIndex, to_documents
from modules.proc_legal.types import DocMeta, StoredArticle
from modules.retrieval import contract as retrieval
from modules.retrieval.contract import (
    EmbeddingModelMismatch, Hit, IndexReport, ModelRef, StoreNotMigrated,
)

MODEL = ModelRef(model_id="fake.bow", model_name="bow-v1", dimensions=64)


def art(key="1", text="Texte fictif sur les achats.", version="v1", language="fr", text_id="fictif-a"):
    return StoredArticle(text_id, version, language, key, 1, f"Article {key}", text)


def meta(current=True, source_url=None, label="legal", rank="decree"):
    return DocMeta("Texte fictif", source_url, label, rank, date(2018, 8, 1), True, current)


def hit(citation, excerpt="Texte fictif", score=0.5):
    return Hit(collection=COLLECTION, document_id="d", chunk_index=0, source="s", title="t", excerpt=excerpt,
               score=score, level="public", citation=citation, model=MODEL)


GOOD = {"text_id": "fictif-a", "version": "v1", "language": "fr", "article": "1"}


def test_documents_are_public_and_cited():
    docs = to_documents([(art(), meta()), (art("2", version="v0", language="ar", text_id="fictif-b"),
                                           meta(current=False, source_url="https://exemple.invalid/x"))])
    first, second = docs
    assert first.level == "public" and first.collection == COLLECTION == "proc_legal"
    assert first.id == "fictif-a/v1/fr/1"
    assert first.source == "fictif-a@v1"
    assert first.title == "Texte fictif — Article 1"
    assert first.text == "Texte fictif sur les achats."
    assert first.citation == {"text_id": "fictif-a", "version": "v1", "language": "fr", "article": "1",
                              "label": "legal", "rank": "decree", "effective_date": "2018-08-01",
                              "fictitious": True}
    assert first.metadata == {"text_id": "fictif-a", "version": "v1", "language": "fr", "current": True}
    assert second.level == "public" and second.id == "fictif-b/v0/ar/2"
    assert second.source == "https://exemple.invalid/x"
    assert second.metadata["current"] is False


def test_blank_article_not_sent():
    docs = to_documents([(art("1", text=""), meta()), (art("2", text="  \n "), meta()), (art("3"), meta())])
    assert [d.id for d in docs] == ["fictif-a/v1/fr/3"]


def test_retrieval_index_calls_index_once_with_all_articles(monkeypatch):
    calls = []

    def fake_index(documents):
        calls.append(documents)
        return IndexReport(collection=COLLECTION, documents=len(documents), chunks=3, replaced_chunks=0, model=MODEL)

    monkeypatch.setattr(retrieval, "index", fake_index)
    result = RetrievalIndex().index([(art("1"), meta()), (art("2"), meta()), (art("3", text=""), meta())])
    assert result == "fake.bow"
    assert len(calls) == 1
    assert [d.id for d in calls[0]] == ["fictif-a/v1/fr/1", "fictif-a/v1/fr/2"]


def test_empty_batch_makes_no_retrieval_call(monkeypatch):
    calls = []
    monkeypatch.setattr(retrieval, "index", lambda docs: calls.append(docs))
    assert RetrievalIndex().index([]) is None
    assert RetrievalIndex().index([(art("1", text=""), meta()), (art("2", text=" "), meta())]) is None
    assert calls == []


def test_retrieval_index_maps_hits_and_drops_malformed(monkeypatch):
    hits = [
        hit(GOOD, excerpt="un", score=0.9),
        hit({k: v for k, v in GOOD.items() if k != "article"}),
        hit({**GOOD, "version": 3}),
        hit({**GOOD, "text_id": None}),
        hit({**GOOD, "language": ""}),
        hit({}),
        hit({**GOOD, "article": "2.1", "language": "ar"}, excerpt="deux", score=0.4),
    ]
    monkeypatch.setattr(retrieval, "search", lambda *a, **kw: hits)
    out = RetrievalIndex().search("achats", 5, None, None, False)
    assert [(h.text_id, h.version, h.language, h.key, h.excerpt, h.score) for h in out] == [
        ("fictif-a", "v1", "fr", "1", "un", 0.9),
        ("fictif-a", "v1", "ar", "2.1", "deux", 0.4),
    ]


@pytest.mark.parametrize("error", [StoreNotMigrated("search", "UndefinedTable"), EmbeddingModelMismatch(None, None),
                                   RuntimeError("secret query text")])
def test_retrieval_errors_become_search_unavailable(monkeypatch, error):
    def boom(*a, **kw):
        raise error

    monkeypatch.setattr(retrieval, "search", boom)
    with pytest.raises(SearchUnavailable) as exc:
        RetrievalIndex().search("secret query text", 5, None, None, True)
    assert exc.value.error_class == type(error).__name__
    assert "secret" not in str(exc.value)
    assert type(error).__name__ in str(exc.value)

    monkeypatch.setattr(retrieval, "index", boom)
    with pytest.raises(SearchUnavailable) as exc:
        RetrievalIndex().index([(art(), meta())])
    assert exc.value.error_class == type(error).__name__


def test_retrieval_search_passes_current_filter(monkeypatch):
    seen = []

    def fake_search(query, collection, k=5, filters=None, level=None):
        seen.append((query, collection, k, filters, level))
        return []

    monkeypatch.setattr(retrieval, "search", fake_search)
    index = RetrievalIndex()
    index.search("q", 7, "fr", "fictif-a", True)
    index.search("q", 7, None, None, True)
    index.search("q", 7, "ar", None, False)
    index.search("q", 7, None, None, False)
    assert seen == [
        ("q", "proc_legal", 7, {"language": "fr", "text_id": "fictif-a", "current": True}, None),
        ("q", "proc_legal", 7, {"current": True}, None),
        ("q", "proc_legal", 7, {"language": "ar"}, None),
        ("q", "proc_legal", 7, None, None),
    ]


def test_memory_index_deterministic_and_filtered():
    index = MemoryIndex()
    assert index.index([(art("1", text=""), meta())]) is None
    entries = [
        (art("1", text="Achats fictifs urgents", version="v1"), meta(current=False)),
        (art("1", text="Achats fictifs urgents", version="v2"), meta(current=True)),
        (art("2", text="achats seulement", version="v2"), meta()),
        (art("3", text="rien de commun", version="v2"), meta()),
        (art("4", text="Achats fictifs", version="v2", language="ar"), meta()),
        (art("5", text="Achats fictifs urgents", text_id="fictif-b"), meta()),
    ]
    assert index.index(entries) == "memory"
    out = index.search("achats FICTIFS urgents", 10, None, None, False)
    ids = [(h.text_id, h.version, h.language, h.key) for h in out]
    assert ids == [("fictif-a", "v1", "fr", "1"), ("fictif-a", "v2", "fr", "1"), ("fictif-b", "v1", "fr", "5"),
                   ("fictif-a", "v2", "ar", "4"), ("fictif-a", "v2", "fr", "2")]
    assert [h.score for h in out] == [3.0, 3.0, 3.0, 2.0, 1.0]
    assert out[0].excerpt == "Achats fictifs urgents"
    assert out == index.search("achats FICTIFS urgents", 10, None, None, False)
    assert len(index.search("achats", 2, None, None, False)) == 2
    cur = index.search("achats fictifs urgents", 10, None, None, True)
    assert ("fictif-a", "v1", "fr", "1") not in [(h.text_id, h.version, h.language, h.key) for h in cur]
    assert ("fictif-a", "v2", "fr", "1") in [(h.text_id, h.version, h.language, h.key) for h in cur]
    assert [h.language for h in index.search("achats", 10, "ar", None, False)] == ["ar"]
    assert {h.text_id for h in index.search("achats", 10, None, "fictif-b", False)} == {"fictif-b"}
    # replacement of an indexed id
    index.index([(art("2", text="texte entierement nouveau", version="v2"), meta())])
    assert index.search("seulement", 10, None, None, False) == []
    assert [h.key for h in index.search("nouveau", 10, None, None, False)] == ["2"]
