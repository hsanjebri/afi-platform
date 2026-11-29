"""The gate on tool-route answers in Arabic, with Arabic-Indic digits."""
from modules.dalila_conversation import gate
from modules.dalila_conversation.tests.grounding_helpers import citation, fact


def test_arabic_indic_digits_matching_the_fact_are_accepted():
    assert gate.answer_gate_problems("المساحة ٥٠٠٠ م²", [fact("٥٠٠٠ م²")], [], "ar") == []


def test_arabic_indic_digits_off_by_one_are_refused():
    assert gate.answer_gate_problems("المساحة ٥٠٠١ م²", [fact("٥٠٠٠ م²")], [], "ar")


def test_western_digits_for_an_arabic_fact_are_refused_or_equal():
    # the same value in the other digit family is still the tool's value; any other value is refused
    assert gate.answer_gate_problems("المساحة 4999 م²", [fact("٥٠٠٠ م²")], [], "ar")


def test_an_invented_arabic_quote_is_refused():
    text = "حسب «نص غير موجود» في المرسوم."
    assert "quote_not_cited" in gate.answer_gate_problems(text, [], [citation(quote="سقف العقوبة")], "ar")


def test_a_cited_arabic_quote_is_accepted():
    assert gate.answer_gate_problems("حسب «سقف العقوبة» في المرسوم.", [],
                                     [citation(quote="سقف العقوبة", document="المرسوم", page=None, version=None)],
                                     "ar") == []
