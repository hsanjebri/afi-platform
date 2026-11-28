"""proc_watch: regulatory watch of the public procurement portal. The one door of the module.

The watch reads the portal listing and stores each new notice as a pending item. Only the legal administrator
decides on an item, and each decision is audited. Nothing read from the portal is an instruction, and nothing is
applied to the legal corpus by the watch. Errors carry a fixed message, never page text.
"""
from datetime import date, datetime
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator

from kernel.health import ModuleHealth

SCHEMA = "proc_watch"  # PostgreSQL schema owned by this module

ItemStatus = Literal["pending", "accepted", "rejected"]
Decision = Literal["accepted", "rejected"]
RunStatus = Literal["running", "ok", "partial", "failed", "disabled", "busy"]
ChangeField = Literal["reference", "published_on_text", "title"]

READER_ROLES = frozenset({"legal_admin", "director_general", "procurement_officer"})
VALIDATOR_ROLES = frozenset({"legal_admin"})
MAX_ENTRIES_PER_PAGE = 200
SUMMARY_MAX_CHARS = 600
SUMMARY_LABEL_FR = "Résumé rédigé par un modèle, à valider"
SUMMARY_LABEL_AR = "ملخص كتبه نموذج، في انتظار التحقق"


# ---- errors -------------------------------------------------------------------------
class WatchError(Exception):
    """Base of the proc_watch errors. Built with no argument or a fixed French message, never with page text."""


class ItemNotFound(WatchError):
    def __init__(self, message: str = "Élément introuvable"):
        super().__init__(message)


class DecisionConflict(WatchError):
    def __init__(self, message: str = "Élément déjà décidé"):
        super().__init__(message)


class DecisionNotAudited(WatchError):
    def __init__(self, message: str = "Décision enregistrée, journal indisponible : renvoyez la même décision."):
        super().__init__(message)


class StoreRefused(WatchError):
    def __init__(self, message: str = "Modification refusée"):
        super().__init__(message)


class FetchFailed(WatchError):
    def __init__(self, message: str = "Lecture du portail échouée"):
        super().__init__(message)


class FetchRefused(FetchFailed):
    def __init__(self, message: str = "Adresse refusée"):
        super().__init__(message)


class FetchRedirect(FetchFailed):
    def __init__(self, message: str = "Redirection refusée"):
        super().__init__(message)


class FetchHttpStatus(FetchFailed):
    def __init__(self, message: str = "Statut HTTP refusé"):
        super().__init__(message)


class FetchContentRefused(FetchFailed):
    def __init__(self, message: str = "Type de contenu refusé"):
        super().__init__(message)


class FetchTooLarge(FetchFailed):
    def __init__(self, message: str = "Page trop volumineuse"):
        super().__init__(message)


class FetchDeadline(FetchFailed):
    def __init__(self, message: str = "Délai de lecture dépassé"):
        super().__init__(message)


class FetchNetwork(FetchFailed):
    def __init__(self, message: str = "Erreur réseau"):
        super().__init__(message)


class PageRejected(WatchError):
    def __init__(self, message: str = "Page refusée"):
        super().__init__(message)


class PageStructureUnknown(PageRejected):
    def __init__(self, message: str = "Structure de page inconnue"):
        super().__init__(message)


class PageDecodeFailed(PageRejected):
    def __init__(self, message: str = "Décodage de page impossible"):
        super().__init__(message)


class EntryRejected(WatchError):
    def __init__(self, message: str = "Entrée refusée"):
        super().__init__(message)


class EntryMissingField(EntryRejected):
    def __init__(self, message: str = "Champ obligatoire absent"):
        super().__init__(message)


class EntryLinkRefused(EntryRejected):
    def __init__(self, message: str = "Lien refusé"):
        super().__init__(message)


class EntryLinkShared(EntryRejected):
    def __init__(self, message: str = "Lien partagé par plusieurs entrées"):
        super().__init__(message)


class EntryTooLong(EntryRejected):
    def __init__(self, message: str = "Champ trop long"):
        super().__init__(message)


class EntryControlCharacter(EntryRejected):
    def __init__(self, message: str = "Caractère de contrôle refusé"):
        super().__init__(message)


class TooManyEntries(WatchError):
    """Used as a counter name in `ParsedPage.rejected`."""

    def __init__(self, message: str = "Trop d'entrées dans la page"):
        super().__init__(message)


class RunDeadline(WatchError):
    def __init__(self, message: str = "Délai du passage dépassé"):
        super().__init__(message)


# ---- models -------------------------------------------------------------------------
class PortalEntry(BaseModel):
    link: str  # https, normalised; the key of an item
    title: str = Field(min_length=1, max_length=500)
    reference: str | None = Field(default=None, max_length=120)
    published_on_text: str | None = Field(default=None, max_length=20)  # the cleaned date cell as read
    published_on: date | None = None  # parsed from published_on_text
    excerpt: str | None = Field(default=None, max_length=2000)

    @field_validator("link")
    @classmethod
    def _https_link(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("link must be https")
        return value


class ParsedPage(BaseModel):
    rows_seen: int
    entries: list[PortalEntry]
    rejected: dict[str, int]  # error class name -> count


class ItemChange(BaseModel):
    field: ChangeField
    value: str | None
    seen_at: datetime
    run_id: int


class ItemSummary(BaseModel):
    """A model-written summary of a notice: generated, to be validated, never a replacement of a verbatim field."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str = Field(min_length=1, max_length=SUMMARY_MAX_CHARS)
    created_at: datetime
    generated: Literal[True] = True
    review: Literal["à valider"] = "à valider"
    label_fr: Literal[SUMMARY_LABEL_FR] = SUMMARY_LABEL_FR
    label_ar: Literal[SUMMARY_LABEL_AR] = SUMMARY_LABEL_AR


class WatchItem(BaseModel):
    id: int
    link: str
    title: str
    reference: str | None = None
    published_on_text: str | None = None
    published_on: date | None = None
    excerpt: str | None = None
    first_seen_at: datetime
    run_id: int
    status: ItemStatus
    changes: list[ItemChange] = Field(default_factory=list)
    decided_by_id: str | None = None
    decided_by: str | None = None
    decided_at: datetime | None = None
    decision_note: str | None = None
    summary: ItemSummary | None = None


class DigestEntry(BaseModel):
    item_id: int
    title: str
    reference: str | None = None
    published_on_text: str | None = None
    link: str
    summary: ItemSummary | None = None


class RunDigest(BaseModel):
    run_id: int
    finished_at: datetime
    new_count: int
    entries: list[DigestEntry]


class WatchListing(BaseModel):
    digest: RunDigest | None = None
    items: list[WatchItem]


class RunReport(BaseModel):
    run_id: int | None = None
    status: RunStatus
    started_at: datetime
    finished_at: datetime | None = None
    pages_planned: int = 0
    pages_read: int = 0
    rows_seen: int = 0
    items_new: int = 0
    items_known: int = 0
    items_failed: int = 0
    changes_noted: int = 0
    summaries_kept: int = Field(default=0, ge=0)
    summaries_refused: int = Field(default=0, ge=0)
    summaries_unavailable: int = Field(default=0, ge=0)
    summaries_skipped: int = Field(default=0, ge=0)
    failures: dict[str, int] = Field(default_factory=dict)


class Actor(BaseModel):
    id: str
    name: str
    roles: frozenset[str] = frozenset()


class Fetcher(Protocol):
    def get(self, url: str) -> bytes: ...


# ---- functions ----------------------------------------------------------------------
def run_watch(*, fetcher: Fetcher | None = None) -> RunReport:
    from modules.proc_watch import service
    return service.run_watch(fetcher=fetcher)


def list_items(*, status: ItemStatus | None = None, limit: int = 50) -> WatchListing:
    from modules.proc_watch import service
    return service.list_items(status=status, limit=limit)


def latest_digest() -> RunDigest | None:
    from modules.proc_watch import service
    return service.latest_digest()


def get_item(item_id: int) -> WatchItem:
    from modules.proc_watch import service
    return service.get_item(item_id)


def decide_item(item_id: int, decision: Decision, actor: Actor, *, note: str | None = None,
                now: datetime | None = None) -> WatchItem:
    from modules.proc_watch import service
    return service.decide_item(item_id, decision, actor, note=note, now=now)


def health() -> ModuleHealth:
    from modules.proc_watch import service
    return service.health()
