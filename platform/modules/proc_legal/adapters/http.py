"""proc_legal HTTP adapter: read-only routes over the legal corpus. Legal text is returned verbatim and cited; an
error body never carries article text or the query. A store failure answers 503 with a fixed body, no detail."""
from datetime import date
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, StringConstraints

from modules.proc_legal import contract
from modules.proc_legal.contract import (
    AMENDMENT_KINDS, HASH_PATTERN, NOTE_ID_PATTERN, TEXT_REF_PATTERN, AmendmentLink, AmendmentRefused, ArticleLookup,
    CorpusUnavailable, InternalNote, Language, LegalHit, LegalText, NoteRefused,
)

router = APIRouter(prefix="/legal", tags=["legal"])


@router.get("/texts", response_model=list[LegalText])
def get_texts() -> list[LegalText]:
    """Every stored text with its versions."""
    try:
        return contract.list_texts()
    except CorpusUnavailable:
        raise HTTPException(503, "Corpus juridique indisponible.") from None


@router.get("/texts/{text_id}/articles/{article}", response_model=ArticleLookup)
def get_article(text_id: str, article: str, version: str | None = None, at: date | None = None) -> ArticleLookup:
    """One article, exact, in both languages. `version` or `at` (not both); without either, the latest version."""
    key = contract.normalize_article_key(article)
    if key is None:
        raise HTTPException(422, "Numéro d'article invalide.")
    try:
        found = contract.get_article(text_id, key, version, at)
    except ValueError:
        raise HTTPException(422, "Indiquer soit la version, soit la date.") from None
    except CorpusUnavailable:
        raise HTTPException(503, "Corpus juridique indisponible.") from None
    if found is None:
        raise HTTPException(404, "Article introuvable.")
    return found


@router.get("/search", response_model=list[LegalHit])
def get_search(q: str = Query(min_length=1, max_length=2000), k: int = Query(5, ge=1, le=20),
               language: Language | None = None, text_id: str | None = None,
               all_versions: bool = False) -> list[LegalHit]:
    """Verbatim, cited hits. 503 rather than an incomplete answer."""
    try:
        return contract.search(q, k, language, text_id, all_versions)
    except CorpusUnavailable:
        raise HTTPException(503, "Recherche juridique indisponible.") from None


# ---- internal notes and amendment links: written by the legal administrator only (the permission table) ----
class NoteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note_id: Annotated[str, StringConstraints(pattern=NOTE_ID_PATTERN)]
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    text_ref: Annotated[str, StringConstraints(pattern=TEXT_REF_PATTERN)] | None = None


class ReceiptIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    received_on: date
    text_hash: Annotated[str, StringConstraints(pattern=HASH_PATTERN)]


class AmendmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    from_version: str
    to_version: str
    kind: str


def _recorder(request: Request) -> str:
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(401, "Session requise.")
    return user.display_name


@router.get("/notes", response_model=list[InternalNote])
def get_notes() -> list[InternalNote]:
    """AFI's internal notes: reference and hash only, never the text. Not part of the search index."""
    return contract.list_internal_notes()


@router.post("/notes", response_model=InternalNote, status_code=201)
def post_note(body: NoteIn, request: Request) -> InternalNote:
    try:
        return contract.add_internal_note(body.note_id, body.title, _recorder(request), body.text_ref)
    except NoteRefused as e:
        raise HTTPException(409, f"Note refusée : {e.reason}.") from None


@router.post("/notes/{note_id}/receive", response_model=InternalNote)
def post_note_receipt(note_id: str, body: ReceiptIn, request: Request) -> InternalNote:
    """A person records that the note was received, with the hash of its text."""
    try:
        return contract.receive_internal_note(note_id, body.received_on, body.text_hash, _recorder(request))
    except NoteRefused as e:
        raise HTTPException(404 if e.reason == "unknown_note" else 422, f"Note refusée : {e.reason}.") from None


@router.get("/amendments/{text_id}", response_model=list[AmendmentLink])
def get_amendments(text_id: str, at: date | None = None) -> list[AmendmentLink]:
    try:
        return contract.list_amendments(text_id, at)
    except CorpusUnavailable:
        raise HTTPException(503, "Corpus juridique indisponible.") from None


@router.post("/amendments/{text_id}", response_model=AmendmentLink, status_code=201)
def post_amendment(text_id: str, body: AmendmentIn, request: Request) -> AmendmentLink:
    if body.kind not in AMENDMENT_KINDS:
        raise HTTPException(422, "Type d'amendement invalide.")
    try:
        return contract.add_amendment_link(text_id, body.from_version, body.to_version, body.kind, _recorder(request))
    except AmendmentRefused as e:
        raise HTTPException(404 if e.reason.startswith("unknown_") else 409, f"Amendement refusé : {e.reason}.") from None
    except CorpusUnavailable:
        raise HTTPException(503, "Corpus juridique indisponible.") from None
