import string
from decimal import Decimal

import pytest
from pydantic import ValidationError

from modules.proc_legal_assistant.contract import QUESTION_MAX, RISK_READERS, AskRequest, AssistantAnswer, Label, health
from modules.proc_legal_assistant.models import Citation
from modules.proc_legal_assistant.texts import FIELDS, NBSP, TEXTS, fmt_amount, fmt_date, normalise


def test_question_limit_is_2000():
    assert QUESTION_MAX == 2000


def test_question_2000_accepted():
    assert len(AskRequest(question="a" * 2000).question) == 2000


def test_question_2001_refused():
    with pytest.raises(ValidationError, match="at most 2000"):
        AskRequest(question="a" * 2001)


def test_empty_question_refused():
    with pytest.raises(ValidationError):
        AskRequest(question="")


def test_language_values():
    assert AskRequest(question="q").language == "fr"
    assert AskRequest(question="q", language="ar").language == "ar"
    assert AskRequest(question="q", language="en").language == "en"
    assert AssistantAnswer(outcome="answered", language="en").language == "en"
    with pytest.raises(ValidationError):
        AskRequest(question="q", language="de")
    with pytest.raises(ValidationError):
        AssistantAnswer(outcome="answered", language="de")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):  # a citation holds the source text's language, never English
        Citation(article="1", version_basis="confirmed", label="legal", rule_status="active", language="en")  # type: ignore[arg-type]
    assert Citation(article="1", version_basis="confirmed", label="legal", rule_status="active", language="ar").language == "ar"


def test_tender_and_lot_positive():
    assert AskRequest(question="q", tender=1, lot=1).lot == 1
    for field in ("tender", "lot"):
        with pytest.raises(ValidationError):
            AskRequest(question="q", **{field: 0})


def test_labels_are_the_four_kinds():
    from typing import get_args
    assert set(get_args(Label)) == {"legal", "contractual", "internal", "recommendation"}


def test_answer_is_confidential_and_risk_readers_fixed():
    assert AssistantAnswer(outcome="answered").level == "confidential"
    assert RISK_READERS == {"procurement_officer", "committee_secretariat", "director_general"}


def test_health_is_stub():
    assert health().module == "proc_legal_assistant"


def test_fmt_amount():
    assert fmt_amount(Decimal("1234567")) == f"1{NBSP}234{NBSP}567"
    assert fmt_amount(Decimal("500000.000")) == f"500{NBSP}000"
    assert fmt_amount(Decimal("500000.001")) == f"500{NBSP}000,001"
    assert fmt_amount(Decimal("499999.999"), "ar") == f"499{NBSP}999,999"
    assert fmt_amount(Decimal("0.5")) == "0,500"
    for raw in ("200000.001", "199999.999", "1234.5"):
        d = Decimal(raw)
        assert Decimal(fmt_amount(d).replace(NBSP, "").replace(",", ".")) == d


def test_fmt_amount_refuses_float_and_finer_than_millime():
    with pytest.raises(TypeError):
        fmt_amount(1.5)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        fmt_amount(Decimal("1.0001"))


def test_fmt_date_and_normalise():
    from datetime import date
    assert fmt_date(date(2026, 3, 7)) == "07/03/2026"
    assert normalise("  Appel  d’Offres  É ") == "appel d'offres e"
    assert normalise("أَلْفَصْلُ") == normalise("الفصل")
    assert normalise("إعلان") == normalise("اعلان")


def test_texts_complete():
    arabic = set(chr(c) for c in range(0x0600, 0x06FF))
    for key, by_lang in TEXTS.items():
        assert set(by_lang) == {"fr", "ar", "en"}, key
        assert any(ch in arabic for ch in by_lang["ar"]), key
        assert not any(ch in arabic for ch in by_lang["en"]), key
        assert by_lang["en"].strip(), key
        for lang, template in by_lang.items():
            used = {f for _, f, _, _ in string.Formatter().parse(template) if f}
            assert used <= FIELDS.get(key, frozenset()), (key, lang, used)
    assert set(FIELDS) <= set(TEXTS)
