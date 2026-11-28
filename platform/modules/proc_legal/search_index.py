"""Derived search index of the legal corpus: documents for retrieval, and a deterministic in-memory twin for tests."""
import re
from typing import Protocol

from kernel.data_levels import DataLevel
from modules.proc_legal.contract import COLLECTION, SearchUnavailable
from modules.proc_legal.types import DocMeta, IndexHit, StoredArticle
from modules.retrieval import contract as retrieval

Entry = tuple[StoredArticle, DocMeta]


class SearchIndex(Protocol):
    def index(self, entries: list[Entry]) -> str | None:
        """Index the articles; returns the model id, or None when no document was sent."""

    def search(self, query: str, k: int, language: str | None, text_id: str | None,
               current_only: bool, level: DataLevel | None = None) -> list[IndexHit]: ...


def document_id(article: StoredArticle) -> str:
    return f"{article.text_id}/{article.version}/{article.language}/{article.key}"


def to_documents(entries: list[Entry]) -> list[retrieval.Document]:
    """One public retrieval document per article with a non-blank text."""
    documents = []
    for article, meta in entries:
        if not article.text.strip():
            continue
        documents.append(retrieval.Document(
            id=document_id(article),
            collection=COLLECTION,
            source=meta.source_url or f"{article.text_id}@{article.version}",
            title=f"{meta.title} — {article.heading}",
            text=article.text,
            level="public",
            citation={
                "text_id": article.text_id,
                "version": article.version,
                "language": article.language,
                "article": article.key,
                "label": meta.label,
                "rank": meta.rank,
                "effective_date": meta.effective_date.isoformat(),
                "fictitious": meta.fictitious,
            },
            metadata={
                "text_id": article.text_id,
                "version": article.version,
                "language": article.language,
                "current": meta.current,
            },
        ))
    return documents


def _hit_to_index_hit(hit: retrieval.Hit) -> IndexHit | None:
    c = hit.citation
    keys = ("text_id", "version", "language", "article")
    if not all(isinstance(c.get(name), str) and c.get(name) for name in keys):
        return None
    return IndexHit(text_id=c["text_id"], version=c["version"], language=c["language"], key=c["article"],
                    excerpt=hit.excerpt, score=hit.score)


class RetrievalIndex:
    def index(self, entries: list[Entry]) -> str | None:
        documents = to_documents(entries)
        if not documents:
            return None
        try:
            report = retrieval.index(documents)
        except Exception as e:
            raise SearchUnavailable(type(e).__name__) from None
        return report.model.model_id

    def search(self, query: str, k: int, language: str | None, text_id: str | None,
               current_only: bool, level: DataLevel | None = None) -> list[IndexHit]:
        filters: dict[str, str | bool] = {}
        if language is not None:
            filters["language"] = language
        if text_id is not None:
            filters["text_id"] = text_id
        if current_only:
            filters["current"] = True
        try:
            hits = retrieval.search(query, collection=COLLECTION, k=k, filters=filters or None, level=level)
        except Exception as e:
            raise SearchUnavailable(type(e).__name__) from None
        return [h for h in (_hit_to_index_hit(hit) for hit in hits) if h is not None]


class MemoryIndex:
    """In-process index for tests only: token overlap score, the excerpt is the whole article text."""

    def __init__(self) -> None:
        self._docs: dict[str, tuple[StoredArticle, DocMeta]] = {}

    @staticmethod
    def _tokens(text: str) -> set[str]:
        return set(re.findall(r"\w+", text.casefold()))

    def index(self, entries: list[Entry]) -> str | None:
        sent = [(a, m) for a, m in entries if a.text.strip()]
        for article, meta in sent:
            self._docs[document_id(article)] = (article, meta)
        return "memory" if sent else None

    def search(self, query: str, k: int, language: str | None, text_id: str | None,
               current_only: bool, level: DataLevel | None = None) -> list[IndexHit]:
        wanted = self._tokens(query)
        scored = []
        for doc_id, (article, meta) in self._docs.items():
            if language is not None and article.language != language:
                continue
            if text_id is not None and article.text_id != text_id:
                continue
            if current_only and not meta.current:
                continue
            score = len(wanted & self._tokens(article.text))
            if score:
                scored.append((-score, doc_id, article))
        scored.sort(key=lambda s: (s[0], s[1]))
        return [IndexHit(text_id=a.text_id, version=a.version, language=a.language, key=a.key,
                         excerpt=a.text, score=float(-neg)) for neg, _, a in scored[:k]]
