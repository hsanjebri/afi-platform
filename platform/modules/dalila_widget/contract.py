"""dalila_widget contract: the public channel of Dalila. Other modules use this file only.

The conversation port (`ConversationPort`) is served by a deterministic answerer with no model; every answer is
labelled provisional. `use_conversation_port` lets another agent take its place. Keys are issued and revoked through
these functions and the module CLI, never through a public route.
"""
from datetime import datetime

from kernel.health import ModuleHealth
from modules.dalila_widget.models import (
    CONVERSATION_ID_PATTERN,
    MAX_QUESTION_CHARS,
    AccessRefused,
    AggregateSource,
    AnswerSource,
    CitationLabel,
    ConversationAnswer,
    ConversationPort,
    ConversationRequest,
    FollowUp,
    IssuedKey,
    KeyRefused,
    Language,
    LegacyChatRefusal,
    LegacyChatRequest,
    LegacyChatResponse,
    PageContext,
    RowSource,
    SiteAccess,
    SiteKey,
    SpokenConversationAnswer,
    SpokenConversationPort,
    SpokenConversationRequest,
    WidgetCitation,
    WidgetRequest,
)

__all__ = [
    "SCHEMA", "CONVERSATION_ID_PATTERN", "MAX_QUESTION_CHARS", "AccessRefused", "AggregateSource", "AnswerSource",
    "CitationLabel", "ConversationAnswer", "ConversationPort", "ConversationRequest", "FollowUp", "IssuedKey",
    "KeyRefused", "Language", "LegacyChatRefusal", "LegacyChatRequest", "LegacyChatResponse", "PageContext",
    "RowSource", "SiteAccess", "SiteKey", "SpokenConversationAnswer", "SpokenConversationPort",
    "SpokenConversationRequest", "WidgetCitation", "WidgetRequest",
    "allowed_preflight_origin", "answer_legacy", "ask", "ask_spoken", "authorize", "health", "issue_site_key", "list_site_keys",
    "revoke_site_key", "set_legacy_origin_only", "use_conversation_port",
]

SCHEMA = "dalila_widget"  # PostgreSQL schema owned by this module


def ask(request: ConversationRequest) -> ConversationAnswer:
    from modules.dalila_widget import service
    return service.ask(request)


def ask_spoken(request: SpokenConversationRequest) -> SpokenConversationAnswer | None:
    """A spoken widget turn on the installed port; None when that port cannot answer a spoken turn."""
    from modules.dalila_widget import service
    return service.ask_spoken(request)


def answer_legacy(request: LegacyChatRequest) -> LegacyChatResponse:
    from modules.dalila_widget import service
    return service.answer_legacy(request)


def authorize(*, key: str | None, origin: str | None, mode: str, now: datetime | None = None) -> SiteAccess:
    from modules.dalila_widget import service
    return service.authorize(key=key, origin=origin, mode=mode, now=now)


def allowed_preflight_origin(origin: str | None) -> str | None:
    from modules.dalila_widget import service
    return service.allowed_preflight_origin(origin)


def use_conversation_port(port: ConversationPort | None) -> None:
    from modules.dalila_widget import service
    service.use_conversation_port(port)


def issue_site_key(*, site: str, allowed_origins: list[str], issued_by: str,
                   rate_limit_per_minute: int | None = None, now: datetime | None = None) -> IssuedKey:
    from modules.dalila_widget import service
    return service.issue_site_key(site=site, allowed_origins=allowed_origins, issued_by=issued_by,
                                  rate_limit_per_minute=rate_limit_per_minute, now=now)


def revoke_site_key(*, key_id: str, revoked_by: str, now: datetime | None = None) -> SiteKey:
    from modules.dalila_widget import service
    return service.revoke_site_key(key_id=key_id, revoked_by=revoked_by, now=now)


def set_legacy_origin_only(*, key_id: str, enabled: bool, set_by: str, rate_limit_per_minute: int | None = None,
                           now: datetime | None = None) -> SiteKey:
    from modules.dalila_widget import service
    return service.set_legacy_origin_only(key_id=key_id, enabled=enabled, set_by=set_by,
                                          rate_limit_per_minute=rate_limit_per_minute, now=now)


def list_site_keys() -> list[SiteKey]:
    from modules.dalila_widget import service
    return service.list_site_keys()


def health() -> ModuleHealth:
    from modules.dalila_widget import service
    return service.health()
