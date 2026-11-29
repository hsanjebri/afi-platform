"""Internal notes and amendment links: the rules around the two append-only records.

Nothing here reads or writes the corpus index: notes never enter search, and a link only says which version
amends which, never what the text says. No model is involved.
"""
import hashlib
import threading
from datetime import date

from modules.proc_legal import notes, service
from modules.proc_legal.contract import (
    AMENDMENT_KINDS,
    AmendmentLink,
    AmendmentRefused,
    ArticleWithAmendments,
    InternalNote,
    NoteRefused,
)

_write_lock = threading.Lock()  # one writer at a time inside this process: the cycle check and the append go together


def hash_note_text(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()


def _today() -> date:
    return service._tunis_today(service._now())


# ---- notes --------------------------------------------------------------------------
def add_internal_note(note_id: str, title: str, recorded_by: str, text_ref: str | None = None) -> InternalNote:
    note = InternalNote(note_id=note_id, title=title, text_ref=text_ref, recorded_by=recorded_by)
    with _write_lock:
        if notes.store().latest_note(note_id) is not None:
            raise NoteRefused("note_exists")
        return notes.store().add_note(note)


def receive_internal_note(note_id: str, received_on: date, text_hash: str, recorded_by: str) -> InternalNote:
    with _write_lock:
        current = notes.store().latest_note(note_id)
        if current is None:
            raise NoteRefused("unknown_note")
        if not text_hash:
            raise NoteRefused("text_hash_required")
        if received_on > _today():
            raise NoteRefused("received_in_future")
        revision = InternalNote(note_id=note_id, title=current.title, text_ref=current.text_ref,
                                received_on=received_on, text_hash=text_hash, recorded_by=recorded_by)
        return notes.store().add_note(revision)


def get_internal_note(note_id: str) -> InternalNote | None:
    return notes.store().latest_note(note_id)


def list_internal_notes() -> list[InternalNote]:
    return notes.store().list_notes()


# ---- amendment links ----------------------------------------------------------------
def _reaches(links: list[AmendmentLink], start: str, goal: str) -> bool:
    edges: dict[str, set[str]] = {}
    for link in links:
        edges.setdefault(link.from_version, set()).add(link.to_version)
    seen, stack = set(), [start]
    while stack:
        node = stack.pop()
        if node == goal:
            return True
        if node in seen:
            continue
        seen.add(node)
        stack.extend(edges.get(node, ()))
    return False


def add_amendment_link(text_id: str, from_version: str, to_version: str, kind: str, recorded_by: str
                       ) -> AmendmentLink:
    if kind not in AMENDMENT_KINDS:
        raise AmendmentRefused("unknown_kind")
    state = service.store().state(text_id)
    if state is None:
        raise AmendmentRefused("unknown_text")
    if from_version not in state.versions or to_version not in state.versions:
        raise AmendmentRefused("unknown_version")
    if from_version == to_version:
        raise AmendmentRefused("same_version")
    link = AmendmentLink(text_id=text_id, from_version=from_version, to_version=to_version, kind=kind,
                         recorded_by=recorded_by)
    with _write_lock:
        existing = notes.store().amendments(text_id)
        if any((l.from_version, l.to_version) == (from_version, to_version) for l in existing):
            raise AmendmentRefused("duplicate_link")
        if _reaches(existing, to_version, from_version):
            raise AmendmentRefused("cycle")
        stored = notes.store().add_amendment(link)
    return stored.model_copy(update={"effective_on": state.versions[to_version].effective_date})


def list_amendments(text_id: str, at: date | None = None) -> list[AmendmentLink]:
    state = service.store().state(text_id)
    if state is None:
        return []
    out = []
    for link in notes.store().amendments(text_id):
        ver = state.versions.get(link.to_version)
        if ver is None:
            continue
        if at is not None and ver.effective_date > at:
            continue
        out.append(link.model_copy(update={"effective_on": ver.effective_date}))
    return out


def get_article_with_amendments(text_id: str, article: str, version: str | None = None, at: date | None = None
                                ) -> ArticleWithAmendments:
    found = service.get_article(text_id, article, version, at)
    day = at if at is not None else _today()
    return ArticleWithAmendments(article=found, amendments=list_amendments(text_id),
                                 in_force=list_amendments(text_id, day), at=day)
