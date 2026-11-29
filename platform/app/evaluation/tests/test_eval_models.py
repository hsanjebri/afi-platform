"""Tests des modèles du format afi-eval/1."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from pydantic import ValidationError

from app.evaluation.models import (
    CALC_FUNCTIONS,
    CalcItem,
    Context,
    EvalSet,
    LanguageEntry,
    LegalItem,
    check_language_registry,
)


def _header(product: str, task: str, items: list[dict[str, Any]], **over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "format": "afi-eval/1",
        "set_id": f"{product}.{task}.fr",
        "version": "1.0.0",
        "product": product,
        "task": task,
        "status": "active",
        "synthetic": True,
        "description": "Jeu inventé.",
        "items": items,
    }
    data.update(over)
    return data


FACT = {
    "id": "fr.001",
    "language": "fr",
    "question": "Quel est le lot ?",
    "context_ref": "zone_a",
    "required_facts": ["TEST-001"],
}
NO_ANSWER = {
    "id": "fr.001",
    "language": "fr",
    "question": "Quel est le prix ?",
    "context_ref": "zone_a",
    "reason": "Le contexte ne donne pas de prix.",
    "absent_topic": "prix_lot",
}
LEGAL = {
    "id": "fr.001",
    "language": "fr",
    "question": "Quel article ?",
    "expect": "citation",
    "expected_text_id": "decree-2014-1039",
    "expected_article": "50",
    "expected_version": "2014",
    "expectation_status": "verified",
    "source_path": "data/rassed/rules/rules_draft.yaml",
    "source_ref": "R-001",
}
CALC = {
    "id": "add_days.01",
    "function": "add_days",
    "inputs": {"start": "2026-01-01", "days": 10},
    "note": "1er janvier + 10 jours.",
    "expected": {"value": "2026-01-11"},
}
SPEECH = {"id": "fr.001", "language": "fr", "reference": "bonjour tout le monde", "audio_path": None}

MINIMAL = {
    ("dalila", "fact_exact"): FACT,
    ("dalila", "no_answer"): NO_ANSWER,
    ("dalila", "speech_transcription"): SPEECH,
    ("rassed", "legal_citation"): LEGAL,
    ("rassed", "calculation"): CALC,
}


def _calc(function: str, inputs: dict[str, Any], expected: dict[str, Any]) -> dict[str, Any]:
    return {"id": "c.01", "function": function, "inputs": inputs, "note": "à la main", "expected": expected}


def test_valid_minimal_set_of_each_task_parses() -> None:
    for (product, task), item in MINIMAL.items():
        parsed = EvalSet.model_validate(_header(product, task, [item]))
        assert len(parsed.items) == 1
        assert parsed.items[0].id == item["id"]
        assert type(parsed.items[0]).__name__.endswith("Item")


def test_unknown_field_refused() -> None:
    with pytest.raises(ValidationError):
        EvalSet.model_validate(_header("dalila", "fact_exact", [FACT], surprise=1))
    with pytest.raises(ValidationError):
        EvalSet.model_validate(_header("dalila", "fact_exact", [{**FACT, "surprise": 1}]))


def test_duplicate_item_id_refused() -> None:
    with pytest.raises(ValidationError, match="double"):
        EvalSet.model_validate(_header("dalila", "fact_exact", [FACT, copy.deepcopy(FACT)]))


def test_active_empty_set_refused_pending_empty_allowed() -> None:
    with pytest.raises(ValidationError, match="au moins un élément"):
        EvalSet.model_validate(_header("dalila", "fact_exact", []))
    pending = EvalSet.model_validate(_header("dalila", "fact_exact", [], status="pending"))
    assert pending.items == ()


@pytest.mark.parametrize("value", [False, 1, "true", None])
def test_synthetic_must_be_true(value: Any) -> None:
    with pytest.raises(ValidationError):
        EvalSet.model_validate(_header("dalila", "fact_exact", [FACT], synthetic=value))


def test_task_product_pairing() -> None:
    with pytest.raises(ValidationError, match="n'existe pas pour le produit"):
        EvalSet.model_validate(_header("rassed", "fact_exact", [FACT]))
    with pytest.raises(ValidationError, match="n'existe pas pour le produit"):
        EvalSet.model_validate(_header("dalila", "calculation", [CALC]))


@pytest.mark.parametrize("version", ["1.0", "v1.0.0", "1.0.0-rc1", "", "1.0.x"])
def test_bad_version_refused(version: str) -> None:
    with pytest.raises(ValidationError, match="version invalide"):
        EvalSet.model_validate(_header("dalila", "fact_exact", [FACT], version=version))


def test_bad_format_and_set_id_refused() -> None:
    with pytest.raises(ValidationError, match="format inconnu"):
        EvalSet.model_validate(_header("dalila", "fact_exact", [FACT], format="afi-eval/2"))
    with pytest.raises(ValidationError, match="set_id invalide"):
        EvalSet.model_validate(_header("dalila", "fact_exact", [FACT], set_id="Dalila"))


def test_target_checks() -> None:
    ok = {"metric": "accuracy", "value": "1.00", "status": "to_confirm"}
    assert EvalSet.model_validate(_header("dalila", "fact_exact", [FACT], target=ok)).target
    for bad in ({**ok, "value": "1.5"}, {**ok, "value": 1.0}, {**ok, "value": "-0.1"}):
        with pytest.raises(ValidationError):
            EvalSet.model_validate(_header("dalila", "fact_exact", [FACT], target=bad))
    with pytest.raises(ValidationError, match="wer"):
        EvalSet.model_validate(
            _header("dalila", "fact_exact", [FACT], target={**ok, "metric": "wer"})
        )


def test_calc_unknown_function_or_input_refused() -> None:
    with pytest.raises(ValidationError, match="fonction de calcul inconnue"):
        CalcItem.model_validate(_calc("nope", {}, {"value": "2026-01-01"}))
    with pytest.raises(ValidationError, match="entrée inconnue"):
        CalcItem.model_validate(
            _calc("add_days", {"start": "2026-01-01", "days": 1, "extra": 1}, {"value": "2026-01-02"})
        )


def test_calc_missing_required_input_refused() -> None:
    with pytest.raises(ValidationError, match="obligatoire manquante"):
        CalcItem.model_validate(_calc("add_days", {"start": "2026-01-01"}, {"value": "2026-01-02"}))


def test_calc_value_and_error_exclusive() -> None:
    inputs = {"start": "2026-01-01", "days": 1}
    with pytest.raises(ValidationError, match="exactement l'un"):
        CalcItem.model_validate(
            _calc("add_days", inputs, {"value": "2026-01-02", "error": "ValueError"})
        )
    with pytest.raises(ValidationError, match="exactement l'un"):
        CalcItem.model_validate(_calc("add_days", inputs, {"status": "ok"}))
    with pytest.raises(ValidationError):
        CalcItem.model_validate(_calc("add_days", inputs, {"error": "RuntimeError"}))
    assert CalcItem.model_validate(_calc("add_days", inputs, {"error": "KeyError"})).expected.error
    # a null value is a value when the function allows it
    assert CalcItem.model_validate(
        _calc("deadline_for", {"rule_id": "r", "trigger": "2026-01-01"}, {"value": None})
    )
    assert CalcItem.model_validate(_calc("legal_offer_validity", {"opening": "2026-01-01"}, {"value": None}))


@pytest.mark.parametrize("function,inputs", [
    ("j120_milestones", {"opening": "2026-01-01"}),
    ("days_left", {"deadline": "2026-01-02", "as_of": "2026-01-01"}),
    ("add_days", {"start": "2026-01-01", "days": 1}),
    ("article_50_check", {"category": "works", "estimated_ttc": "1000"}),
    ("late_penalty", {"amount_excl_vat": "100", "daily_rate": "1/600", "days_late": 1}),
])
def test_calc_null_value_refused_where_a_value_cannot_be_absent(function, inputs) -> None:
    with pytest.raises(ValidationError, match="ne peut pas être nul"):
        CalcItem.model_validate(_calc(function, inputs, {"value": None}))


def test_calc_null_value_allowed_for_the_evaluation_target() -> None:
    """An internal rule with no validation gives no target (#62): a null value is the expected answer."""
    item = CalcItem.model_validate(
        _calc("evaluation_target", {"sent_for_evaluation": "2026-01-01", "as_of": "2026-01-02"}, {"value": None})
    )
    assert item.expected.value is None


def test_float_anywhere_in_calc_refused() -> None:
    with pytest.raises(ValidationError, match="nombre à virgule"):
        CalcItem.model_validate(
            _calc("late_penalty", {"amount_excl_vat": 1200.5, "daily_rate": "1/3000", "days_late": 1}, {"value": "0.400"})
        )
    with pytest.raises(ValidationError, match="nombre à virgule"):
        CalcItem.model_validate(
            _calc(
                "add_days",
                {"start": "2026-01-01", "days": 1},
                {"value": "2026-01-02", "details": {"ratio": {"nested": [0.5]}}},
            )
        )
    with pytest.raises(ValidationError, match="nombre à virgule"):
        CalcItem.model_validate(
            _calc("add_days", {"start": "2026-01-01", "days": 1.0}, {"value": "2026-01-02"})
        )


def test_calc_bool_where_int_expected_refused() -> None:
    late = {"amount_excl_vat": "1200", "daily_rate": "1/3000", "days_late": True}
    with pytest.raises(ValidationError, match="entier"):
        CalcItem.model_validate(_calc("late_penalty", late, {"value": "0.400"}))
    with pytest.raises(ValidationError, match="entier"):
        CalcItem.model_validate(
            _calc("add_days", {"start": "2026-01-01", "days": False}, {"value": "2026-01-01"})
        )
    with pytest.raises(ValidationError, match="booléen"):
        CalcItem.model_validate(
            _calc("alert_level", {"due": "2026-01-01", "as_of": "2026-01-01", "done": 1}, {"value": "due"})
        )
    # the right types pass
    assert CalcItem.model_validate(
        _calc("alert_level", {"due": "2026-01-01", "as_of": "2026-01-01", "done": True}, {"value": None})
    )


def test_calc_expected_value_type_per_function() -> None:
    days_left = {"deadline": "2026-01-10", "as_of": "2026-01-01"}
    assert CalcItem.model_validate(_calc("days_left", days_left, {"value": 9}))
    for bad in (False, True, "9", None):
        with pytest.raises(ValidationError, match="expected.value"):
            CalcItem.model_validate(_calc("days_left", days_left, {"value": bad}))

    penalty = {"amount_excl_vat": "1200", "daily_rate": "1/3000", "days_late": 1}
    assert CalcItem.model_validate(_calc("late_penalty", penalty, {"value": "0.400"}))
    for bad in ("1200.0", "1200", "1200.0000", 1200):
        with pytest.raises(ValidationError, match="3 décimales|expected.value"):
            CalcItem.model_validate(_calc("late_penalty", penalty, {"value": bad}))

    add = {"start": "2026-01-01", "days": 1}
    import datetime

    for bad in (datetime.date(2026, 1, 2), "2026-02-30", "02/01/2026", 5):
        with pytest.raises(ValidationError, match="expected.value"):
            CalcItem.model_validate(_calc("add_days", add, {"value": bad}))

    j120 = {
        "j60": "2026-03-02",
        "j120_minus_45": "2026-04-16",
        "j90": "2026-04-01",
        "j120": "2026-05-01",
    }
    opening = {"opening": "2026-01-01"}
    assert CalcItem.model_validate(_calc("j120_milestones", opening, {"value": j120}))
    missing = {k: v for k, v in j120.items() if k != "j90"}
    with pytest.raises(ValidationError, match="clés"):
        CalcItem.model_validate(_calc("j120_milestones", opening, {"value": missing}))
    with pytest.raises(ValidationError, match="clés"):
        CalcItem.model_validate(_calc("j120_milestones", opening, {"value": {**j120, "j30": "2026-01-31"}}))

    art = {"category": "travaux", "estimated_ttc": "1000"}
    assert CalcItem.model_validate(_calc("article_50_check", art, {"value": "below_min"}))
    with pytest.raises(ValidationError, match="expected.value"):
        CalcItem.model_validate(_calc("article_50_check", art, {"value": "capped"}))

    alert = {"due": "2026-01-01", "as_of": "2026-01-01"}
    assert CalcItem.model_validate(_calc("alert_level", alert, {"value": None}))
    with pytest.raises(ValidationError, match="expected.value"):
        CalcItem.model_validate(_calc("alert_level", alert, {"value": "red"}))


def test_calc_input_enum_and_pattern() -> None:
    with pytest.raises(ValidationError, match="day_type"):
        CalcItem.model_validate(
            _calc("add_days", {"start": "2026-01-01", "days": 1, "day_type": "lunar"}, {"value": "2026-01-02"})
        )
    with pytest.raises(ValidationError, match="rate|taux"):
        CalcItem.model_validate(
            _calc("late_penalty", {"amount_excl_vat": "1", "daily_rate": "0.5", "days_late": 1}, {"value": "0.000"})
        )


def test_calc_signature_table_matches_plan() -> None:
    assert set(CALC_FUNCTIONS) == {
        "j120_milestones",
        "legal_offer_validity",
        "days_left",
        "late_penalty",
        "article_50_check",
        "add_days",
        "deadline_for",
        "evaluation_target",
        "alert_level",
    }
    assert set(CALC_FUNCTIONS["late_penalty"].required) == {"amount_excl_vat", "daily_rate", "days_late"}
    assert set(CALC_FUNCTIONS["late_penalty"].optional) == {"final_amount_excl_vat"}


@pytest.mark.parametrize("facts", [[""], ["  "], ["\t\n"], ["ok", " "], []])
def test_blank_fact_refused(facts: list[str]) -> None:
    with pytest.raises(ValidationError):
        EvalSet.model_validate(_header("dalila", "fact_exact", [{**FACT, "required_facts": facts}]))


def test_context_render_one_line_per_fact() -> None:
    ctx = Context.model_validate({"label": "Zone fictive A", "facts": {"lot": "TEST-001", "surface": 120, "etage": 3}})
    assert ctx.render() == "lot: TEST-001\nsurface: 120\netage: 3"
    # file order, not alphabetical
    ctx = Context.model_validate({"label": "x", "facts": {"z": 1, "a": 2}})
    assert ctx.render() == "z: 1\na: 2"
    with pytest.raises(ValidationError):
        Context.model_validate({"label": "x", "facts": {"a": True}})
    with pytest.raises(ValidationError):
        Context.model_validate({"label": "x", "facts": {"a": 1.5}})


def test_verified_legal_needs_version() -> None:
    with pytest.raises(ValidationError, match="expected_version"):
        LegalItem.model_validate({**LEGAL, "expected_version": None})
    assert LegalItem.model_validate(
        {**LEGAL, "expected_version": None, "expectation_status": "to_confirm"}
    )


def test_citation_item_needs_article() -> None:
    with pytest.raises(ValidationError, match="expected_article"):
        LegalItem.model_validate({**LEGAL, "expected_article": None})
    with pytest.raises(ValidationError, match="expected_text_id"):
        LegalItem.model_validate({**LEGAL, "expected_text_id": None})
    abstain = {
        "id": "fr.002",
        "language": "ar",
        "question": "؟",
        "expect": "abstain",
        "expectation_status": "to_confirm",
        "source_path": "data/rassed/rules/rules_draft.yaml",
        "source_ref": "R-001",
    }
    assert LegalItem.model_validate(abstain).expect == "abstain"
    assert LegalItem.model_validate({**abstain, "language": "en"}).language == "en"
    with pytest.raises(ValidationError):
        LegalItem.model_validate({**abstain, "language": "de"})


def _entry(code: str, kind: str = "language", variant_of: str | None = None) -> LanguageEntry:
    return LanguageEntry(
        code=code, name_fr=code, script="Latn", direction="ltr", kind=kind, variant_of=variant_of
    )


def test_language_registry_rules() -> None:
    langs = [_entry(f"l{i}") for i in range(8)]
    check_language_registry(langs)
    check_language_registry([*langs, _entry("l0-Latn", "script_variant", "l0")])
    with pytest.raises(ValueError, match="exactement 8"):
        check_language_registry(langs[:7])
    with pytest.raises(ValueError, match="exactement 8"):
        check_language_registry([*langs, _entry("l8")])
    with pytest.raises(ValueError, match="variant_of"):
        check_language_registry([*langs, _entry("x-Latn", "script_variant", "zz")])
    with pytest.raises(ValueError, match="variant_of"):
        check_language_registry([*langs[:7], _entry("l7", "language", "l0")])
    with pytest.raises(ValueError, match="double"):
        check_language_registry([*langs, _entry("l0")])


def test_no_answer_needs_a_short_absent_topic() -> None:
    without = {k: v for k, v in NO_ANSWER.items() if k != "absent_topic"}
    with pytest.raises(ValidationError, match="absent_topic"):
        EvalSet.model_validate(_header("dalila", "no_answer", [without]))
    for bad in ("", "Prix du lot", "prix-lot", "prix__lot", "_prix"):
        with pytest.raises(ValidationError, match="absent_topic"):
            EvalSet.model_validate(_header("dalila", "no_answer", [{**NO_ANSWER, "absent_topic": bad}]))
    ok = EvalSet.model_validate(_header("dalila", "no_answer", [NO_ANSWER]))
    assert ok.items[0].absent_topic == "prix_lot"


def test_calc_item_status_defaults_to_verified_and_accepts_to_confirm() -> None:
    item = MINIMAL[("rassed", "calculation")]
    assert EvalSet.model_validate(_header("rassed", "calculation", [item])).items[0].expectation_status == "verified"
    flagged = {**item, "expectation_status": "to_confirm"}
    assert EvalSet.model_validate(_header("rassed", "calculation", [flagged])).items[0].expectation_status == "to_confirm"
    with pytest.raises(ValidationError):
        EvalSet.model_validate(_header("rassed", "calculation", [{**item, "expectation_status": "maybe"}]))
