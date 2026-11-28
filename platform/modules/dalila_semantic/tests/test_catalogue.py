import pytest

from modules.dalila_ontology.contract import NAMESPACE, OntologyChanged
from modules.dalila_semantic import catalogue
from modules.dalila_semantic.tests.fakes import VERSION_A, VERSION_B, FakeOntology, concept, make_ports, version


@pytest.fixture(autouse=True)
def _fresh_cache():
    catalogue.reset()
    yield
    catalogue.reset()


def _ontology(**kwargs):
    lot = concept("Lot")
    port = concept("PortX", fr="port", kind="individual", class_iri=NAMESPACE + "Infrastructure")
    other = concept("Lot", fr="plot")
    return FakeOntology([(version(VERSION_A), [lot, port], {}), (version(VERSION_B), [other], {})], **kwargs)


def test_cache_hit_makes_no_concepts_call():
    ontology = _ontology()
    ports = make_ports(ontology=ontology)
    first = catalogue.get(version(VERSION_A), ports)
    second = catalogue.get(version(VERSION_A), ports)
    assert first is second
    assert set(first) == {NAMESPACE + "Lot", NAMESPACE + "PortX"}
    assert ontology.count("concepts") == 1


def test_version_change_between_reads_raises_and_caches_nothing():
    # call 1 is concepts(), call 2 is the second version() read: it already sees the new state
    ontology = _ontology(switch_after={2: 1})
    ports = make_ports(ontology=ontology)
    with pytest.raises(OntologyChanged):
        catalogue.get(version(VERSION_A), ports)
    ontology.switch_after = {}
    ontology.current = 0
    catalogue.get(version(VERSION_A), ports)
    assert ontology.count("concepts") == 2  # nothing was cached by the failed read


def test_unloaded_version_on_second_read_raises():
    ontology = FakeOntology([(version(VERSION_A), [], {}), (None, [], {})], switch_after={2: 1})
    with pytest.raises(OntologyChanged):
        catalogue.get(version(VERSION_A), make_ports(ontology=ontology))


def test_new_version_replaces_cached_one():
    ontology = _ontology()
    ports = make_ports(ontology=ontology)
    catalogue.get(version(VERSION_A), ports)
    ontology.current = 1
    fresh = catalogue.get(version(VERSION_B), ports)
    assert fresh[NAMESPACE + "Lot"].pref_labels == {"fr": "plot"}
    assert ontology.count("concepts") == 2
    catalogue.get(version(VERSION_B), ports)
    assert ontology.count("concepts") == 2


def test_label_and_class_name_helpers():
    both = concept("Lot", pref_labels={"fr": "terrain", "en": "plot"})
    assert catalogue.label_for(both, "en") == "plot"
    assert catalogue.label_for(both, "ar") == "terrain"
    assert catalogue.label_for(both, None) == "terrain"
    no_french = concept("Lot", pref_labels={"en": "b", "ar": "a"})
    assert catalogue.label_for(no_french, "de") == "a"
    only_alt = concept("Lot", fr=None, alt=[("zeta", "und"), ("beta", "en")])
    assert catalogue.label_for(only_alt, None) == "beta"
    assert catalogue.label_for(concept("Lot", fr=None), None) == "Lot"
    assert catalogue.class_name(both) == "Lot"
    port = concept("PortX", kind="individual", class_iri=NAMESPACE + "Infrastructure")
    assert catalogue.class_name(port) == "Infrastructure"
