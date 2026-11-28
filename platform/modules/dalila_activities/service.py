"""dalila_activities service: providers (store, vocabulary, ports) and the facade the contract delegates to.

Tests monkeypatch the providers. Every public function imports its implementation lazily, so importing this module
needs none of the later units.
"""
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any

from kernel.health import ModuleHealth
from modules.dalila_activities.contract import (
    SCHEMA, Actor, ActivityAnswer, ActivityRow, Confirmation, ExtractionReport, NeighbourAnswer, NewRow,
    RowChanges, Vocabulary, ZoneTable,
)
from modules.dalila_activities.settings import get_settings

if TYPE_CHECKING:
    from modules.dalila_activities.contract import NeighbourSource, OcrEngine, ZoneDirectory

_memory_store: Any = None
_memory_lock = Lock()
_vocabulary: Vocabulary | None = None


@lru_cache(maxsize=1)
def _engine() -> Any:
    from modules.dalila_activities.adapters.sql import make_engine
    return make_engine()


def store() -> Any:
    """The row store: one module-global memory store, or the SQL store on the module's own engine."""
    global _memory_store
    if get_settings().store == "memory":
        with _memory_lock:
            if _memory_store is None:
                from modules.dalila_activities.store import MemoryStore
                _memory_store = MemoryStore()
            return _memory_store
    from modules.dalila_activities.adapters.sql import SqlStore
    return SqlStore(_engine())


def vocabulary() -> Vocabulary:
    global _vocabulary
    if _vocabulary is None:
        from modules.dalila_activities import vocabulary as vocabulary_module
        _vocabulary = vocabulary_module.load_vocabulary(get_settings().config_path())
    return _vocabulary


def zone_directory() -> "ZoneDirectory":
    from modules.dalila_activities import ports
    return ports.DalilaZoneDirectory()


def ocr_engine() -> "OcrEngine":
    from modules.dalila_activities import ports
    return ports.NoOcrEngine()


def neighbour_source() -> "NeighbourSource":
    from modules.dalila_activities import ports
    return ports.UnavailableNeighbours()


def _reset_for_tests() -> None:
    global _memory_store, _vocabulary
    with _memory_lock:
        _memory_store = None
    _vocabulary = None
    get_settings.cache_clear()
    _engine.cache_clear()


def get_zone_table(zone_code: int) -> ZoneTable:
    from modules.dalila_activities import review
    return review.get_zone_table(store(), zone_directory(), vocabulary(), zone_code)


def add_row(new: NewRow, actor: Actor) -> ActivityRow:
    from modules.dalila_activities import review
    return review.add_row(store(), vocabulary(), new, actor)


def edit_row(row_id: int, expected_version: int, changes: RowChanges, actor: Actor) -> ActivityRow:
    from modules.dalila_activities import review
    return review.edit_row(store(), vocabulary(), row_id, expected_version, changes, actor)


def reject_row(row_id: int, expected_version: int, actor: Actor) -> ActivityRow:
    from modules.dalila_activities import review
    return review.reject_row(store(), row_id, expected_version, actor)


def confirm_zone(zone_code: int, expected_fingerprint: str, actor: Actor, *,
                 accept_incomplete: bool = False) -> Confirmation:
    from modules.dalila_activities import review
    return review.confirm_zone(store(), zone_directory(), vocabulary(), zone_code, expected_fingerprint, actor,
                               accept_incomplete=accept_incomplete)


def check_activity(zone_code: int, activity: str) -> ActivityAnswer:
    from modules.dalila_activities import checks
    return checks.check_activity(store(), vocabulary(), zone_code, activity)


def check_neighbours(zone_code: int, lot_id: int, activity: str) -> NeighbourAnswer:
    from modules.dalila_activities import checks
    return checks.check_neighbours(store(), vocabulary(), zone_directory(), neighbour_source(), zone_code,
                                   lot_id, activity)


def extract_zone(zone_code: int, *, documents_dir: Path | None = None,
                 document_id: int | None = None) -> ExtractionReport:
    from modules.dalila_activities import ingest
    return ingest.extract_zone(store(), zone_directory(), vocabulary(), ocr_engine(), get_settings(), zone_code,
                               documents_dir=documents_dir, document_id=document_id)


def load_vocabulary() -> Vocabulary:
    return vocabulary()


def health() -> ModuleHealth:
    try:
        vocabulary()
        ok = bool(store().ping())
        if not ok:
            return ModuleHealth(module="dalila_activities", status="down", db_schema=SCHEMA,
                                details={"error": "store_unreachable"})
        return ModuleHealth(module="dalila_activities", status="ok", db_schema=SCHEMA,
                            details={"store": get_settings().store})
    except Exception as e:  # error type only: messages can carry connection strings or document text
        return ModuleHealth(module="dalila_activities", status="down", db_schema=SCHEMA,
                            details={"error": type(e).__name__})
