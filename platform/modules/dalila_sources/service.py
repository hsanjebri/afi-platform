"""dalila_sources implementation: the reader (one run under the run lock, phase A per configured source, phase B
reconcile for every source the store knows), the store choice, the read functions and health.

Nothing fetched is logged or put in an exception message here: the log lines carry the source id, outcome, reason
class, retrieval action, HTTP status, byte count and duration only. This module makes no model call.
"""
import hashlib
import logging
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from types import SimpleNamespace

from kernel.health import ModuleHealth
from modules.dalila_sources import gate
from modules.dalila_sources.adapters.fetch import Fetcher, FetchFailed, Limits
from modules.dalila_sources.config import load_sources
from modules.dalila_sources.contract import (
    SCHEMA,
    DocumentDetail,
    DocumentSummary,
    GateFinding,
    Outcome,
    ReasonClass,
    RetrievalAction,
    RunError,
    RunItem,
    RunReport,
    RunStatus,
    SourceConfigInvalid,
    SourceSpec,
    SourceStatus,
    Trigger,
)
from modules.dalila_sources.extract_html import HtmlExtractFailed, extract_html
from modules.dalila_sources.extract_pdf import MIN_TEXT_CHARS, PdfExtractFailed, extract_pdf
from modules.dalila_sources.indexing import GuardsRedactor, RetrievalIndexer, default_store, reconcile_source
from modules.dalila_sources.settings import DalilaSourcesSettings, get_dalila_sources_settings
from modules.dalila_sources.store import SourcesStore, finding_codes

log = logging.getLogger("modules.dalila_sources")


def utcnow() -> datetime:
    return datetime.now(UTC)


# ---- helpers ---------------------------------------------------------------------------------------------------

def normalise_text(visible: str) -> str:
    """NFC, whitespace runs collapsed within lines, lines stripped, paragraph breaks kept (one blank line)."""
    lines = [" ".join(line.split()) for line in unicodedata.normalize("NFC", visible).split("\n")]
    out: list[str] = []
    for line in lines:
        if line == "" and (not out or out[-1] == ""):
            continue
        out.append(line)
    return "\n".join(out).strip()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class _Result:
    """What phase A learned about one source (no content)."""

    source_id: str
    outcome: Outcome | None = None
    reason: ReasonClass | None = None
    http_status: int | None = None
    bytes_read: int = 0
    document_id: str | None = None
    duration_ms: int = 0
    error_type: str | None = None
    retrieval: RetrievalAction = "none"


def build_components(settings: DalilaSourcesSettings, store=None, fetcher=None, indexer=None, redactor=None):
    """The collaborators of a run: injected ones when given, else the production pieces. The production fetcher is
    built from the settings and never gets a resolver or an address check."""
    if fetcher is None:
        fetcher = Fetcher(
            Limits(connect_timeout_s=settings.connect_timeout_s, read_timeout_s=settings.read_timeout_s,
                   deadline_s=settings.deadline_s, max_redirects=settings.max_redirects,
                   max_head_bytes=settings.max_head_bytes, max_body_bytes=settings.max_html_bytes),
            user_agent=settings.user_agent)
    return SimpleNamespace(
        store=store if store is not None else default_store(),
        fetcher=fetcher,
        indexer=indexer if indexer is not None else RetrievalIndexer(),
        redactor=redactor if redactor is not None else GuardsRedactor(),
    )


# ---- phase A ---------------------------------------------------------------------------------------------------

def _decide_state(doc: DocumentDetail | None, flagged: bool, codes: list[str]) -> str:
    """The state of a version for this fetch (G10)."""
    latest = None if doc is None else doc.last_decision
    if latest is not None and latest.decision == "rejected":
        return "rejected"
    if not flagged:
        return "ready"
    if latest is not None and latest.decision == "confirmed" and set(codes) <= set(latest.findings):
        return "ready"
    return "flagged"


def _read_source(store: SourcesStore, fetcher, inspect: Callable, settings: DalilaSourcesSettings,
                 spec: SourceSpec, at: datetime) -> _Result:
    result = _Result(spec.id)
    try:
        cap = settings.max_pdf_bytes if spec.kind == "pdf" else settings.max_html_bytes
        try:
            fetched = fetcher.fetch(spec.url, kind=spec.kind, max_body_bytes=cap)
        except FetchFailed as exc:
            result.outcome, result.reason, result.http_status = "failed", exc.reason, exc.http_status
            return result
        result.http_status = fetched.status
        result.bytes_read = fetched.bytes_read
        result.duration_ms = fetched.duration_ms

        no_text = False
        try:
            if spec.kind == "pdf":
                pdf = extract_pdf(fetched.body, timeout_s=settings.extract_timeout_s,
                                  max_pages=settings.max_pdf_pages, max_text_chars=settings.max_text_chars,
                                  memory_mb=settings.pdf_memory_mb)
                visible, source_text = pdf.visible, pdf.source
            else:
                html_text = extract_html(fetched.body, fetched.content_type, settings.max_text_chars)
                visible, source_text = html_text.visible, html_text.source
        except (HtmlExtractFailed, PdfExtractFailed) as exc:
            if exc.reason == "no_text":
                no_text = True
            else:
                result.outcome, result.reason = "failed", exc.reason
                return result

        if no_text:
            store.set_current(spec.id, None)
            result.outcome = "no_text"
            return result

        verdict = inspect(visible, source_text)  # always, on every successful extraction, whatever the hash
        findings = [GateFinding(code=f.code, part=f.part, count=f.count) for f in verdict.findings]
        codes = finding_codes(findings)

        if len("".join(visible.split())) < MIN_TEXT_CHARS:
            store.set_current(spec.id, None)
            result.outcome = "no_text"
            return result

        body_sha = _sha256(fetched.body)
        content_sha = _sha256(normalise_text(visible).encode("utf-8"))
        previous_current = (store.get_source(spec.id) or SimpleNamespace(current_document_id=None)).current_document_id
        existing = store.find_document(spec.id, spec.url, body_sha)
        state = _decide_state(existing, verdict.flagged, codes)
        keep_source = source_text if state == "flagged" else None

        if existing is None:
            document_id = store.insert_document(
                source_id=spec.id, fetched_url=spec.url, body_sha256=body_sha, content_sha256=content_sha,
                text=visible, source_text=keep_source, fetched_at=at, final_url=fetched.final_url,
                gate_version=gate.GATE_VERSION, findings=findings, state=state,
                open_findings=codes if state == "flagged" else [])
            previous_state = None
        else:
            # A decision may have been committed since the find: read the version again right before the write so a
            # confirmation or a rejection is never overwritten by the state computed from the older read.
            existing = store.get_document(existing.id)
            state = _decide_state(existing, verdict.flagged, codes)
            keep_source = source_text if state == "flagged" else None
            document_id, previous_state = existing.id, existing.state
            latest = existing.last_decision
            if (state == "flagged" and previous_state != "flagged" and latest is not None
                    and latest.decision == "confirmed"):
                store.reflag(document_id, codes)  # a confirmed version gains uncovered codes: a new review item
            store.set_version_state(document_id, state, findings, gate.GATE_VERSION, keep_source)
        store.set_current(spec.id, document_id)

        result.document_id = document_id
        if state in ("flagged", "rejected"):
            result.outcome = "flagged"
        elif existing is not None and previous_current == document_id and previous_state == "ready":
            result.outcome = "unchanged"
        else:
            result.outcome = "fetched"
        return result
    except Exception as exc:  # noqa: BLE001 - an unexpected error fails this source only; the class name is all we keep
        result.outcome, result.reason, result.error_type = "failed", "internal", type(exc).__name__
        return result


# ---- the run ---------------------------------------------------------------------------------------------------

def _phase_b(store: SourcesStore, indexer, redactor, sources: list[SourceStatus], results: dict[str, _Result],
             at: datetime) -> None:
    for status in sources:
        item = results.setdefault(status.id, _Result(status.id))
        try:
            item.retrieval = reconcile_source(store, indexer, redactor, status.id, at)
        except Exception as exc:  # noqa: BLE001
            item.retrieval, item.error_type = "index_failed", type(exc).__name__


def _counts(items: list[RunItem]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        keys = [f"outcome_{item.outcome}" if item.outcome is not None else "no_outcome", f"retrieval_{item.retrieval}"]
        for key in keys:
            counts[key] = counts.get(key, 0) + 1
    return counts


def _log_item(item: RunItem) -> None:
    log.info("source=%s outcome=%s reason=%s retrieval=%s http_status=%s bytes=%d duration_ms=%d",
             item.source_id, item.outcome, item.reason, item.retrieval, item.http_status, item.bytes_read,
             item.duration_ms)


def run_sources(trigger: Trigger = "manual", *, store=None, fetcher=None, indexer=None, redactor=None,
                inspect: Callable | None = None, settings: DalilaSourcesSettings | None = None,
                now: Callable[[], datetime] = utcnow) -> RunReport:
    settings = settings or get_dalila_sources_settings()
    parts = build_components(settings, store, fetcher, indexer, redactor)
    store = parts.store
    started = now()
    items: list[RunItem] = []
    with store.run_lock() as held:
        if not held:
            run_id = store.start_run(trigger, started, status="skipped", error="run_in_progress")
            finished = now()
            store.finish_run(run_id, "skipped", "run_in_progress", finished, {})
            log.info("run=%s status=skipped error=run_in_progress", run_id)
            return RunReport(id=run_id, trigger=trigger, status="skipped", error="run_in_progress",
                             started_at=started, finished_at=finished, counts={}, items=[])
        run_id = store.start_run(trigger, started)
        status: RunStatus = "failed"
        error: RunError | None = None
        try:
            status, error, items = _run_locked(store, parts, inspect, settings, run_id, now)
        except Exception as exc:  # noqa: BLE001 - the run is finished below whatever happened
            status, error = "failed", "store_failed"
            log.error("run=%s error=store_failed error_type=%s", run_id, type(exc).__name__)
        finally:
            finished = now()
            counts = _counts(items)
            store.finish_run(run_id, status, error, finished, counts)
        log.info("run=%s status=%s error=%s counts=%s", run_id, status, error, counts)
        return RunReport(id=run_id, trigger=trigger, status=status, error=error, started_at=started,
                         finished_at=finished, counts=counts, items=items)


def _run_locked(store: SourcesStore, parts, inspect: Callable | None, settings: DalilaSourcesSettings,
                run_id: str, now: Callable[[], datetime]) -> tuple[RunStatus, RunError | None, list[RunItem]]:
    at = now()
    inspect_fn = inspect if inspect is not None else gate.inspect
    results: dict[str, _Result] = {}
    retired: list[str] = []
    configured: list[str] = []
    status: RunStatus = "completed"
    error: RunError | None = None

    try:
        specs = load_sources(settings.file_path)
    except SourceConfigInvalid:
        # Nothing is fetched, upserted or retired; pending withdrawals are still retried.
        _phase_b(store, parts.indexer, parts.redactor, store.pending_withdrawals(), results, at)
        status, error = "failed", "config_invalid"
        specs = None

    if specs is not None:
        store.upsert_sources(specs, at)
        retired = store.deactivate_missing([s.id for s in specs], at)
        for spec in specs:
            configured.append(spec.id)
            results[spec.id] = _read_source(store, parts.fetcher, inspect_fn, settings, spec, at)
        for sid in retired:
            results[sid] = _Result(sid, outcome="retired")
        _phase_b(store, parts.indexer, parts.redactor, store.sources_needing_reconcile(), results, at)

    ordered = retired + configured + [sid for sid in results if sid not in retired and sid not in configured]
    items: list[RunItem] = []
    for sid in ordered:
        r = results[sid]
        item = RunItem(source_id=sid, outcome=r.outcome, reason=r.reason, retrieval=r.retrieval,
                       http_status=r.http_status, bytes_read=r.bytes_read, document_id=r.document_id,
                       duration_ms=r.duration_ms, error_type=r.error_type)
        store.add_item(run_id, item)
        if r.outcome is not None:  # a source not fetched in this run keeps its last outcome and failure count
            store.record_outcome(sid, r.outcome, r.reason, r.retrieval, r.http_status, at)
        _log_item(item)
        items.append(item)
    return status, error, items


# ---- reads and health ------------------------------------------------------------------------------------------

def list_sources() -> list[SourceStatus]:
    return default_store().list_sources()


def list_runs(limit: int) -> list[RunReport]:
    return default_store().list_runs(limit)


def list_documents(state, limit: int) -> list[DocumentSummary]:
    return default_store().list_documents(state, limit)


def get_document(document_id: str) -> DocumentDetail:
    return default_store().get_document(document_id)


def health() -> ModuleHealth:
    try:
        store = default_store()
        counts = store.counts()
        runs = store.list_runs(1)
        details = {"sources": counts["sources"], "flagged": counts["flagged_documents"],
                   "withdrawal_pending": counts["withdrawal_pending"],
                   "last_run": runs[0].status if runs else None}
        return ModuleHealth(module="dalila_sources", status="ok", db_schema=SCHEMA, details=details)
    except Exception as exc:  # noqa: BLE001 - the class name only
        return ModuleHealth(module="dalila_sources", status="down", db_schema=SCHEMA,
                            details={"error": type(exc).__name__})
