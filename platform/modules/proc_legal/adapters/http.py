"""proc_legal HTTP adapter: read-only routes over the legal corpus. Legal text is returned verbatim and cited; an
error body never carries article text or the query. A store failure answers 503 with a fixed body, no detail."""
from datetime import date

from fastapi import APIRouter, HTTPException, Query

from modules.proc_legal import contract
from modules.proc_legal.contract import ArticleLookup, CorpusUnavailable, Language, LegalHit, LegalText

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
