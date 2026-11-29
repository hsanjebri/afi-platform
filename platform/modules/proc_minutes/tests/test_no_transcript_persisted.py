"""The transcript is not kept: audit trail, logs and the draft's own record hold none of it beyond the quoted
statements the draft is made of."""
import json
import logging

from modules.proc_drafts import contract as drafts
from modules.proc_minutes import contract
from modules.proc_minutes.tests.minutes_helpers import PERSON, SAMPLE, draft

CHATTER = "Séance de la commission d'évaluation, exemple simulé."          # not an opinion: never kept
SECRET = "Mot confidentiel numéro 4711 dit hors sujet."


def test_audit_events_hold_no_transcript_text(world, caplog):
    caplog.set_level(logging.DEBUG)
    d = draft(transcript=SAMPLE + f"\n{SECRET}\n")
    contract.confirm_proposed_step(d.id, 0, PERSON)
    contract.reject_proposed_step(d.id, 1, PERSON)
    blob = json.dumps([e.model_dump(mode="json") for e in world.audit], ensure_ascii=False)
    assert world.audit, "the draft's creation and edits are audited"
    for fragment in ("rapport d'évaluation", "avis favorable", "4711", "25 novembre"):
        assert fragment not in blob
    assert "4711" not in caplog.text and "avis favorable" not in caplog.text


def test_only_statements_and_proposals_reach_the_draft(world):
    d = draft(transcript=SAMPLE + f"\n{SECRET}\n")
    blob = json.dumps(d.fields, ensure_ascii=False)
    assert "4711" not in blob and CHATTER not in blob
    assert "transcript" not in d.fields


def test_the_history_notes_hold_no_statement(world):
    d = draft()
    contract.reject_proposed_step(d.id, 0, PERSON)
    notes = " ".join(e.note or "" for e in drafts.get_draft(d.id).history)
    assert "avis" not in notes and "rapport" not in notes
