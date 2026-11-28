"""proc_watch service: one run of the regulatory watch, its digest, the human decision, the health line.

The watch reads a listing and records what it finds as pending items. It never loads a text into the legal corpus,
never changes a rule and never decides: only the legal administrator accepts or rejects an item, and each decision
is audited. The digest copies the verbatim fields by code; an optional summary is model-written, checked against
the source and labelled generated and to be validated.

Rows rejected at parse time are counted in the run's `failures` by class name: a run that read something it could
not store is `partial`. Health treats `partial` as ok; only `failed` or a stale run degrades it.

Known limit: items first seen in a run killed by the worker's hard time limit stay in a `running` run and appear in
no digest (the digest follows the last finished run); health reports such a run as degraded.
"""
from __future__ import annotations

import logging
import threading
import time
import unicodedata
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from kernel.health import ModuleHealth
from modules.audit import contract as audit
from modules.proc_watch.contract import (
    SCHEMA,
    VALIDATOR_ROLES,
    Actor,
    Decision,
    DecisionConflict,
    DecisionNotAudited,
    DigestEntry,
    Fetcher,
    FetchFailed,
    ItemNotFound,
    ItemStatus,
    PageRejected,
    RunDeadline,
    RunDigest,
    RunReport,
    WatchItem,
    WatchListing,
)
from modules.proc_watch import summary
from modules.proc_watch.portal import parse_listing, plan_urls
from modules.proc_watch.settings import WatchSettings, get_watch_settings
from modules.proc_watch.store import WatchStore

log = logging.getLogger(__name__)

MAX_NOTE_LENGTH = 2000
_COMPARED_FIELDS = ("reference", "published_on_text", "title")

_memory = None
_memory_lock = threading.Lock()


def store() -> WatchStore:
    """The memory store (one shared instance) when WATCH_STORE=memory, else the SQL store."""
    global _memory
    if get_watch_settings().store == "memory":
        with _memory_lock:
            if _memory is None:
                from modules.proc_watch.adapters.memory import MemoryWatchStore
                _memory = MemoryWatchStore()
            return _memory
    from modules.proc_watch.adapters.sql import SqlWatchStore
    return SqlWatchStore()


def _use(given: WatchStore | None) -> WatchStore:
    return given if given is not None else store()


def _reset_memory_store() -> None:
    global _memory
    with _memory_lock:
        _memory = None


def _moment(now: datetime | None) -> datetime:
    return now if now is not None else datetime.now(UTC)


def _build_fetcher(settings: WatchSettings) -> Fetcher:
    from modules.proc_watch.fetch import PortalFetcher
    return PortalFetcher(settings)


# ---- one run -------------------------------------------------------------------------
def run_watch(*, fetcher: Fetcher | None = None, clock: Callable[[], float] = time.monotonic,
              now: datetime | None = None, store: WatchStore | None = None,
              summariser: summary.Summariser | None = None) -> RunReport:
    settings = get_watch_settings()
    started = _moment(now)
    if not settings.enabled or not settings.listing_url:
        return RunReport(run_id=None, status="disabled", started_at=started, finished_at=started)
    st = _use(store)
    with st.run_lock() as got:
        if not got:
            return RunReport(run_id=None, status="busy", started_at=started, finished_at=started)
        run_id = st.start_run(started)
        counts: Counter[str] = Counter()
        failures: Counter[str] = Counter()
        planned = plan_urls(settings)
        crashed = False
        created: list[WatchItem] = []
        deadline = clock() + settings.run_seconds
        try:
            if fetcher is None:
                fetcher = _build_fetcher(settings)
            _read_pages(st, fetcher, settings, planned, run_id, started, clock, deadline, counts, failures,
                        created)
        except Exception as exc:  # an unexpected error ends the run as failed, never leaves it running
            crashed = True
            failures[type(exc).__name__] += 1
        _summarise_new(st, created, summariser or summary.model_summary, settings, clock, deadline, counts,
                       _moment(now))
        if crashed:
            status = "failed"
        elif not failures:
            status = "ok"
        else:
            status = "partial" if counts["pages_read"] > 0 else "failed"
        report = RunReport(
            run_id=run_id, status=status, started_at=started, finished_at=_moment(now),
            pages_planned=len(planned), pages_read=counts["pages_read"], rows_seen=counts["rows_seen"],
            items_new=counts["items_new"], items_known=counts["items_known"],
            items_failed=counts["items_failed"], changes_noted=counts["changes_noted"],
            summaries_kept=counts["summaries_kept"], summaries_refused=counts["summaries_refused"],
            summaries_unavailable=counts["summaries_unavailable"],
            summaries_skipped=counts["summaries_skipped"], failures=dict(failures))
        st.finish_run(run_id, report)
    log.info("proc_watch run: run_id=%s status=%s pages=%s/%s rows=%s new=%s known=%s failed=%s changes=%s "
             "summaries=%s/%s/%s/%s failures=%s", run_id, status, report.pages_read, report.pages_planned,
             report.rows_seen, report.items_new, report.items_known, report.items_failed, report.changes_noted,
             report.summaries_kept, report.summaries_refused, report.summaries_unavailable,
             report.summaries_skipped, report.failures)
    return report


def _read_pages(st: WatchStore, fetcher: Fetcher, settings: WatchSettings, planned: list[str], run_id: int,
                at: datetime, clock: Callable[[], float], deadline: float, counts: Counter,
                failures: Counter, created: list[WatchItem]) -> None:
    for url in planned:
        if clock() >= deadline:
            failures[RunDeadline.__name__] += 1
            return
        try:
            body = fetcher.get(url)
            page = parse_listing(body, url, settings.allowed_host)
        except (FetchFailed, PageRejected) as exc:
            failures[type(exc).__name__] += 1
            continue
        counts["pages_read"] += 1
        counts["rows_seen"] += page.rows_seen
        for name, number in page.rejected.items():
            failures[name] += number
        for entry in page.entries:
            _store_entry(st, entry, run_id, at, counts, failures, created)
        if page.rows_seen == 0:
            return  # only a page with no recognised row ends the listing early


def _store_entry(st: WatchStore, entry, run_id: int, at: datetime, counts: Counter, failures: Counter,
                 created: list[WatchItem]) -> None:
    try:
        item, was_new = st.insert_item(entry, run_id, at)
        counts["items_new" if was_new else "items_known"] += 1
    except Exception as exc:
        counts["items_failed"] += 1
        failures[type(exc).__name__] += 1
        return
    if was_new:
        created.append(item)
        return
    try:
        for field in _COMPARED_FIELDS:
            value = getattr(entry, field)
            if value != st.latest_value(item.id, field):
                st.note_change(item.id, field, value, run_id, at)
                counts["changes_noted"] += 1
    except Exception as exc:
        counts["items_failed"] += 1
        failures[type(exc).__name__] += 1


def _summarise_new(st: WatchStore, created: list[WatchItem], summariser: summary.Summariser,
                   settings: WatchSettings, clock: Callable[[], float], deadline: float, counts: Counter,
                   at: datetime) -> None:
    """Summaries for the items created in this run; they never change the status and never raise."""
    counted = 0

    def count(name: str) -> None:
        nonlocal counted
        counts[name] += 1
        counted += 1

    try:
        stopped = False
        attempts = 0
        with summary.SummaryPhase() as phase:
            for item in created:
                try:
                    remaining = deadline - clock()  # read once: the same value checks and bounds the wait
                    if stopped or attempts >= settings.max_summaries or remaining <= 0:
                        count("summaries_skipped")
                        continue
                    attempts += 1
                    fields = summary.source_fields(item)
                    raw, outcome = phase.ask("\n".join(fields), summariser,
                                             min(settings.summary_seconds, remaining))
                    if outcome == "timeout":
                        stopped = True
                        count("summaries_unavailable")
                    elif outcome == "unavailable" or raw is None:
                        count("summaries_unavailable")
                    else:
                        text, verdict = summary.check_reply(raw, fields)
                        if verdict == "refused" or text is None:
                            count("summaries_refused")
                        elif st.insert_summary(item.id, text, at):
                            count("summaries_kept")
                        else:
                            count("summaries_unavailable")
                except Exception as exc:
                    log.info("proc_watch summary failed: %s", type(exc).__name__)
                    count("summaries_unavailable")
    except Exception as exc:
        log.info("proc_watch summary phase failed: %s", type(exc).__name__)
    for _ in range(len(created) - counted):
        counts["summaries_unavailable"] += 1


# ---- reading -------------------------------------------------------------------------
def latest_digest(*, store: WatchStore | None = None) -> RunDigest | None:
    st = _use(store)
    last = st.last_finished_run()
    if last is None or last.run_id is None:
        return None
    entries = [DigestEntry(item_id=i.id, title=i.title, reference=i.reference,
                           published_on_text=i.published_on_text, link=i.link, summary=i.summary)
               for i in st.items_first_seen_in(last.run_id)]
    return RunDigest(run_id=last.run_id, finished_at=last.finished_at or last.started_at,
                     new_count=len(entries), entries=entries)


def list_items(*, status: ItemStatus | None = None, limit: int = 50,
               store: WatchStore | None = None) -> WatchListing:
    st = _use(store)
    return WatchListing(digest=latest_digest(store=st), items=st.list_items(status, limit))


def get_item(item_id: int, *, store: WatchStore | None = None) -> WatchItem:
    item = _use(store).get_item(item_id)
    if item is None:
        raise ItemNotFound()
    return item


# ---- the decision --------------------------------------------------------------------
def _build_audit_event(item: WatchItem, decision: Decision, actor_id: str, at: datetime) -> audit.AuditEvent:
    return audit.AuditEvent(
        dedupe_key=f"proc_watch:item:{item.id}:{decision}", at=at, actor=actor_id, actor_kind="user",
        module="proc_watch", action=f"proc_watch.item_{decision}", target=f"watch_item:{item.id}",
        sources=[audit.SourceRef(kind="web", ref=item.link)],
        validation=audit.Validation(by=actor_id, at=at,
                                    decision="confirmed" if decision == "accepted" else "rejected"),
        details={"status": decision})


def _record(event: audit.AuditEvent) -> None:
    """Write the audit entry; a failure after the commit leaves the item decided and asks for the same decision."""
    try:
        audit.record(event)
    except audit.AuditWriteFailed:
        raise DecisionNotAudited() from None


def _refused_character(char: str) -> bool:
    """A control character other than tab and newline, or a lone surrogate (NUL is a control character)."""
    return char not in "\t\n" and unicodedata.category(char) in ("Cc", "Cs")


def decide_item(item_id: int, decision: Decision, actor: Actor, *, note: str | None = None,
                now: datetime | None = None, store: WatchStore | None = None) -> WatchItem:
    """Accept or reject a pending item. Only an actor holding the legal administrator role decides."""
    if not VALIDATOR_ROLES & actor.roles:
        raise PermissionError("Seul l'administrateur juridique peut valider un avis.")
    if note is not None:
        note = note.replace("\r\n", "\n").replace("\r", "\n")  # a line break is text: stored as a newline only
    if note is not None and len(note) > MAX_NOTE_LENGTH:
        raise ValueError(f"La note ne peut pas dépasser {MAX_NOTE_LENGTH} caractères.")
    if note is not None and any(_refused_character(c) for c in note):
        raise ValueError("La note contient un caractère non autorisé.")
    st = _use(store)
    item = st.get_item(item_id)
    if item is None:
        raise ItemNotFound()
    at = _moment(now)
    event = _build_audit_event(item, decision, actor.id, at)
    audit.check_event(event)  # before any write: an event that cannot be built leaves the item pending
    decided = st.decide(item_id, decision, actor, note, at)
    if decided is None:
        current = st.get_item(item_id)
        if current is None:
            raise ItemNotFound()
        if current.status != decision or current.decided_by_id is None or current.decided_at is None:
            raise DecisionConflict()
        # the same decision again: repair an audit entry that failed after the commit (same dedupe key)
        _record(_build_audit_event(current, decision, current.decided_by_id, current.decided_at))
        return current
    _record(event)
    return decided


# ---- health --------------------------------------------------------------------------
def health(*, now: datetime | None = None, store: WatchStore | None = None) -> ModuleHealth:
    """Never raises."""
    try:
        settings = get_watch_settings()
        if not settings.enabled:
            return ModuleHealth(module="proc_watch", db_schema=SCHEMA, status="ok", details={"enabled": False})
        st = _use(store)
        last = st.last_run()
        details = {"enabled": True, "last_run_at": None, "last_status": None, "pages_read": None,
                   "items_new": None, "items_failed": None, "failures": {}, "pending_items": st.count_pending()}
        if last is None:
            return ModuleHealth(module="proc_watch", db_schema=SCHEMA, status="degraded", details=details)
        reference = last.finished_at or last.started_at
        details.update(last_run_at=reference.isoformat(), last_status=last.status, pages_read=last.pages_read,
                       items_new=last.items_new, items_failed=last.items_failed, failures=dict(last.failures))
        moment = _moment(now)
        limit = timedelta(seconds=2 * (settings.run_seconds + settings.fetch_seconds))
        interrupted = last.status == "running" and moment - last.started_at > limit
        stale = moment - reference > timedelta(hours=settings.stale_hours)
        degraded = interrupted or stale or last.status == "failed"
        return ModuleHealth(module="proc_watch", db_schema=SCHEMA, status="degraded" if degraded else "ok",
                            details=details)
    except Exception as exc:
        return ModuleHealth(module="proc_watch", db_schema=SCHEMA, status="down",
                            details={"error": type(exc).__name__})
