import pytest
from fpdf import FPDF

from modules.dalila_study import textline
from modules.dalila_study.tests.pdf_text import extract_text, normalise
from modules.dalila_study.textline import Run, bidi_runs, draw_text, draw_value, visual_order, wrap


def render(value: str, base: str = "rtl", *, width: float = 170.0) -> bytes:
    pdf = textline.new_document(rtl=base == "rtl")
    draw_text(pdf, value, x=20, y=20, width=width, line_height=6, base=base,
              align="right" if base == "rtl" else "left")
    return bytes(pdf.output())


MIXED_VALUES = [
    "منطقة صناعية 2",
    "منطقة الخير SYNTH-SENTINEL 1",
    "دراسة (مشروع) رقم 12: Ben Arous",
    "المنطقة 3500 م²",
    "Zone الخير 2",
    "حوافز الاستثمار: لا توجد",
    "Zone A-12 (lot 7)",
    "المنطقة (ABC DEF) 12",
    "المنطقة [ABC] 12",
    "المنطقة ((ABC)) 1",
    "المنطقة (ABC",
    "(المنطقة) ABC",
    "ABC (المنطقة) 12",
    "المنطقة؟ (الشمال)",
    "المنطقة «الخير» 3",
    'المنطقة "ABC" 3',
    "المنطقة 'ABC' 3",
    "المنطقة، الخير؛ 3!",
    "منطقة 12.5 كم.",
    "منطقة: ABC-12/3",
    "منطقة - الخير",
]


@pytest.mark.parametrize("value", MIXED_VALUES)
def test_mixed_values_extract_in_exact_logical_order(value):
    assert normalise(extract_text(render(value, "rtl"))) == normalise(value)


@pytest.mark.parametrize("value", ["Zone industrielle n° 2 : Béja (Nord)", "Industrial area «East» 12.5 km, lot A-3"])
def test_latin_values_ltr_exact(value):
    assert normalise(extract_text(render(value, "ltr"))) == normalise(value)


def test_unshaped_control_fails():
    value = "منطقة صناعية"
    pdf = FPDF()
    pdf.add_font(textline.FONT_FAMILY, "", str(textline.FONT_PATH))
    pdf.set_font(textline.FONT_FAMILY, size=10)
    pdf.add_page()
    pdf.cell(text=value)
    assert normalise(extract_text(bytes(pdf.output()))) != normalise(value)


def test_brackets_take_the_enclosing_arabic_level():
    runs = bidi_runs("المنطقة (ABC DEF) 12", "rtl")
    assert [r.level for r in runs if r.text in ("(", ")")] == [1, 1]
    assert {r.level for r in runs if r.text in ("ABC", "DEF")} == {2}


def test_odd_level_runs_split_strong_and_neutral():
    runs = bidi_runs("المنطقة«الخير»3", "rtl")
    assert [(r.level, r.text) for r in runs] == [
        (1, "المنطقة"), (1, "«"), (1, "الخير"), (1, "»"), (2, "3"),
    ]
    # even-level words are never split
    assert [r.text for r in bidi_runs("A-12/3", "ltr")] == ["A-12/3"]


def test_non_spacing_marks_stay_with_their_letter():
    runs = bidi_runs("كَتَبَ", "rtl")
    assert [r.text for r in runs] == ["كَتَبَ"]


def test_visual_order_l2():
    def runs(levels):
        return [Run(level, "x") for level in levels]

    assert visual_order(runs([1, 2, 1])) == [2, 1, 0]
    assert visual_order(runs([0, 1, 2])) == [0, 2, 1]
    assert visual_order(runs([2])) == [0]
    assert visual_order(runs([1])) == [0]
    assert visual_order([]) == []
    assert visual_order(runs([0, 0])) == [0, 1]


def test_whitespace_runs_take_the_lower_neighbour_level():
    runs = bidi_runs("Zone الخير 2", "ltr")
    levels = {(r.text, r.level) for r in runs if r.space}
    assert levels == {(" ", 0), (" ", 1)}  # before the Arabic (0 and 1), before the digit (1 and 2)
    spaces = [r for r in runs if r.space]
    assert all(r.space for r in spaces) and len(spaces) == 2
    assert [r.level for r in spaces] == [0, 1]


def test_wrap_long_arabic_sentence():
    sentence = " ".join(["دراسة المشروع الصناعي في المنطقة"] * 6)
    pdf = textline.new_document(rtl=True)
    lines = wrap(pdf, sentence, 60.0, "rtl")
    assert len(lines) >= 2
    out = render(sentence, "rtl", width=60.0)
    assert normalise(extract_text(out)) == normalise(sentence)


def test_overlong_word_breaks():
    word = "A" * 80
    pdf = textline.new_document()
    lines = wrap(pdf, word, 30.0, "ltr")
    assert len(lines) >= 2
    assert "".join(lines) == word
    assert all(textline._line_width(pdf, line, "ltr") <= 30.0 for line in lines)


def test_bidi_controls_stripped():
    value = "‫منطقة‬ ⁦ABC⁩‏ 1"
    assert textline.strip_controls(value) == "منطقة ABC 1"
    extracted = extract_text(render(value, "rtl"))
    assert normalise(extracted) == "منطقة ABC 1"
    assert not any(ch in extracted for ch in "‎‏‪‫‬‭‮⁦⁧⁨⁩")


def test_value_falls_back_to_isolated_ltr_cell(monkeypatch):
    seen: list[str] = []
    real = textline.draw_text

    def spy(pdf, text, **kw):
        seen.append(kw["base"])
        return real(pdf, text, **kw)

    monkeypatch.setattr(textline, "round_trips", lambda value, base: base == "ltr")
    monkeypatch.setattr(textline, "draw_text", spy)
    pdf = textline.new_document(rtl=True)
    assert draw_value(pdf, "المنطقة (ABC DEF) 12", x=20, y=20, width=170, line_height=6, base="rtl", align="right")
    assert seen == ["ltr"]
    assert "ABC" in extract_text(bytes(pdf.output()))


def test_value_not_drawn_when_nothing_round_trips(monkeypatch):
    monkeypatch.setattr(textline, "round_trips", lambda value, base: False)
    pdf = textline.new_document(rtl=True)
    assert not draw_value(pdf, "المنطقة (ABC DEF) 12", x=20, y=20, width=170, line_height=6, base="rtl",
                          align="right")
    assert "ABC" not in extract_text(bytes(pdf.output()))
    assert "المنطقة" not in extract_text(bytes(pdf.output()))


def test_value_drawn_directly_when_it_round_trips():
    pdf = textline.new_document(rtl=True)
    assert draw_value(pdf, "منطقة صناعية 2", x=20, y=20, width=170, line_height=6, base="rtl", align="right")
    assert normalise(extract_text(bytes(pdf.output()))) == "منطقة صناعية 2"
