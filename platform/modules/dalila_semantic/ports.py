"""Ports: the provider calls and the state store the module's logic runs on, so tests can inject fakes."""
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol


class StateUnavailable(Exception):
    """The state store could not be read or written."""


@dataclass(frozen=True)
class IndexState:
    version: str
    document_ids: tuple[str, ...]
    concepts: int
    documents: int
    synced_at: datetime


class StateStore(Protocol):
    def read(self) -> IndexState | None: ...

    def write(self, state: IndexState) -> None: ...

    def lock(self) -> AbstractContextManager[bool]:
        """Yield True when this holder got the lock, False when another holds it."""
        ...


@dataclass(frozen=True)
class KnowledgeSyncPorts:
    """What the dump-knowledge sync runs on; kept apart from `Ports` so the concept sync and its fakes stay as they are."""

    export: Callable[[], Any]  # dalila_data.list_knowledge_redacted
    index: Callable[..., Any]  # retrieval.index
    delete_documents: Callable[..., Any]  # retrieval.delete_documents
    redact: Callable[[str], str]  # guards.redact_personal_data, text only
    state: StateStore


@dataclass(frozen=True)
class Ports:
    version: Callable[..., Any]  # dalila_ontology.version
    concepts: Callable[..., Any]  # dalila_ontology.concepts
    match_label: Callable[..., Any]  # dalila_ontology.match_label
    select: Callable[..., Any]  # dalila_ontology.select
    search: Callable[..., Any]  # retrieval.search
    index: Callable[..., Any]  # retrieval.index
    delete_documents: Callable[..., Any]  # retrieval.delete_documents
    decide: Callable[..., Any]  # inference.decide
    redact: Callable[[str], str]  # guards.redact_personal_data, text only
    state: StateStore
