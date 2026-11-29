"""dalila_assistant safety: personal data is removed before anything else reads the visitor's text.

Only `Protected.text` is used after this step: routing, tools, model and memory never see the original.
"""
import logging

from pydantic import BaseModel, ConfigDict, Field

from modules.guards import contract as guards

log = logging.getLogger("dalila_assistant")


class ProtectionUnavailable(RuntimeError):
    """The personal-data guard failed: the turn ends `unavailable` and no model is called."""


class Protected(BaseModel):
    """The redacted text and how many items of each kind were removed. The text is never printed in a repr."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True, hide_input_in_errors=True)

    text: str = Field(repr=False)
    removed: dict[str, int] = Field(default_factory=dict)


def protect(text: str) -> Protected:
    """Redact personal data (names, phones, CIN, RNE, e-mail) through `guards`; raise when the guard fails."""
    try:
        result = guards.redact_personal_data(text)
    except Exception as exc:
        log.warning("personal-data guard failed: %s", type(exc).__name__)
        raise ProtectionUnavailable("personal-data guard unavailable") from None
    return Protected(text=result.text, removed={kind: int(count) for kind, count in result.removed.items()})
