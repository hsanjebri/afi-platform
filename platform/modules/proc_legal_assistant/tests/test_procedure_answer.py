from datetime import date
from decimal import Decimal

import pytest

from modules.proc_legal_assistant.contract import ProcedureAnswer, procedure_answer
from modules.proc_legal_assistant.tests.legal_helpers import AS_OF, go, make_ports
from modules.proc_legal_assistant.tests.test_facts import corpus, lookup

KINDS = {"amount", "category", "procedure", "committee", "invitation"}


def test_same_sentences_as_ask():
    ports, _ = make_ports(
        corpus_text_id=lambda text: None,
        list_texts=lambda: corpus("fictif-decret"),
        get_article=lambda text_id, article, **kwargs: lookup(article=article),
    )
    asked = go("Quelle procédure pour des fournitures informatiques de 150 000 DT TTC ?", ports=ports)
    answer = procedure_answer(Decimal("150000"), "supplies", True, lang="fr", as_of=AS_OF, ports=ports)
    assert isinstance(answer, ProcedureAnswer)
    assert [s for s in answer.sentences if s.kind in KINDS] == [s for s in asked.sentences if s.kind in KINDS]
    assert answer.citations == [c for c in asked.citations]
    assert {c.article for c in answer.citations} == {"50", "51"}
    assert all(c.text_id == "fictif-decret" and c.version == "v1" for c in answer.citations)


def test_outcome_with_todays_catalogue_is_a_simplified_procedure_to_confirm():
    answer = procedure_answer(Decimal("150000"), "supplies", True, lang="fr", as_of=AS_OF)
    assert answer.procedure_outcome == "procedure" and answer.procedure == "simplified"
    assert answer.committee is None and answer.committee_undetermined  # no routing is confirmed: « à confirmer »
    assert not answer.boundary


def test_amount_sentence_holds_the_exact_amount():
    answer = procedure_answer(Decimal("153456.789"), "supplies", True, lang="fr", as_of=AS_OF)
    assert "153" + chr(0x202F) + "456,789" in next(s.text for s in answer.sentences if s.kind == "amount")


def test_unknown_category_raises():
    with pytest.raises(ValueError):
        procedure_answer(Decimal("1000"), "supplies", None, lang="fr", as_of=date(2026, 6, 1))
    with pytest.raises(ValueError):
        procedure_answer(Decimal("1000"), "studies", None, lang="ar", as_of=date(2026, 6, 1))
