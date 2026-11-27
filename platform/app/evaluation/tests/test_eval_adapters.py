from fractions import Fraction
from pathlib import Path

import pytest

from app.evaluation.adapters import RulesCalculationAdapter, SelfTestAdapter
from app.evaluation.models import (
    CalcItem,
    Context,
    Corpus,
    EvalSet,
    LanguageEntry,
    SystemAnswer,
)
from app.evaluation.runner import score_item


def lang(code, script="Latn", kind="language", variant_of=None):
    return LanguageEntry(
        code=code, name_fr=code, script=script, direction="ltr",
        kind=kind, variant_of=variant_of,
    )


def make_set(set_id, product, task, items, **extra):
    return EvalSet.model_validate(
        {
            "format": "afi-eval/1", "set_id": set_id, "version": "1.0.0", "product": product,
            "task": task, "status": "active", "synthetic": True, "description": "jeu de test",
            "items": items, **extra,
        }
    )


FACT = {
    "id": "fr.001", "language": "fr", "question": "Quel délai ?",
    "context_ref": "w1", "required_facts": ["120", "TEST-LOT-1"],
}
NOANS = {"id": "fr.002", "language": "fr", "question": "Qui ?", "context_ref": "w1", "reason": "absent", "absent_topic": "sujet"}
LEGAL = {
    "id": "l.001", "language": "fr", "question": "Quel article ?", "expect": "citation",
    "expected_text_id": "decret_2014_1039", "expected_article": "72", "expected_version": "1.0.0",
    "expectation_status": "to_confirm", "source_path": "x", "source_ref": "y",
}
LEGAL_ABSTAIN = {
    "id": "l.002", "language": "fr", "question": "Autre ?", "expect": "abstain",
    "expectation_status": "to_confirm", "source_path": "x", "source_ref": "y",
}
CALC = {
    "id": "c.001", "function": "days_left",
    "inputs": {"deadline": "2026-05-16", "as_of": "2026-01-15"}, "note": "n",
    "expected": {"value": 121, "status": "active", "flags_include": ["f"], "details": {"k": "v"}},
}
CALC_ERR = {
    "id": "c.002", "function": "late_penalty",
    "inputs": {"amount_excl_vat": "10", "daily_rate": "1/10", "days_late": -1}, "note": "n",
    "expected": {"error": "ValueError"},
}
SPEECH = {"id": "s.001", "language": "fr", "reference": "un deux trois quatre"}


def build_corpus():
    sets = (
        make_set("dalila.facts.fr", "dalila", "fact_exact", [FACT]),
        make_set("dalila.noanswer.fr", "dalila", "no_answer", [NOANS]),
        make_set("rassed.legal.fr", "rassed", "legal_citation", [LEGAL, LEGAL_ABSTAIN]),
        make_set("rassed.calc.x", "rassed", "calculation", [CALC, CALC_ERR]),
        make_set("dalila.speech.fr", "dalila", "speech_transcription", [SPEECH]),
    )
    world = {"w1": Context(label="monde", facts={"zone": "Zone fictive A", "lot": "TEST-LOT-1", "delai": 120})}
    return Corpus(root=Path("."), languages=(lang("fr"),), world=world, sets=sets)


def answers(adapter, corpus):
    return [(s, i, adapter.answer(s, i, corpus)) for s in corpus.sets for i in s.items]


def test_self_test_error_rate_zero_all_correct():
    corpus = build_corpus()
    for eval_set, item, answer in answers(SelfTestAdapter(Fraction(0)), corpus):
        outcome = score_item(eval_set, item, answer)
        assert outcome.passed in (True, None), item.id
        if eval_set.task == "speech_transcription":
            assert outcome.edits == 0 and outcome.ref_words == 4
        if eval_set.task == "legal_citation" and item.expect == "citation":
            assert answer.citations[0].text_id == "decret_2014_1039"
            assert answer.citations[0].version == "1.0.0"
    by_id = {i.id: a for _, i, a in answers(SelfTestAdapter(Fraction(0)), corpus)}
    assert by_id["c.002"].error == "ValueError"
    assert by_id["fr.001"].text == "zone: Zone fictive A\nlot: TEST-LOT-1\ndelai: 120"


def test_self_test_error_rate_one_all_wrong():
    corpus = build_corpus()
    for eval_set, item, answer in answers(SelfTestAdapter(Fraction(1)), corpus):
        outcome = score_item(eval_set, item, answer)
        if eval_set.task == "speech_transcription":
            assert outcome.edits == 1
        else:
            assert outcome.passed is False, item.id
    by_id = {i.id: a for _, i, a in answers(SelfTestAdapter(Fraction(1)), corpus)}
    assert "TEST-LOT" not in by_id["fr.001"].text and "120" not in by_id["fr.001"].text
    assert by_id["l.002"].citations[0].article == "0" and not by_id["l.002"].abstained
    assert by_id["c.001"].value == "__auto_test_wrong__"


def test_self_test_draw_is_stable():
    # sha256("0\x1fdalila.facts.fr\x1ffr.001")[:16] = 74eb30b1252aa118 -> 0.4567 of 2**64
    assert SelfTestAdapter(Fraction(1, 2), seed=0).is_wrong("dalila.facts.fr", "fr.001")
    assert not SelfTestAdapter(Fraction(9, 20), seed=0).is_wrong("dalila.facts.fr", "fr.001")
    # sha256("7\x1frassed.calculation.rules\x1fcalc.j120.01")[:16] = 0af93a1b57ed78b4 -> 0.0429
    assert SelfTestAdapter(Fraction(1, 20), seed=7).is_wrong("rassed.calculation.rules", "calc.j120.01")
    assert not SelfTestAdapter(Fraction(1, 100), seed=7).is_wrong("rassed.calculation.rules", "calc.j120.01")
    # sha256("3\x1fx.y\x1fi")[:16] = 76848cda98910a48 -> 0.4630
    assert SelfTestAdapter(Fraction(47, 100), seed=3).is_wrong("x.y", "i")
    assert not SelfTestAdapter(Fraction(46, 100), seed=3).is_wrong("x.y", "i")


@pytest.mark.parametrize("rate", [Fraction(-1, 10), Fraction(11, 10)])
def test_self_test_rate_out_of_range_raises(rate):
    with pytest.raises(ValueError):
        SelfTestAdapter(rate)


def calc_item(function, inputs, expected=None):
    return CalcItem.model_validate(
        {"id": "c.x", "function": function, "inputs": inputs, "note": "n",
         "expected": expected or {"error": "ValueError"}}
    )


def test_rules_adapter_converts_inputs_and_canonicalises():
    adapter = RulesCalculationAdapter()
    corpus = build_corpus()
    penalty = adapter.answer(
        corpus.sets[3],
        calc_item("late_penalty", {"amount_excl_vat": "120000", "daily_rate": "1/1000", "days_late": 10},
                  {"value": "1200.000"}),
        corpus,
    )
    assert penalty.value == "1200.000" and isinstance(penalty.value, str)
    assert penalty.details["capped"] is False
    milestones = adapter.answer(
        corpus.sets[3], calc_item(
            "j120_milestones", {"opening": "2026-01-15"},
            {"value": {"j60": "2026-03-17", "j120_minus_45": "2026-04-01",
                       "j90": "2026-04-16", "j120": "2026-05-16"}},
        ),
        corpus,
    )
    assert milestones.value == {
        "j60": "2026-03-17", "j120_minus_45": "2026-04-01", "j90": "2026-04-16", "j120": "2026-05-16",
    }


def test_rules_adapter_returns_error_class_name():
    adapter = RulesCalculationAdapter()
    corpus = build_corpus()
    item = calc_item("late_penalty", {"amount_excl_vat": "10", "daily_rate": "1/10", "days_late": -1})
    assert adapter.answer(corpus.sets[3], item, corpus).error == "ValueError"
    unknown = calc_item("deadline_for", {"rule_id": "no_such_rule", "trigger": "2026-01-10"})
    assert adapter.answer(corpus.sets[3], unknown, corpus).error == "KeyError"


def test_rules_adapter_supports_only_calculation():
    adapter = RulesCalculationAdapter()
    assert adapter.kind == "product" and adapter.name == "proc_rules (produit)"
    assert adapter.supports("calculation")
    for task in ("fact_exact", "no_answer", "speech_transcription", "legal_citation"):
        assert not adapter.supports(task)
