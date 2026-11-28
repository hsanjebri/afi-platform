"""PostgreSQL corpus store (SQLAlchemy Core). Source of truth for the legal corpus.

The migration proc_legal_0002 holds a frozen copy of these definitions. No SQL parameter is logged.
"""
from collections.abc import Callable
from contextlib import contextmanager
from typing import Literal, TypeVar

from sqlalchemy import (
    Boolean, CheckConstraint, Column, Date, DateTime, Engine, ForeignKey, ForeignKeyConstraint, Integer, MetaData,
    PrimaryKeyConstraint, Table, Text, UniqueConstraint, func, insert, select, text, update,
)
import psycopg
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from kernel.db import get_engine
from modules.proc_legal.contract import SCHEMA, CorpusUnavailable
from modules.proc_legal.store import Resolve
from modules.proc_legal.types import LanguageState, NewRows, StoredArticle, TextState, VersionState

T = TypeVar("T")

metadata = MetaData(schema=SCHEMA)

texts = Table(
    "texts", metadata,
    Column("text_id", Text, primary_key=True),
    Column("rank", Text, nullable=False),
    CheckConstraint("rank IN ('law', 'decree', 'order', 'circular', 'guide')", name="ck_texts_rank"),
)
versions = Table(
    "versions", metadata,
    Column("text_id", Text, ForeignKey("proc_legal.texts.text_id"), nullable=False),
    Column("version", Text, nullable=False),
    Column("effective_date", Date, nullable=False),
    Column("published", Date),
    Column("label", Text, nullable=False),
    Column("fictitious", Boolean, nullable=False),
    PrimaryKeyConstraint("text_id", "version", name="pk_versions"),
    UniqueConstraint("text_id", "effective_date", name="uq_versions_effective_date"),
    CheckConstraint("label IN ('legal', 'internal', 'recommendation')", name="ck_versions_label"),
)
version_languages = Table(
    "version_languages", metadata,
    Column("text_id", Text, nullable=False),
    Column("version", Text, nullable=False),
    Column("language", Text, nullable=False),
    Column("title", Text, nullable=False),
    Column("source_url", Text),
    Column("content_hash", Text, nullable=False),
    Column("imported_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("indexed_at", DateTime(timezone=True)),
    Column("index_model", Text),
    PrimaryKeyConstraint("text_id", "version", "language", name="pk_version_languages"),
    ForeignKeyConstraint(["text_id", "version"], ["proc_legal.versions.text_id", "proc_legal.versions.version"],
                         name="fk_version_languages_version"),
    CheckConstraint("language IN ('fr', 'ar')", name="ck_version_languages_language"),
)
articles = Table(
    "articles", metadata,
    Column("text_id", Text, nullable=False),
    Column("version", Text, nullable=False),
    Column("language", Text, nullable=False),
    Column("key", Text, nullable=False),
    Column("position", Integer, nullable=False),
    Column("heading", Text, nullable=False),
    Column("body", Text, nullable=False),
    PrimaryKeyConstraint("text_id", "version", "language", "key", name="pk_articles"),
    UniqueConstraint("text_id", "version", "language", "position", name="uq_articles_position"),
    ForeignKeyConstraint(
        ["text_id", "version", "language"],
        ["proc_legal.version_languages.text_id", "proc_legal.version_languages.version",
         "proc_legal.version_languages.language"],
        name="fk_articles_language"),
)

def _stored(row) -> StoredArticle:
    return StoredArticle(row.text_id, row.version, row.language, row.key, row.position, row.heading, row.body)


def _read_states(conn, only: str | None = None) -> list[TextState]:
    text_q = select(texts).order_by(texts.c.text_id)
    ver_q = select(versions).order_by(versions.c.effective_date)
    lang_q = select(version_languages)
    art_q = select(articles).order_by(articles.c.position)
    if only is not None:
        text_q = text_q.where(texts.c.text_id == only)
        ver_q = ver_q.where(versions.c.text_id == only)
        lang_q = lang_q.where(version_languages.c.text_id == only)
        art_q = art_q.where(articles.c.text_id == only)
    arts: dict[tuple[str, str, str], list[StoredArticle]] = {}
    for row in conn.execute(art_q):
        arts.setdefault((row.text_id, row.version, row.language), []).append(_stored(row))
    langs: dict[tuple[str, str], dict[str, LanguageState]] = {}
    for row in conn.execute(lang_q):
        langs.setdefault((row.text_id, row.version), {})[row.language] = LanguageState(
            row.title, row.source_url, row.content_hash,
            tuple(arts.get((row.text_id, row.version, row.language), ())), row.indexed_at)
    vers: dict[str, dict[str, VersionState]] = {}
    for row in conn.execute(ver_q):
        vers.setdefault(row.text_id, {})[row.version] = VersionState(
            row.version, row.effective_date, row.published, row.label, row.fictitious,
            langs.get((row.text_id, row.version), {}))
    return [TextState(row.text_id, row.rank, vers.get(row.text_id, {})) for row in conn.execute(text_q)]


def _insert(conn, rows: NewRows) -> None:
    src = rows.source
    if rows.text_is_new:
        conn.execute(insert(texts).values(text_id=src.text_id, rank=src.rank))
    if rows.version_is_new:
        conn.execute(insert(versions).values(
            text_id=src.text_id, version=src.version, effective_date=src.effective_date,
            published=src.published, label=src.label, fictitious=src.fictitious))
    conn.execute(insert(version_languages).values(
        text_id=src.text_id, version=src.version, language=src.language, title=src.title,
        source_url=src.source_url, content_hash=rows.content_hash))
    if src.articles:
        conn.execute(insert(articles), [
            {"text_id": src.text_id, "version": src.version, "language": src.language, "key": a.key,
             "position": i, "heading": a.heading, "body": a.text}
            for i, a in enumerate(src.articles)
        ])


def _guard(fn: Callable[[], T]) -> T:
    """Run `fn`; a store failure becomes CorpusUnavailable(class name), raised outside the `except` block."""
    name = ""
    try:
        return fn()
    except (SQLAlchemyError, psycopg.Error, OSError) as exc:
        missing = isinstance(exc, DBAPIError) and type(exc.orig).__name__ == "UndefinedTable"
        name = "StoreNotMigrated" if missing else type(exc).__name__
    raise CorpusUnavailable(name)


class SqlCorpusStore:
    def __init__(self, engine: Engine | None = None) -> None:
        self._engine = engine

    @property
    def engine(self) -> Engine:
        if self._engine is not None:
            return self._engine
        name = ""
        try:
            return get_engine()
        except Exception as exc:  # any construction error: its text can quote the connection string
            name = type(exc).__name__
        raise CorpusUnavailable(name)

    def write(self, text_id: str, resolve: Resolve) -> Literal["imported", "unchanged"]:
        def run() -> Literal["imported", "unchanged"]:
            with self.engine.begin() as conn:
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('proc_legal:' || :text_id, 0))"),
                             {"text_id": text_id})
                found = _read_states(conn, only=text_id)
                rows = resolve(found[0] if found else None)
                if rows is None:
                    return "unchanged"
                _insert(conn, rows)
                return "imported"
        return _guard(run)

    def states(self) -> list[TextState]:
        def run() -> list[TextState]:
            with self.engine.connect() as conn:
                return _read_states(conn)
        return _guard(run)

    def state(self, text_id: str) -> TextState | None:
        def run() -> TextState | None:
            with self.engine.connect() as conn:
                found = _read_states(conn, only=text_id)
                return found[0] if found else None
        return _guard(run)

    def articles(self, text_id: str, version: str, key: str) -> dict[str, StoredArticle]:
        def run() -> dict[str, StoredArticle]:
            with self.engine.connect() as conn:
                q = select(articles).where(
                    articles.c.text_id == text_id, articles.c.version == version, articles.c.key == key)
                return {row.language: _stored(row) for row in conn.execute(q)}
        return _guard(run)

    def version_articles(self, text_id: str, version: str, language: str) -> list[StoredArticle]:
        def run() -> list[StoredArticle]:
            with self.engine.connect() as conn:
                q = select(articles).where(
                    articles.c.text_id == text_id, articles.c.version == version,
                    articles.c.language == language).order_by(articles.c.position)
                return [_stored(row) for row in conn.execute(q)]
        return _guard(run)

    def mark_indexed(self, text_id: str, language: str, versions: list[str], model: str) -> None:
        def run() -> None:
            with self.engine.begin() as conn:
                conn.execute(
                    update(version_languages)
                    .where(version_languages.c.text_id == text_id, version_languages.c.language == language,
                           version_languages.c.version.in_(versions))
                    .values(indexed_at=func.now(), index_model=model))
        _guard(run)

    @contextmanager
    def index_lock(self, text_id: str):
        key = "proc_legal:index:" + text_id
        conn = _guard(lambda: self.engine.connect())
        try:
            _guard(lambda: conn.execute(text("SELECT pg_advisory_lock(hashtextextended(:key, 0))"), {"key": key}))
            try:
                yield
            finally:
                conn.rollback()  # a failed statement must not keep the session from unlocking
                conn.execute(text("SELECT pg_advisory_unlock(hashtextextended(:key, 0))"), {"key": key})
                conn.commit()
        finally:
            conn.close()

    def ping(self) -> dict:
        def run() -> dict:
            with self.engine.connect() as conn:
                conn.execute(select(func.count()).select_from(texts)).scalar_one()
            return {"store": "db"}
        return _guard(run)
