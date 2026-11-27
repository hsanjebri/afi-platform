import re
from collections import Counter

import yaml

from app.evaluation.__main__ import main
from app.evaluation.adapters import RulesCalculationAdapter, SelfTestAdapter
from app.evaluation.loader import load_all
from app.evaluation.models import CalcItem, Corpus, FactItem, LegalItem
from app.evaluation.normalize import fact_present, is_numeric_fact
from app.evaluation.runner import run
from kernel.config import REPO_ROOT

EVAL = REPO_ROOT / "eval"
CODES = ["fr", "ar", "en", "de", "tr", "aeb", "aeb-Latn", "arq", "ayl"]


def sets_of(corpus, product, task):
    return [s for s in corpus.sets if s.product == product and s.task == task]


def test_all_committed_sets_load():
    corpus = load_all()
    assert len(corpus.sets) == 22
    assert len({s.set_id for s in corpus.sets}) == 22


def test_counts_per_language_and_task():
    corpus = load_all()
    registry = {e.code: e for e in corpus.languages}
    assert sorted(registry) == sorted(CODES)
    assert "ary" not in registry
    assert [e.code for e in corpus.languages if e.kind == "language"].__len__() == 8
    variants = [e for e in corpus.languages if e.kind == "script_variant"]
    assert [(e.code, e.variant_of) for e in variants] == [("aeb-Latn", "aeb")]

    for task, expected in (("fact_exact", 8), ("no_answer", 5)):
        found = sets_of(corpus, "dalila", task)
        assert len(found) == 9
        per_code = {s.items[0].language: len(s.items) for s in found}
        assert per_code == {code: expected for code in CODES}
        assert all(s.status == "active" for s in found)
        for s in found:
            assert {i.language for i in s.items} == {s.items[0].language}
    assert sum(len(s.items) for s in sets_of(corpus, "dalila", "fact_exact")) == 72
    assert sum(len(s.items) for s in sets_of(corpus, "dalila", "no_answer")) == 45

    legal = sets_of(corpus, "rassed", "legal_citation")
    assert sorted((s.items[0].language, len(s.items)) for s in legal) == [("ar", 12), ("fr", 12)]
    calc = sets_of(corpus, "rassed", "calculation")
    assert [len(s.items) for s in calc] == [45]
    speech = sets_of(corpus, "dalila", "speech_transcription")
    assert [(s.status, len(s.items)) for s in speech] == [("pending", 0)]

    assert len(corpus.sets) == 22
    assert sum(len(s.items) for s in corpus.sets) == 186
    assert len(list((EVAL / "dalila").rglob("*.yaml")) + list((EVAL / "rassed").rglob("*.yaml"))) == 22


def test_language_table_counts_8_languages(capsys):
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "8 langues, 9 variétés" in out.splitlines()[0]
    table = out.split("\nPar langue\n", 1)[1].splitlines()[2:]
    rows = [[c.strip() for c in line.split("|")] for line in table if "|" in line]
    top = [r for r in rows if not r[0].startswith("dont ")]
    nested = [r for r in rows if r[0].startswith("dont ")]
    per_kind = Counter(r[1] for r in top)
    assert per_kind == {"auto-test (simulé)": 8}
    assert [r[0] for r in top] == ["fr", "ar", "en", "de", "tr", "aeb", "arq", "ayl"]
    assert [r[0] for r in nested] == ["dont aeb (Arab)", "dont aeb-Latn (Latn)"]
    assert not any(r[0].startswith("aeb-Latn") for r in top)
    index = rows.index(nested[0])
    assert rows[index - 1][0] == "aeb"


def test_calculation_set_passes_against_proc_rules():
    corpus = load_all()
    calc_sets = tuple(s for s in corpus.sets if s.task == "calculation")
    only = Corpus(root=corpus.root, languages=corpus.languages, world=corpus.world, sets=calc_sets)
    report = run(only, mode="auto", self_test=SelfTestAdapter(), product_adapters=(RulesCalculationAdapter(),))
    assert report.items == 45
    failing = [f"{f.item_id} ({f.error})" if f.error else f.item_id for f in report.failures]
    assert failing == []
    assert [(r.system_kind, r.n, r.passed) for r in report.rows] == [("product", 45, 45)]


def test_legal_expected_article_matches_rules_catalogue():
    corpus = load_all()
    catalogue = yaml.safe_load((REPO_ROOT / "data/rassed/rules/rules_draft.yaml").read_text(encoding="utf-8"))
    rules = {r["id"]: r for r in catalogue["deadlines"]} | catalogue
    checked = 0
    for s in sets_of(corpus, "rassed", "legal_citation"):
        for item in s.items:
            assert isinstance(item, LegalItem)
            if item.expect != "citation":
                continue
            entry = rules[item.source_ref]
            assert f"Art. {item.expected_article}" in entry["source"], item.id
            checked += 1
    assert checked == 20


def test_no_legal_item_is_verified_while_no_law_text_is_committed():
    corpus = load_all()
    for s in sets_of(corpus, "rassed", "legal_citation"):
        for item in s.items:
            if item.expect == "citation":
                assert item.expectation_status == "to_confirm", item.id
                assert item.expected_version is None, item.id
        assert s.target is not None and s.target.status == "to_confirm"


def test_default_command_prints_every_task(capsys):
    assert main([]) == 0
    out = capsys.readouterr().out
    for task in ("fact_exact", "no_answer", "speech_transcription", "legal_citation", "calculation"):
        assert task in out
    corpus = load_all()
    for entry in corpus.languages:
        assert entry.code in out
    assert "proc_rules (produit)" in out
    assert "auto-test (simulé)" in out
    assert "en attente" in out


def test_no_required_fact_is_given_away_by_its_question():
    # Exclusion: a lot id (non numeric fact) that the question itself names for a question ABOUT
    # that lot is not a giveaway (the answer must still restate it); only numeric facts are checked.
    corpus = load_all()
    checked = 0
    for s in sets_of(corpus, "dalila", "fact_exact"):
        for item in s.items:
            assert isinstance(item, FactItem)
            checked += 1
            for fact in item.required_facts:
                if not is_numeric_fact(fact):
                    continue
                assert not fact_present(fact, item.question), f"{item.id}: {fact!r} figure dans la question"
    assert checked == 72
