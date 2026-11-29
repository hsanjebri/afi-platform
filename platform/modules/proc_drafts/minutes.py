"""The one change a person's decision makes to a commission_minutes draft (#89): the status of a proposed step."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from modules.proc_drafts import service
from modules.proc_drafts.contract import Actor, Draft, DraftEvent, DraftRejected


def mark_proposed_step(draft_id: int, index: int, status: Literal["confirmed", "rejected"], actor: Actor,
                       now: datetime | None, store: service.DraftStore | None = None) -> Draft:
    if status not in ("confirmed", "rejected"):
        raise ValueError("status must be confirmed or rejected")
    target_store = service._use(store)
    draft = service._pending(draft_id, target_store)
    if draft.kind != "commission_minutes":
        raise DraftRejected("Ce projet n'est pas un procès-verbal de commission.")
    steps = [dict(item) for item in draft.fields.get("proposed_steps") or []]
    if not 0 <= index < len(steps):
        raise DraftRejected("Cette date proposée n'existe pas.")
    if steps[index]["status"] != "proposed":
        raise DraftRejected("Cette date proposée est déjà décidée.")
    steps[index]["status"] = status
    steps[index]["decided_by"] = actor.name
    at = service._now(now)
    updated = draft.model_copy(update={"fields": {**draft.fields, "proposed_steps": steps},
                                       "version": draft.version + 1})
    word = "confirmée" if status == "confirmed" else "rejetée"
    event = DraftEvent(at=at, action="edited", actor=actor.name, version=updated.version,
                       note=f"Date proposée {index + 1} {word}.")
    saved = target_store.save_change(updated, draft.version, event)
    if saved is None:
        raise DraftRejected("Le projet a changé entre-temps : rechargez-le.")
    service._audit(saved, "edited", actor.id, "user", at)
    return saved
