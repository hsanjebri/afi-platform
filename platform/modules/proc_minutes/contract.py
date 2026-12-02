"""proc_minutes: minutes of a commission session drawn from a transcript (#89).

Rules kept by this module:
- Dates, steps and the quoted statements are found by code (modules.proc_minutes.extract). No model decides them. An
  optional summariser may word the observations; it receives text with personal data removed and must be local.
- The result is a « projet à valider » draft of kind commission_minutes. Nothing is recorded in the life cycle until a
  named person confirms one proposed step (BF18); validating the draft records nothing.
- Rassed never deduces the opinion given and never proposes an award or an elimination: statements are quoted as said.
- The recording and the transcript are confidential and are not stored: only the quoted statements live in the draft,
  never in the audit trail or the logs. Audio is not read here (no local speech-to-text exists yet).
"""
from collections.abc import Callable
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from modules.proc_contracts.contract import CommitteeBody, RecordedEvent, Step
from modules.proc_drafts.contract import Actor, Draft

SCHEMA = None  # stores nothing: the draft carries the proposals

MAX_TRANSCRIPT_CHARS = 200_000
MAX_STATEMENTS = 200


class ProposedStep(BaseModel):
    """A step date found in the transcript, waiting for a person."""
    lot_id: str
    step: Step
    on: date
    evidence: str                                   # the quoted cue it comes from
    evidence_span: tuple[int, int]                  # its offsets in the transcript
    status: Literal["proposed", "confirmed", "rejected"] = "proposed"
    decided_by: str | None = Field(None)


class MinutesRefused(ValueError):
    """The request cannot be served (empty or too long transcript, no lot, audio). Nothing was written."""


def draft_minutes_from_transcript(lot_ids: list[str], transcript: str, session_body: CommitteeBody, held_on: date, *,
                                  created_by: str, today: date | None = None,
                                  summarise: Callable[[str], str] | None = None) -> Draft:
    """Prepare the minutes draft and its proposed step dates. Records nothing in the life cycle. `summarise`, when
    given, must be a local model: it receives the statements with personal data removed and its text goes to the
    observations only. Raises MinutesRefused."""
    from modules.proc_minutes import service
    return service.draft_minutes_from_transcript(lot_ids, transcript, session_body, held_on, created_by=created_by,
                                                 today=today, summarise=summarise)


def confirm_proposed_step(draft_id: int, index: int, actor: Actor) -> RecordedEvent:
    """A named person accepts one proposed date: the only place that records a life-cycle event (confirmed=True).
    Raises proc_drafts DraftRejected / DraftNotFound or proc_contracts EventRejected."""
    from modules.proc_minutes import service
    return service.confirm_proposed_step(draft_id, index, actor)


def reject_proposed_step(draft_id: int, index: int, actor: Actor) -> Draft:
    """A named person rejects one proposed date: nothing is recorded."""
    from modules.proc_minutes import service
    return service.reject_proposed_step(draft_id, index, actor)

