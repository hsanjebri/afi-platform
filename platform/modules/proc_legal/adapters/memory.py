"""In-memory corpus store (tests and LEGAL_STORE=memory)."""
import threading
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Literal

from modules.proc_legal.store import Resolve
from modules.proc_legal.types import LanguageState, NewRows, StoredArticle, TextState, VersionState


class MemoryCorpusStore:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._texts: dict[str, TextState] = {}
        self._index_locks: dict[str, threading.Lock] = {}

    def write(self, text_id: str, resolve: Resolve) -> Literal["imported", "unchanged"]:
        with self._lock:
            rows = resolve(self._texts.get(text_id))
            if rows is None:
                return "unchanged"
            self._insert(rows)
            return "imported"

    def _insert(self, rows: NewRows) -> None:
        src = rows.source
        current = self._texts.get(src.text_id)
        versions = dict(current.versions) if current else {}
        existing = versions.get(src.version)
        languages = dict(existing.languages) if existing else {}
        stored = tuple(
            StoredArticle(src.text_id, src.version, src.language, a.key, i, a.heading, a.text)
            for i, a in enumerate(src.articles)
        )
        languages[src.language] = LanguageState(src.title, src.source_url, rows.content_hash, stored, None)
        versions[src.version] = VersionState(
            src.version, src.effective_date, src.published, src.label, src.fictitious, languages)
        self._texts[src.text_id] = TextState(src.text_id, current.rank if current else src.rank, versions)

    def states(self) -> list[TextState]:
        with self._lock:
            return sorted(self._texts.values(), key=lambda t: t.text_id)

    def state(self, text_id: str) -> TextState | None:
        with self._lock:
            return self._texts.get(text_id)

    def articles(self, text_id: str, version: str, key: str) -> dict[str, StoredArticle]:
        with self._lock:
            found = self._texts.get(text_id)
            ver = found.versions.get(version) if found else None
            if ver is None:
                return {}
            return {lang: art for lang, st in ver.languages.items() for art in st.articles if art.key == key}

    def version_articles(self, text_id: str, version: str, language: str) -> list[StoredArticle]:
        with self._lock:
            found = self._texts.get(text_id)
            ver = found.versions.get(version) if found else None
            state = ver.languages.get(language) if ver else None
            return sorted(state.articles, key=lambda a: a.position) if state else []

    def mark_indexed(self, text_id: str, language: str, versions: list[str], model: str) -> None:
        with self._lock:
            found = self._texts.get(text_id)
            if found is None:
                return
            now = datetime.now(UTC)
            new_versions = dict(found.versions)
            for name in versions:
                ver = new_versions.get(name)
                state = ver.languages.get(language) if ver else None
                if state is None:
                    continue
                langs = dict(ver.languages)
                langs[language] = LanguageState(
                    state.title, state.source_url, state.content_hash, state.articles, now)
                new_versions[name] = VersionState(
                    ver.version, ver.effective_date, ver.published, ver.label, ver.fictitious, langs)
            self._texts[text_id] = TextState(found.text_id, found.rank, new_versions)

    @contextmanager
    def index_lock(self, text_id: str):
        with self._lock:
            lock = self._index_locks.setdefault(text_id, threading.Lock())
        with lock:
            yield

    def ping(self) -> dict:
        return {"store": "memory"}
