"""Tests du chargeur validant : tous les jeux sont construits dans tmp_path."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from app.evaluation.loader import (
    SetValidationError,
    load_all,
    load_languages,
    load_set,
    load_world,
)
from app.evaluation.models import Corpus, LanguageEntry

_LANGS = [
    {"code": c, "name_fr": c, "script": "Latn", "direction": "ltr", "kind": "language", "variant_of": None}
    for c in ("fr", "ar", "en", "de", "tr", "aeb", "arq", "ayl")
]
_VARIANT = {
    "code": "aeb-Latn",
    "name_fr": "arabizi",
    "script": "Latn",
    "direction": "ltr",
    "kind": "script_variant",
    "variant_of": "aeb",
}
_WORLD = {
    "contexts": {
        "zone_x": {"label": "Zone X", "facts": {"lot": "TEST-X-01", "surface_m2": 2400, "prix": 85}}
    }
}


def _dump(path: Path, data: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


def _fact_item(**over: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": "fr.fact.01",
        "language": "fr",
        "question": "Quelle est la surface ?",
        "context_ref": "zone_x",
        "required_facts": ["2400"],
    }
    item.update(over)
    return item


def _set(set_id: str = "dalila.fact_exact.fr", task: str = "fact_exact", items=None, **over) -> dict:
    data: dict[str, Any] = {
        "format": "afi-eval/1",
        "set_id": set_id,
        "version": "1.0.0",
        "product": "dalila",
        "task": task,
        "status": "active",
        "synthetic": True,
        "description": "Jeu inventé.",
        "items": [_fact_item()] if items is None else items,
    }
    data.update(over)
    return data


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "eval"
    _dump(root / "languages.yaml", {"languages": _LANGS + [_VARIANT]})
    _dump(root / "worlds" / "dalila.yaml", _WORLD)
    _dump(root / "dalila" / "fact" / "fr.yaml", _set())
    return root


def _refused(root: Path, *needles: str) -> SetValidationError:
    with pytest.raises(SetValidationError) as info:
        load_all(root, repo_root=root.parent)
    for needle in needles:
        assert needle in str(info.value)
    return info.value


def _rewrite(root: Path, name: str, data: Any) -> None:
    _dump(root / "dalila" / "fact" / name, data)


def test_valid_tree_loads_sorted(tree: Path) -> None:
    _rewrite(tree, "b.yaml", _set("dalila.fact_exact.tr", items=[_fact_item(language="tr")]))
    _rewrite(tree, "a.yaml", _set("dalila.fact_exact.de", items=[_fact_item(language="de")]))
    corpus = load_all(tree, repo_root=tree.parent)
    assert isinstance(corpus, Corpus)
    assert [e.code for e in corpus.languages] == [e["code"] for e in _LANGS] + ["aeb-Latn"]
    assert [s.set_id for s in corpus.sets] == [
        "dalila.fact_exact.de",
        "dalila.fact_exact.fr",
        "dalila.fact_exact.tr",
    ]
    assert corpus.root == tree
    assert set(corpus.world) == {"zone_x"}
    again = load_all(tree, repo_root=tree.parent)
    assert [s.set_id for s in again.sets] == [s.set_id for s in corpus.sets]


@pytest.mark.parametrize("fact", ["...", "—"])
def test_punctuation_only_fact_refused(tree: Path, fact: str) -> None:
    _rewrite(tree, "fr.yaml", _set(items=[_fact_item(required_facts=[fact])]))
    _refused(tree, "fait attendu vide", "fr.fact.01")


def test_error_names_file_item_and_reason(tree: Path) -> None:
    _rewrite(tree, "bad.yaml", _set("dalila.fact_exact.bad", items=[_fact_item(id="fr.bad.07", question=3)]))
    error = _refused(tree, "dalila/fact/bad.yaml", "fr.bad.07")
    assert error.item_id == "fr.bad.07"
    assert str(error).startswith("dalila/fact/bad.yaml: fr.bad.07: ")
    assert error.reason


def test_header_error_says_en_tete(tree: Path) -> None:
    _rewrite(tree, "fr.yaml", _set(version="1"))
    error = _refused(tree, "dalila/fact/fr.yaml: en-tête: ")
    assert error.item_id is None


def test_yaml_syntax_error_refused(tree: Path) -> None:
    (tree / "dalila" / "fact" / "fr.yaml").write_text("items: [unclosed\n  - : :", encoding="utf-8")
    _refused(tree, "dalila/fact/fr.yaml", "YAML invalide")


def test_unknown_language_refused(tree: Path) -> None:
    _rewrite(tree, "fr.yaml", _set(items=[_fact_item(language="xx")]))
    _refused(tree, "langue inconnue", "fr.fact.01")


def test_registry_must_have_exactly_8_languages(tmp_path: Path) -> None:
    path = tmp_path / "languages.yaml"
    for entries in (_LANGS[:7], _LANGS + [{**_LANGS[0], "code": "es"}]):
        _dump(path, {"languages": entries})
        with pytest.raises(SetValidationError, match="exactement 8 langues"):
            load_languages(path)
    _dump(path, {"languages": _LANGS + [_VARIANT]})
    assert len(load_languages(path)) == 9


def test_script_variant_must_point_to_a_language(tmp_path: Path) -> None:
    path = tmp_path / "languages.yaml"
    variant_of_variant = {**_VARIANT, "code": "aeb-x", "variant_of": "aeb-Latn"}
    for bad in (
        {**_VARIANT, "variant_of": None},
        {**_VARIANT, "variant_of": "zz"},
        variant_of_variant,
    ):
        entries = _LANGS + [_VARIANT, bad] if bad is variant_of_variant else _LANGS + [bad]
        _dump(path, {"languages": entries})
        with pytest.raises(SetValidationError, match="doit désigner une langue"):
            load_languages(path)


def test_unknown_context_ref_refused(tree: Path) -> None:
    _rewrite(tree, "fr.yaml", _set(items=[_fact_item(context_ref="nulle_part")]))
    _refused(tree, "context_ref inconnu", "fr.fact.01")


def test_required_fact_absent_from_context_refused(tree: Path) -> None:
    _rewrite(tree, "fr.yaml", _set(items=[_fact_item(required_facts=["999"])]))
    _refused(tree, "absent du contexte", "fr.fact.01")


def _legal(**over: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": "fr.legal.01",
        "language": "fr",
        "question": "Quel article ?",
        "expect": "citation",
        "expected_text_id": "texte_inventé",
        "expected_article": "50",
        "expected_version": None,
        "expectation_status": "to_confirm",
        "source_path": "source.yaml",
        "source_ref": "regle",
    }
    item.update(over)
    return item


def _legal_set(*items: dict[str, Any]) -> dict[str, Any]:
    return _set("rassed.legal_citation.fr", "legal_citation", list(items), product="rassed")


def test_verified_legal_item_needs_version_and_existing_source(tmp_path: Path) -> None:
    (tmp_path / "source.yaml").write_text("regle: 1\n", encoding="utf-8")
    langs = [LanguageEntry(**e) for e in _LANGS]
    kwargs = {"languages": langs, "world": {}, "repo_root": tmp_path}
    ok = _dump(tmp_path / "ok.yaml", _legal_set(_legal(expectation_status="verified", expected_version="2014")))
    assert load_set(ok, **kwargs).items[0].expected_version == "2014"
    no_version = _dump(tmp_path / "nv.yaml", _legal_set(_legal(expectation_status="verified")))
    with pytest.raises(SetValidationError, match="expected_version"):
        load_set(no_version, **kwargs)
    no_source = _dump(
        tmp_path / "ns.yaml",
        _legal_set(_legal(expectation_status="verified", expected_version="2014", source_path="absent.yaml")),
    )
    with pytest.raises(SetValidationError, match="source_path"):
        load_set(no_source, **kwargs)


def test_missing_legal_source_path_refused(tree: Path) -> None:
    root = tree
    _dump(root / "rassed" / "legal" / "fr.yaml", _legal_set(_legal(source_path="nulle/part.yaml")))
    _refused(root, "source_path introuvable", "fr.legal.01")
    (root.parent / "source.yaml").write_text("regle: 1\n", encoding="utf-8")
    _dump(root / "rassed" / "legal" / "fr.yaml", _legal_set(_legal()))
    assert len(load_all(root, repo_root=root.parent).sets) == 2
    _dump(root / "rassed" / "legal" / "fr.yaml", _legal_set(_legal(source_path="../../etc/passwd")))
    _refused(root, "source_path introuvable")


@pytest.mark.parametrize(
    "text",
    ["écrire à jean@example.org", "tel +216 20 000 000", "code 12345678", "رقم ١٢٣٤٥٦٧٨", "۱۲۳۴۵۶۷۸"],
)
def test_personal_data_pattern_refused(tree: Path, text: str) -> None:
    _rewrite(tree, "fr.yaml", _set(items=[_fact_item(question=text)]))
    _refused(tree, "donnée personnelle", "fr.fact.01")
    _rewrite(tree, "fr.yaml", _set(description=text))
    _refused(tree, "donnée personnelle", "en-tête")
    _rewrite(tree, "fr.yaml", _set(items=[_fact_item(question="montant 123456 et 1234567")]))
    assert load_all(tree, repo_root=tree.parent).sets


@pytest.mark.parametrize("text", ["20 123 456", "20.123.456", "20-123-456", "2012 3456", "٢٠ ١٢٣ ٤٥٦"])
def test_grouped_phone_like_number_refused(tree: Path, text: str) -> None:
    _rewrite(tree, "fr.yaml", _set(items=[_fact_item(question=f"appeler {text}")]))
    _refused(tree, "donnée personnelle", "fr.fact.01")


def test_dates_and_short_groups_are_not_personal_data(tree: Path) -> None:
    question = "avant 2026-05-15 voir 12 34 56 et 1.5.2 puis 2400 m2"
    _rewrite(tree, "fr.yaml", _set(items=[_fact_item(question=question)]))
    assert load_all(tree, repo_root=tree.parent).sets


@pytest.mark.parametrize("text", ["jean@example.org", "+216 xx xx", "20 123 456"])
def test_personal_data_in_world_refused(tmp_path: Path, text: str) -> None:
    for where in ("label", "fact_value", "fact_name"):
        context: dict[str, Any] = {"label": "Zone X", "facts": {"lot": "TEST-X-01"}}
        if where == "label":
            context["label"] = text
        elif where == "fact_value":
            context["facts"]["contact"] = text
        else:
            context["facts"][text] = "x"
        path = _dump(tmp_path / f"{where}.yaml", {"contexts": {"zone_x": context}})
        with pytest.raises(SetValidationError, match="donnée personnelle") as info:
            load_world(path)
        assert "zone_x" in str(info.value)


def test_item_language_must_match_file_language(tree: Path) -> None:
    _rewrite(tree, "fr.yaml", _set(items=[_fact_item(language="en")]))
    error = _refused(tree, "fr.fact.01", "'en'", "'fr'", "fr.yaml")
    assert "langue" in error.reason
    # Case-insensitive: the arabizi variant is written aeb-latn in the set id.
    _rewrite(tree, "fr.yaml", _set("dalila.fact_exact.aeb-latn", items=[_fact_item(language="aeb-Latn")]))
    assert len(load_all(tree, repo_root=tree.parent).sets) == 1
    _rewrite(tree, "fr.yaml", _set("dalila.fact_exact.aeb-latn", items=[_fact_item(language="aeb")]))
    _refused(tree, "fr.fact.01", "langue")


def _calc(**over: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": "calc.01",
        "function": "legal_offer_validity",
        "inputs": {"opening": "2026-01-15"},
        "note": "15/01 + 120 jours",
        "expected": {"value": "2026-05-15"},
    }
    item.update(over)
    return item


def _calc_set(*items: dict[str, Any]) -> dict[str, Any]:
    return _set("rassed.calculation.x", "calculation", list(items), product="rassed")


def test_float_in_calculation_refused(tree: Path) -> None:
    item = _calc(
        function="late_penalty",
        inputs={"amount_excl_vat": 1200.5, "daily_rate": "1/3000", "days_late": 3},
        expected={"value": "1.200"},
    )
    _dump(tree / "rassed" / "calc.yaml", _calc_set(item))
    _refused(tree, "calc.01", "guillemets")


def test_unquoted_date_in_calculation_refused(tree: Path) -> None:
    (tree / "rassed").mkdir()
    (tree / "rassed" / "calc.yaml").write_text(
        "format: afi-eval/1\nset_id: rassed.calculation.x\nversion: '1.0.0'\nproduct: rassed\n"
        "task: calculation\nstatus: active\nsynthetic: true\ndescription: d\nitems:\n"
        "  - id: calc.01\n    function: legal_offer_validity\n    inputs: {opening: 2026-01-15}\n"
        "    note: n\n    expected: {value: '2026-05-15'}\n",
        encoding="utf-8",
    )
    _refused(tree, "date non citée", "calc.01")


def test_duplicate_set_id_across_files_refused(tree: Path) -> None:
    _rewrite(tree, "other.yaml", _set())
    _refused(tree, "set_id en double", "dalila/fact/other.yaml", "dalila/fact/fr.yaml")


def test_duplicate_item_id_refused(tree: Path) -> None:
    _rewrite(tree, "fr.yaml", _set(items=[_fact_item(), _fact_item()]))
    _refused(tree, "en double", "fr.fact.01")


def test_stray_yaml_under_sets_refused(tree: Path) -> None:
    _dump(tree / "rassed" / "notes.yaml", {"note": "pas un jeu"})
    _refused(tree, "rassed/notes.yaml", "format")
    _dump(tree / "rassed" / "notes.yaml", ["pas", "un", "mapping"])
    _refused(tree, "rassed/notes.yaml", "mapping")


def test_empty_root_refused(tree: Path) -> None:
    (tree / "dalila" / "fact" / "fr.yaml").unlink()
    _refused(tree, "aucun jeu trouvé")


def test_unicode_rtl_question_round_trips(tmp_path: Path) -> None:
    root = tmp_path / "eval"
    _dump(root / "languages.yaml", {"languages": _LANGS})
    world = {"contexts": {"zone_x": {"label": "منطقة", "facts": {"lot": "TEST-X-01", "surface_m2": 2400}}}}
    _dump(root / "worlds" / "dalila.yaml", world)
    question = "ما هي مساحة القطعة ؟ ‏"
    sets = _set("dalila.fact_exact.ar", items=[_fact_item(language="ar", question=question, required_facts=["2400"])])
    path = root / "dalila" / "ar.yaml"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xef\xbb\xbf" + yaml.safe_dump(sets, allow_unicode=True).encode("utf-8"))
    corpus = load_all(root, repo_root=tmp_path)
    assert corpus.sets[0].items[0].question == question
    assert corpus.world["zone_x"].label == "منطقة"


def test_world_refuses_decimals(tmp_path: Path) -> None:
    bad = {"contexts": {"z": {"label": "Z", "facts": {"prix": 1.5}}}}
    with pytest.raises(SetValidationError, match="nombre à virgule"):
        load_world(_dump(tmp_path / "w.yaml", bad))


def test_committed_files_load() -> None:
    from kernel.config import REPO_ROOT

    languages = load_languages(REPO_ROOT / "eval" / "languages.yaml")
    world = load_world(REPO_ROOT / "eval" / "worlds" / "dalila.yaml")
    assert len([e for e in languages if e.kind == "language"]) == 8
    assert world
    for name in ("rassed/calculation/rules.yaml", "rassed/legal_citation/fr.yaml", "rassed/legal_citation/ar.yaml"):
        loaded = load_set(REPO_ROOT / "eval" / name, languages=languages, world=world, repo_root=REPO_ROOT)
        assert loaded.items
