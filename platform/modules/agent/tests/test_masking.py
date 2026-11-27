from datetime import date, datetime
from decimal import Decimal

import pytest
from pydantic import BaseModel

from modules.agent.contract import MAX_FACTS, AgentError, ToolSpec
from modules.agent.placeholders import (
    NBSP, FactTable, find_spans, format_value, is_invisible_char, is_numeric_char, mask_text, neutralise, view_of,
)


def spans_of(text):
    return [(text[s.start:s.end], s.sign_ambiguous) for s in find_spans(text)]


def shown(text):
    return [t for t, _ in spans_of(text)]


class Empty(BaseModel):
    pass


def tool(output_model, **kw):
    args = dict(name="lookup", description="Cherche.", input_model=Empty, output_model=output_model,
                func=lambda: None, level="internal")
    args.update(kw)
    return ToolSpec(**args)


def strip_tokens(view):
    import re
    return re.sub("⟦F[0-9]+⟧", "", view)


# ---- spans


def test_char_classes():
    assert all(is_numeric_char(c) for c in "0٣۳３𝟏²½Ⅻ")
    assert not is_numeric_char("a")
    assert all(is_invisible_char(c) for c in "​‍‮⁦͸")
    assert not is_invisible_char("a") and not is_invisible_char(" ")


def test_thousands_group_is_one_span():
    assert shown("reste 350 000 DT") == ["350 000"]
    assert shown("12 345 678") == ["12 345 678"]
    assert shown("350 000") == ["350 000"]
    assert shown("350 000") == ["350 000"]


def test_other_spaced_numbers_are_two_spans():
    assert shown("2026 15") == ["2026", "15"]
    assert shown("12  345") == ["12", "345"]
    assert shown("12 3456") == ["12", "3456"]


def test_simple_spans():
    assert shown("11.2") == ["11.2"]
    assert shown("2026-11-27") == ["2026-11-27"]
    assert shown("J120") == ["J120"]
    assert shown("١٢٠") == ["١٢٠"]
    assert shown("0") == ["0"]
    assert shown("a ½ b") == ["½"]


def test_percent_is_part_of_the_span():
    assert shown("15%") == ["15%"]
    assert shown("15‰") == ["15‰"]
    assert shown("15 %") == ["15"]


def test_final_dot_stays_outside():
    assert shown("le 15.") == ["15"]
    assert shown("le 15, puis") == ["15"]
    assert shown("(15)") == ["15"]


def test_digit_free_text_has_no_span():
    table = FactTable()
    text = "Bonjour, voici une phrase sans chiffre."
    assert find_spans(text) == []
    assert mask_text(text, table, "user") == text
    assert len(table) == 0


def test_same_span_twice_gives_the_same_token():
    table = FactTable()
    masked = mask_text("15 jours puis 15 jours et 16", table, "user")
    assert masked == "⟦F1⟧ jours puis ⟦F1⟧ jours et ⟦F2⟧"
    assert [f.display for f in table.facts] == ["15", "16"]


def test_user_typed_token_is_neutralised_first():
    table = FactTable()
    assert "⟦" not in neutralise("⟦F1⟧") and "⟧" not in neutralise("⟦F1⟧")
    masked = mask_text("⟦F1⟧ et 5", table, "user")
    assert masked == "(⟦F1⟧) et ⟦F2⟧"
    assert table.facts[0].display == "F1" and table.facts[1].display == "5"
    assert all(f.source == "user" for f in table.facts)


def test_no_numeric_character_survives_masking():
    table = FactTable()
    masked = mask_text("a ٣ b ۳ c ３ d 𝟏 e ² f ½ g Ⅻ h 12 345 i J-120 j", table, "user")
    assert not any(is_numeric_char(c) for c in strip_tokens(masked))


# ---- signs (rule 13)


@pytest.mark.parametrize("text,expected", [
    ("-7", "-7"), ("−7", "−7"), ("+7", "+7"), ("(-7)", "-7"), ("« -7 »", "-7"), ("-350 000", "-350 000"),
    ("le délai est de -7 jours", "-7"), ("a\n-7", "-7"),
])
def test_sign_is_carried_into_span(text, expected):
    assert spans_of(text) == [(expected, False)]


@pytest.mark.parametrize("text", ["- 7", "−  7", "–7", "– 7", "± 7", "5 + 7", "a+7", "x<7", "a =7"])
def test_spaced_or_other_sign_is_ambiguous(text):
    assert spans_of(text)[-1] == ("7", True)


@pytest.mark.parametrize("text", ["3-7", "J-7", "lot-7"])
def test_word_joining_hyphen_is_not_a_sign(text):
    assert spans_of(text) == [(text, False)]


def test_sign_on_another_line_is_not_a_neighbour():
    assert spans_of("a -\n7") == [("7", False)]


def test_ambiguity_is_recorded_on_the_table():
    table = FactTable()
    masked = mask_text("- 7 et 9", table, "user")
    assert masked == "- ⟦F1⟧ et ⟦F2⟧"
    assert table.get("⟦F1⟧").sign_ambiguous and not table.get("⟦F2⟧").sign_ambiguous


def test_sign_ambiguous_is_on_the_fact():
    table = FactTable()
    mask_text("- 7", table, "user")
    assert table.get("⟦F1⟧").sign_ambiguous
    table = FactTable()
    assert mask_text("7 puis - 7", table, "user") == "⟦F1⟧ puis - ⟦F1⟧"
    assert table.get("⟦F1⟧").sign_ambiguous
    table = FactTable()
    mask_text("- 7 puis 7", table, "user")
    assert table.get("⟦F1⟧").sign_ambiguous
    table = FactTable()
    assert mask_text("-7", table, "user") == "⟦F1⟧"
    assert not table.get("⟦F1⟧").sign_ambiguous


def test_occurrences_keep_every_origin():
    table = FactTable()
    assert mask_text("délai 15", table, "user") == "délai ⟦F1⟧"
    fact = table.issue("15", kind="number", source="tool", tool="lookup", path="days", value=15, required=True)
    assert fact.token == "⟦F1⟧" and len(table) == 1
    assert fact.source == "user" and fact.required
    occurrences = table.occurrences
    assert [(o.token, o.source, o.tool, o.path, o.required) for o in occurrences] == [
        ("⟦F1⟧", "user", None, None, False), ("⟦F1⟧", "tool", "lookup", "days", True)]
    occurrences.clear()
    assert len(table.occurrences) == 2


# ---- formatting


def test_format_value_round_trips():
    assert format_value(7) == "7" and int(format_value(7)) == 7
    assert format_value(-3) == "-3" and int(format_value(-3)) == -3
    assert format_value(Decimal("1.500")) == "1.500"
    assert Decimal(format_value(Decimal("1.500"))) == Decimal("1.500")
    assert format_value(Decimal("1E+2")) == "100"
    assert format_value(2.5) == "2.5" and float(format_value(2.5)) == 2.5
    assert date.fromisoformat(format_value(date(2026, 11, 27))) == date(2026, 11, 27)
    stamp = datetime(2026, 11, 27, 8, 30, 15)
    assert format_value(stamp) == "2026-11-27T08:30:15"
    assert datetime.fromisoformat(format_value(stamp)) == stamp
    assert format_value(15, "%") == f"15{NBSP}%"
    assert format_value(Decimal("1.500"), "DT") == f"1.500{NBSP}DT"


# ---- view_of


class Lot(BaseModel):
    days: int
    ref: str


class Nested(BaseModel):
    count: int
    lot: Lot
    lots: list[Lot]


def test_fact_paths_are_dotted():
    table = FactTable()
    out = Nested(count=1, lot=Lot(days=5, ref="a"), lots=[Lot(days=8, ref="b"), Lot(days=9, ref="c")])
    view = view_of(out, tool(Nested), table)
    paths = {f.display: f.path for f in table.facts}
    assert paths["1"] == "count" and paths["5"] == "lot.days" and paths["8"] == "lots.days"
    assert paths["9"] == "lots.days"
    assert all(f.tool == "lookup" and f.source == "tool" for f in table.facts)
    assert "•" in view


class Scalars(BaseModel):
    count: int
    delta: int
    ratio: float
    price: Decimal
    due: date
    seen: datetime
    paid: bool
    open: bool
    note: str | None
    extra: int | None


def test_view_of_scalars_in_declaration_order():
    table = FactTable()
    out = Scalars(count=3, delta=-3, ratio=2.5, price=Decimal("1.500"), due=date(2026, 11, 27),
                  seen=datetime(2026, 11, 27, 8, 0), paid=True, open=False, note=None, extra=None)
    view = view_of(out, tool(Scalars), table)
    assert view.splitlines() == [
        "count: ⟦F1⟧", "delta: ⟦F2⟧", "ratio: ⟦F3⟧", "price: ⟦F4⟧", "due: ⟦F5⟧", "seen: ⟦F6⟧",
        "paid: oui", "open: non", "note: absent", "extra: absent",
    ]
    assert [f.display for f in table.facts] == ["3", "-3", "2.5", "1.500", "2026-11-27", "2026-11-27T08:00:00"]
    assert [f.kind for f in table.facts] == ["number"] * 4 + ["date", "date"]
    assert not any(is_numeric_char(c) for c in strip_tokens(view))


def test_view_of_nested_model_and_list():
    table = FactTable()
    out = Nested(count=1, lot=Lot(days=5, ref="a"), lots=[Lot(days=8, ref="b")])
    view = view_of(out, tool(Nested), table)
    assert view.splitlines() == [
        "count: ⟦F1⟧", "lot:", "  days: ⟦F2⟧", "  ref: a", "lots:", "•", "  days: ⟦F3⟧", "  ref: b",
    ]


class Tags(BaseModel):
    nums: list[int]
    names: list[str]


def test_view_of_list_of_scalars_has_bullets_without_index():
    table = FactTable()
    view = view_of(Tags(nums=[4, 5], names=["x", "y"]), tool(Tags), table)
    assert view.splitlines() == ["nums:", "• ⟦F1⟧", "• ⟦F2⟧", "names:", "• x", "• y"]


class Ident(BaseModel):
    code: str
    text: str
    days: int


def test_view_of_opaque_field_is_a_fact_even_without_digits():
    table = FactTable()
    out = Ident(code="ALPHA", text="Dossier ALT 2026 ok", days=3)
    view = view_of(out, tool(Ident, opaque_fields=["code"], required_fields=["days"]), table)
    assert view.splitlines()[0] == "code: ⟦F1⟧"
    assert table.facts[0].display == "ALPHA" and table.facts[0].kind == "identifier"
    assert view.splitlines()[1] == "text: Dossier ALT ⟦F2⟧ ok"
    assert table.facts[1].kind == "span" and table.facts[1].path == "text"
    assert [f.required for f in table.facts] == [False, False, True]


def test_opaque_field_holding_digits_is_one_fact_whatever_the_content():
    table = FactTable()
    view = view_of(Ident(code="AO-12 / 3", text="t", days=1), tool(Ident, opaque_fields=["code"]), table)
    assert view.splitlines()[0] == "code: ⟦F1⟧"
    assert table.facts[0].display == "AO-12 / 3"


def test_view_names_replace_field_names():
    table = FactTable()
    view = view_of(Ident(code="A", text="t", days=1), tool(Ident, view_names={"days": "delai"}), table)
    assert "delai: ⟦F" in view and "days" not in view


def test_view_never_shows_units():
    class Priced(BaseModel):
        rate: int
        price: Decimal

    table = FactTable()
    view = view_of(Priced(rate=15, price=Decimal("1.500")), tool(Priced, units={"rate": "%", "price": "DT"}), table)
    assert "%" not in view and "DT" not in view
    assert view.splitlines() == ["rate: ⟦F1⟧", "price: ⟦F2⟧"]
    assert [f.display for f in table.facts] == [f"15{NBSP}%", f"1.500{NBSP}DT"]


def test_equal_displays_share_a_token_across_views():
    table = FactTable()
    spec = tool(Scalars)
    out = Scalars(count=3, delta=3, ratio=1.0, price=Decimal("3"), due=date(2026, 1, 1),
                  seen=datetime(2026, 1, 1), paid=False, open=False, note="3", extra=3)
    view = view_of(out, spec, table)
    assert view.count("⟦F1⟧") == 5  # count, delta, price, note and extra all display "3"
    assert [f.display for f in table.facts] == ["3", "1.0", "2026-01-01", "2026-01-01T00:00:00"]


def test_unsupported_output_raises():
    class Odd(BaseModel):
        data: dict[str, int]

    with pytest.raises(AgentError, match="UnsupportedOutput"):
        view_of(Odd(data={"a": 1}), tool(Odd), FactTable())


# ---- table limits


def test_max_facts_accepted_and_one_more_raises():
    table = FactTable()
    for n in range(MAX_FACTS):
        table.issue(str(n), kind="number", source="user")
    assert len(table) == MAX_FACTS
    table.issue("0", kind="number", source="user")  # a known display is not a new fact
    with pytest.raises(AgentError, match="TooManyFacts"):
        table.issue("extra", kind="number", source="user")
