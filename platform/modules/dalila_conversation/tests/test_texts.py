"""Fixed texts: land-plot wording (not tender lots) and count agreement of the fewer-than-three message."""
from pathlib import Path

import pytest

from modules.dalila_conversation import render, spec, texts


@pytest.mark.parametrize("count,fr,ar", [
    (1, "Seul 1 lot correspond à votre demande.", "لا توجد سوى قطعة واحدة مطابقة لطلبكم."),
    (2, "Seuls 2 lots correspondent à votre demande.", "لا توجد سوى قطعتين مطابقتين لطلبكم."),
    (3, "Seuls 3 lots correspondent à votre demande.", "لا توجد سوى 3 قطع مطابقة لطلبكم."),
])
def test_fewer_than_three_agrees_with_the_count(count, fr, ar):
    assert render.code_text("fr", "fewer_than_three", count) == fr
    assert render.code_text("ar", "fewer_than_three", count) == ar


def test_other_texts_ignore_the_count_variants():
    assert render.code_text("ar", "intro_fallback") == "هذه هي القطع الأقرب إلى طلبكم، محسوبة آليا."


def test_arabic_texts_say_plot_not_tender_lot():
    assert texts.DALILA_TEXTS["fallback_header"]["ar"] == "تعذّر عليّ صياغة جملة موثوقة. هذه هي القطع المحسوبة آليا :"
    assert texts.DALILA_TEXTS["needs_input"]["ar"] == "تنقص معلومة لترتيب القطع."
    assert texts.RANK_QUESTION["ar"] == "رتّب قطع هذه المنطقة حسب المساحة المطلوبة."
    every = [v for by in (*texts.TEXTS.values(), *texts.DALILA_TEXTS.values(), texts.RANK_QUESTION) for v in
             (by.values() if isinstance(by, dict) else [by])]
    assert not any("قسط" in v or "أقساط" in v for v in every)
    source = Path(spec.__file__).read_text(encoding="utf-8")
    assert "قائمة قطع محسوبة آليا" in source and "أقساط" not in source
