from rdflib import OWL, RDF, XSD, Literal, URIRef
from rdflib.namespace import SKOS

from modules.dalila_ontology.abox import AmenityFacts, ImportFacts, ZoneFacts
from modules.dalila_ontology.contract import INDIVIDUALS, NAMESPACE
from modules.dalila_ontology.graph import ONTOLOGY, build_graph
from modules.dalila_ontology.normalize import normalize_label
from modules.dalila_ontology.vocabulary import load_vocabulary, tbox_graph

VOCAB = load_vocabulary()
KINDS = {1: "airport", 2: "port", 6: "electricity"}
CATEGORIES = ("hospital", "bank")


def _zone(code=1, fr="Zone Fake Alpha", ar="منطقة وهمية", amenities=(), services=()):
    return ZoneFacts(code=code, name_fr=fr, name_ar=ar, amenities=tuple(amenities), service_categories=tuple(services))


def _facts(*zones, run="run-1"):
    return ImportFacts(zones=tuple(zones), source_import_run=run)


def _build(*zones, run="run-1", vocab=VOCAB):
    return build_graph(vocab, _facts(*zones, run=run), KINDS, CATEGORIES)


def _amenity(i, fr=None, ar=None):
    return AmenityFacts(amenity_id=i, label_fr=fr, label_ar=ar)


def test_zone_gets_code_and_fr_ar_labels():
    built = _build(_zone(7))
    node = URIRef(INDIVIDUALS + "zone/7")
    g = built.graph
    assert (node, RDF.type, URIRef(NAMESPACE + "Zone")) in g
    assert (node, RDF.type, OWL.NamedIndividual) in g
    assert (node, URIRef(NAMESPACE + "zoneCode"), Literal(7, datatype=XSD.integer)) in g
    assert (node, SKOS.prefLabel, Literal("Zone Fake Alpha", lang="fr")) in g
    assert (node, SKOS.prefLabel, Literal("منطقة وهمية", lang="ar")) in g
    assert (node, SKOS.hiddenLabel, Literal("zone fake alpha", lang="fr")) in g
    assert built.counts.zones == 1 and built.counts.labels_generated == 2 and built.counts.zones_unnamed == 0


def test_unnamed_zone_counted_and_kept():
    built = _build(_zone(3, fr=None, ar="  "), _zone(4, fr="---", ar=None))
    node = URIRef(INDIVIDUALS + "zone/3")
    assert (node, RDF.type, URIRef(NAMESPACE + "Zone")) in built.graph
    assert list(built.graph.objects(node, SKOS.prefLabel)) == []
    assert built.counts.zones_unnamed == 2  # a blank name and a name that normalizes to nothing
    assert built.counts.labels_skipped == 1  # only the "---" label counts as a skipped label
    assert built.counts.labels_generated == 0


def test_amenity_label_becomes_alt_label_of_kind():
    built = _build(_zone(1, amenities=[_amenity(1, fr="Aérodrome Fake Zéro", ar="مطار وهمي"),
                                        _amenity(6, fr="Courant Fake")]))
    airport = URIRef(INDIVIDUALS + "kind/airport")
    g = built.graph
    assert (airport, SKOS.altLabel, Literal("Aérodrome Fake Zéro", lang="fr")) in g
    assert (airport, SKOS.altLabel, Literal("مطار وهمي", lang="ar")) in g
    assert (airport, SKOS.hiddenLabel, Literal("aerodrome fake zero", lang="fr")) in g
    assert (airport, URIRef(NAMESPACE + "amenityId"), Literal(1, datatype=XSD.integer)) in g
    assert (URIRef(INDIVIDUALS + "zone/1"), URIRef(NAMESPACE + "hasInfrastructureInfo"), airport) in g
    assert (URIRef(INDIVIDUALS + "zone/1"), URIRef(NAMESPACE + "hasUtilityInfo"),
            URIRef(INDIVIDUALS + "kind/electricity")) in g
    assert built.counts.labels_generated == 4 + 1  # two zone names, three amenity labels


def test_same_input_same_version():
    a, b = _build(_zone(1), _zone(2, fr="Autre Fake")), _build(_zone(2, fr="Autre Fake"), _zone(1))
    assert a.version == b.version and len(a.version) == 64
    assert (ONTOLOGY, OWL.versionInfo, Literal(a.version)) in a.graph
    assert (ONTOLOGY, URIRef(NAMESPACE + "sourceImportRun"), Literal("run-1")) in a.graph


def test_reparsed_tbox_same_version():
    def bnodes(graph):
        return {n for t in graph for n in t if n.__class__.__name__ == "BNode"}

    assert bnodes(tbox_graph()).isdisjoint(bnodes(tbox_graph()))
    assert _build(_zone(1)).version == _build(_zone(1)).version


def test_one_label_changes_version():
    assert _build(_zone(1)).version != _build(_zone(1, fr="Zone Fake Beta")).version


def test_generated_label_conflicts_skipped():
    # 1. a zone name that normalizes like a curated label of any resource ("Électricité" is the electricity kind)
    curated_fr = VOCAB.individuals["electricity"].pref["fr"]
    built = _build(_zone(1, fr=curated_fr.upper(), ar=None))
    assert built.counts.labels_skipped == 1 and built.counts.labels_generated == 0
    assert list(built.graph.objects(URIRef(INDIVIDUALS + "zone/1"), SKOS.prefLabel)) == []
    # 2. an amenity label equal to a curated label of a different resource (airport label on the port kind)
    other = VOCAB.individuals["airport"].pref["en"]
    built = _build(_zone(1, fr=None, ar=None, amenities=[_amenity(2, fr=other)]))
    assert built.counts.labels_skipped == 1 and built.counts.labels_generated == 0
    # 3. an amenity label the target kind already has
    own = VOCAB.individuals["port"].pref["fr"]
    built = _build(_zone(1, fr=None, ar=None, amenities=[_amenity(2, fr=own)]))
    assert built.counts.labels_skipped == 1 and built.counts.labels_generated == 0
    assert (URIRef(INDIVIDUALS + "zone/1"), URIRef(NAMESPACE + "hasInfrastructureInfo"),
            URIRef(INDIVIDUALS + "kind/port")) in built.graph  # the link survives


def test_empty_import_builds_tbox_and_curated_only():
    built = build_graph(VOCAB, ImportFacts(zones=(), source_import_run=None), KINDS, CATEGORIES)
    g = built.graph
    assert not [s for s in g.subjects(RDF.type, URIRef(NAMESPACE + "Zone")) if isinstance(s, URIRef)
                and str(s).startswith(INDIVIDUALS)]
    assert (URIRef(NAMESPACE + "Lot"), SKOS.altLabel, Literal("plot", lang="en")) in g
    assert (URIRef(NAMESPACE + "Lot"), SKOS.prefLabel, Literal("9at3a", lang="aeb-Latn")) in g
    assert (URIRef(INDIVIDUALS + "kind/port"), RDF.type, URIRef(NAMESPACE + "Infrastructure")) in g
    assert (URIRef(INDIVIDUALS + "service/hospital"), RDF.type, URIRef(NAMESPACE + "Service")) in g
    assert list(g.objects(ONTOLOGY, URIRef(NAMESPACE + "sourceImportRun"))) == []
    assert (ONTOLOGY, OWL.versionInfo, Literal(built.version)) in g
    assert built.counts.zones == 0 and built.counts.triples == len(g)


def test_hidden_labels_are_normalized_forms():
    built = _build(_zone(1, fr="Électricité Fake  Zone", ar=None))
    g = built.graph
    for subject, _p, label in g.triples((None, SKOS.hiddenLabel, None)):
        sources = [o for p in (SKOS.prefLabel, SKOS.altLabel) for o in g.objects(subject, p)
                   if o.language == label.language and normalize_label(str(o)) == str(label)]
        assert sources, (subject, label)
        assert str(label) == normalize_label(str(label))
    node = URIRef(INDIVIDUALS + "zone/1")
    assert (node, SKOS.hiddenLabel, Literal("electricite fake zone", lang="fr")) in g
    # properties get no hidden label
    assert not list(g.objects(URIRef(NAMESPACE + "inZone"), SKOS.hiddenLabel))

