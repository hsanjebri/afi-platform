from decimal import Decimal

import pytest

from modules.proc_assistant import execution_figures


@pytest.mark.parametrize("question", [
    "Done at 40 %, 65 % of the time elapsed. Analyse the situation.",
    "65 % of the time elapsed, done at 40 %. Analyse the situation.",
    "The work is 40 % complete but 65 % of the contractual period has gone.",
])
def test_english_jury_question_reads_progress_and_time(question):
    f = execution_figures.read(question)
    assert (f.progress, f.time, f.financial) == (Decimal(40), Decimal(65), None)
    assert f.unclassified == 0 and f.ambiguous == []


def test_english_payment_cues_read_financial():
    assert execution_figures.read("We have paid 30 %").financial == Decimal(30)
    assert execution_figures.read("invoiced 30 %, done at 40 %").financial == Decimal(30)


def test_financial_progress_is_not_physical_progress():
    f = execution_figures.read("Financial progress 30 %")
    assert (f.financial, f.progress) == (Decimal(30), None)
    f = execution_figures.read("30 % financial progress, 40 % physical progress")
    assert (f.financial, f.progress) == (Decimal(30), Decimal(40))


def test_english_percentage_without_cue_is_still_reported():
    f = execution_figures.read("Please check 40 % for me")
    assert f.unclassified == 1 and f.progress is None and f.time is None


def test_english_class_named_twice_is_ambiguous():
    f = execution_figures.read("done at 40 % then done at 50 %")
    assert f.ambiguous == ["progress"] and f.progress is None


def test_english_percent_words_are_percentages():
    f = execution_figures.read("done at 40 percent, 65 per cent of the time")
    assert (f.progress, f.time) == (Decimal(40), Decimal(65))
    assert execution_figures.read("paid 30 pct").financial == Decimal(30)
    assert execution_figures.read("done at 40 percentage").progress is None
