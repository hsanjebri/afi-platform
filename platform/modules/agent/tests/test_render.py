import pytest

from modules.agent.placeholders import NBSP, FactTable, RenderedSpan, check_rendered, format_value, render


def table_of(*displays):
    t = FactTable()
    for display in displays:
        t.issue(display, kind="number", source="tool")
    return t


def built(parts, displays):
    """A text and spans built directly: a str part is text, an int part is the span of that display."""
    text, spans = "", []
    for part in parts:
        if isinstance(part, int):
            display = displays[part]
            spans.append(RenderedSpan(len(text), len(text) + len(display), f"⟦F{part + 1}⟧"))
            text += display
        else:
            text += part
    return text, spans


def kinds(text, spans, table):
    return [p.kind for p in check_rendered(text, spans, table)]


def test_render_substitutes_displays_exactly():
    t = table_of("15", f"1.500{NBSP}DT", "ALPHA")
    out = render("Reste ⟦F1⟧ jours, soit ⟦F2⟧ ; code ⟦F3⟧.\r\nFin", t)
    assert out.text == f"Reste 15 jours, soit 1.500{NBSP}DT ; code ALPHA.\nFin"
    assert [(s.token, out.text[s.start:s.end]) for s in out.spans] == [
        ("⟦F1⟧", "15"), ("⟦F2⟧", f"1.500{NBSP}DT"), ("⟦F3⟧", "ALPHA")]
    assert check_rendered(out.text, out.spans, t) == []
    assert render("rien", t).spans == []


def test_render_repeats_a_token():
    t = table_of("15")
    out = render("⟦F1⟧ et ⟦F1⟧", t)
    assert out.text == "15 et 15" and len(out.spans) == 2


@pytest.mark.parametrize("displays,parts", [
    (["15", "3"], [0, 1]),
    (["7", "7"], [0, 1]),
    (["350", "000"], [0, " ", 1]),
])
def test_check_rendered_rejects_merged_numbers(displays, parts):
    t = FactTable()
    for i, d in enumerate(displays):
        t.issue(d, kind="number", source="tool", path=f"p{i}")
    assert len(t) == len(set(displays))
    # two facts with the same display share a token; build the spans by hand
    text, spans = "", []
    for part in parts:
        if isinstance(part, int):
            d = displays[part]
            spans.append(RenderedSpan(len(text), len(text) + len(d), t.issue(d, kind="number", source="tool").token))
            text += d
        else:
            text += part
    found = kinds(text, spans, t)
    assert "span_outside_fact" in found
    assert "adjacent_tokens" in found or "glued_token" in found


@pytest.mark.parametrize("before,after", [("-(", ")"), ("- (", ")"), ("(-", ")"), ("−(", ")")])
def test_check_rendered_rejects_parenthesised_sign(before, after):
    t = table_of("15")
    text = f"{before}15{after}"
    spans = [RenderedSpan(len(before), len(before) + 2, "⟦F1⟧")]
    found = kinds(text, spans, t)
    assert "char_not_allowed" in found


@pytest.mark.parametrize("text,start", [("ALPHA.ALT", 0), ("ALT.ALPHA", 4), ("ALPHA-x", 0), ("xALPHA", 1)])
def test_check_rendered_rejects_identifier_extension(text, start):
    t = FactTable()
    t.issue("ALPHA", kind="identifier", source="tool")
    spans = [RenderedSpan(start, start + 5, "⟦F1⟧")]
    assert "glued_token" in kinds(text, spans, t)


@pytest.mark.parametrize("text", ["15%", "15 %", "15‰"])
def test_check_rendered_rejects_unit_glue(text):
    t = table_of("15")
    found = kinds(text, [RenderedSpan(0, 2, "⟦F1⟧")], t)
    assert "char_not_allowed" in found


def test_check_rendered_rejects_number_outside_spans():
    t = table_of("15")
    text = "Reste 15 jours sur 20"
    found = kinds(text, [RenderedSpan(6, 8, "⟦F1⟧")], t)
    assert "number_outside_token" in found and "span_outside_fact" in found
    assert "number_outside_token" in kinds("Reste 15 jours", [], t)


def test_check_rendered_rejects_wrong_display_and_unknown_token_and_bad_spans():
    t = table_of("15")
    assert kinds("Reste 16 jours", [RenderedSpan(6, 8, "⟦F1⟧")], t)[0] == "display_mismatch"
    assert kinds("Reste 15 jours", [RenderedSpan(6, 8, "⟦F2⟧")], t)[0] == "unknown_token"
    assert kinds("Reste 15 jours", [RenderedSpan(6, 40, "⟦F1⟧")], t) == ["bad_span"]
    assert kinds("Reste 15 jours", [RenderedSpan(6, 8, "⟦F1⟧"), RenderedSpan(7, 9, "⟦F1⟧")], t) == ["bad_span"]


@pytest.mark.parametrize("display", [
    "-3", "+7", f"15{NBSP}%", f"1.500{NBSP}DT", f"15{NBSP}‰", f"15{NBSP}د.ت", "2026-11-27", "−3", f"12 345{NBSP}DT",
    format_value(15, "%"),
])
def test_signed_and_unit_displays_pass(display):
    t = table_of(display)
    for parts in (["Reste ", 0, "."], ["Reste ", 0, " jours"], ["Liste\n• ", 0, "\n• ", 0, " ok"], [0, "."], ["(", 0, ")"],
                  ["« ", 0, " »"]):
        text, spans = built(parts, [display])
        assert check_rendered(text, spans, t) == [], (parts, kinds(text, spans, t))


def test_unit_is_inside_the_rendered_span():
    t = table_of(format_value(15, "%"))
    out = render("⟦F1⟧.", t)
    assert out.text == f"15{NBSP}%."
    assert len(out.spans) == 1 and out.text[out.spans[0].start:out.spans[0].end] == f"15{NBSP}%"
    assert check_rendered(out.text, out.spans, t) == []
    short = [RenderedSpan(0, 2, "⟦F1⟧")]
    found = kinds(out.text, short, t)
    assert "display_mismatch" in found and "char_not_allowed" in found
    after = kinds(f"15{NBSP}%x", [RenderedSpan(0, 4, "⟦F1⟧")], t)
    assert after == ["glued_token"]


def test_check_rendered_rejects_mid_line_bullet_after_span():
    t = table_of("15")
    found = kinds("15 • x", [RenderedSpan(0, 2, "⟦F1⟧")], t)
    assert "char_not_allowed" in found


def test_fallback_and_fixed_replies_pass_check_rendered():
    t = table_of("15", f"1.500{NBSP}DT", "ALPHA", "-3", "2026-11-27")
    fallback = ("Voici les faits fournis par l’outil :\n• Délai restant : ⟦F1⟧\n• Montant : ⟦F2⟧\n"
                "• Référence : ⟦F3⟧\n• Écart : ⟦F4⟧\n• Échéance : ⟦F5⟧")
    out = render(fallback, t)
    assert len(out.spans) == 5 and check_rendered(out.text, out.spans, t) == []
    arabic = render("المبلغ المتبقي : ⟦F2⟧ ، والأجل : ⟦F5⟧ .", t)
    assert check_rendered(arabic.text, arabic.spans, t) == []
    for fixed in ("Je ne peux pas répondre à cette question.", "لا أستطيع الإجابة عن هذا السؤال.",
                  "Précisez le dossier concerné, s’il vous plaît."):
        assert check_rendered(fixed, [], t) == []
