from modules.proc_drafts import contract as drafts
from modules.proc_minutes import contract
from modules.proc_minutes.tests.minutes_helpers import PERSON, docx_text, draft


def text_of(d):
    return docx_text(drafts.render_document(d.id)[1])


def test_document_quotes_statements_and_lists_proposals_with_their_state(world):
    d = draft()
    contract.confirm_proposed_step(d.id, 0, PERSON)
    text = text_of(d)
    assert "PROJET À VALIDER" in text
    assert "« La commission rend un avis favorable avec réserves sur le lot 12. »" in text
    assert "25/11/2026" in text and "01/09/2026" in text
    assert "confirmée" in text and "proposée, en attente d'une personne" in text
    assert "à apposer à la main" in text


def test_document_makes_no_award_or_opinion_of_its_own(world):
    text = text_of(draft()).lower()
    assert "ne propose ni attribution ni élimination" in text
    assert "attribué" not in text and "éliminé" not in text


def test_no_proposal_prints_a_blank_not_an_invention(world):
    d = draft(transcript="Séance ouverte.\nLa commission rend un avis favorable.")
    text = text_of(d)
    assert "Aucune date proposée." in text and "à compléter à la main" in text
