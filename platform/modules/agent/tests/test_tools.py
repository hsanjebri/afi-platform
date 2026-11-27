from datetime import date
from decimal import Decimal

import pytest
from pydantic import BaseModel, Field, ValidationError

from modules.agent.contract import MAX_CANDIDATES, NONE_OPTION, Fact, ToolSpec
from modules.agent.tools import Binding, NeedsInput, ToolFailure, bind, candidates, invoke, parse_as


def fact(display, n=1, ambiguous=False):
    return Fact(token=f"⟦F{n}⟧", display=display, kind="span", source="user",
                sign_ambiguous=ambiguous)


def facts(*displays):
    return [fact(d, i + 1) for i, d in enumerate(displays)]


class Out(BaseModel):
    result: int


def make_tool(input_model, func=None, **kw):
    calls = []

    def default(**arguments):
        calls.append(arguments)
        return Out(result=1)

    tool = ToolSpec(name="lookup", description="Cherche une valeur.", input_model=input_model,
                    output_model=Out, func=func or default, level="internal", **kw)
    tool._calls = calls  # type: ignore[attr-defined]
    return tool


class IntIn(BaseModel):
    days: int


class NonNegIn(BaseModel):
    days: int = Field(ge=0)


def no_choice(label, options):
    raise AssertionError("choose must not be called")


def test_parse_dates():
    expected = date(2026, 11, 27)
    for text in ("2026-11-27", "27/11/2026", "27-11-2026", "٢٠٢٦-١١-٢٧", "٢٧/١١/٢٠٢٦"):
        assert parse_as(fact(text), date) == expected
    assert parse_as(fact("2026-02-30"), date) is None
    assert parse_as(fact("29/02/2027"), date) is None
    assert parse_as(fact("29/02/2028"), date) == date(2028, 2, 29)
    assert parse_as(fact("27.11.2026"), date) is None
    assert parse_as(fact("12"), date) is None


def test_parse_int_and_decimal():
    assert parse_as(fact("120"), int) == 120
    assert parse_as(fact("١٢٠"), int) == 120
    for text in ("350 000", "350 000", "350 000", "12 345 678"):
        assert parse_as(fact(text), int) == int("".join(c for c in text if c.isdigit()))
    assert parse_as(fact("11.2"), int) is None
    assert parse_as(fact("J120"), int) is None
    assert parse_as(fact("15%"), int) is None
    assert parse_as(fact("2"), int) == 2
    assert parse_as(fact("²"), int) is None
    assert parse_as(fact("11.2"), Decimal) == Decimal("11.2")
    assert parse_as(fact("11,2"), Decimal) == Decimal("11.2")
    assert parse_as(fact("1.500"), Decimal) == Decimal("1.500")
    assert str(parse_as(fact("1.500"), Decimal)) == "1.500"
    assert parse_as(fact("350 000,5"), Decimal) == Decimal("350000.5")
    assert parse_as(fact("120"), Decimal) == Decimal("120")
    assert parse_as(fact("1.2.3"), Decimal) is None
    assert parse_as(fact("1,2,3"), Decimal) is None
    assert parse_as(fact("2026-11-27"), Decimal) is None
    assert parse_as(fact("3-7"), Decimal) is None
    assert parse_as(fact("3-7"), str) == "3-7"
    assert parse_as(fact("lot-7"), str) == "lot-7"
    assert parse_as(fact("7"), int | None) == 7


def test_single_candidate_binds_without_model():
    tool = make_tool(IntIn)
    result = bind(tool, facts("120"), {}, no_choice)
    assert result == Binding({"days": 120}, {"days": "⟦F1⟧"})


def test_two_candidates_ask_choose_with_tokens_only():
    tool = make_tool(IntIn)
    seen = []

    def choose(label, options):
        seen.append((label, options))
        return "⟦F2⟧"

    result = bind(tool, facts("120", "15"), {}, choose)
    assert result == Binding({"days": 15}, {"days": "⟦F2⟧"})
    (label, options), = seen
    assert label == "days"
    assert options == ["⟦F1⟧", "⟦F2⟧", NONE_OPTION]
    assert len(set(options)) == len(options)
    assert "120" not in "".join(options) and "15" not in "".join(options)


def test_none_choice_on_required_param_needs_input():
    tool = make_tool(IntIn)
    assert bind(tool, facts("120", "15"), {}, lambda label, options: NONE_OPTION) == NeedsInput("days")
    assert bind(tool, facts("120", "15"), {}, lambda label, options: "⟦F9⟧") == NeedsInput("days")
    assert bind(tool, [], {}, no_choice) == NeedsInput("days")
    assert bind(tool, facts("texte"), {}, no_choice) == NeedsInput("days")


def test_choice_outside_the_offered_options_is_treated_as_none():
    tool = make_tool(IntIn)
    offered = []

    def answers(text):
        def choose(label, options):
            offered.append(options)
            return text
        return choose

    none_result = bind(tool, facts("120", "15"), {}, lambda label, options: NONE_OPTION)
    # a token not offered, a bare value a model wrote itself, a letter, a mangled token, the empty string
    for text in ("⟦F3⟧", "⟦F9⟧", "99", "15", "120", "B", "⟦F1", "⟦F1⟧ ", "AUCUNE", ""):
        result = bind(tool, facts("120", "15"), {}, answers(text))
        assert type(result) is type(none_result) is NeedsInput
        assert result == none_result == NeedsInput("days") and result.error is None
    assert len(offered) == 10 and all(o == ["⟦F1⟧", "⟦F2⟧", NONE_OPTION] for o in offered)
    assert tool._calls == []  # type: ignore[attr-defined]
    # an optional parameter then takes its default, exactly as for "aucune"

    class OptIn(BaseModel):
        days: int = 30

    optional = make_tool(OptIn)
    assert bind(optional, facts("120", "15"), {}, answers("99")) == Binding({}, {})


def test_optional_param_gets_default_when_no_candidate():
    class OptIn(BaseModel):
        days: int = 30

    tool = make_tool(OptIn)
    assert bind(tool, [], {}, no_choice) == Binding({}, {})
    assert bind(tool, facts("120", "15"), {}, lambda label, options: NONE_OPTION) == Binding({}, {})


def test_candidates_capped_at_25():
    tool = make_tool(IntIn)
    many = facts(*[str(i) for i in range(1, 27)])
    found = candidates(IntIn.model_fields["days"], many)
    assert len(found) == MAX_CANDIDATES == 25
    assert [f.display for f, _ in found] == [str(i) for i in range(1, 26)]
    seen = []

    def choose(label, options):
        seen.append(options)
        return options[0]

    result = bind(tool, many, {}, choose)
    assert len(seen[0]) == 26 and seen[0][-1] == NONE_OPTION
    assert "⟦F26⟧" not in seen[0]
    assert result == Binding({"days": 1}, {"days": "⟦F1⟧"})


def test_candidates_keep_text_order_and_user_facts_only():
    tool_fact = Fact(token="⟦F3⟧", display="9", kind="number", source="tool", tool="lookup", path="result")
    found = candidates(IntIn.model_fields["days"], [fact("5", 1), tool_fact, fact("texte", 2), fact("7", 4)])
    assert [f.display for f, _ in found] == ["5", "7"]


def test_missing_context_is_tool_failure():
    class CtxIn(BaseModel):
        today: date
        days: int

    tool = make_tool(CtxIn, context_params=["today"])
    assert bind(tool, facts("5"), {}, no_choice) == ToolFailure("MissingContext")
    result = bind(tool, facts("5"), {"today": date(2026, 11, 27)}, no_choice)
    assert result == Binding({"today": date(2026, 11, 27), "days": 5}, {"today": "context", "days": "⟦F1⟧"})


def test_tool_exception_keeps_class_name_only():
    def boom(**arguments):
        raise KeyError("secret 12345")

    result = invoke(make_tool(IntIn, boom), {"days": 5})
    assert result == ToolFailure("KeyError")
    assert "secret" not in repr(result) and "12345" not in repr(result)


def test_wrong_output_type_is_tool_failure():
    assert invoke(make_tool(IntIn, lambda **a: {"result": 1}), {"days": 5}) == ToolFailure("WrongOutput")
    assert invoke(make_tool(IntIn, lambda **a: None), {"days": 5}) == ToolFailure("WrongOutput")


def test_invoke_returns_output_and_calls_with_validated_values():
    tool = make_tool(IntIn)
    assert invoke(tool, {"days": 5}) == Out(result=1)
    assert tool._calls == [{"days": 5}]


def test_invalid_input_needs_input():
    tool = make_tool(IntIn)
    assert invoke(tool, {}) == NeedsInput(None, "ValidationError")
    assert invoke(tool, {"days": "abc"}) == NeedsInput(None, "ValidationError")
    assert tool._calls == []


def test_negative_input_binds_negative_value():
    tool = make_tool(IntIn)
    for text in ("-7", "−7"):
        assert bind(tool, facts(text), {}, no_choice) == Binding({"days": -7}, {"days": "⟦F1⟧"})
    assert parse_as(fact("-350 000"), int) == -350000
    assert parse_as(fact("−1,5"), Decimal) == Decimal("-1.5")


def test_plus_sign_binds_positive_value():
    tool = make_tool(IntIn)
    assert bind(tool, facts("+7"), {}, no_choice) == Binding({"days": 7}, {"days": "⟦F1⟧"})


def test_negative_input_fails_non_negative_constraint():
    tool = make_tool(NonNegIn)
    for text in ("-7", "−7"):
        bound = bind(tool, facts(text), {}, no_choice)
        assert bound == Binding({"days": -7}, {"days": "⟦F1⟧"})
        assert invoke(tool, bound.arguments) == NeedsInput(None, "ValidationError")
    assert tool._calls == []
    assert invoke(tool, {"days": 7}) == Out(result=1)


def test_spaced_sign_is_never_bound_as_number():
    tool = make_tool(IntIn)
    assert bind(tool, [fact("7", 1, ambiguous=True)], {}, no_choice) == NeedsInput("days")
    assert parse_as(fact("7", ambiguous=True), Decimal) is None
    result = bind(tool, [fact("7", 1, ambiguous=True), fact("9", 2)], {}, no_choice)
    assert result == Binding({"days": 9}, {"days": "⟦F2⟧"})
    # a str parameter still accepts it
    assert parse_as(fact("7", ambiguous=True), str) == "7"


def test_masked_ambiguous_sign_is_never_bound():
    from modules.agent.placeholders import FactTable, mask_text
    tool = make_tool(IntIn)

    def bound(text):
        table = FactTable()
        mask_text(text, table, "user")
        return bind(tool, table.facts, {}, no_choice)

    assert bound("- 7") == NeedsInput("days")
    assert bound("- 7 et 9") == Binding({"days": 9}, {"days": "⟦F2⟧"})
    assert bound("7 puis - 7") == NeedsInput("days")
    assert bound("\u22127") == Binding({"days": -7}, {"days": "⟦F1⟧"})


def test_range_hyphen_is_not_a_number_candidate():
    tool = make_tool(IntIn)
    assert candidates(IntIn.model_fields["days"], facts("3-7")) == []
    assert bind(tool, facts("3-7"), {}, no_choice) == NeedsInput("days")

    class StrIn(BaseModel):
        ref: str

    assert bind(make_tool(StrIn), facts("3-7"), {}, no_choice) == Binding({"ref": "3-7"}, {"ref": "⟦F1⟧"})


def test_forbidden_tool_name_is_refused():
    for name in ("approve_offer", "pay_invoice", "notifier_client"):
        with pytest.raises(ValidationError):
            ToolSpec(name=name, description="Cherche.", input_model=IntIn, output_model=Out,
                     func=lambda **a: Out(result=1), level="internal")
