"""SQL of the knowledge export: the knowledge rows, the dump's known promoter names and the last import run.

Only what the redacted export needs is read. The link columns (`source_log_id`, `created_by`, `nb_utilisations`) point
to visitors or usage and are never selected, and `chatbot_logs` is never joined. Every value goes in as a bound
parameter or is a literal of this file.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg.errors
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import ProgrammingError

from kernel.db import get_engine
from modules.dalila_data.contract import SCHEMA
from modules.dalila_data.knowledge import KnowledgeRow

_ROWS = text(
    f"SELECT id, question, reponse, mots_cles, lang, actif, updated_at FROM {SCHEMA}.chatbot_knowledge ORDER BY id")
_NAMES = text(
    f"SELECT DISTINCT promoter FROM {SCHEMA}.lot_holders WHERE promoter IS NOT NULL ORDER BY promoter")
_LAST_RUN = text(f"SELECT run_id FROM {SCHEMA}.import_runs ORDER BY finished_at DESC, run_id DESC LIMIT 1")


@contextmanager
def _migrated() -> Iterator[None]:
    try:
        yield
    except ProgrammingError as exc:
        if isinstance(exc.orig, psycopg.errors.UndefinedTable):
            raise RuntimeError(
                f"schema {SCHEMA} is not migrated: run python -m kernel.migrations upgrade") from None
        raise


class KnowledgeSchemaSource:
    """The export's three reads over the imported schema. Without an engine, `kernel.db`'s is opened per call."""

    def __init__(self, engine: Engine | None = None):
        self._engine = engine

    @contextmanager
    def _connect(self) -> Iterator[Connection]:
        with (self._engine or get_engine()).connect() as conn:
            yield conn

    def rows(self) -> list[KnowledgeRow]:
        with _migrated(), self._connect() as conn:
            return [
                KnowledgeRow(id=row.id, question=row.question, answer=row.reponse, keywords=row.mots_cles,
                             lang=row.lang, active=row.actif, updated_at=row.updated_at)
                for row in conn.execute(_ROWS)
            ]

    def known_names(self) -> list[str]:
        with _migrated(), self._connect() as conn:
            return [value for (value,) in conn.execute(_NAMES) if value]

    def last_import_run_id(self) -> str | None:
        with _migrated(), self._connect() as conn:
            return conn.execute(_LAST_RUN).scalar_one_or_none()
