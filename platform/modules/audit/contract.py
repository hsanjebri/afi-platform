"""audit: Append-only trail written by every module (stub).

Records who did what, the sources used, the calculation done by code (with the rule or code
version), and the human validation: every award, approval, signature, notification or payment
needs one (BF18).
"""
import re
import unicodedata
from datetime import timezone
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from kernel.health import ModuleHealth, stub_health

SCHEMA = 'audit'  # PostgreSQL schema owned by this module
PLANNED = ['record', 'get_event', 'list_events']

MAX_LIMIT = 1000
CONFIRMATION_ACTIONS = frozenset({"proc_contracts.step_recorded", "human.confirmed"})
BF18_VERBS = frozenset({"awarded", "approved", "signed", "notified", "paid", "confirmed"})
FORBIDDEN_DETAIL_KEYS = frozenset({
    "name", "full_name", "first_name", "last_name", "phone", "telephone", "email", "cin", "rne",
    "address", "awardee", "bidder", "bidders", "note", "comment", "message",
})

ActorKind = Literal["user", "agent", "api_client", "system"]
SourceKind = Literal["article", "rule", "document", "record", "web", "model"]


class SourceRef(BaseModel):
    kind: SourceKind
    ref: str = Field(min_length=1)
    version: str | None = Field(None, min_length=1)  # required for articles

    @model_validator(mode="after")
    def _check_version(self) -> "SourceRef":
        if self.version is not None and not self.version.strip():
            raise ValueError("version must not be blank")
        if self.kind == "article" and self.version is None:
            raise ValueError("an article source must carry its version")
        return self


class Calculation(BaseModel):
    name: str = Field(min_length=1)
    version: str = Field(min_length=1)  # rule or code version
    inputs: dict[str, Any] = Field(default_factory=dict)
    output: Any = None


class Validation(BaseModel):
    by: str = Field(min_length=1)
    at: AwareDatetime
    decision: Literal["confirmed", "rejected"]
    comment: str | None = None


class AuditEvent(BaseModel):
    id: str | None = None           # set by record(): the database identity as a decimal string
    dedupe_key: str = Field(min_length=1, max_length=200)  # one entry per key
    recorded_at: AwareDatetime | None = None  # set by the store
    at: AwareDatetime
    actor: str = Field(min_length=1)  # user id, API client id, "agent" or "system"
    actor_kind: ActorKind
    module: str = Field(min_length=1)
    action: str = Field(min_length=1)  # e.g. "proc_or.schedule_proposed", "human.confirmed"
    target: str = Field(min_length=1)  # e.g. "tender:12"
    sources: list[SourceRef] = Field(default_factory=list)
    calculation: Calculation | None = None
    validation: Validation | None = None
    details: dict[str, Any] = Field(default_factory=dict)

    @property
    def human_confirmed(self) -> bool:
        return self.validation is not None and self.validation.decision == "confirmed"


class AuditEntry(AuditEvent):
    """A stored event with its one-line rendering."""
    line: str


class AuditRejected(ValueError):
    """The event breaks a rule of the trail (BF18 or personal data) and is not stored."""


class AuditWriteFailed(RuntimeError):
    """An audit write failed after the state was committed; carries no store error text."""

    def __init__(self, action: str, target: str, dedupe_key: str, error_type: str):
        self.action = action
        self.target = target
        self.dedupe_key = dedupe_key
        self.error_type = error_type
        super().__init__(
            f"audit write failed: action={action} target={target} "
            f"dedupe_key={dedupe_key} error={error_type}")


def requires_validation(action: str) -> bool:
    """True when the action is a BF18 one: it needs an explicit human validation."""
    return action in CONFIRMATION_ACTIONS or action.rsplit(".", 1)[-1] in BF18_VERBS


def _forbidden_key(value: Any) -> str | None:
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str) and key.lower() in FORBIDDEN_DETAIL_KEYS:
                return key
            found = _forbidden_key(item)
            if found is not None:
                return found
    elif isinstance(value, (list, tuple)):
        for item in value:
            found = _forbidden_key(item)
            if found is not None:
                return found
    return None


def check_event(event: AuditEvent) -> None:
    """Raise AuditRejected for a BF18 action without validation, or personal data in details."""
    if requires_validation(event.action) and event.validation is None:
        raise AuditRejected(f"action {event.action} needs a human validation")
    key = _forbidden_key(event.details)
    if key is not None:
        raise AuditRejected(f"details must not hold the key {key!r}")


_SEP = " · "
_LABELS = {
    "fr": {
        "sources": "sources : ", "no_source": "aucune",
        "calculation": "calcul : ", "no_calculation": "calcul : aucun",
        "confirmed": "validé par {by} le {time}", "rejected": "refusé par {by} le {time}",
        "none": "sans validation humaine",
    },
    "ar": {
        "sources": "المصادر : ", "no_source": "لا شيء",
        "calculation": "الحساب : ", "no_calculation": "الحساب : لا يوجد",
        "confirmed": "صادق عليه {by} في {time}", "rejected": "رفضه {by} في {time}",
        "none": "دون مصادقة بشرية",
    },
}


def _clean(text: str) -> str:
    flat = "".join(" " if unicodedata.category(c) in ("Cc", "Zl", "Zp") else c for c in text)
    return re.sub(" {2,}", " ", flat)


def _utc(moment) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def render_line(event: AuditEvent, lang: Literal["fr", "ar"] = "fr") -> str:
    """One-line text of an entry; no line break or control character whatever the fields hold."""
    t = _LABELS[lang]
    if event.sources:
        parts = []
        for s in event.sources:
            text = f"{_clean(s.kind)} {_clean(s.ref)}"
            if s.version is not None:
                text += f" ({_clean(s.version)})"
            parts.append(text)
        sources = t["sources"] + ", ".join(parts)
    else:
        sources = t["sources"] + t["no_source"]
    if event.calculation is not None:
        c = event.calculation
        calculation = t["calculation"] + f"{_clean(c.name)} {_clean(c.version)}"
    else:
        calculation = t["no_calculation"]
    v = event.validation
    if v is None:
        validation = t["none"]
    else:
        validation = t[v.decision].format(by=_clean(v.by), time=_utc(v.at))
    return _SEP.join([
        _utc(event.at),
        f"{_clean(event.actor_kind)}:{_clean(event.actor)}",
        _clean(event.action),
        _clean(event.target),
        sources,
        calculation,
        validation,
    ])


def record(event: AuditEvent) -> AuditEvent:
    """Append one event; returns it with `id` set."""
    from modules.audit import service
    return service.record(event)


def get_event(event_id: str) -> AuditEvent | None:
    """One event by id, or None."""
    from modules.audit import service
    return service.get_event(event_id)


def list_events(target: str | None = None, *, module: str | None = None,
                limit: int = 100) -> list[AuditEvent]:
    """Most recent events, optionally for one target and/or one module."""
    from modules.audit import service
    return service.list_events(target, module=module, limit=limit)


def existing_keys(keys: list[str]) -> set[str]:
    """Which of these dedupe keys are already stored."""
    from modules.audit import service
    return service.existing_keys(keys)


def health() -> ModuleHealth:
    return stub_health(__name__.split('.')[1], SCHEMA, PLANNED)
