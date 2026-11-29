"""proc_minutes implementation: transcript in, draft out; the only life-cycle write is the confirmation of a step."""
from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime

from kernel.config import get_settings
from modules.guards import contract as guards
from modules.proc_contracts import contract as contracts
from modules.proc_drafts import contract as drafts
from modules.proc_drafts.contract import Actor, Draft, DraftCalculation, DraftNotFound, DraftRejected
from modules.proc_minutes import extract
from modules.proc_minutes.contract import MAX_STATEMENTS, MAX_TRANSCRIPT_CHARS, MinutesRefused, ProposedStep

CALCULATION = "commission_minutes"
CALCULATION_VERSION = "1"
TITLE = "Procès-verbal de commission (projet)"


def draft_minutes_from_transcript(lot_ids, transcript, session_body, held_on: date, *, created_by: str,
                                  today: date | None = None, summarise: Callable[[str], str] | None = None) -> Draft:
    lots = list(dict.fromkeys(lot.strip() for lot in lot_ids if lot.strip()))
    if not lots:
        raise MinutesRefused("Indiquez le ou les lots examinés : Rassed ne les devine pas.")
    if not transcript.strip():
        raise MinutesRefused("La transcription est vide.")
    if len(transcript) > MAX_TRANSCRIPT_CHARS:
        raise MinutesRefused("La transcription est trop longue.")
    today = today or get_settings().today()
    cues = extract.parse_cues(transcript)
    statements = [{"at": c.at, "text": c.text} for c in cues if extract.is_statement(c.text)][:MAX_STATEMENTS]
    found = extract.propose(cues, lots, held_on, today)
    proposed = [ProposedStep(lot_id=f.lot_id, step=f.step, on=f.on, evidence=f.evidence,
                             evidence_span=f.span).model_dump(mode="json") for f in found]
    fields = {"session_body": session_body, "held_on": held_on.isoformat(), "lot_ids": lots,
              "statements": statements, "proposed_steps": proposed,
              "observations": _observations(statements, summarise)}
    target = f"minutes:{held_on.isoformat()}:{','.join(lots)}:{drafts.fingerprint({'s': statements, 'p': proposed})}"
    # the calculation record holds counts only: no transcript text reaches the audit trail
    calc = DraftCalculation(name=CALCULATION, version=CALCULATION_VERSION,
                            inputs={"lot_ids": lots, "held_on": held_on.isoformat(), "cues": len(cues)},
                            output={"statements": len(statements), "proposed_steps": len(proposed)})
    return drafts.create_draft("commission_minutes", target, TITLE, fields, created_by=created_by, calculation=calc)


def _observations(statements: list[dict], summarise: Callable[[str], str] | None) -> str:
    """Wording only. The summariser sees personal-data-free text; with none, the observations stay empty."""
    if summarise is None or not statements:
        return ""
    clean = guards.redact_personal_data("\n".join(s["text"] for s in statements)).text
    return summarise(clean).strip()[:drafts.MAX_TEXT_LENGTH]


def _proposal(draft_id: int, index: int) -> tuple[Draft, dict]:
    found = drafts.get_draft(draft_id)
    if found is None:
        raise DraftNotFound("Projet introuvable.")
    draft = found.draft
    if draft.kind != "commission_minutes":
        raise DraftRejected("Ce projet n'est pas un procès-verbal de commission.")
    steps = draft.fields.get("proposed_steps") or []
    if draft.status != "pending" or not 0 <= index < len(steps) or steps[index]["status"] != "proposed":
        raise DraftRejected("Cette date n'est plus proposée : projet décidé, date inconnue ou déjà tranchée.")
    return draft, steps[index]


def confirm_proposed_step(draft_id: int, index: int, actor: Actor) -> contracts.RecordedEvent:
    draft, item = _proposal(draft_id, index)
    event = contracts.LifecycleEvent(
        lot_id=item["lot_id"], step=item["step"], on=date.fromisoformat(item["on"]), recorded_by=actor.name,
        confirmed=True, note=f"Procès-verbal de commission, projet n° {draft_id} (confirmé par {actor.name}).")
    recorded = contracts.record_event(event)              # EventRejected leaves the proposal open
    drafts.mark_proposed_step(draft_id, index, "confirmed", actor)
    return recorded


def reject_proposed_step(draft_id: int, index: int, actor: Actor) -> Draft:
    _proposal(draft_id, index)
    return drafts.mark_proposed_step(draft_id, index, "rejected", actor)

