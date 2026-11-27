"""Mapping and egress storage for guards: one protocol, a PostgreSQL store and an in-memory store.

`SqlStore` runs on its own bounded engine (`make_engine`), never on the shared one, so a stuck database
costs a caller seconds, not the shared 30 s pool checkout. No original value, key or scope is ever
logged, put in an error message or carried by an exception: a failure is a fixed `GuardsError`, raised
outside the `except` block so it has no `__cause__` and no `__context__`.
"""
import json
import logging
import secrets
import threading
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any, Protocol

import psycopg
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from kernel.config import get_settings
from modules.guards.contract import EgressRecord, GuardsRefused, GuardsUnavailable, MappingNotFound

POOL_SIZE = 5
POOL_TIMEOUT_S = 2
CONNECT_TIMEOUT_S = 2
DB_TIMEOUT_MS = 2000
IDLE_IN_TRANSACTION_TIMEOUT_MS = 10000

_PREFIX = {"bidder": "BIDDER", "person": "PERSON", "amount": "AMOUNT", "reference": "REF"}
_MAX_LETTERS = 4

Item = tuple[str, str, str]  # (kind, value_key, original written form)
Assigned = tuple[str, str, dict[tuple[str, str], str]]  # (mapping_id, issue_id, {(kind, value_key): placeholder})


def placeholder(kind: str, n: int) -> str:
    """`[BIDDER_A]` for n = 1, bijective base 26 (26 is `Z`, 27 is `AA`); no digit in the token."""
    prefix = _PREFIX.get(kind)
    if prefix is None or n < 1:
        raise GuardsRefused("invalid placeholder request")
    letters = ""
    while n:
        n, rest = divmod(n - 1, 26)
        letters = chr(ord("A") + rest) + letters
    if len(letters) > _MAX_LETTERS:
        raise GuardsRefused("too many pseudonyms in one scope")
    return f"[{prefix}_{letters}]"


def _canonical_uuid(value: object) -> str | None:
    """The value when it is a lowercase canonical UUID string, else None."""
    if not isinstance(value, str):
        return None
    try:
        return value if str(uuid.UUID(value)) == value else None
    except ValueError:
        return None


def _first_forms(items: list[Item]) -> list[Item]:
    """One entry per (kind, value_key), the first written form of the call, in order of appearance."""
    seen: dict[tuple[str, str], Item] = {}
    for kind, value_key, original in items:
        if kind not in _PREFIX:
            raise GuardsRefused("invalid pseudonym kind")
        seen.setdefault((kind, value_key), (kind, value_key, original))
    return list(seen.values())


def _plan(known: dict[tuple[str, str], str], items: list[Item]) -> tuple[dict[tuple[str, str], str], list[Item]]:
    """Placeholders for every item, and the items that need a new entry, next letters per kind."""
    counts = {kind: 0 for kind in _PREFIX}
    for kind, _ in known:
        counts[kind] += 1
    mapping, new = {}, []
    for item in items:
        key = (item[0], item[1])
        if key in known:
            mapping[key] = known[key]
        else:
            counts[item[0]] += 1
            mapping[key] = known[key] = placeholder(item[0], counts[item[0]])
            new.append(item)
    return mapping, new


class Store(Protocol):
    def assign(self, scope: str, items: list[Item]) -> Assigned: ...

    def lookup_issue(self, issue_id: str) -> tuple[str, dict[str, str]]: ...

    def digest_key(self) -> bytes: ...

    def append_egress(self, record: EgressRecord) -> EgressRecord: ...

    def list_egress(self, since: datetime | None, limit: int) -> list[EgressRecord]: ...

    def ping(self) -> None: ...


class MemoryStore:
    """Dicts behind a lock, for unit tests and CI leak tests; the key is random per instance."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._key = secrets.token_bytes(32)
        self._scopes: dict[str, str] = {}
        self._entries: dict[str, dict[tuple[str, str], str]] = {}
        self._issues: dict[str, tuple[str, dict[str, str]]] = {}
        self._egress: list[EgressRecord] = []

    def assign(self, scope: str, items: list[Item]) -> Assigned:
        items = _first_forms(items)
        with self._lock:
            mapping_id = self._scopes.setdefault(scope, str(uuid.uuid4()))
            known = self._entries.setdefault(mapping_id, {})
            mapping, _ = _plan(known, items)
            issue_id = str(uuid.uuid4())
            self._issues[issue_id] = (mapping_id, {mapping[(k, v)]: original for k, v, original in items})
            return mapping_id, issue_id, mapping

    def lookup_issue(self, issue_id: str) -> tuple[str, dict[str, str]]:
        with self._lock:
            stored = self._issues.get(issue_id) if _canonical_uuid(issue_id) else None
            found = None if stored is None else (stored[0], dict(stored[1]))
        if found is None:
            raise MappingNotFound("no mapping for this issue")
        return found

    def digest_key(self) -> bytes:
        return self._key

    def append_egress(self, record: EgressRecord) -> EgressRecord:
        with self._lock:
            stored = record.model_copy(update={"id": str(len(self._egress) + 1)})
            self._egress.append(stored)
            return stored

    def list_egress(self, since: datetime | None, limit: int) -> list[EgressRecord]:
        with self._lock:
            rows = [r for r in self._egress if since is None or r.at >= since]
        rows.sort(key=lambda r: (r.at, int(r.id or 0)), reverse=True)
        return rows[:limit]

    def ping(self) -> None:
        return None


ENGINE_LOGGING_NAME = "guards"


class _InfoAndAbove(logging.Filter):
    """Drops every record below INFO: DEBUG records of an engine carry result rows (originals, the key)."""

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno >= logging.INFO


def _quiet_engine_logger() -> None:
    """Filter on the guards engine's own logger, once; applies before propagation, whatever level is set."""
    engine_logger = logging.getLogger(f"sqlalchemy.engine.Engine.{ENGINE_LOGGING_NAME}")
    if not any(isinstance(f, _InfoAndAbove) for f in engine_logger.filters):
        engine_logger.addFilter(_InfoAndAbove())


def make_engine(url: str | None = None, *, pool_size: int = POOL_SIZE) -> Engine:
    """Guards' own engine: bounded pool and checkout, connect and server timeouts, no bound values or
    result rows ever logged."""
    _quiet_engine_logger()
    return create_engine(
        url or get_settings().database_url,
        pool_size=pool_size,
        max_overflow=0,
        pool_timeout=POOL_TIMEOUT_S,
        pool_pre_ping=True,
        hide_parameters=True,
        logging_name=ENGINE_LOGGING_NAME,
        connect_args={
            "connect_timeout": CONNECT_TIMEOUT_S,
            "options": (f"-c statement_timeout={DB_TIMEOUT_MS} -c lock_timeout={DB_TIMEOUT_MS} "
                        f"-c idle_in_transaction_session_timeout={IDLE_IN_TRANSACTION_TIMEOUT_MS}"),
            "keepalives": 1,
            "keepalives_idle": 2,
            "keepalives_interval": 1,
            "keepalives_count": 2,
        },
    )


_EGRESS_COLUMNS = "id, at, task, provider, model, level, mapping_id, findings, replaced, blocked, payload_digest"


def _egress_from_row(row: Any) -> EgressRecord:
    return EgressRecord(
        id=str(row.id), at=row.at, task=row.task, provider=row.provider, model=row.model, level=row.level,
        mapping_id=None if row.mapping_id is None else str(row.mapping_id), findings=row.findings,
        replaced=row.replaced, blocked=row.blocked, payload_digest=row.payload_digest,
    )


class SqlStore:
    """PostgreSQL store (schema `guards`); every transaction is bounded by statement and lock timeouts."""

    def __init__(self, engine: Engine | None = None) -> None:
        self._engine = engine or make_engine()

    def _run(self, work: Callable[[Any], Any]) -> Any:
        """Run `work(connection)` in one transaction; any database failure is `GuardsUnavailable`."""
        failed = False
        result = None
        try:
            with self._engine.begin() as conn:
                conn.execute(text(f"SET LOCAL statement_timeout = {DB_TIMEOUT_MS}"))
                conn.execute(text(f"SET LOCAL lock_timeout = {DB_TIMEOUT_MS}"))
                result = work(conn)
        except (SQLAlchemyError, psycopg.Error, OSError):
            failed = True
        if failed:
            raise GuardsUnavailable("guards store unavailable")
        return result

    def assign(self, scope: str, items: list[Item]) -> Assigned:
        items = _first_forms(items)
        proposed_mapping, issue_id = str(uuid.uuid4()), str(uuid.uuid4())

        def work(conn):
            conn.execute(text("INSERT INTO guards.pseudonym_scopes (mapping_id, scope) "
                              "VALUES (:m, :s) ON CONFLICT (scope) DO NOTHING"),
                         {"m": proposed_mapping, "s": scope})
            mapping_id = str(conn.execute(text("SELECT mapping_id FROM guards.pseudonym_scopes "
                                               "WHERE scope = :s FOR UPDATE"), {"s": scope}).scalar_one())
            known = {(r.kind, r.value_key): r.placeholder for r in conn.execute(
                text("SELECT kind, value_key, placeholder FROM guards.pseudonym_entries "
                     "WHERE mapping_id = :m"), {"m": mapping_id})}
            mapping, new = _plan(known, items)
            if new:
                conn.execute(text("INSERT INTO guards.pseudonym_entries "
                                  "(mapping_id, kind, placeholder, value_key) VALUES (:m, :k, :p, :v)"),
                             [{"m": mapping_id, "k": k, "p": mapping[(k, v)], "v": v} for k, v, _ in new])
            conn.execute(text("INSERT INTO guards.pseudonym_issues (issue_id, mapping_id) VALUES (:i, :m)"),
                         {"i": issue_id, "m": mapping_id})
            if items:
                conn.execute(text("INSERT INTO guards.pseudonym_issue_entries (issue_id, placeholder, original) "
                                  "VALUES (:i, :p, :o)"),
                             [{"i": issue_id, "p": mapping[(k, v)], "o": o} for k, v, o in items])
            return mapping_id, issue_id, mapping

        return self._run(work)

    def lookup_issue(self, issue_id: str) -> tuple[str, dict[str, str]]:
        if _canonical_uuid(issue_id) is None:
            raise MappingNotFound("no mapping for this issue")

        def work(conn):
            head = conn.execute(text("SELECT mapping_id FROM guards.pseudonym_issues WHERE issue_id = :i"),
                                {"i": issue_id}).first()
            if head is None:
                return None
            rows = conn.execute(text("SELECT placeholder, original FROM guards.pseudonym_issue_entries "
                                     "WHERE issue_id = :i"), {"i": issue_id})
            return str(head.mapping_id), {r.placeholder: r.original for r in rows}

        found = self._run(work)
        if found is None:
            raise MappingNotFound("no mapping for this issue")
        return found

    def digest_key(self) -> bytes:
        def work(conn):
            row = conn.execute(text("SELECT key FROM guards.digest_key WHERE id = 1")).first()
            return None if row is None else bytes(row.key)

        key = self._run(work)
        if key is None or len(key) != 32:
            raise GuardsUnavailable("guards digest key missing")
        return key

    def append_egress(self, record: EgressRecord) -> EgressRecord:
        def work(conn):
            row = conn.execute(text(
                "INSERT INTO guards.egress_log (at, task, provider, model, level, mapping_id, findings, "
                "replaced, blocked, payload_digest) VALUES (:at, :task, :provider, :model, :level, "
                ":mapping_id, CAST(:findings AS jsonb), :replaced, :blocked, :payload_digest) "
                f"RETURNING {_EGRESS_COLUMNS}"),
                {"at": record.at, "task": record.task, "provider": record.provider, "model": record.model,
                 "level": record.level, "mapping_id": record.mapping_id,
                 "findings": json.dumps(list(record.findings)), "replaced": record.replaced,
                 "blocked": record.blocked, "payload_digest": record.payload_digest}).one()
            return _egress_from_row(row)

        return self._run(work)

    def list_egress(self, since: datetime | None, limit: int) -> list[EgressRecord]:
        def work(conn):
            where = "" if since is None else "WHERE at >= :since "
            params: dict[str, Any] = {"limit": limit}
            if since is not None:
                params["since"] = since
            rows = conn.execute(text(f"SELECT {_EGRESS_COLUMNS} FROM guards.egress_log {where}"
                                     "ORDER BY at DESC, id DESC LIMIT :limit"), params)
            return [_egress_from_row(r) for r in rows]

        return self._run(work)

    def ping(self) -> None:
        self._run(lambda conn: conn.execute(text("SELECT 1")).scalar_one())
