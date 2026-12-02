
"""proc_legal: legal corpus (decree and guides) stored by article and immutable version, with exact lookup and
cited verbatim search. Every answer cites the article and the version. Legal text is data, never instructions.
"""
import re
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints, field_validator, model_validator

from kernel.data_levels import DataLevel
from kernel.health import ModuleHealth

SCHEMA = 'proc_legal'  # PostgreSQL schema owned by this module
COLLECTION = "proc_legal"  # retrieval collection holding the derived search index

Rank = Literal["law", "decree", "order", "circular", "guide"]
Label = Literal["legal", "internal", "recommendation"]
Language = Literal["fr", "ar"]
LANGUAGES = ("fr", "ar")

TEXT_ID_PATTERN = r"^[a-z0-9][a-z0-9-]{0,63}$"
VERSION_PATTERN = r"^[a-z0-9][a-z0-9.-]{0,63}$"
NOTE_ID_PATTERN = r"^[a-z0-9][a-z0-9-]{0,63}$"
TEXT_REF_PATTERN = r"^[^\x00-\x1f\x7f]{1,200}$"
HASH_PATTERN = r"^[0-9a-f]{64}$"
AMENDMENT_KINDS = ("amends", "repeals", "supersedes")

ARTICLE_KEY_PATTERN = (
    r"^[1-9][0-9]{0,3}(\.[0-9]{1,3}){0,3}"
    r"( (bis|ter|quater|quinquies|sexies|septies|octies|nonies|decies"
    r"|undecies|duodecies|tredecies|quaterdecies|quindecies"
    r"|sexdecies|septdecies|octodecies))?$"
)

_KEY_RE = re.compile(ARTICLE_KEY_PATTERN)
_TEXT_ID_RE = re.compile(TEXT_ID_PATTERN)
_VERSION_RE = re.compile(VERSION_PATTERN)

# Rank and label must agree; a circular takes either label, explicitly.
RANK_LABELS: dict[str, frozenset[str]] = {
    "law": frozenset({"legal"}),
    "decree": frozenset({"legal"}),
    "order": frozenset({"legal"}),
    "circular": frozenset({"legal", "recommendation"}),
    "guide": frozenset({"recommendation"}),
}


class LegalError(Exception):
    """Base of the proc_legal errors. Messages carry reasons, line numbers, keys and class names, never text."""


class SourceRefused(LegalError):
    def __init__(self, reason: str, line: int | None = None, key: str | None = None):
        self.reason = reason
        self.line = line
        self.key = key
        parts = [f"Source refusée : {reason}"]
        if line is not None:
            parts.append(f"ligne {line}")
        if key is not None:
            parts.append(f"article {key}")
        super().__init__(", ".join(parts))


class VersionConflict(LegalError):
    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(f"Conflit de version : {reason}")


class CorpusUnavailable(LegalError):
    """The corpus store cannot be reached or read; carries the error class name only."""

    def __init__(self, error_class: str):
        self.error_class = error_class
        super().__init__(f"Corpus indisponible : {error_class}")


class SearchUnavailable(CorpusUnavailable):
    def __init__(self, error_class: str):
        self.error_class = error_class
        LegalError.__init__(self, f"Recherche indisponible : {error_class}")


def _check_string(value, key: str | None = None) -> None:
    """Refuse NUL and any string that does not encode as UTF-8 (a lone surrogate), without echoing it."""
    if isinstance(value, str):
        if "\x00" in value:
            raise SourceRefused("unsupported_character", key=key)
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            raise SourceRefused("unsupported_character", key=key) from None


class SourceArticle(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    key: str
    heading: str
    text: str

    @field_validator("*", mode="before")
    @classmethod
    def _storable(cls, value, info):
        # `key` is declared first, so after a valid key `info.data` holds it; a bad key itself is never echoed.
        key = info.data.get("key") if info.field_name != "key" else None
        _check_string(value, key if isinstance(key, str) else None)
        return value


class LegalSource(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    text_id: str
    title: str
    rank: Rank
    label: Label
    version: str
    effective_date: date
    published: date | None = None
    language: Language
    source_url: str | None = None
    fictitious: bool
    articles: list[SourceArticle]

    @field_validator("text_id", "title", "version", "source_url", mode="before")
    @classmethod
    def _storable(cls, value):
        _check_string(value)
        return value

    @field_validator("text_id")
    @classmethod
    def _text_id(cls, value: str) -> str:
        if not _TEXT_ID_RE.fullmatch(value):
            raise ValueError("invalid text_id")
        return value

    @field_validator("version")
    @classmethod
    def _version(cls, value: str) -> str:
        if not _VERSION_RE.fullmatch(value):
            raise ValueError("invalid version")
        return value

    @field_validator("articles")
    @classmethod
    def _articles(cls, value: list[SourceArticle]) -> list[SourceArticle]:
        if not value:
            raise ValueError("at least one article")
        seen: set[str] = set()
        for article in value:
            if not _KEY_RE.fullmatch(article.key):
                raise ValueError("article key is not canonical")
            if article.key in seen:
                raise ValueError("duplicate article key")
            seen.add(article.key)
        return value

    @model_validator(mode="after")
    def _rank_label(self) -> "LegalSource":
        if self.label not in RANK_LABELS[self.rank]:
            raise ValueError("rank and label disagree")
        return self


class ArticleText(BaseModel):
    language: Language
    title: str
    heading: str
    text: str
    source_url: str | None = None


class ArticleLookup(BaseModel):
    text_id: str
    article: str
    version: str
    effective_date: date
    rank: Rank
    label: Label
    fictitious: bool
    fr: ArticleText | None = None
    ar: ArticleText | None = None
    missing_languages: list[Language] = []


class NoteRefused(LegalError):
    """The note is refused before anything is stored; `reason` is a stable code."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(f"Note interne refusée : {reason}")


class AmendmentRefused(LegalError):
    """The amendment link is refused before anything is stored; `reason` is a stable code."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(f"Amendement refusé : {reason}")


class InternalNote(BaseModel):
    """AFI's own internal note: a reference and a hash of its text, never the text. `awaiting` until received."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    note_id: Annotated[str, StringConstraints(pattern=NOTE_ID_PATTERN)]
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    received_on: date | None = None
    text_ref: Annotated[str, StringConstraints(pattern=TEXT_REF_PATTERN)] | None = None
    text_hash: Annotated[str, StringConstraints(pattern=HASH_PATTERN)] | None = None
    label: Literal["internal"] = "internal"
    status: Literal["awaiting", "received"] | None = None
    recorded_by: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    recorded_at: AwareDatetime | None = None  # set by the store
    revision: int | None = None               # set by the store

    @model_validator(mode="after")
    def _status_matches_receipt(self) -> "InternalNote":
        expected = "received" if self.received_on is not None else "awaiting"
        if self.status is not None and self.status != expected:
            raise ValueError("status disagrees with received_on")
        object.__setattr__(self, "status", expected)
        return self


class AmendmentLink(BaseModel):
    """`to_version` <kind>s `from_version` in one text, in force from the effective date of `to_version`.

    Append-only; never edited or deleted.
    """
    model_config = ConfigDict(frozen=True, extra="forbid")

    text_id: Annotated[str, StringConstraints(pattern=TEXT_ID_PATTERN)]
    from_version: Annotated[str, StringConstraints(pattern=VERSION_PATTERN)]
    to_version: Annotated[str, StringConstraints(pattern=VERSION_PATTERN)]
    kind: Literal["amends", "repeals", "supersedes"]
    recorded_by: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    at: AwareDatetime | None = None  # set by the store
    link_id: int | None = None       # set by the store
    effective_on: date | None = None  # effective date of `to_version`, set on read


class ArticleWithAmendments(BaseModel):
    """An article lookup plus the amendment links of its text; `in_force` are those effective at `at`."""
    article: ArticleLookup | None
    amendments: list[AmendmentLink]
    in_force: list[AmendmentLink]
    at: date


class VersionLanguage(BaseModel):
    title: str
    articles: int
    indexed: bool


class LegalVersion(BaseModel):
    version: str
    effective_date: date
    published: date | None = None
    label: Label
    fictitious: bool
    languages: dict[Language, VersionLanguage]


class LegalText(BaseModel):
    text_id: str
    rank: Rank
    versions: list[LegalVersion]

    @field_validator("versions")
    @classmethod
    def _sorted(cls, value: list[LegalVersion]) -> list[LegalVersion]:
        return sorted(value, key=lambda v: v.effective_date)


class LegalHit(BaseModel):
    text_id: str
    article: str
    version: str
    language: Language
    label: Label
    rank: Rank
    effective_date: date
    fictitious: bool
    heading: str
    excerpt: str
    score: float


class ImportReport(BaseModel):
    text_id: str
    version: str
    language: Language
    status: Literal["imported", "unchanged"]
    articles: int
    preamble_chars: int = 0
    indexed: bool
    index_error: str | None = None


def normalize_article_key(raw: str) -> str | None:
    """The single article-key normaliser; None when the key is not a valid article key."""
    from modules.proc_legal import articles
    return articles.normalize_article_key(raw)


def split_articles(body: str, language: Language) -> tuple[list[SourceArticle], int]:
    """Split a plain-text body by article headings; returns the articles and the preamble character count."""
    from modules.proc_legal import articles
    return articles.split_articles(body, language)


def load_source_file(path: Path | str) -> tuple[LegalSource, int]:
    """Read and validate one source file; returns the source and its preamble character count."""
    from modules.proc_legal import sources
    return sources.load_source_file(path)


def import_source(source: LegalSource, preamble_chars: int = 0, *, actor: str | None = None) -> ImportReport:
    """The only write path of the corpus.

    Raises SourceRefused (future effective date), VersionConflict, CorpusUnavailable, ValueError (invalid actor)
    before anything is stored; AuditWriteFailed after the commit (re-run the same import to complete the audit trail).
    """
    from modules.proc_legal import service
    return service.import_source(source, preamble_chars, actor=actor)


def list_texts() -> list[LegalText]:
    """Every stored text with its versions."""
    from modules.proc_legal import service
    return service.list_texts()


def get_article(text_id: str, article: str, version: str | None = None, at: date | None = None) -> ArticleLookup | None:
    """One article, exact. Version asked for, or in force at `at`, or the latest; both given is a ValueError."""
    from modules.proc_legal import service
    return service.get_article(text_id, article, version, at)


def search(query: str, k: int = 5, language: Language | None = None, text_id: str | None = None,
           all_versions: bool = False, level: DataLevel | None = None) -> list[LegalHit]:
    """Search articles; every hit is verbatim and cited. Raises SearchUnavailable rather than answer incompletely.

    `level` is the caller's data level, forwarded to retrieval so the query is routed accordingly (a confidential
    caller never reaches an external model); None keeps the default behaviour.
    """
    from modules.proc_legal import service
    return service.search(query, k, language, text_id, all_versions, level=level)


def health() -> ModuleHealth:
    from modules.proc_legal import service
    return service.health()


def hash_note_text(text: str) -> str:
    """SHA-256 of a note's text with whitespace collapsed; the person loading a note computes it, the text stays out."""
    from modules.proc_legal import amendments
    return amendments.hash_note_text(text)


def add_internal_note(note_id: str, title: str, recorded_by: str, text_ref: str | None = None) -> InternalNote:
    """Record a note as `awaiting` (not received yet). Refused when the id exists (NoteRefused)."""
    from modules.proc_legal import amendments
    return amendments.add_internal_note(note_id, title, recorded_by, text_ref)


def receive_internal_note(note_id: str, received_on: date, text_hash: str, recorded_by: str) -> InternalNote:
    """A person records that the note was received on `received_on`, with the hash of its text. New revision.

    Refused (NoteRefused): unknown_note, received_in_future, text_hash_required.
    """
    from modules.proc_legal import amendments
    return amendments.receive_internal_note(note_id, received_on, text_hash, recorded_by)


def get_internal_note(note_id: str) -> InternalNote | None:
    from modules.proc_legal import amendments
    return amendments.get_internal_note(note_id)


def list_internal_notes() -> list[InternalNote]:
    from modules.proc_legal import amendments
    return amendments.list_internal_notes()


def add_amendment_link(text_id: str, from_version: str, to_version: str, kind: str, recorded_by: str
                       ) -> AmendmentLink:
    """Append one link. Raises AmendmentRefused: unknown_text, unknown_version, same_version, duplicate_link, cycle."""
    from modules.proc_legal import amendments
    return amendments.add_amendment_link(text_id, from_version, to_version, kind, recorded_by)


def list_amendments(text_id: str, at: date | None = None) -> list[AmendmentLink]:
    """Links of one text; with `at`, only those whose amending version is in force on that day."""
    from modules.proc_legal import amendments
    return amendments.list_amendments(text_id, at)


def get_article_with_amendments(text_id: str, article: str, version: str | None = None, at: date | None = None
                                ) -> ArticleWithAmendments:
    from modules.proc_legal import amendments
    return amendments.get_article_with_amendments(text_id, article, version, at)
