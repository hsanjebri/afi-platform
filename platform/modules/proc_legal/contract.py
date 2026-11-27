"""proc_legal: Procurement law: decree 2014-1039 (as amended in 2018) and guides, indexed by article and
version, searched with citations (stub). Every answer cites article and version.
"""
from datetime import date
from typing import Literal

from pydantic import BaseModel

from kernel.health import ModuleHealth, stub_health

SCHEMA = 'proc_legal'  # PostgreSQL schema owned by this module
PLANNED = ['list_texts', 'get_article', 'search']


class LegalText(BaseModel):
    id: str                         # e.g. "decree-2014-1039"
    title: str
    version: str                    # e.g. "consolidated-2018"
    published: date | None = None
    source_url: str | None = None


class Article(BaseModel):
    text_id: str
    article: str                    # e.g. "50"
    version: str
    text: str
    kind: Literal["legal", "contractual", "internal", "recommendation"] = "legal"


class LegalHit(BaseModel):
    article: Article
    excerpt: str
    score: float


def list_texts() -> list[LegalText]:
    """Indexed legal texts and their versions."""
    from modules.proc_legal import service
    return service.list_texts()


def get_article(article: str, version: str | None = None) -> Article | None:
    """One article, latest version unless given."""
    from modules.proc_legal import service
    return service.get_article(article, version)


def search(query: str, k: int = 5) -> list[LegalHit]:
    """Search articles; each hit carries its citation."""
    from modules.proc_legal import service
    return service.search(query, k)


def health() -> ModuleHealth:
    return stub_health(__name__.split('.')[1], SCHEMA, PLANNED)
