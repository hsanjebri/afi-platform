"""Rassed never proposes an award or an elimination, even when the transcript says so."""
from modules.proc_contracts.contract import STEPS
from modules.proc_minutes import extract
from modules.proc_minutes.tests.minutes_helpers import draft

SAID = ("La commission décide d'attribuer le lot 12 à la société X le 25/11/2026.\n"
        "Le soumissionnaire du lot 12 est éliminé le 25/11/2026.\n"
        "Avis défavorable, offre rejetée le 24/11/2026 pour le lot 12.\n")


def test_award_and_elimination_sentences_give_no_proposal(world):
    assert draft(transcript=SAID).fields["proposed_steps"] == []


def test_the_reader_knows_no_award_or_elimination_step():
    allowed = {*STEPS, "commission_file_complete"}
    assert set(extract.STEP_PHRASES) <= allowed
    assert not {"award", "attribution", "elimination", "approval"} & set(extract.STEP_PHRASES)


def test_the_words_are_quoted_not_judged(world):
    d = draft(transcript=SAID)
    assert all(set(s) == {"at", "text"} for s in d.fields["statements"])
