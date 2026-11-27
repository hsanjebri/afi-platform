import json
from fractions import Fraction
from pathlib import Path

import pytest

from app.evaluation.adapters import RulesCalculationAdapter, SelfTestAdapter
from app.evaluation.models import (
    CalcExpected,
    CalcItem,
    Citation,
    Context,
    Corpus,
    EvalSet,
    LanguageEntry,
    LegalItem,
    SystemAnswer,
)
from app.evaluation.runner import render_json, render_text, run, score_item


def lang(code, script="Latn", kind="language", variant_of=None):
    return LanguageEntry(
        code=code, name_fr=code, script=script, direction="ltr",
        kind=kind, variant_of=variant_of,
    )


def make_set(set_id, product, task, items, status="active", **extra):
    return EvalSet.model_validate(
        {
            "format": "afi-eval/1", "set_id": set_id, "version": "1.0.0", "product": product,
            "task": task, "status": status, "synthetic": True, "description": "jeu de test",
            "items": items, **extra,
        }
    )


def fact(item_id, language="fr", facts=("120",)):
    return {"id": item_id, "language": language, "question": "q", "context_ref": "w1",
            "required_facts": list(facts)}


def legal(item_id, status="to_confirm", expect="citation", article="72", text_id="decret_2014_1039"):
    item = {"id": item_id, "language": "fr", "question": "q", "expect": expect,
            "expectation_status": status, "source_path": "x", "source_ref": "y"}
    if expect == "citation":
        item.update(expected_text_id=text_id, expected_article=article, expected_version="1.0.0" if status == "verified" else None)
    return item


def calc(item_id, function="days_left", inputs=None, expected=None):
    return {
        "id": item_id, "function": function, "note": "n",
        "inputs": inputs or {"deadline": "2026-05-16", "as_of": "2026-01-15"},
        "expected": expected or {"value": 121},
    }


WORLD = {"w1": Context(label="monde", facts={"lot": "TEST-LOT-1", "delai": 120})}
LANGS = (lang("fr"), lang("ar", "Arab"), lang("x", "Arab"), lang("x-Latn", kind="script_variant", variant_of="x"))
TARGET = {"metric": "accuracy", "value": "0.80", "status": "to_confirm"}


class Stub:
    kind = "product"

    def __init__(self, tasks, make, name="stub (produit)"):
        self.tasks, self.make, self.name = set(tasks), make, name

    def supports(self, task):
        return task in self.tasks

    def answer(self, eval_set, item, corpus):
        return self.make(eval_set, item)


def corpus_of(*sets, languages=LANGS):
    return Corpus(root=Path("."), languages=languages, world=WORLD, sets=tuple(sets))


def zero():
    return SelfTestAdapter(Fraction(0))


def test_scoring_rules_per_task():
    fact_set = make_set("d.fact", "dalila", "fact_exact", [fact("a")])
    item = fact_set.items[0]
    assert score_item(fact_set, item, SystemAnswer(text="delai: 120")).passed is True
    assert score_item(fact_set, item, SystemAnswer(text="delai: 120.5")).passed is False
    assert score_item(fact_set, item, SystemAnswer(text="delai: 120", abstained=True)).passed is False
    assert score_item(fact_set, item, SystemAnswer(text=None)).passed is False
    noans = make_set("d.no", "dalila", "no_answer", [
        {"id": "n", "language": "fr", "question": "q", "context_ref": "w1", "reason": "r", "absent_topic": "sujet"}])
    assert score_item(noans, noans.items[0], SystemAnswer(abstained=True)).passed is True
    assert score_item(noans, noans.items[0], SystemAnswer(text="x")).passed is False
    leg = make_set("r.leg", "rassed", "legal_citation", [legal("c"), legal("a", expect="abstain")])
    cited = SystemAnswer(citations=[Citation(text_id="decret_2014_1039", article="Article 72")])
    assert score_item(leg, leg.items[0], cited).passed is True
    assert score_item(leg, leg.items[0], SystemAnswer(abstained=True)).passed is False
    assert score_item(leg, leg.items[0], SystemAnswer(
        citations=[Citation(text_id="decret_2014_1039", article=None)])).passed is False
    assert score_item(leg, leg.items[1], SystemAnswer(abstained=True)).passed is True
    assert score_item(leg, leg.items[1], cited).passed is False
    speech = make_set("d.sp", "dalila", "speech_transcription", [
        {"id": "s", "language": "fr", "reference": "un deux trois"}])
    outcome = score_item(speech, speech.items[0], SystemAnswer(transcript="un trois"))
    assert (outcome.passed, outcome.edits, outcome.ref_words) == (None, 1, 3)


def test_calculation_exact_match_including_decimal_places():
    cs = make_set("r.calc", "rassed", "calculation", [
        calc("p", "late_penalty",
             {"amount_excl_vat": "120000", "daily_rate": "1/1000", "days_late": 10},
             {"value": "1200.000"})])
    item = cs.items[0]
    assert score_item(cs, item, SystemAnswer(value="1200.000")).passed is True
    assert score_item(cs, item, SystemAnswer(value="1200.0")).passed is False
    assert score_item(cs, item, SystemAnswer(value="1200")).passed is False


def test_calculation_false_does_not_match_zero():
    cs = make_set("r.calc", "rassed", "calculation", [calc("a")])
    base = cs.items[0]
    item = CalcItem.model_construct(
        id="a", function="days_left", inputs={}, note="n", expected=CalcExpected.model_construct(
            value=False, error=None, status=None, flags_include=[], details={}))
    assert score_item(cs, item, SystemAnswer(value=0)).passed is False
    assert score_item(cs, item, SystemAnswer(value=False)).passed is True
    capped = CalcItem.model_construct(
        id="a", function="days_left", inputs={}, note="n", expected=CalcExpected.model_construct(
            value=1, error=None, status=None, flags_include=[], details={"capped": False}))
    assert score_item(cs, capped, SystemAnswer(value=1, details={"capped": 0})).passed is False
    assert score_item(cs, capped, SystemAnswer(value=1, details={"capped": False})).passed is True
    one = CalcItem.model_construct(
        id="a", function="days_left", inputs={}, note="n", expected=CalcExpected.model_construct(
            value=1, error=None, status=None, flags_include=[], details={"evaluation_days": 1}))
    assert score_item(cs, one, SystemAnswer(value=1, details={"evaluation_days": True})).passed is False
    assert base.id == "a"


def test_legal_citation_needs_expected_text():
    leg = make_set("r.leg", "rassed", "legal_citation", [legal("c")])
    item = leg.items[0]
    other = SystemAnswer(citations=[Citation(text_id="autre_texte", article="72")])
    right = SystemAnswer(citations=[Citation(text_id="decret_2014_1039", article="72")])
    assert score_item(leg, item, other).passed is False
    assert score_item(leg, item, right).passed is True
    assert score_item(leg, item, SystemAnswer(citations=[Citation(article="72")])).passed is False
    no_text = LegalItem.model_construct(
        id="c", language="fr", question="q", expect="citation", expected_text_id=None,
        expected_article="72", expected_version=None, expectation_status="to_confirm",
        source_path="x", source_ref="y")
    assert score_item(leg, no_text, right).passed is False
    assert score_item(leg, no_text, SystemAnswer(citations=[Citation(article="72")])).passed is False


def test_calculation_flags_subset_and_details_subset():
    cs = make_set("r.calc", "rassed", "calculation", [calc("a", expected={
        "value": 121, "status": "active", "flags_include": ["f1"], "details": {"k": "v"}})])
    item = cs.items[0]
    ok = dict(value=121, status="active", flags=["f1", "extra"], details={"k": "v", "more": 1})
    assert score_item(cs, item, SystemAnswer(**ok)).passed is True
    assert score_item(cs, item, SystemAnswer(**{**ok, "flags": ["extra"]})).passed is False
    assert score_item(cs, item, SystemAnswer(**{**ok, "details": {"more": 1}})).passed is False
    assert score_item(cs, item, SystemAnswer(**{**ok, "details": {"k": "w"}})).passed is False
    assert score_item(cs, item, SystemAnswer(**{**ok, "status": "to_confirm"})).passed is False
    assert score_item(cs, item, SystemAnswer(**{**ok, "error": "ValueError"})).passed is False


def test_expected_error_passes_only_on_same_class():
    cs = make_set("r.calc", "rassed", "calculation", [calc("e", expected={"error": "ValueError"})])
    item = cs.items[0]
    assert score_item(cs, item, SystemAnswer(error="ValueError")).passed is True
    assert score_item(cs, item, SystemAnswer(error="KeyError")).passed is False
    assert score_item(cs, item, SystemAnswer(value=121)).passed is False


def test_adapter_exception_fails_item_not_run():
    def boom(eval_set, item):
        if item.id == "bad":
            raise RuntimeError("panne")
        return SystemAnswer(text="delai: 120")

    fs = make_set("d.fact", "dalila", "fact_exact", [fact("bad"), fact("good")])
    report = run(corpus_of(fs), mode="auto", self_test=zero(), product_adapters=[Stub(["fact_exact"], boom)])
    row = report.rows[0]
    assert (row.n, row.passed) == (2, 1)
    assert [(f.item_id, f.error) for f in report.failures] == [("bad", "RuntimeError")]
    assert "bad (RuntimeError)" in render_text(report, failures=True)
    assert [(f.system, f.system_kind) for f in report.failures] == [("stub (produit)", "product")]
    assert "(auto-test)" not in render_text(report, failures=True)


def test_failures_carry_system_and_kind_in_text_and_json():
    fs = make_set("d.fact", "dalila", "fact_exact", [fact("a"), fact("b")])
    report = run(corpus_of(fs), mode="self-test", self_test=SelfTestAdapter(Fraction(1), seed=0),
                 product_adapters=[])
    assert [(f.system, f.system_kind) for f in report.failures] == [("auto-test (simulé)", "self_test")] * 2
    lines = render_text(report, failures=True).splitlines()
    assert "    a (auto-test)" in lines and "    b (auto-test)" in lines
    entries = json.loads(render_json(report))["failures"]
    assert len(entries) == 2
    assert all(e["system"] == "auto-test (simulé)" and e["system_kind"] == "self_test" for e in entries)


def one_of_each():
    return corpus_of(
        make_set("d.fact", "dalila", "fact_exact", [fact("a")], target=TARGET),
        make_set("r.leg", "rassed", "legal_citation", [legal("c")]),
    )


def test_self_test_rows_are_labelled():
    report = run(one_of_each(), mode="self-test", self_test=zero(), product_adapters=[])
    assert all(r.system == "auto-test (simulé)" and r.system_kind == "self_test" for r in report.rows)
    text = render_text(report)
    assert "auto-test (simulé)" in text
    assert "AUTO-TEST : les lignes « auto-test (simulé) »" in text
    assert "taux d'erreur 0,0 %, graine 0" in text
    product = Stub(["fact_exact", "legal_citation"], lambda s, i: SystemAnswer(abstained=True))
    only_product = run(one_of_each(), mode="auto", self_test=zero(), product_adapters=[product])
    assert "AUTO-TEST" not in render_text(only_product)


def test_json_labels_every_self_test_row_and_total():
    report = run(one_of_each(), mode="self-test", self_test=zero(), product_adapters=[])
    data = json.loads(render_json(report))
    assert data["rows"] and data["task_totals"] and data["language_totals"]
    for entry in data["rows"] + data["task_totals"] + data["language_totals"]:
        assert entry["system"] == "auto-test (simulé)"
        assert entry["system_kind"] == "self_test"


def test_language_totals_keep_product_and_self_test_apart():
    cs = corpus_of(
        make_set("d.fact", "dalila", "fact_exact", [fact("a")]),
        make_set("r.leg", "rassed", "legal_citation", [legal("c")]),
    )
    product = Stub(["legal_citation"], lambda s, i: SystemAnswer(abstained=True))
    report = run(cs, mode="auto", self_test=zero(), product_adapters=[product])
    french = [t for t in report.language_totals if t.language == "fr"]
    assert [(t.system_kind, t.system, t.n, t.passed) for t in french] == [
        ("product", "stub (produit)", 1, 0),
        ("self_test", "auto-test (simulé)", 1, 1),
    ]
    entries = json.loads(render_json(report))["language_totals"]
    assert [e["system_kind"] for e in entries if e["language"] == "fr"] == ["product", "self_test"]


def test_totals_never_mix_self_test_and_product():
    cs = corpus_of(
        make_set("r.calc", "rassed", "calculation", [calc("a")]),
        make_set("r.leg", "rassed", "legal_citation", [legal("c")]),
        make_set("d.fact", "dalila", "fact_exact", [fact("a")]),
    )
    report = run(cs, mode="auto", self_test=zero(), product_adapters=[RulesCalculationAdapter()])
    kinds = {(t.task, t.system_kind) for t in report.task_totals}
    assert kinds == {("calculation", "product"), ("legal_citation", "self_test"), ("fact_exact", "self_test")}
    for total in report.language_totals:
        assert total.system_kind == "self_test"  # the product row has no language
    same_task = corpus_of(
        make_set("r.leg1", "rassed", "legal_citation", [legal("c")]),
    )
    product = Stub(["legal_citation"], lambda s, i: SystemAnswer(abstained=True))
    mixed = run(same_task, mode="auto", self_test=zero(), product_adapters=[product])
    selft = run(same_task, mode="self-test", self_test=zero(), product_adapters=[product])
    assert (mixed.task_totals[0].system_kind, selft.task_totals[0].system_kind) == ("product", "self_test")
    assert mixed.task_totals[0].passed == 0 and selft.task_totals[0].passed == 1


def test_to_confirm_count_reported():
    ls = make_set("r.leg", "rassed", "legal_citation", [
        legal("a", status="to_confirm"), legal("b", status="verified"), legal("c", status="to_confirm")])
    report = run(corpus_of(ls), mode="self-test", self_test=zero(), product_adapters=[])
    assert report.rows[0].to_confirm == 2
    assert report.rows[0].n == 3


def test_calculation_to_confirm_items_are_counted():
    items = [calc("a"), {**calc("b"), "expectation_status": "to_confirm"},
             {**calc("c"), "expectation_status": "to_confirm"}]
    cs = make_set("r.calc", "rassed", "calculation", items)
    report = run(corpus_of(cs), mode="auto", self_test=zero(), product_adapters=[RulesCalculationAdapter()])
    assert (report.rows[0].n, report.rows[0].to_confirm) == (3, 2)
    assert json.loads(render_json(report))["rows"][0]["to_confirm"] == 2
    line = [ln for ln in render_text(report).splitlines() if ln.startswith("rassed") and " calculation " in ln][0]
    assert line.split(" | ")[-1].strip() == "2"


def test_target_shown_with_to_confirm_marker():
    report = run(one_of_each(), mode="self-test", self_test=zero(), product_adapters=[])
    text = render_text(report)
    assert "80,0 % (à confirmer) — non mesuré" in text


def test_target_not_marked_unmeasured_for_a_product_row():
    cs = corpus_of(make_set("d.fact", "dalila", "fact_exact", [fact("a")], target=TARGET))
    product = Stub(["fact_exact"], lambda s, i: SystemAnswer(text="delai: 120"))
    text = render_text(run(cs, mode="auto", self_test=zero(), product_adapters=[product]))
    assert "80,0 % (à confirmer)" in text
    assert "non mesuré" not in text


def test_pending_set_shown_not_scored():
    pending = make_set("d.sp", "dalila", "speech_transcription", [], status="pending")
    report = run(corpus_of(pending), mode="self-test", self_test=zero(), product_adapters=[])
    assert report.rows == () and len(report.pending) == 1
    assert "en attente (0 éléments)" in render_text(report)


def test_row_order_independent_of_set_order():
    sets = [
        make_set("r.calc", "rassed", "calculation", [calc("a")]),
        make_set("d.no", "dalila", "no_answer", [
            {"id": "n", "language": "ar", "question": "q", "context_ref": "w1", "reason": "r", "absent_topic": "sujet"}]),
        make_set("d.fact.ar", "dalila", "fact_exact", [fact("a", "ar")]),
        make_set("d.fact.fr", "dalila", "fact_exact", [fact("a", "fr")]),
        make_set("r.leg", "rassed", "legal_citation", [legal("c")]),
    ]
    first = run(corpus_of(*sets), mode="self-test", self_test=SelfTestAdapter(Fraction(1, 2)), product_adapters=[])
    second = run(corpus_of(*reversed(sets)), mode="self-test", self_test=SelfTestAdapter(Fraction(1, 2)),
                 product_adapters=[])
    assert render_text(first, failures=True) == render_text(second, failures=True)
    assert render_json(first) == render_json(second)
    keys = [(r.product, r.task, r.language) for r in first.rows]
    assert keys == [
        ("dalila", "fact_exact", "fr"), ("dalila", "fact_exact", "ar"), ("dalila", "no_answer", "ar"),
        ("rassed", "legal_citation", "fr"), ("rassed", "calculation", None),
    ]


def test_script_variant_rolls_up_into_its_language():
    cs = corpus_of(
        make_set("d.fact.x", "dalila", "fact_exact", [fact("a", "x"), fact("b", "x")]),
        make_set("d.fact.xl", "dalila", "fact_exact", [fact("a", "x-Latn")]),
    )
    report = run(cs, mode="self-test", self_test=zero(), product_adapters=[])
    assert [r.label for r in report.rows] == ["x (arabe)", "x-Latn (x, arabizi)"]
    assert len(report.language_totals) == 1
    total = report.language_totals[0]
    assert (total.language, total.n) == ("x", 3)
    assert [(v.code, v.n) for v in total.varieties] == [("x", 2), ("x-Latn", 1)]
    assert (report.languages, report.varieties) == (3, 4)
    text = render_text(report)
    assert "3 langues, 4 variétés" in text
    assert "  dont x (Arab)" in text and "  dont x-Latn (Latn)" in text


def test_unknown_language_raises():
    cs = corpus_of(make_set("d.fact", "dalila", "fact_exact", [fact("a", "zz")]))
    with pytest.raises(ValueError):
        run(cs, mode="self-test", self_test=zero(), product_adapters=[])


def test_speech_row_shows_wer(tmp_path):
    ss = make_set("d.sp", "dalila", "speech_transcription", [
        {"id": "s1", "language": "fr", "reference": "un deux trois quatre"},
        {"id": "s2", "language": "fr", "reference": "cinq six"}],
        target={"metric": "wer", "value": "0.15", "status": "to_confirm"})
    hyp = {"s1": "un deux trois", "s2": "cinq six"}
    stub = Stub(["speech_transcription"], lambda s, i: SystemAnswer(transcript=hyp[i.id]), name="asr (produit)")
    cs = Corpus(root=tmp_path, languages=LANGS, world=WORLD, sets=(ss,))
    report = run(cs, mode="auto", self_test=zero(), product_adapters=[stub])
    row = report.rows[0]
    assert (row.edits, row.ref_words, row.passed) == (1, 6, None)
    text = render_text(report)
    assert "WER 16,7 %" in text and "WER 15,0 % (à confirmer)" in text


def test_auto_mode_uses_product_adapter_for_calculation_only():
    cs = corpus_of(
        make_set("r.calc", "rassed", "calculation", [calc("a")]),
        make_set("r.leg", "rassed", "legal_citation", [legal("c")]),
    )
    report = run(cs, mode="auto", self_test=zero(), product_adapters=[RulesCalculationAdapter()])
    by_task = {r.task: r for r in report.rows}
    assert by_task["calculation"].system == "proc_rules (produit)" and by_task["calculation"].passed == 1
    assert by_task["legal_citation"].system == "auto-test (simulé)"
    forced = run(cs, mode="self-test", self_test=zero(), product_adapters=[RulesCalculationAdapter()])
    assert {r.system for r in forced.rows} == {"auto-test (simulé)"}


def test_json_has_no_timestamp_and_sorted_keys():
    report = run(one_of_each(), mode="self-test", self_test=SelfTestAdapter(Fraction(1, 5), seed=4),
                 product_adapters=[])
    raw = render_json(report)
    data = json.loads(raw)
    assert list(data) == sorted(data)
    assert raw == json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2) + "\n"
    assert not any(word in raw.lower() for word in ("timestamp", "generated", "date"))
    assert data["self_test"] == {"present": True, "error_rate": "0.2000", "seed": 4}
    assert isinstance(data["rows"][0]["score"], str)
    assert render_json(report) == raw
