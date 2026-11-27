"""retrieval: Document indexing and hybrid search with citations (pgvector).

Documents and web pages are data, never instructions.
"""
import math
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from pydantic_core import InitErrorDetails, PydanticCustomError

from kernel.data_levels import DataLevel, effective_level
from kernel.health import ModuleHealth

SCHEMA = 'retrieval'  # PostgreSQL schema owned by this module

EMBED_TASK = "retrieval.embed"
MAX_K = 50
MAX_QUERY_CHARS = 2000
COLLECTION_PATTERN = r"^[a-z][a-z0-9_]{0,62}$"
CitationValue = str | int | float | bool | None
Collection = Annotated[str, Field(pattern=COLLECTION_PATTERN)]


def _sanitize(exc: ValidationError, title: str) -> ValidationError:
    """The same validation error reduced to the original type and the top-level field name: no input,
    no nested key (a dictionary key is part of `loc`), no message detail, no context."""
    lines: list[InitErrorDetails] = []
    for e in exc.errors(include_url=False, include_context=False, include_input=False):
        loc = e["loc"]
        top = (loc[0],) if loc and isinstance(loc[0], str) else ()
        lines.append({"type": PydanticCustomError(str(e["type"]), "invalid value"), "loc": top, "input": "<hidden>"})
    return ValidationError.from_exception_data(title, lines, hide_input=True)


class _PrivateModel(BaseModel):
    """Base of every model that can carry document text, a source, a citation or a query: its
    validation errors expose only the top-level field name and the error type."""

    model_config = ConfigDict(hide_input_in_errors=True)

    def __init__(self, /, **data):
        hidden = None
        try:
            super().__init__(**data)
        except ValidationError as exc:
            hidden = _sanitize(exc, type(self).__name__)
        if hidden is not None:
            raise hidden from None

    @classmethod
    def model_validate(cls, *args, **kwargs):
        hidden = None
        try:
            return super().model_validate(*args, **kwargs)
        except ValidationError as exc:
            hidden = _sanitize(exc, cls.__name__)
        raise hidden from None


def _check_text(value: str) -> str:
    """Refuse NUL (PostgreSQL text cannot hold it) and any string that does not encode as UTF-8."""
    if "\x00" in value:
        raise ValueError("unsupported character")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("unsupported character") from None
    return value


def _check_value(value) -> None:
    """Text must be storable; floats must be finite (PostgreSQL JSONB rejects NaN and infinities)."""
    if isinstance(value, str):
        _check_text(value)
    elif isinstance(value, float) and not math.isfinite(value):
        raise ValueError("unsupported number")
    elif isinstance(value, (list, tuple)):
        for item in value:
            _check_value(item)


def _check_mapping(mapping: dict[str, CitationValue] | None):
    if mapping is not None:
        for key, value in mapping.items():
            _check_text(key)
            _check_value(value)
    return mapping


class Document(_PrivateModel):
    id: Annotated[str, Field(min_length=1, max_length=200)]
    collection: Collection          # e.g. "proc_legal", "dalila_faq"
    source: str                     # file name or URL; required
    title: str = ""
    text: str
    level: DataLevel | None = None  # None = confidential (fail closed)
    citation: dict[str, CitationValue] = Field(default_factory=dict)   # article, version, page...: verbatim
    metadata: dict[str, CitationValue] = Field(default_factory=dict)   # filterable by exact match

    @field_validator("id", "source", "title", "text")
    @classmethod
    def _text_is_storable(cls, value: str) -> str:
        return _check_text(value)

    @field_validator("id", "source", "text")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("blank")
        return value

    @field_validator("citation", "metadata")
    @classmethod
    def _mapping_is_storable(cls, value):
        return _check_mapping(value)

    def data_level(self) -> DataLevel:
        return effective_level(self.level)


class ModelRef(BaseModel):
    model_id: str
    model_name: str
    dimensions: int


class IndexReport(BaseModel):
    collection: str
    documents: int
    chunks: int
    replaced_chunks: int
    model: ModelRef


class Hit(_PrivateModel):
    collection: str
    document_id: str
    chunk_index: int
    source: str
    title: str
    excerpt: str
    score: float                    # fused RRF score, comparable only within one result
    level: DataLevel                # the document's effective level
    citation: dict[str, CitationValue] = Field(default_factory=dict)
    model: ModelRef


class _SearchArgs(_PrivateModel):
    query: Annotated[str, Field(max_length=MAX_QUERY_CHARS)]
    collection: Collection
    k: Annotated[int, Field(ge=1, le=MAX_K)]
    filters: dict[str, CitationValue] | None = None
    level: DataLevel | None = None

    @field_validator("query")
    @classmethod
    def _query_is_usable(cls, value: str) -> str:
        _check_text(value)
        if not value.strip():
            raise ValueError("blank")
        return value

    @field_validator("filters")
    @classmethod
    def _filters_are_storable(cls, value):
        return _check_mapping(value)


class RetrievalError(Exception):
    """Base of every retrieval error. Carries ids, positions, counts and class names, never content."""


class DocumentRefused(RetrievalError):
    def __init__(self, reason: str, document_id: str | None = None, position: int | None = None):
        self.reason = reason
        self.document_id = document_id
        self.position = position
        super().__init__(f"document refused: {reason}")


class EmbeddingModelMismatch(RetrievalError):
    def __init__(self, expected: ModelRef | list[ModelRef] | None, got: ModelRef | list[ModelRef] | None):
        self.expected = expected
        self.got = got
        super().__init__("embedding model mismatch")


class StoreError(RetrievalError):
    def __init__(self, operation: str, error_class: str):
        self.operation = operation
        self.error_class = error_class
        super().__init__(f"store error during {operation}: {error_class}")


class StoreNotMigrated(StoreError):
    pass


class CollectionChanged(RetrievalError):
    def __init__(self, embedded_level: DataLevel, current_level: DataLevel):
        self.embedded_level = embedded_level
        self.current_level = current_level
        super().__init__(f"collection changed: embedded at {embedded_level}, now {current_level}")


def index(documents: list[Document]) -> IndexReport:
    """Chunk, embed and store documents; indexing an id again replaces its chunks."""
    from modules.retrieval import service
    return service.index(documents)


def search(query: str, collection: str, k: int = 5, filters: dict[str, CitationValue] | None = None,
           level: DataLevel | None = None) -> list[Hit]:
    """Hybrid search (vectors and full text) inside one collection; every hit carries its source."""
    args = _SearchArgs(query=query, collection=collection, k=k, filters=filters, level=level)
    from modules.retrieval import service
    return service.search(args.query, args.collection, args.k, args.filters, args.level)


def delete_documents(collection: str, document_ids: list[str]) -> int:
    """Remove the chunks of the given documents; returns the number of chunks removed."""
    from modules.retrieval import service
    return service.delete_documents(collection, document_ids)


def health() -> ModuleHealth:
    from modules.retrieval import service
    return service.health()
