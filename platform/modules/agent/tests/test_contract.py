from datetime import date
from decimal import Decimal

import pytest
from pydantic import BaseModel, ValidationError, create_model

from modules.agent import contract as c
from modules.agent.contract import (
    AgentRequest, AgentSpec, Route, ToolSpec, alphabet_problems, health,
)


class In(BaseModel):
    reference: str
    amount: int


class Out(BaseModel):
    days_left: int


def tool(name="deadline_lookup", **kw):
    args = dict(name=name, description="Cherche le delai restant.", input_model=In, output_model=Out,
                func=lambda reference, amount: Out(days_left=1), level="internal")
    args.update(kw)
    return ToolSpec(**args)


def spec(**kw):
    args = dict(
        name="demo", route_task="demo.route", bind_task="demo.bind", draft_task="demo.draft",
        routes=[Route(name="deadlines", description="Questions sur les delais", tools=["deadline_lookup"])],
        tools=[tool()], system_prompt="Tu rediges une reponse courte.",
    )
    args.update(kw)
    return AgentSpec(**args)


def test_valid_spec_builds_and_health_is_ok():
    assert spec().max_redrafts == 1
    h = health()
    assert h.status == "ok" and h.module == "agent" and h.db_schema is None
    assert c.SCHEMA is None


def test_tool_spec_refuses_write_effect():
    assert tool().effect == "read"
    with pytest.raises(ValidationError):
        tool(effect="write")


@pytest.mark.parametrize("name", ["approve_award", "notifier_soumissionnaire", "pay", "sign_off", "payer"])
def test_tool_spec_refuses_decision_verbs(name):
    with pytest.raises(ValidationError):
        tool(name=name)


@pytest.mark.parametrize("name", ["payment_status", "signature_date", "assigned_lots"])
def test_tool_spec_accepts_lookalike_words(name):
    assert tool(name=name).name == name


BAD_CHARS = ["3", "٣", "²", "​"]


def _field_model(field_name):
    return create_model("Dyn", **{field_name: (str, ...)})


@pytest.mark.parametrize("bad", BAD_CHARS)
def test_spec_refuses_numbers_in_model_visible_text(bad):
    with pytest.raises(ValidationError):
        spec(system_prompt=f"Tu rediges{bad} une reponse.")
    with pytest.raises(ValidationError):
        spec(routes=[Route(name="r", description=f"Delais{bad}", reply={"fr": "x"})])
    with pytest.raises(ValidationError):
        Route(name="r", description=f"Delais{bad}", reply={"fr": "x"})
    with pytest.raises(ValidationError):
        tool(description=f"Cherche{bad}")
    with pytest.raises(ValidationError):
        tool(input_model=_field_model(f"p{bad}"))
    with pytest.raises(ValidationError):
        tool(view_names={"days_left": f"jours{bad}"})
    with pytest.raises(ValidationError):
        tool(output_model=_field_model(f"f{bad}"))
    # an output field with such a name is accepted when mapped in view_names
    assert tool(output_model=_field_model(f"f{bad}"), view_names={f"f{bad}": "champ"}, func=lambda **k: None,
                input_model=In)


@pytest.mark.parametrize("bad", ["%", " - ", "/", "€", "3"])
def test_spec_refuses_fixed_text_outside_alphabet(bad):
    with pytest.raises(ValidationError):
        Route(name="r", description="Hors perimetre", reply={"fr": f"Hors{bad}perimetre"})
    with pytest.raises(ValidationError):
        tool(labels={"days_left": {"fr": f"Delai{bad}restant"}})
    with pytest.raises(ValidationError):
        spec(texts={"fallback_header": {"fr": f"Voici{bad}les faits"}})


def test_spec_accepts_french_and_arabic_fixed_text():
    arabic = "مَرْحَبًا، كَيْفَ أَسْاعِدُك؟"
    s = spec(
        routes=[Route(name="r", description="Hors perimetre",
                      reply={"fr": "C’est-à-dire hors périmètre.", "ar": arabic})],
        tools=[], texts={"fallback_header": {"fr": "C’est-à-dire :", "ar": arabic}},
    )
    assert s.routes[0].reply["ar"] == arabic
    assert tool(labels={"days_left": {"fr": "Délai restant", "ar": arabic}}).labels
    assert tool(units={"days_left": "%"}).units  # a unit is attached to a display by code


ACCEPTED = (
    "ab Ab ǅ ʰ א ا"  # Lu Ll Lt Lm Lo
    "   \n"
    "(«“\"x\")»”"
    ".,;:!?…،؛؟۔"
    "\n  • puce"
    " c’est-à-dire l'un d‐un"
    " é بَ"  # decomposed accent, Arabic vowel sign
)


def test_alphabet_problems_matches_rule_one():
    assert alphabet_problems(ACCEPTED) == []
    assert alphabet_problems("") == []
    assert c.WHITESPACE_OK == {" ", "\n", " ", " "}
    assert c.OPENERS == {"(", "«", "“", '"'}
    assert c.CLOSERS == {")", "»", "”", '"'}
    assert c.SENTENCE_PUNCT == set(".,;:!?…،؛؟۔")
    assert c.WORD_JOINERS == {"-", "‐", "'", "’"}
    assert c.BULLET == "•"
    assert c.SIGN_CHARS == {"-", "−", "+"}
    refused = {
        "char_not_allowed": [
            "a - b", "a − b", "a + b", "a ± b", "a – b", "a — b", "-x", "x-", "a ‐ b",
            "a < b", "a = b", "a > b", "a ~ b", "a × b", "a ÷ b",  # Sm
            "€", "$",  # Sc
            "^", "¨",  # Sk
            "©", "☃",  # So
            "50%", "‰", "°", "a/b", "a\\b", "a_b", "a@b", "#", "&", "*", "[", "]", "{", "}", "|",
            "a\tb", "a\rb", "a\r\nb", "a   b",
            "a • b", "x•", "•x", "•• x",  # bullet mid line / not followed by space
            "́a", "1́".replace("1", " "), "a l’ b", "'a", "a'",  # mark with no letter, joiner not between letters
        ],
        "number_outside_token": ["3", "٣", "۳", "３", "\U0001d7cf", "²", "½", "Ⅻ", "a3"],
        "invisible_char": ["​", "‍", "‮", "⁦", "", "͸"],
        "malformed_token": ["⟦", "⟧", "⟦F⟧"],
    }
    for kind, texts in refused.items():
        for text in texts:
            found = alphabet_problems(text)
            assert found, f"{text!r} should be refused"
            if text.strip() and kind != "char_not_allowed":
                assert kind in found, f"{text!r}: {found}"
    assert alphabet_problems("• a\n  • b") == []


def test_alphabet_problems_names_each_kind_once():
    assert alphabet_problems("a % b %​3 3") == ["char_not_allowed", "invisible_char", "number_outside_token"]


def test_spec_refuses_unbindable_parameter():
    class Bad(BaseModel):
        flag: bool

    class Bad2(BaseModel):
        items: list[int]

    class Good(BaseModel):
        a: int
        b: Decimal
        c: date
        d: str
        e: int | None = None
        f: str | None = None

    for model in (Bad, Bad2):
        with pytest.raises(ValidationError):
            tool(input_model=model)
    assert tool(input_model=Good)
    # a context parameter is exempt from the bindable rule, and must be an input field
    assert tool(input_model=Bad, context_params=["flag"])
    with pytest.raises(ValidationError):
        tool(context_params=["missing"])


def test_route_must_name_existing_tools():
    with pytest.raises(ValidationError):
        spec(routes=[Route(name="r", description="Delais", tools=["ghost"])])


def test_names_are_unique_and_well_formed():
    with pytest.raises(ValidationError):
        spec(routes=[Route(name="r", description="Un", reply={"fr": "x"}), Route(name="r", description="Deux", reply={"fr": "x"})])
    with pytest.raises(ValidationError):
        spec(tools=[tool(), tool()])
    for bad in ("Route", "r2", "_r", "r-x"):
        with pytest.raises(ValidationError):
            Route(name=bad, description="Delais", reply={"fr": "x"})
        with pytest.raises(ValidationError):
            tool(name=bad)


@pytest.mark.parametrize("field", ["route_task", "bind_task", "draft_task"])
@pytest.mark.parametrize("bad", ["route", "Demo.route", "demo.", "demo.1x", "demo.route.x", ".route"])
def test_task_names_follow_inference_pattern(field, bad):
    with pytest.raises(ValidationError):
        spec(**{field: bad})
    assert spec(**{field: "demo2.step_1"})


def _routes(n):
    return [Route(name="r" + chr(97 + i // 26) + chr(97 + i % 26), description=f"Sujet {'x' * i}",
                  reply={"fr": "Hors perimetre"}) for i in range(n)]


def test_route_count_bounds():
    assert spec(routes=_routes(1), tools=[])
    assert spec(routes=_routes(26), tools=[])
    for n in (0, 27):
        with pytest.raises(ValidationError):
            spec(routes=_routes(n), tools=[])


def test_route_descriptions_distinct():
    def two(a, b):
        return [Route(name="a", description=a, reply={"fr": "x"}), Route(name="b", description=b, reply={"fr": "x"})]

    assert spec(routes=two("Delais", "Penalites"), tools=[])
    for a, b in [("Delais", "Delais"), ("Delais", "DELAIS"), ("Delais restants", "  Delais   restants "), ("Delais", "\tdelais\n")]:
        with pytest.raises(ValidationError):
            spec(routes=two(a, b), tools=[])
    with pytest.raises(ValidationError):
        Route(name="a", description="   ", reply={"fr": "x"})


def test_max_redrafts_bounds():
    for ok in (0, 1, 2):
        assert spec(max_redrafts=ok).max_redrafts == ok
    for bad in (-1, 3):
        with pytest.raises(ValidationError):
            spec(max_redrafts=bad)


def test_request_level_defaults_to_none():
    r = AgentRequest(question="Quel delai ?")
    assert r.level is None and r.language == "fr" and r.context == {}
    assert AgentRequest(question="q", language="ar", level="public").level == "public"
    for bad in ("fra", "FR", "f", "f1"):
        with pytest.raises(ValidationError):
            AgentRequest(question="q", language=bad)


def test_request_context_accepts_code_values():
    r = AgentRequest(question="q", context={"today": date(2026, 11, 27), "n": 3, "d": Decimal("1.5"), "s": "x"})
    assert r.context["today"] == date(2026, 11, 27)


def test_question_length_bounds():
    assert AgentRequest(question="a" * 4000)
    for bad in ("a" * 4001, ""):
        with pytest.raises(ValidationError):
            AgentRequest(question=bad)


def _many(n):
    return create_model("Many", **{f"p{chr(97 + i)}": (int, ...) for i in range(n)})


def test_decided_params_cap():
    t8 = tool(input_model=_many(8), func=lambda **k: None)
    assert spec(routes=[Route(name="r", description="Sujet", tools=[t8.name])], tools=[t8])
    t9 = tool(input_model=_many(9), func=lambda **k: None)
    with pytest.raises(ValidationError):
        spec(routes=[Route(name="r", description="Sujet", tools=[t9.name])], tools=[t9])
    # context parameters are not decided by the model
    t9c = tool(input_model=_many(9), context_params=["pa"], func=lambda **k: None)
    assert spec(routes=[Route(name="r", description="Sujet", tools=[t9c.name])], tools=[t9c])


def _out_with_lots():
    class Lot(BaseModel):
        days: int
        ref: str

    class Deep(BaseModel):
        lot: Lot
        lots: list[Lot]
        top: int = 0

    return Deep


def _plain(**kw):
    return tool(func=lambda **k: None, input_model=In, **kw)


ACCEPTED_UNITS = ["%", "‰", "°", "DT", "jours", "jours ouvrés", "د.ت", "DT/an", "e\u0301cole", "a" * 12]
REFUSED_UNITS = [
    "", "a" * 13, "0", "٣", "²", "½", "-", "−", "+", "±", "–", "—", "⟦", "⟧", "(", ")", "«", ",", ";", "€", "$",
    "_", "\u200b", "\u202e", "\u2066", "\u00a0", "\u202f", "\t", "\n", " DT", "DT ", "D  T", ".DT", "DT.", "/an",
    "D./T", "DT0", "\u0301", "%/an",
]


@pytest.mark.parametrize("unit", ACCEPTED_UNITS)
def test_unit_rule_accepts(unit):
    assert c.unit_ok(unit)
    assert tool(units={"days_left": unit}).units == {"days_left": unit}


@pytest.mark.parametrize("unit", REFUSED_UNITS)
def test_unit_rule_refuses(unit):
    assert not c.unit_ok(unit)
    with pytest.raises(ValidationError):
        tool(units={"days_left": unit})


def test_unit_rule():
    assert c.MAX_UNIT_CHARS == 12
    assert c.UNIT_SYMBOLS == {"%", "‰", "°"}
    assert c.UNIT_JOINERS == {".", "/"}
    assert all(c.unit_ok(u) for u in ACCEPTED_UNITS)
    assert not any(c.unit_ok(u) for u in REFUSED_UNITS)


def test_unit_only_on_numeric_leaf():
    class Leaves(BaseModel):
        i: int
        f: float
        d: Decimal
        li: list[int]
        oi: int | None = None
        dt: date
        s: str
        b: bool

    class Wrap(BaseModel):
        inner: Leaves

    for good in ("i", "f", "d", "li", "oi"):
        assert _plain(output_model=Leaves, units={good: "DT"})
    for bad in ("dt", "s", "b", "ghost"):
        with pytest.raises(ValidationError):
            _plain(output_model=Leaves, units={bad: "DT"})
    with pytest.raises(ValidationError):
        _plain(output_model=Wrap, units={"inner": "DT"})
    assert _plain(output_model=Wrap, units={"inner.i": "DT"})


def test_route_has_tools_or_reply():
    for kw in (dict(), dict(tools=["t"], reply={"fr": "x"}), dict(reply={}), dict(tools=["t"], reply={}),
               dict(reply={"ar": "x"}), dict(reply={"FR": "x"}), dict(reply={"fr": "x", "fra": "y"})):
        with pytest.raises(ValidationError):
            Route(name="r", description="Sujet", **kw)
    assert Route(name="r", description="Sujet", tools=["t"]).reply is None
    assert Route(name="r", description="Sujet", reply={"fr": "x", "ar": "y"}).tools == []


def test_texts_shape():
    for key in c.TEXT_KEYS:
        assert spec(texts={key: {"fr": "Voici", "ar": "مرحبا"}}).texts[key]["ar"] == "مرحبا"
    with pytest.raises(ValidationError):
        spec(texts={"ghost": {"fr": "Voici"}})
    with pytest.raises(ValidationError):
        spec(texts={"fr": {"fallback_header": "Voici"}})
    with pytest.raises(ValidationError):
        spec(texts={"fallback_header": {"FR": "Voici"}})


def test_labels_shape():
    assert tool(labels={"days_left": {"fr": "Délai", "ar": "مرحبا"}}).labels["days_left"]["ar"] == "مرحبا"
    with pytest.raises(ValidationError):
        tool(labels={"days_left": "Délai"})
    with pytest.raises(ValidationError):
        tool(labels={"days_left": {"fra": "Délai"}})


def test_output_paths_are_dotted():
    deep = _out_with_lots()
    for field, good in (("units", "DT"), ("labels", {"fr": "Jours"}), ("view_names", "jours")):
        for path in ("lot.days", "lots.days"):
            assert _plain(output_model=deep, **{field: {path: good}})
        for path in ("days", "lot.ghost"):
            with pytest.raises(ValidationError):
                _plain(output_model=deep, **{field: {path: good}})
    for path in ("lot.days", "lots.days"):
        assert _plain(output_model=deep, required_fields=[path])
    for path in ("days", "lot.ghost", "lot"):
        with pytest.raises(ValidationError):
            _plain(output_model=deep, required_fields=[path])
    assert _plain(output_model=deep, opaque_fields=["lot.ref"])
    for path in ("days", "lot.ghost", "lot", "lot.days"):
        with pytest.raises(ValidationError):
            _plain(output_model=deep, opaque_fields=[path])
    for field, good in (("units", "DT"), ("labels", {"fr": "Jours"})):
        with pytest.raises(ValidationError):
            _plain(output_model=deep, **{field: {"lot": good}})
    assert _plain(output_model=deep, view_names={"lot": "lot"})


def test_nested_digit_field_needs_its_dotted_path():
    class Lot(BaseModel):
        f3: int

    class Wrap(BaseModel):
        lot: Lot

    with pytest.raises(ValidationError):
        _plain(output_model=Wrap)
    with pytest.raises(ValidationError):
        _plain(output_model=Wrap, view_names={"f3": "champ"})
    assert _plain(output_model=Wrap, view_names={"lot.f3": "champ"})


def test_text_keys_constant():
    assert c.TEXT_KEYS == ("fallback_header", "needs_input", "unavailable", "tool_failed", "refused", "fact_label")
    assert c.LANGUAGE_PATTERN == r"^[a-z]{2}$"


def test_constants_and_outcomes():
    assert (c.MAX_FACTS, c.MAX_DRAFT_CHARS, c.MAX_VIEW_CHARS, c.MAX_QUESTION_CHARS) == (200, 8000, 20000, 4000)
    assert (c.MAX_DECIDED_PARAMS, c.MAX_CANDIDATES, c.MAX_ROUTES, c.NONE_OPTION) == (8, 25, 26, "aucune")
    assert c.TOKEN_PATTERN == "⟦F([1-9][0-9]{0,2})⟧"
    assert c.TRACING_ENV_VARS == ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING_V2",
                                  "LANGCHAIN_TRACING", "LANGCHAIN_HANDLER")
    assert set(c.Outcome.__args__) == {"answered", "out_of_scope", "needs_input", "refused", "unavailable",
                                       "tool_failed", "fallback"}
    assert set(c.Step.model_fields) == {"node", "outcome", "ms", "task", "tool", "tokens", "problems", "error", "count"}


def test_run_delegates_to_the_service_and_returns_a_documented_outcome():
    only_reply = AgentSpec(
        name="demo", route_task="demo.route", bind_task="demo.bind", draft_task="demo.draft",
        routes=[Route(name="other", description="Questions hors du sujet.", reply={"fr": "Hors du périmètre."})],
        system_prompt="Tu réponds aux questions.",
    )
    reply = c.run(only_reply, AgentRequest(question="Une question ?"))
    assert reply.outcome == "out_of_scope"
    assert reply.text == "Hors du périmètre."


def test_fact_sign_ambiguous_defaults_false():
    fact = c.Fact(token="⟦F1⟧", display="7", kind="span", source="user")
    assert fact.sign_ambiguous is False
    assert c.Fact(token="⟦F1⟧", display="7", kind="span", source="user", sign_ambiguous=True).sign_ambiguous
