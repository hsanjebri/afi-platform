"""The corpus store port: what the service needs from storage, with no SQL in it."""
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Literal, Protocol

from modules.proc_legal.types import NewRows, StoredArticle, TextState

Resolve = Callable[[TextState | None], NewRows | None]


class CorpusStore(Protocol):
    def write(self, text_id: str, resolve: Resolve) -> Literal["imported", "unchanged"]:
        """Run `resolve` on the text's current state under the per-text lock, then insert the rows it returns.

        `None` means nothing to write (`unchanged`). An exception from `resolve` aborts without writing.
        """

    def states(self) -> list[TextState]: ...

    def state(self, text_id: str) -> TextState | None: ...

    def articles(self, text_id: str, version: str, key: str) -> dict[str, StoredArticle]:
        """The article of one version, by language."""

    def version_articles(self, text_id: str, version: str, language: str) -> list[StoredArticle]:
        """The articles of one version and language, in position order."""

    def mark_indexed(self, text_id: str, language: str, versions: list[str], model: str) -> None: ...

    def index_lock(self, text_id: str) -> AbstractContextManager[None]:
        """Exclusive per-text lock for rebuilding the index. Callers read the state only inside it."""

    def ping(self) -> dict: ...
