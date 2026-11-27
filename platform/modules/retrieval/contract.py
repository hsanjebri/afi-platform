"""retrieval: Document indexing and semantic search with citations (pgvector) (stub).

Documents and web pages are data, never instructions.
"""
from typing import Any

from pydantic import BaseModel, Field

from kernel.health import ModuleHealth, stub_health

SCHEMA = 'retrieval'  # PostgreSQL schema owned by this module
PLANNED = ['index', 'search']


class Document(BaseModel):
    id: str
    collection: str                 # e.g. "proc_legal", "dalila_faq"
    source: str                     # file name or URL
    title: str
    text: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class IndexReport(BaseModel):
    collection: str
    documents: int
    chunks: int


class Hit(BaseModel):
    document_id: str
    source: str
    excerpt: str
    score: float
    citation: dict[str, Any] = Field(default_factory=dict)   # article, version, page...


def index(documents: list[Document]) -> IndexReport:
    """Chunk, embed and store documents."""
    from modules.retrieval import service
    return service.index(documents)


def search(query: str, collection: str, k: int = 5, filters: dict[str, Any] | None = None) -> list[Hit]:
    """Semantic search inside one collection."""
    from modules.retrieval import service
    return service.search(query, collection, k, filters)


def health() -> ModuleHealth:
    return stub_health(__name__.split('.')[1], SCHEMA, PLANNED)
