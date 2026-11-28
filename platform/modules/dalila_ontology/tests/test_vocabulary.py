import copy
import hashlib
from pathlib import Path

import pytest
import rdflib
import yaml
from rdflib import OWL, RDF
from rdflib.collection import Collection
from rdflib.compare import to_canonical_graph

from modules.dalila_ontology import vocabulary
from modules.dalila_ontology.contract import CLASSES, NAMESPACE, VARIETIES
from modules.dalila_ontology.vocabulary import VocabularyError, load_vocabulary, tbox_graph
from modules.dalila_tools import contract as tools

SHIPPED = Path(vocabulary.__file__).with_name("vocabulary") / "labels.yaml"


def _raw() -> dict:
    return copy.deepcopy(yaml.safe_load(SHIPPED.read_text(encoding="utf-8")))


def _load_raw(raw: dict, tmp_path: Path):
    path = tmp_path / "labels.yaml"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    return load_vocabulary(path)


def test_shipped_vocabulary_loads():
    vocab = load_vocabulary()
    assert len(vocab.classes) == 9
    assert vocab.individuals and vocab.properties


def test_every_class_has_pref_and_alt_in_every_variety():
    vocab = load_vocabulary()
    for name, entry in vocab.classes.items():
        for variety in VARIETIES:
            assert entry.pref[variety].strip(), (name, variety)
            assert entry.alt[variety], (name, variety)


def test_every_individual_has_pref_in_every_variety_and_alt_in_fr_ar_en_arabizi():
    for name, entry in load_vocabulary().individuals.items():
        for variety in VARIETIES:
            assert entry.pref[variety].strip(), (name, variety)
        for variety in ("fr", "ar", "en", "aeb-Latn"):
            assert entry.alt[variety], (name, variety)


def test_plot_words_are_labels_of_lot():
    lot = load_vocabulary().classes["Lot"]

    def has(variety: str, text: str) -> bool:
        return lot.pref.get(variety) == text or text in lot.alt.get(variety, [])

    assert has("fr", "terrain")
    assert has("en", "plot")
    assert has("ar", "أرض")
    assert has("aeb-Latn", "9at3a")


def test_one_curated_individual_per_tool_kind():
    individuals = load_vocabulary().individuals.values()
    kinds = sorted(e.tool_kind for e in individuals if e.tool_kind)
    assert kinds == sorted(set(tools.amenity_kinds().values()))


def test_one_service_individual_per_category():
    individuals = load_vocabulary().individuals.values()
    categories = sorted(e.service_category for e in individuals if e.service_category)
    assert categories == sorted(tools.service_categories())


def test_distance_kinds_are_infrastructure():
    individuals = load_vocabulary().individuals.values()
    infrastructure = {e.tool_kind for e in individuals if e.class_name == "Infrastructure"}
    for kind in tools.DISTANCE_KINDS:
        assert kind in infrastructure


def test_class_missing_alt_in_one_variety_rejected(tmp_path):
    raw = _raw()
    del raw["classes"]["Lot"]["alt"]["tr"]
    with pytest.raises(VocabularyError) as error:
        _load_raw(raw, tmp_path)
    assert error.value.key == "Lot" or "Lot" in str(error.value)
    assert error.value.rule == "alt_missing_in_a_variety"


def test_individual_missing_pref_in_one_variety_rejected(tmp_path):
    raw = _raw()
    del raw["individuals"]["port"]["pref"]["tr"]
    with pytest.raises(VocabularyError) as error:
        _load_raw(raw, tmp_path)
    assert error.value.rule == "pref_missing_in_a_variety"
    assert "port" in str(error.value)


@pytest.mark.parametrize("variety", ["fr", "ar", "en", "aeb-Latn"])
def test_individual_missing_alt_in_required_variety_rejected(tmp_path, variety):
    raw = _raw()
    del raw["individuals"]["port"]["alt"][variety]
    with pytest.raises(VocabularyError) as error:
        _load_raw(raw, tmp_path)
    assert error.value.rule == "alt_missing_in_fr_ar_en_arabizi"
    assert "port" in str(error.value)


def test_duplicate_alt_label_on_one_resource_and_variety_rejected(tmp_path):
    raw = _raw()
    raw["classes"]["Zone"]["alt"]["fr"].append("Zone  Industrielle")
    with pytest.raises(VocabularyError) as error:
        _load_raw(raw, tmp_path)
    assert error.value.rule == "duplicate_alt_label"
    assert "Zone" in str(error.value)


def test_two_pref_labels_same_language_rejected(tmp_path):
    raw = _raw()
    raw["classes"]["Zone"]["pref"]["fr"] = ["zone", "secteur géographique"]
    with pytest.raises(VocabularyError) as error:
        _load_raw(raw, tmp_path)
    assert error.value.rule == "two_pref_same_language"
    assert "Zone" in str(error.value)
    assert "secteur" not in str(error.value)


def test_pref_and_alt_same_label_rejected(tmp_path):
    raw = _raw()
    raw["classes"]["Zone"]["alt"]["fr"].append("ZONE")
    with pytest.raises(VocabularyError) as error:
        _load_raw(raw, tmp_path)
    assert error.value.rule == "pref_and_alt_same_label"


def test_same_normalized_label_on_two_resources_rejected(tmp_path):
    raw = _raw()
    raw["classes"]["Procedure"]["alt"]["fr"].append("Terrain")
    with pytest.raises(VocabularyError) as error:
        _load_raw(raw, tmp_path)
    assert error.value.rule == "same_normalized_label_on_two_resources"
    assert "Procedure" in str(error.value)
    assert "errain" not in str(error.value)


def test_unknown_variety_rejected(tmp_path):
    raw = _raw()
    raw["classes"]["Zone"]["alt"]["xx"] = ["zone x"]
    with pytest.raises(VocabularyError) as error:
        _load_raw(raw, tmp_path)
    assert error.value.rule == "unknown_variety"


def test_label_empty_after_normalization_rejected(tmp_path):
    raw = _raw()
    raw["classes"]["Zone"]["alt"]["fr"].append("'-.")
    with pytest.raises(VocabularyError) as error:
        _load_raw(raw, tmp_path)
    assert error.value.rule == "label_empty_after_normalization"


def test_tbox_parses_and_declares_nine_disjoint_classes():
    graph = tbox_graph()
    classes = {str(c) for c in graph.subjects(RDF.type, OWL.Class) if str(c).startswith(NAMESPACE)}
    assert classes == set(CLASSES)
    (node,) = graph.subjects(RDF.type, OWL.AllDisjointClasses)
    members = set(Collection(graph, graph.value(node, OWL.members)))
    assert {str(m) for m in members} == set(CLASSES)
    assert not any(graph.subjects(RDF.type, rdflib.URIRef(NAMESPACE + "Zone")))  # no individual


def test_tbox_canonical_hash_stable_across_parses():
    def digest() -> str:
        canonical = to_canonical_graph(tbox_graph())
        lines = sorted(canonical.serialize(format="nt").splitlines())
        return hashlib.sha256("\n".join(lines).encode()).hexdigest()

    assert digest() == digest()
