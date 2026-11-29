"""guards implementation: the eleven contract functions over levels, scanner, pseudonyms, untrusted and the store.

Every function raises only `GuardsError` (`scan_outbound` returns a refusal instead). An unexpected
exception is turned into the matching `GuardsError` outside the `except` block, so the error carries no
cause and no text. Logs hold the operation name, counts, levels, reason codes, the mapping id and
exception type names, never a text, a known value, an original, a scope or the key.
"""
import hashlib
import hmac
import threading
from collections.abc import Callable
from datetime import datetime
from typing import TypeVar

from kernel.data_levels import UNLABELLED_LEVEL, DataLevel, highest_level
from kernel.health import ModuleHealth
from kernel.telemetry import get_logger
from modules.guards import levels, pseudonyms, scanner, untrusted
from modules.guards.contract import (
    MAX_PAYLOAD_CHARS,
    MAX_TEXT_CHARS,
    SCHEMA,
    EgressRecord,
    GuardsError,
    GuardsRefused,
    GuardsUnavailable,
    OutboundScan,
    OutboundScanRequest,
    PseudonymisedText,
    PseudonymiseRequest,
    RedactionResult,
)
from modules.guards.detectors import PATTERN_KINDS, detect
from modules.guards.store import SqlStore, Store

__all__ = [
    "store", "use_store", "reset_store", "label_document", "label_field", "label_fields", "known_fields",
    "payload_digest", "redact_personal_data", "pseudonymise", "restore", "scan_outbound",
    "record_egress", "list_egress", "wrap_untrusted", "health",
]

_log = get_logger("guards")
_T = TypeVar("_T")

_MAX_LIST_LIMIT = 1000
_store: Store | None = None
_store_lock = threading.Lock()


def store() -> Store:
    """The module-level store, built on first use; a failure to build it is `GuardsUnavailable`."""
    global _store
    with _store_lock:
        if _store is not None:
            return _store
        built: Store | None = None
        try:
            built = SqlStore()
        except Exception:  # noqa: BLE001 - nothing about the cause is kept
            built = None
        if built is None:
            _log.warning("guards op=store failed")
            raise GuardsUnavailable("guards store unavailable")
        _store = built
        return built


def use_store(replacement: Store) -> None:
    """Substitute the store (tests)."""
    global _store
    with _store_lock:
        _store = replacement


def reset_store() -> None:
    """Forget the built store so the next call builds a new one (tests)."""
    global _store
    with _store_lock:
        _store = None


def _guarded(op: str, work: Callable[[], _T]) -> _T:
    """Run `work`; a `GuardsError` passes unchanged, anything else becomes `GuardsRefused` raised outside."""
    failure: str | None = None
    result: _T | None = None
    try:
        result = work()
    except GuardsError:
        raise
    except Exception as exc:  # noqa: BLE001
        failure = type(exc).__name__
    if failure is not None:
        _log.warning("guards op=%s failed error=%s", op, failure)
        raise GuardsRefused("internal failure")
    return result  # type: ignore[return-value]


def value_matchable(value: str) -> bool:
    """Whether a known value is long enough (after normalisation) for `redact` and `scan` to match it.

    `detectors` skips a known value whose skeleton is shorter than 2 characters; a caller that must not
    store text containing such a value uses this to learn that, because the skip is silent."""
    from modules.guards.text import skeleton
    return len(skeleton(value).text) >= 2


def label_document(document_type: str) -> DataLevel:
    return _guarded("label_document", lambda: levels.label_document(document_type))


def label_field(record_type: str, field: str) -> DataLevel:
    return _guarded("label_field", lambda: levels.label_field(record_type, field))


def label_fields(record_type: str, fields: list[str]) -> DataLevel:
    return _guarded("label_fields", lambda: levels.label_fields(record_type, fields))


def known_fields(record_type: str) -> frozenset[str]:
    return _guarded("known_fields", lambda: levels.known_fields(record_type))


def payload_digest(text: str) -> str:
    """HMAC-SHA-256 of the payload under the store's key; the payload is never returned or logged."""
    if len(text) > MAX_PAYLOAD_CHARS:
        raise GuardsRefused("input over a limit")
    key = _guarded_store("payload_digest", lambda: store().digest_key())
    return _guarded(
        "payload_digest", lambda: hmac.new(key, text.encode("utf-8"), hashlib.sha256).hexdigest()
    )


def _guarded_store(op: str, work: Callable[[], _T]) -> _T:
    """Like `_guarded`, for work that reaches the store: an unexpected failure is `GuardsUnavailable`."""
    failure: str | None = None
    result: _T | None = None
    try:
        result = work()
    except GuardsError:
        raise
    except Exception as exc:  # noqa: BLE001
        failure = type(exc).__name__
    if failure is not None:
        _log.warning("guards op=%s store failed error=%s", op, failure)
        raise GuardsUnavailable("guards store unavailable")
    return result  # type: ignore[return-value]


def redact_personal_data(text: str, known_names: list[str] | None = None) -> RedactionResult:
    result = _guarded("redact_personal_data", lambda: scanner.redact(text, known_names))
    _log.info("guards op=redact_personal_data removed=%s", dict(result.removed))
    return result


def pseudonymise(request: PseudonymiseRequest) -> PseudonymisedText:
    current = store()
    result = _guarded("pseudonymise", lambda: pseudonyms.pseudonymise(request, current))
    counts: dict[str, int] = {}
    for p in result.pseudonyms:
        counts[p.kind] = counts.get(p.kind, 0) + 1
    _log.info("guards op=pseudonymise mapping_id=%s kinds=%s", result.mapping_id, counts)
    return result


def restore(text: str, issued: PseudonymisedText) -> str:
    if len(text) > MAX_TEXT_CHARS:
        raise GuardsRefused("input over a limit")
    current = store()
    return _guarded("restore", lambda: pseudonyms.restore(text, issued, current))


def scan_outbound(request: OutboundScanRequest) -> OutboundScan:
    """Never raises: a failure is a refusal with a reason code."""
    result: OutboundScan | None = None
    failure: str | None = None
    try:
        result = scanner.scan(request)
    except Exception as exc:  # noqa: BLE001
        failure = type(exc).__name__
    if result is None:
        _log.warning("guards op=scan_outbound failed error=%s", failure)
        return OutboundScan(
            allowed=False,
            level=highest_level([request.level, UNLABELLED_LEVEL]),
            reasons=["scanner_error"],
        )
    _log.info(
        "guards op=scan_outbound allowed=%s level=%s reasons=%s findings=%d",
        result.allowed, result.level, list(result.reasons), len(result.findings),
    )
    return result


def record_egress(record: EgressRecord) -> EgressRecord:
    """Append to the egress log; refuses when the detector finds anything in the metadata."""
    metadata = "\n".join((record.task, record.provider, record.model))
    found = _guarded("record_egress", lambda: detect(metadata, pattern_kinds=PATTERN_KINDS))
    if found:
        _log.warning("guards op=record_egress refused findings=%d", len(found))
        raise GuardsRefused("egress metadata rejected")
    current = store()
    stored = _guarded("record_egress", lambda: current.append_egress(record))
    _log.info("guards op=record_egress level=%s blocked=%s", stored.level, stored.blocked)
    return stored


def list_egress(since: datetime | None = None, limit: int = 100) -> list[EgressRecord]:
    if not 1 <= limit <= _MAX_LIST_LIMIT or (since is not None and since.tzinfo is None):
        raise GuardsRefused("invalid query")
    current = store()
    return _guarded("list_egress", lambda: current.list_egress(since, limit))


def wrap_untrusted(text: str, source: str) -> str:
    return _guarded("wrap_untrusted", lambda: untrusted.wrap(text, source))


def health() -> ModuleHealth:
    """`ok` when the store answers and holds its key, else `down` with the exception type only."""
    error: str | None = None
    try:
        current = store()
        current.ping()
        current.digest_key()
    except Exception as exc:  # noqa: BLE001 - health never raises; only the type name is kept
        error = type(exc).__name__
    if error is not None:
        return ModuleHealth(module="guards", status="down", db_schema=SCHEMA, details={"error": error})
    return ModuleHealth(module="guards", status="ok", db_schema=SCHEMA)
