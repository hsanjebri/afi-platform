"""proc_legal implementation: versioned corpus import, exact lookup, cited search over a derived index.

Facts come from the store, never from a model: no generation call, article text is returned verbatim.
"""
import threading
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from kernel.config import get_settings
from kernel.data_levels import DataLevel
from kernel.health import ModuleHealth
from modules.audit import contract as audit
from modules.proc_legal import sources
from modules.proc_legal.articles import normalize_article_key
from modules.proc_legal.contract import (
    LANGUAGES,
    SCHEMA,
    ArticleLookup,
    ArticleText,
    CorpusUnavailable,
    ImportReport,
    LegalHit,
    LegalSource,
    LegalText,
    LegalVersion,
    SearchUnavailable,
    SourceRefused,
    VersionConflict,
    VersionLanguage,
)
from modules.proc_legal.search_index import Entry, MemoryIndex, RetrievalIndex, SearchIndex
from modules.proc_legal.store import CorpusStore
from modules.proc_legal.types import DocMeta, NewRows, StoredArticle, TextState, VersionState

TIMEZONE = "Africa/Tunis"
AUDIT_KEY = "proc_legal.import:{text_id}:{version}:{language}"
MAX_ACTOR = 200
MAX_K = 50  # retrieval has no paging: the ceiling of one request

_memory_store = None
_memory_index = None
_memory_lock = threading.Lock()


# ---- store and index selection ------------------------------------------------------
def store() -> CorpusStore:
    global _memory_store
    if get_settings().legal_store == "memory":
        with _memory_lock:
            if _memory_store is None:
                from modules.proc_legal.adapters.memory import MemoryCorpusStore
                _memory_store = MemoryCorpusStore()
            return _memory_store
    from modules.proc_legal.adapters.sql import SqlCorpusStore
    return SqlCorpusStore()


def index() -> SearchIndex:
    global _memory_index
    if get_settings().legal_store == "memory":
        with _memory_lock:
            if _memory_index is None:
                _memory_index = MemoryIndex()
            return _memory_index
    return RetrievalIndex()


def _use_store(given: CorpusStore | None) -> CorpusStore:
    return given if given is not None else store()


def _use_index(given: SearchIndex | None) -> SearchIndex:
    return given if given is not None else index()


def _reset_memory() -> None:
    """Tests only: forget the memory store and the memory index."""
    global _memory_store, _memory_index
    with _memory_lock:
        _memory_store = None
        _memory_index = None


# ---- helpers ------------------------------------------------------------------------
def _current_version(state: TextState, language: str) -> str | None:
    """The version with the greatest effective date that exists in `language`."""
    candidates = [v for v in state.versions.values() if language in v.languages]
    return max(candidates, key=lambda v: v.effective_date).version if candidates else None


def _unindexed(state: TextState, language: str) -> bool:
    return any(v.languages[language].indexed_at is None for v in state.versions.values() if language in v.languages)


# ---- import -------------------------------------------------------------------------
def _now() -> datetime:
    return datetime.now(UTC)


def _tunis_today(now: datetime) -> date:
    return now.astimezone(ZoneInfo(TIMEZONE)).date()


def _check_actor(actor: str | None) -> None:
    if actor is None:
        return
    bad = not actor.strip() or len(actor) > MAX_ACTOR or "\x00" in actor
    if not bad:
        try:
            actor.encode("utf-8")
        except UnicodeEncodeError:
            bad = True
    if bad:
        raise ValueError("invalid_actor")


def _import_event(source: LegalSource, preamble_chars: int, actor: str | None, now: datetime) -> audit.AuditEvent:
    return audit.AuditEvent(
        dedupe_key=AUDIT_KEY.format(text_id=source.text_id, version=source.version, language=source.language),
        at=now, actor=actor if actor is not None else "system",
        actor_kind="user" if actor is not None else "system",
        module="proc_legal", action="proc_legal.version_imported",
        target=f"legal:{source.text_id}:{source.version}:{source.language}",
        sources=[audit.SourceRef(kind="document", ref=source.text_id, version=source.version)],
        details={"articles": len(source.articles), "preamble_chars": preamble_chars})


def _resolver(source: LegalSource, digest: str):
    def resolve(state: TextState | None) -> NewRows | None:
        if state is None:
            return NewRows(text_is_new=True, version_is_new=True, source=source, content_hash=digest)
        existing = state.versions.get(source.version)
        if existing is not None and source.language in existing.languages:
            if existing.languages[source.language].content_hash == digest:
                return None
            raise VersionConflict("content_differs")
        if state.rank != source.rank:
            raise VersionConflict("rank_differs")
        if existing is not None:
            if (existing.effective_date, existing.label, existing.fictitious, existing.published) != (
                    source.effective_date, source.label, source.fictitious, source.published):
                raise VersionConflict("version_fields_differ")
            return NewRows(text_is_new=False, version_is_new=False, source=source, content_hash=digest)
        if any(v.effective_date == source.effective_date for v in state.versions.values()):
            raise VersionConflict("effective_date_taken")
        return NewRows(text_is_new=False, version_is_new=True, source=source, content_hash=digest)
    return resolve


def import_source(source: LegalSource, preamble_chars: int = 0, *, actor: str | None = None,
                  store: CorpusStore | None = None, index: SearchIndex | None = None) -> ImportReport:
    """The only write path. Raises VersionConflict; an indexing failure never fails the import.

    The corpus commits first, the audit entry follows; AuditWriteFailed leaves the version stored and a re-run of
    the same import writes the missing entry.
    """
    _check_actor(actor)
    now = _now()
    if source.effective_date > _tunis_today(now):
        raise SourceRefused("effective_date_in_future")
    st = _use_store(store)
    ix = _use_index(index)
    digest = sources.content_hash(source)
    status = st.write(source.text_id, _resolver(source, digest))
    state = st.state(source.text_id)
    needs_sync = status == "imported" or (state is not None and _unindexed(state, source.language))
    indexed, error = True, None
    if needs_sync:
        try:
            sync_index(source.text_id, source.language, store=st, index=ix)
        except Exception as e:  # class name only: messages could carry text
            indexed, error = False, type(e).__name__
    audit.record(_import_event(source, preamble_chars, actor, now))
    return ImportReport(text_id=source.text_id, version=source.version, language=source.language, status=status,
                        articles=len(source.articles), preamble_chars=preamble_chars, indexed=indexed,
                        index_error=error)


def sync_index(text_id: str, language: str, *, store: CorpusStore | None = None,
               index: SearchIndex | None = None) -> None:
    """Rebuild the index of one (text, language) from storage, under the per-text index lock.

    Raises whatever the index raises (SearchUnavailable); the versions then stay stored and unindexed.
    """
    st = _use_store(store)
    ix = _use_index(index)
    with st.index_lock(text_id):
        state = st.state(text_id)
        if state is None:
            return
        current = _current_version(state, language)
        if current is None:
            return
        entries: list[Entry] = []
        names: list[str] = []
        for ver in state.versions.values():
            lang_state = ver.languages.get(language)
            if lang_state is None:
                continue
            names.append(ver.version)
            meta = DocMeta(title=lang_state.title, source_url=lang_state.source_url, label=ver.label,
                           rank=state.rank, effective_date=ver.effective_date, fictitious=ver.fictitious,
                           current=ver.version == current)
            entries.extend((article, meta) for article in sorted(lang_state.articles, key=lambda a: a.position))
        model = ix.index(entries)
        st.mark_indexed(text_id, language, names, model or "none")


# ---- reads --------------------------------------------------------------------------
def list_texts() -> list[LegalText]:
    texts = []
    for state in _use_store(None).states():
        versions = [
            LegalVersion(
                version=ver.version, effective_date=ver.effective_date, published=ver.published, label=ver.label,
                fictitious=ver.fictitious,
                languages={lang: VersionLanguage(title=ls.title, articles=len(ls.articles),
                                                 indexed=ls.indexed_at is not None)
                           for lang, ls in ver.languages.items()})
            for ver in state.versions.values()
        ]
        texts.append(LegalText(text_id=state.text_id, rank=state.rank, versions=versions))
    return texts


def _resolve_version(state: TextState, version: str | None, at: date | None) -> VersionState | None:
    if version is not None:
        return state.versions.get(version)
    candidates = list(state.versions.values())
    if at is not None:
        candidates = [v for v in candidates if v.effective_date <= at]
    return max(candidates, key=lambda v: v.effective_date) if candidates else None


def get_article(text_id: str, article: str, version: str | None = None, at: date | None = None
                ) -> ArticleLookup | None:
    if version is not None and at is not None:
        raise ValueError("version et at ne peuvent pas être donnés ensemble")
    key = normalize_article_key(article)
    if key is None:
        return None
    st = _use_store(None)
    state = st.state(text_id)
    if state is None:
        return None
    ver = _resolve_version(state, version, at)
    if ver is None:
        return None
    found = st.articles(text_id, ver.version, key)
    if not found:
        return None
    texts: dict[str, ArticleText] = {}
    for lang, stored in found.items():
        lang_state = ver.languages[lang]
        texts[lang] = ArticleText(language=lang, title=lang_state.title, heading=stored.heading, text=stored.text,
                                  source_url=lang_state.source_url)
    return ArticleLookup(
        text_id=text_id, article=key, version=ver.version, effective_date=ver.effective_date, rank=state.rank,
        label=ver.label, fictitious=ver.fictitious, fr=texts.get("fr"), ar=texts.get("ar"),
        missing_languages=[lang for lang in LANGUAGES if lang not in texts])


# ---- search -------------------------------------------------------------------------
def search(query: str, k: int = 5, language: str | None = None, text_id: str | None = None,
           all_versions: bool = False, level: DataLevel | None = None, *, store: CorpusStore | None = None,
           index: SearchIndex | None = None) -> list[LegalHit]:
    st = _use_store(store)
    try:
        # 1. coverage, from the store's own state
        if text_id is not None:
            found = st.state(text_id)
            states = [found] if found is not None else []
        else:
            states = st.states()
        covered: dict[tuple[str, str, str], tuple[TextState, VersionState]] = {}
        for state in states:
            for lang in LANGUAGES:
                if language is not None and lang != language:
                    continue
                current = _current_version(state, lang)
                for ver in state.versions.values():
                    if lang in ver.languages and (all_versions or ver.version == current):
                        covered[(state.text_id, ver.version, lang)] = (state, ver)
        if not covered:
            return []
        # 2. completeness: never a silently incomplete answer
        if any(ver.languages[lang].indexed_at is None for (_, _, lang), (_, ver) in covered.items()):
            raise SearchUnavailable("index_incomplete")
    except SearchUnavailable:
        raise
    except CorpusUnavailable as e:
        raise SearchUnavailable(e.error_class) from None
    ix = _use_index(index)
    extra = {"level": level} if level is not None else {}

    def check(hits) -> list[LegalHit]:
        kept: list[LegalHit] = []
        seen: set[tuple[str, str, str, str]] = set()
        for hit in hits:
            member = covered.get((hit.text_id, hit.version, hit.language))
            if member is None:
                continue
            identity = (hit.text_id, hit.version, hit.language, hit.key)
            if identity in seen:
                continue
            state, ver = member
            stored: StoredArticle | None = next(
                (a for a in ver.languages[hit.language].articles if a.key == hit.key), None)
            if stored is None or not hit.excerpt.strip() or hit.excerpt not in stored.text:
                continue
            seen.add(identity)
            kept.append(LegalHit(
                text_id=hit.text_id, article=stored.key, version=hit.version, language=hit.language,
                label=ver.label, rank=state.rank, effective_date=ver.effective_date, fictitious=ver.fictitious,
                heading=stored.heading, excerpt=hit.excerpt, score=hit.score))
        return kept

    # 3-5. filtered query, check, one larger refetch when short
    asked = min(MAX_K, 4 * k)
    hits = ix.search(query, asked, language, text_id, not all_versions, **extra)
    kept = check(hits)
    if len(kept) < k and len(hits) >= asked and asked < MAX_K:
        kept = check(ix.search(query, MAX_K, language, text_id, not all_versions, **extra))
    return kept[:k]


# ---- health -------------------------------------------------------------------------
def health() -> ModuleHealth:
    name = "memory"
    try:
        name = get_settings().legal_store
        st = store()
        st.ping()
        states = st.states()
        versions = [ver for state in states for ver in state.versions.values()]
        language_states = [ls for ver in versions for ls in ver.languages.values()]
        fictitious = sum(1 for v in versions if v.fictitious)
        if not versions:
            corpus = "empty"
        elif fictitious == len(versions):
            corpus = "fictitious_only"
        else:
            corpus = "loaded"
        details = {
            "store": name,
            "texts": len(states),
            "versions": len(versions),
            "articles": sum(len(ls.articles) for ls in language_states),
            "unindexed": sum(1 for ls in language_states if ls.indexed_at is None),
            "fictitious_versions": fictitious,
            "corpus": corpus,
        }
        return ModuleHealth(module="proc_legal", status="ok", db_schema=SCHEMA, details=details)
    except CorpusUnavailable as e:
        return ModuleHealth(module="proc_legal", status="down", db_schema=SCHEMA,
                            details={"store": name, "error": e.error_class})
    except Exception as e:  # class name only: messages can carry connection strings
        return ModuleHealth(module="proc_legal", status="down", db_schema=SCHEMA,
                            details={"store": name, "error": type(e).__name__})
