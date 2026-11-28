"""Rule confirmations: the committed fact of what a named person read, and the store that keeps it.

Append-only: there is no update and no delete. The effective confirmation of a rule is the matching row with the
highest id."""
from __future__ import annotations

import threading
from typing import Annotated, Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints

from kernel.config import get_settings

_memory = None
_memory_lock = threading.Lock()


class RuleConfirmation(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: int | None = None
    rule_id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{1,64}$")]
    fingerprint: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    text_id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")]
    article: Annotated[str, StringConstraints(min_length=1, max_length=32)]
    version: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9.-]{0,63}$")]
    confirmed_by: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    confirmed_at: AwareDatetime


class ConfirmationStore(Protocol):
    def add(self, confirmation: RuleConfirmation) -> RuleConfirmation:
        """Store the row and return it with its id. Idempotent on (rule_id, fingerprint, text_id, article,
        version, confirmed_by): a repeat returns the stored row unchanged."""
        ...

    def list(self, rule_id: str | None = None) -> list[RuleConfirmation]:
        """Every stored row (of one rule when given), ordered by id."""
        ...


def store() -> ConfirmationStore:
    global _memory
    if get_settings().rules_store == "memory":
        with _memory_lock:
            if _memory is None:
                from modules.proc_rules.adapters.confirmations_memory import MemoryConfirmationStore
                _memory = MemoryConfirmationStore()
            return _memory
    from modules.proc_rules.adapters.confirmations_sql import SqlConfirmationStore
    return SqlConfirmationStore()


def _reset_memory_store() -> None:
    global _memory
    with _memory_lock:
        _memory = None
