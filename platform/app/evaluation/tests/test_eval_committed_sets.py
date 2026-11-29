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
    assert len(corpus.sets) == 23
    assert len({s.set_id for s in corpus.sets}) == 23


def test_counts_per_language_and_task():
    corpus = load_all()
    registry = {e.code: e for e in corpus.languages}
    assert sorted(registry) == sorted(CODES)
    assert "ary" not in registry
    assert [e.code for e in corpus.languages if e.kind == "language"].__len__() == 8
    variants = [e for e in corpus.languages if e.kind == "script_variant"]
    assert [(e.code, e.variant_of) for e in variants] == [("aeb-Latn", "aeb")]

    for task, expected in (("fact_exact", 13), ("no_answer", 7)):
        found = sets_of(corpus, "dalila", task)
        assert len(found) == 9
        per_code = {s.items[0].language: len(s.items) for s in found}
        assert per_code == {code: expected for code in CODES}
        assert all(s.status == "active" for s in found)
        for s in found:
            assert {i.language for i in s.items} == {s.items[0].language}
    assert sum(len(s.items) for s in sets_of(corpus, "dalila", "fact_exact")) == 117
    assert sum(len(s.items) for s in sets_of(corpus, "dalila", "no_answer")) == 63

    legal = sets_of(corpus, "rassed", "legal_citation")
    assert sorted((s.items[0].language, len(s.items)) for s in legal) == [("ar", 12), ("en", 12), ("fr", 12)]
    calc = sets_of(corpus, "rassed", "calculation")
    assert [len(s.items) for s in calc] == [45]
    speech = sets_of(corpus, "dalila", "speech_transcription")
    assert [(s.status, len(s.items)) for s in speech] == [("pending", 0)]

    assert len(corpus.sets) == 23
    assert sum(len(s.items) for s in corpus.sets) == 261
    assert len(list((EVAL / "dalila").rglob("*.yaml")) + list((EVAL / "rassed").rglob("*.yaml"))) == 23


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
    assert checked == 30


def test_no_legal_item_is_verified_while_no_law_text_is_committed():
    corpus = load_all()
    for s in sets_of(corpus, "rassed", "legal_citation"):
        for item in s.items:
            if item.expect == "citation":
                assert item.expectation_status == "to_confirm", item.id
                assert item.expected_version is None, item.id
        assert s.target is not None and s.target.status == "to_confirm"


def test_rassed_english_line_printed(capsys):
    assert main([]) == 0
    out = capsys.readouterr().out
    cells = [[c.strip() for c in line.split("|")] for line in out.splitlines() if "|" in line]
    assert any(r[:4] == ["rassed", "legal_citation", "en", "auto-test (simulé)"] for r in cells)
    per_language = out.split("\nPar langue\n", 1)[1]
    assert any(
        line.split("|")[0].strip() == "en" and "auto-test (simulé)" in line
        for line in per_language.splitlines()
    )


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
    assert checked == 117


# Templates of the no-answer sets: context and declared absent topic, the same in every variety.
NO_ANSWER_TEMPLATES = {
    1: ("zone_alpha", "prix_lot_test_z_99"),
    2: ("zone_alpha", "tarif_electricite"),
    3: ("zone_epsilon", "acheteur_lot"),
    4: ("dossier_test", "date_prochaine_seance_commission"),
    5: ("zone_beta", "cout_raccordement_eau"),
    6: ("zone_alpha", "meteo_demain"),
    7: ("zone_beta", "incitation_installation"),
}
ARABIC_VARIETIES = {"ar", "aeb", "arq", "ayl"}
LATIN_VARIETIES = {"fr", "en", "de", "tr", "aeb-Latn"}
ARABIC_LETTERS = re.compile(r"[ء-يٱ-ۓ]")
LOT_ID = re.compile(r"TEST-[A-Z]-\d+")


def _number(item) -> int:
    return int(item.id.rsplit(".", 1)[1])


def test_no_answer_templates_are_pinned_and_their_topic_is_absent_from_the_world():
    corpus = load_all()
    found = sets_of(corpus, "dalila", "no_answer")
    assert len(found) == 9
    for s in found:
        assert [_number(i) for i in s.items] == [1, 2, 3, 4, 5, 6, 7], s.set_id
        for item in s.items:
            context_ref, topic = NO_ANSWER_TEMPLATES[_number(item)]
            assert (item.context_ref, item.absent_topic) == (context_ref, topic), item.id
            context = corpus.world[item.context_ref]
            assert item.absent_topic not in context.facts, item.id
    # The lot of N1 is invented and must not exist anywhere in the world.
    lot = "TEST-Z-99"
    for name, context in corpus.world.items():
        assert lot not in map(str, context.facts.values()), name


def test_question_script_matches_its_variety():
    corpus = load_all()
    seen = set()
    for task in ("fact_exact", "no_answer"):
        for s in sets_of(corpus, "dalila", task):
            for item in s.items:
                seen.add(item.language)
                has_arabic = bool(ARABIC_LETTERS.search(item.question))
                if item.language in ARABIC_VARIETIES:
                    assert has_arabic, f"{item.id} : aucune lettre arabe"
                else:
                    assert item.language in LATIN_VARIETIES
                    assert not has_arabic, f"{item.id} : lettre arabe dans une variété latine"
    assert seen == ARABIC_VARIETIES | LATIN_VARIETIES


def test_each_template_names_the_same_lots_in_every_variety():
    corpus = load_all()
    for task in ("fact_exact", "no_answer"):
        found = sets_of(corpus, "dalila", task)
        assert len(found) == 9
        lots: dict[int, dict[str, list[str]]] = {}
        for s in found:
            for item in s.items:
                lots.setdefault(_number(item), {})[item.language] = sorted(LOT_ID.findall(item.question))
        assert sorted(lots) == list(range(1, 1 + len(lots)))
        for number, per_language in lots.items():
            assert set(per_language) == set(CODES), (task, number)
            reference = per_language["fr"]
            for language, named in per_language.items():
                assert named == reference, f"{task} modèle {number} : {language} nomme {named}, fr {reference}"


def test_calculation_scenarios_resting_on_an_unstated_delay_are_to_confirm():
    corpus = load_all()
    (calc_set,) = sets_of(corpus, "rassed", "calculation")
    flagged = sorted(i.id for i in calc_set.items if i.expectation_status == "to_confirm")
    assert flagged == ["calc.alert.05", "calc.alert.06"]
    note = {i.id: i.note for i in calc_set.items}["calc.j120.01"]
    assert "+ 61, 76, 91 et 121" in note and "60" not in note


def test_command_counts_the_two_calculation_scenarios_to_confirm(capsys):
    assert main([]) == 0
    out = capsys.readouterr().out
    line = next(ln for ln in out.splitlines() if ln.startswith("rassed") and " calculation " in ln)
    cells = [c.strip() for c in line.split(" | ")]
    assert cells[3] == "proc_rules (produit)" and cells[-1] == "2"
