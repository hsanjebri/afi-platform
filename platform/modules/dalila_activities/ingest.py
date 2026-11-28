"""Ingestion: from a zone's specification documents to stored pages and proposed rows.

Files are looked up by the final component of the stored name only, inside one documents folder, and the bytes read
are bounded by the read itself. Nothing read from a document is put in a log line, an error or a report.
"""
import hashlib
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import IO

from modules.dalila_activities import clauses
from modules.dalila_activities.contract import (
    DocumentNotFound, DocumentOutcome, DocumentOutcomeKind, ExtractionRefused, ExtractionReport, MediaType, OcrEngine,
    PageSource, ProposedRow, Vocabulary, ZoneDirectory, ZoneDocumentRef, ZoneNotFound,
)
from modules.dalila_activities.extract_pdf import PdfExtractFailed, extract_pdf
from modules.dalila_activities.settings import DalilaActivitiesSettings
from modules.dalila_activities.store import ActivityStore
from modules.dalila_activities.vocabulary import normalise

_PDF_MAGIC = b"%PDF-"
_JPEG_MAGIC = b"\xff\xd8\xff"
_KNOWN_EXTENSIONS = {".pdf": "pdf", ".jpg": "jpeg", ".jpeg": "jpeg"}

Opener = Callable[[Path, str], IO[bytes]]


def _open(path: Path, mode: str) -> IO[bytes]:
    return open(path, mode)


def read_bounded(path: Path, limit: int, *, opener: Opener = _open) -> bytes | None:
    """Open the file once and read at most `limit + 1` bytes; `None` when more than `limit` bytes came out."""
    with opener(path, "rb") as handle:
        body = handle.read(limit + 1)
    return None if len(body) > limit else body


def final_component(stored_name: str) -> str | None:
    """The one component of a stored name that is looked up, or `None` when the name is unsafe."""
    if not isinstance(stored_name, str) or "\\" in stored_name or "\x00" in stored_name or stored_name.startswith("/"):
        return None
    parts = stored_name.split("/")
    if ".." in parts or parts[-1] in ("", ".", ".."):
        return None
    return parts[-1]


def _ambiguous_names(directory: ZoneDirectory) -> set[str]:
    """Final components held by two or more document records, across every zone and type."""
    holders: dict[str, set[int]] = {}
    for ref in directory.all_documents():
        name = final_component(ref.file_name)
        if name is not None:
            holders.setdefault(name, set()).add(ref.id)
    return {name for name, ids in holders.items() if len(ids) > 1}


def _resolve(folder: Path, name: str) -> tuple[Path | None, DocumentOutcomeKind | None]:
    """The file to read, or the refusal: the resolved path must stay in the folder and be a regular file."""
    try:
        resolved = (folder / name).resolve()
        if not resolved.is_relative_to(folder):
            return None, "unsafe_file_name"
        if not resolved.exists():
            return None, "file_missing"
        if not resolved.is_file():
            return None, "unsafe_file_name"
    except (OSError, RuntimeError, ValueError):
        return None, "unsafe_file_name"
    return resolved, None


def _non_space(text: str) -> int:
    return sum(1 for ch in text if not ch.isspace())


def _clean(text: str) -> str:
    return text.replace("\x00", "")


def _selected(directory: ZoneDirectory, vocab: Vocabulary, zone_code: int, document_id: int | None) -> list[ZoneDocumentRef]:
    documents = directory.zone_documents(zone_code)
    if document_id is not None:
        chosen = [ref for ref in documents if ref.id == document_id]
        if not chosen:
            raise DocumentNotFound(str(document_id))
        return chosen
    types = {normalise(t).strip() for t in vocab.specification_doc_types}
    return [ref for ref in documents if normalise(ref.doc_type).strip() in types]


def _outcome(ref: ZoneDocumentRef, kind: DocumentOutcomeKind, **counts) -> DocumentOutcome:
    return DocumentOutcome(zone_document_id=ref.id, file_name=ref.file_name, outcome=kind, **counts)


def _known(store: ActivityStore, ref: ZoneDocumentRef, sha256: str, now: datetime) -> DocumentOutcome | None:
    """R8 and R12: bytes already stored make that version current again, with no new page or row."""
    stored = store.document_by_sha(ref.id, sha256)
    if stored is None:
        return None
    kind: DocumentOutcomeKind = "already_read" if stored.current else "restored"
    if not stored.current:
        store.make_current(stored.id, now)
    sources = [page.source for page in store.pages(stored.id)]
    return _outcome(ref, kind, pages=stored.page_count, ocr_pages=sources.count("ocr"),
                    unread_pages=sources.count("unread"))


def _read_pages(content: bytes, kind: str, ocr: OcrEngine, settings: DalilaActivitiesSettings
                ) -> list[tuple[int, PageSource, str]]:
    """Pages as (number, source, text). Raises `PdfExtractFailed` or `RuntimeError` (the OCR port failed)."""
    media: MediaType = "application/pdf" if kind == "pdf" else "image/jpeg"
    if kind == "pdf":
        texts: list[str] = list(extract_pdf(
            content, timeout_s=settings.extract_timeout_s, max_pages=settings.max_pdf_pages,
            max_text_chars=settings.max_text_chars, memory_mb=settings.pdf_memory_mb).pages)
    else:
        texts = [""]
    pages: list[tuple[int, PageSource, str]] = []
    for number, text in enumerate(texts, start=1):
        if _non_space(text) >= settings.min_page_chars:
            pages.append((number, "text_layer", _clean(text)))
            continue
        try:
            ocr_text = ocr.read_page(content, media, number)
        except Exception:  # noqa: BLE001 - the engine's message could carry document text
            raise RuntimeError("ocr_failed") from None
        if ocr_text is not None and ocr_text.strip():
            pages.append((number, "ocr", _clean(ocr_text)))
        else:
            pages.append((number, "unread", ""))
    return pages


def _ingest_one(store: ActivityStore, vocab: Vocabulary, ocr: OcrEngine, settings: DalilaActivitiesSettings,
                folder: Path, ambiguous: set[str], ref: ZoneDocumentRef) -> DocumentOutcome:
    name = final_component(ref.file_name)
    if name is None:
        return _outcome(ref, "unsafe_file_name")
    if name in ambiguous:
        return _outcome(ref, "ambiguous_file_name")
    path, refusal = _resolve(folder, name)
    if path is None:
        return _outcome(ref, refusal or "unsafe_file_name")
    kind = _KNOWN_EXTENSIONS.get(os.path.splitext(name)[1].lower())
    if kind is None:
        return _outcome(ref, "unsupported_format")
    limit = settings.max_pdf_bytes
    try:
        if path.stat().st_size > limit:  # early refusal only; the read below is the bound
            return _outcome(ref, "too_large")
        content = read_bounded(path, limit, opener=_open)
    except FileNotFoundError:
        return _outcome(ref, "file_missing")
    except OSError:
        return _outcome(ref, "extract_failed")
    if content is None:
        return _outcome(ref, "too_large")
    if not content.startswith(_PDF_MAGIC if kind == "pdf" else _JPEG_MAGIC):
        return _outcome(ref, "content_mismatch")

    sha256 = hashlib.sha256(content).hexdigest()
    now = datetime.now(UTC)
    known = _known(store, ref, sha256, now)
    if known is not None:
        return known

    try:
        pages = _read_pages(content, kind, ocr, settings)
    except PdfExtractFailed as failure:
        return _outcome(ref, failure.reason)  # type: ignore[arg-type]  # reasons are outcome kinds
    except RuntimeError:
        return _outcome(ref, "extract_failed")
    rows: list[ProposedRow] = []
    skipped: dict[str, int] = {}
    for number, source, text in pages:
        if source == "unread":
            continue
        proposal = clauses.propose(vocab, text, number)
        rows.extend(proposal.rows)
        for reason, count in proposal.skipped.items():
            skipped[reason] = skipped.get(reason, 0) + count
    try:
        store.save_extraction(ref.zone_code, ref.id, ref.file_name, sha256, pages, rows, now)
    except ValueError:  # another run stored the same bytes first: that version is now the one to make current
        raced = _known(store, ref, sha256, now)
        if raced is None:
            raise
        return raced
    sources = [source for _, source, _ in pages]
    return _outcome(ref, "read", pages=len(pages), ocr_pages=sources.count("ocr"),
                    unread_pages=sources.count("unread"), rows_proposed=len(rows), skipped_clauses=skipped)


def extract_zone(store: ActivityStore, directory: ZoneDirectory, vocab: Vocabulary, ocr: OcrEngine,
                 settings: DalilaActivitiesSettings, zone_code: int, *, documents_dir: Path | None = None,
                 document_id: int | None = None) -> ExtractionReport:
    """Read the zone's specification documents (or the one `document_id`); one document failing never stops the next."""
    if not directory.zone_exists(zone_code):
        raise ZoneNotFound(str(zone_code))
    configured = documents_dir if documents_dir is not None else settings.documents_path()
    if configured is None:
        raise ExtractionRefused("documents_dir_unset")
    if document_id is None and not vocab.specification_doc_types:
        raise ExtractionRefused("no_specification_types")
    selected = _selected(directory, vocab, zone_code, document_id)
    folder = Path(configured).resolve()
    ambiguous = _ambiguous_names(directory)
    outcomes = [_ingest_one(store, vocab, ocr, settings, folder, ambiguous, ref) for ref in selected]
    return ExtractionReport(zone_code=zone_code, documents=outcomes)
