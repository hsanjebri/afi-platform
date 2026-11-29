"""The evaluation grid's sentence: « L'AFI souhaite acquérir 50 ordinateurs. Aide-moi à préparer ce marché. »
is understood as an IT supplies purchase of 50 units, and the first question is the estimated amount."""
from modules.proc_preparation.contract import PreparationInput, prepare
from modules.proc_preparation.texts import TEXTS
from modules.proc_preparation.tests.preparation_helpers import JURY_AR, JURY_FR


def test_jury_fr_asks_amount_first():
    answer = prepare(PreparationInput(question=JURY_FR))
    assert answer.outcome == "needs_input"
    assert answer.state.nature == "supplies" and answer.state.it is True and answer.state.quantity == 50
    assert answer.state.estimated_ttc is None            # 50 is a quantity, never the amount
    assert answer.question.missing == "amount" and answer.question.skippable is False
    assert answer.question.prompt == TEXTS["q_amount"]["fr"] and "confidentiel" in answer.question.prompt
    assert answer.sentences == [] and answer.steps == [] and answer.documents == []


def test_jury_ar_asks_amount_first():
    answer = prepare(PreparationInput(question=JURY_AR, language="ar"))
    assert answer.outcome == "needs_input"
    assert answer.state.nature == "supplies" and answer.state.it is True and answer.state.quantity == 50
    assert answer.state.estimated_ttc is None
    assert answer.question.missing == "amount" and answer.question.prompt == TEXTS["q_amount"]["ar"]


def test_jury_en_asks_amount_first():
    answer = prepare(PreparationInput(question="The agency wants to buy 50 computers. Help me prepare this tender.",
                                      language="en"))
    assert answer.state.nature == "supplies" and answer.state.it is True and answer.state.quantity == 50
    assert answer.question.missing == "amount" and answer.question.prompt == TEXTS["q_amount"]["en"]


def test_the_amount_in_the_first_sentence_is_taken_and_the_next_item_asked():
    question = "L'AFI souhaite acquérir 50 ordinateurs pour 150 000 DT. Aide-moi à préparer ce marché."
    answer = prepare(PreparationInput(question=question))
    assert str(answer.state.estimated_ttc) == "150000" and answer.state.quantity == 50
    assert answer.question.missing == "quantity_lots"
    assert answer.question.prompt == TEXTS["q_lots_only"]["fr"]      # the quantity is known: only the lots are asked


def test_a_value_in_the_input_wins_over_the_sentence():
    from decimal import Decimal
    question = "L'AFI souhaite acquérir 50 ordinateurs pour 150 000 DT."
    answer = prepare(PreparationInput(question=question, estimated_ttc=Decimal("99000"), quantity=40))
    assert answer.state.estimated_ttc == Decimal("99000") and answer.state.quantity == 40
