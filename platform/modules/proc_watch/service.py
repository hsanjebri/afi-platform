"""proc_watch service: skeleton, filled by the service unit."""
from datetime import datetime

from kernel.health import ModuleHealth
from modules.proc_watch.contract import (
    Actor,
    Decision,
    Fetcher,
    ItemStatus,
    RunDigest,
    RunReport,
    WatchItem,
    WatchListing,
)

_memory = None


def _reset_memory_store() -> None:
    raise NotImplementedError("filled by the service unit")


def run_watch(*, fetcher: Fetcher | None = None) -> RunReport:
    raise NotImplementedError("filled by the service unit")


def list_items(*, status: ItemStatus | None = None, limit: int = 50) -> WatchListing:
    raise NotImplementedError("filled by the service unit")


def latest_digest() -> RunDigest | None:
    raise NotImplementedError("filled by the service unit")


def get_item(item_id: int) -> WatchItem:
    raise NotImplementedError("filled by the service unit")


def decide_item(item_id: int, decision: Decision, actor: Actor, *, note: str | None = None,
                now: datetime | None = None) -> WatchItem:
    raise NotImplementedError("filled by the service unit")


def health() -> ModuleHealth:
    raise NotImplementedError("filled by the service unit")
