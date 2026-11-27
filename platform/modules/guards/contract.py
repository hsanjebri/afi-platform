"""guards: Safety checks before any model call (stub).

- personal data (names, phones, CIN, RNE) is removed before any model call
- confidential data (offers, evaluation reports, bidder names, estimates) never goes to an
  external model
- documents and web pages are wrapped as data, never treated as instructions
"""
from typing import Literal

from pydantic import BaseModel

from kernel.health import ModuleHealth, stub_health

SCHEMA = None  # owns no tables
PLANNED = ['redact_personal_data', 'check_outbound', 'wrap_untrusted']


PersonalDataKind = Literal["name", "phone", "cin", "rne", "email"]


class RedactionResult(BaseModel):
    text: str
    removed: dict[PersonalDataKind, int]


class GuardDecision(BaseModel):
    allowed: bool
    reasons: list[str]


def redact_personal_data(text: str) -> RedactionResult:
    """Replace personal data with placeholders."""
    from modules.guards import service
    return service.redact_personal_data(text)


def check_outbound(text: str, confidential: bool, destination: Literal["external", "local"]) -> GuardDecision:
    """Decide whether a payload may leave for the given destination."""
    from modules.guards import service
    return service.check_outbound(text, confidential, destination)


def wrap_untrusted(text: str, source: str) -> str:
    """Wrap a document so a model reads it as data, never as instructions."""
    from modules.guards import service
    return service.wrap_untrusted(text, source)


def health() -> ModuleHealth:
    return stub_health(__name__.split('.')[1], SCHEMA, PLANNED)
