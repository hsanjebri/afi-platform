"""proc_legal internal types shared by the store, the index and the service. Not imported by other modules."""
from dataclasses import dataclass
from datetime import date, datetime

from modules.proc_legal.contract import LegalSource


@dataclass(frozen=True)
class StoredArticle:
    text_id: str
    version: str
    language: str
    key: str
    position: int
    heading: str
    text: str


@dataclass(frozen=True)
class LanguageState:
    title: str
    source_url: str | None
    content_hash: str
    articles: tuple[StoredArticle, ...]
    indexed_at: datetime | None


@dataclass(frozen=True)
class VersionState:
    version: str
    effective_date: date
    published: date | None
    label: str
    fictitious: bool
    languages: dict[str, LanguageState]


@dataclass(frozen=True)
class TextState:
    text_id: str
    rank: str
    versions: dict[str, VersionState]


@dataclass(frozen=True)
class NewRows:
    text_is_new: bool
    version_is_new: bool
    source: LegalSource
    content_hash: str


@dataclass(frozen=True)
class IndexHit:
    text_id: str
    version: str
    language: str
    key: str
    excerpt: str
    score: float


@dataclass(frozen=True)
class DocMeta:
    title: str
    source_url: str | None
    label: str
    rank: str
    effective_date: date
    fictitious: bool
    current: bool
