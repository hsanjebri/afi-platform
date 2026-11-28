import logging

import pytest
from pydantic import ValidationError

from modules.dalila_ontology.contract import NAMESPACE, StoreUnavailable
from modules.dalila_semantic import catalogue, mapping, textprep
from modules.dalila_semantic.contract import CONCEPT_COLLECTION, DECIDE_TASK, NONE_OPTION, InputRefused
from modules.dalila_semantic.tests.fakes import (
    FAKE_EMAIL, FAKE_PHONE, VERSION_A, VERSION_B, FakeDecider, FakeOntology, FakeRetrieval, FakeStateStore,
    concept, expanding_redact, failing_redact, hit, index_state, make_ports, match, normalize, version,
)
from modules.inference.contract import CallUsage, Decision, NoModelAvailable
from modules.retrieval.contract import DocumentRefused

VERSION_C = "c" * 64
_PORT_CLASS = NAMESPACE + "Infrastructure"


@pytest.fixture(autouse=True)
def _fresh_cache():
    catalogue.reset()
    yield
    catalogue.reset()


def decision(choice, probabilities):
    probabilities = {**probabilities, "(reste)": 1.0 - sum(probabilities.values())}
    return Decision(task=DECIDE_TASK, choice=choice, probabilities=probabilities,
                    usage=CallUsage(provider="ollama", model="fake", latency_ms=0, trace_id="fake-trace"))


def _lot():
    return concept("Lot", fr="terrain", alt=[("9at3a", "und"), ("plot", "en")])


def _port():
    return concept("PortMina", fr="port", kind="individual", class_iri=_PORT_CLASS, tool_kind="port",
                   alt=[("mina", "und")])


def _exact_map(*concepts_with_labels):
    result: dict = {}
    for item, labels in concepts_with_labels:
        for label in labels:
            result.setdefault(normalize(label), []).append(match(item))
    return result


def _ontology(items=None, exact=None, sha=VERSION_A):
    lot, port = _lot(), _port()
    items = items if items is not None else [lot, port]
    exact = exact if exact is not None else _exact_map((lot, ["9at3a", "terrain", "plot"]), (port, ["mina", "port"]))
    return FakeOntology([(version(sha), items, exact)])


def _ports(ontology=None, retrieval=None, decider=None, state="fresh", **kwargs):
    if state == "fresh":
        state = FakeStateStore(index_state(VERSION_A))
    return make_ports(ontology=ontology or _ontology(), retrieval=retrieval or FakeRetrieval(),
                      decider=decider or FakeDecider(), state=state, **kwargs)


def _map(text, ports, variety=None):
    return mapping.map_concepts(text, variety, ports)


def _all_model_text(retrieval, decider):
    parts = [query for query, *_ in retrieval.searches]
    for request in decider.requests:
        parts += [message.content for message in request.messages] + list(request.options)
    return "\n".join(parts)


def test_exact_arabizi_and_french_words():
    result = _map("9at3a près de mina", _ports())
    assert result.status == "ok" and result.version == VERSION_A
    assert [(m.iri, m.how, m.tool_kind) for m in result.matched] == [
        (NAMESPACE + "Lot", "exact", None), (NAMESPACE + "PortMina", "exact", "port")]
    assert result.matched[1].class_name == "Infrastructure" and result.matched[1].probability is None


def test_vowelled_arabic_and_decomposed_accent_match():
    ontology = _ontology()
    _map("أَرْض de aé́roport", _ports(ontology))
    looked_up = [arg for name, arg in ontology.calls if name == "match_label"]
    assert "أَرْض" in looked_up and "aé́roport" in looked_up
    assert not any(gram in ("أ", "ر", "ض", "ae") for gram in looked_up)


def test_multiword_label():
    two, three, four = concept("Two", fr="zone franche"), concept("Three", fr="port de mina"), concept("Four", fr="a b c d")
    exact = _exact_map((two, ["zone franche"]), (three, ["port de mina"]), (four, ["a b c d"]))
    ontology = _ontology([two, three, four], exact)
    result = _map("zone franche port de mina a b c d", _ports(ontology))
    assert {m.iri for m in result.matched} == {two.iri, three.iri}
    looked_up = [arg for name, arg in ontology.calls if name == "match_label"]
    assert "a b c d" not in looked_up and "a b c" in looked_up


def test_ngram_cap_boundary():
    base = [f"w{i}" for i in range(21)]
    sixty_four = " ".join(base + ["w0", "w5"])
    sixty_five = " ".join(base + ["w0", "zz"])
    assert len(textprep.ngrams(textprep.words(sixty_four), cap=10**6)[0]) == 64
    assert len(textprep.ngrams(textprep.words(sixty_five), cap=10**6)[0]) == 65
    ontology = _ontology()
    assert _map(sixty_four, _ports(ontology)).reasons == []
    assert ontology.count("match_label") == 64
    ontology = _ontology()
    result = _map(sixty_five, _ports(ontology))
    assert result.reasons == ["lookups_capped"] and result.status == "degraded"
    assert ontology.count("match_label") == 64


def test_text_length_boundary():
    assert _map("mot " * 500, _ports()).status == "ok"
    with pytest.raises(InputRefused) as too_long:
        _map("a" * 2001, _ports())
    assert too_long.value.reason == "too_long"
    with pytest.raises(InputRefused) as blank:
        _map("   \n", _ports())
    assert blank.value.reason == "blank"


def test_input_cleaning_to_blank_is_refused():
    for text in ("\x00", "\ud800", " \x00 \ud800\t"):
        ontology, retrieval, decider = _ontology(), FakeRetrieval(), FakeDecider()
        with pytest.raises(InputRefused) as refused:
            _map(text, _ports(ontology, retrieval, decider))
        assert refused.value.reason == "blank"
        assert ontology.calls == [] and retrieval.searches == [] and decider.requests == []


def test_text_redacted_to_blank_is_refused():
    ports = _ports(redact=lambda text: "")
    with pytest.raises(InputRefused) as refused:
        _map(FAKE_EMAIL, ports)
    assert refused.value.reason == "blank"


def test_query_bound_after_redaction():
    retrieval = FakeRetrieval()
    result = _map("x" * 2000, _ports(retrieval=retrieval, redact=expanding_redact))
    assert len(retrieval.searches) == 1
    assert len(retrieval.searches[0][0]) <= 2000
    assert "text_truncated" in result.reasons


def test_nul_and_lone_surrogate():
    ontology, retrieval, decider = _ontology(), FakeRetrieval({CONCEPT_COLLECTION: [hit(NAMESPACE + "Lot")]}), FakeDecider(
        [decision(NONE_OPTION, {NONE_OPTION: 0.9})])
    result = _map("9at3a\x00 mi\ud800na", _ports(ontology, retrieval, decider))
    assert result.status == "ok" and result.reasons == []
    assert [m.iri for m in result.matched] == [NAMESPACE + "Lot", NAMESPACE + "PortMina"]
    assert {m.how for m in result.matched} == {"exact"}
    assert [name_arg for name_arg in ontology.calls if name_arg[0] == "match_label"] == [
        ("match_label", "9at3a"), ("match_label", "9at3a mina"), ("match_label", "mina")]
    assert [query for query, *_ in retrieval.searches] == ["9at3a mina"]
    seen = [arg for name, arg in ontology.calls if name == "match_label"] + [_all_model_text(retrieval, decider)]
    for text in seen:
        assert "\x00" not in text and not any(0xD800 <= ord(char) <= 0xDFFF for char in text)
    assert "9at3a" in [arg for name, arg in ontology.calls if name == "match_label"]


def test_search_validation_error_degrades():
    error = ValidationError.from_exception_data("SearchArgs", [])
    result = _map("9at3a", _ports(retrieval=FakeRetrieval(error=error)))
    assert result.reasons == ["query_refused"] and result.status == "degraded"
    assert [m.iri for m in result.matched] == [NAMESPACE + "Lot"]


def test_ontology_not_loaded():
    result = _map("9at3a", _ports(FakeOntology([(None, [], {})])))
    assert (result.status, result.reasons, result.matched, result.version) == ("unavailable", ["ontology_not_loaded"], [], None)


def test_ontology_unavailable():
    result = _map("9at3a", _ports(FakeOntology([(None, [], {})], error=StoreUnavailable())))
    assert (result.status, result.reasons) == ("unavailable", ["ontology_unavailable"])


def _swap_states():
    def zones(code_alpha, code_beta):
        alpha = concept("ZoneAlpha", fr="alpha", kind="individual", class_iri=NAMESPACE + "Zone", zone_code=code_alpha)
        beta = concept("ZoneBeta", fr="beta", kind="individual", class_iri=NAMESPACE + "Zone", zone_code=code_beta)
        return [alpha, beta], _exact_map((alpha, ["alpha"]), (beta, ["beta"]))
    return zones


def test_version_swap_between_reads():
    zones = _swap_states()
    items_a, exact_a = zones(1, 2)
    items_b, exact_b = zones(2, 1)  # the same two names, swapped codes in version B
    states = [(version(VERSION_A), items_a, exact_a), (version(VERSION_B), items_b, exact_b)]
    # calls: 1 version, 2 concepts, 3 catalogue check, 4 first match_label: the ontology flips there
    ontology = FakeOntology(states, switch_after={4: 1})
    ports = _ports(ontology, state=FakeStateStore(index_state(VERSION_B)))
    result = _map("alpha beta", ports)
    assert result.version == VERSION_B and result.status == "ok"
    assert {m.label: m.zone_code for m in result.matched} == {"alpha": 2, "beta": 1}


def test_version_swap_twice_returns_nothing():
    zones = _swap_states()
    items_a, exact_a = zones(1, 2)
    items_b, exact_b = zones(2, 1)
    states = [(version(VERSION_A), items_a, exact_a), (version(VERSION_B), items_b, exact_b),
              (version(VERSION_C), items_a, exact_a)]
    # attempt 1 makes calls 1..7 (flip at 4); attempt 2 starts at 8 and flips at 11
    ontology = FakeOntology(states, switch_after={4: 1, 11: 2})
    decider = FakeDecider()
    retrieval = FakeRetrieval({CONCEPT_COLLECTION: [hit(items_a[0].iri)]})
    result = _map("alpha beta", _ports(ontology, retrieval, decider, state=FakeStateStore(index_state(VERSION_C))))
    assert (result.status, result.reasons, result.matched, result.suggestions) == (
        "unavailable", ["ontology_changed"], [], [])
    assert decider.requests == []


def test_stale_index_skips_semantic_pass():
    retrieval, decider = FakeRetrieval({CONCEPT_COLLECTION: [hit(NAMESPACE + "PortMina")]}), FakeDecider()
    result = _map("9at3a", _ports(retrieval=retrieval, decider=decider, state=FakeStateStore(index_state(VERSION_B))))
    assert retrieval.searches == [] and decider.requests == []
    assert [m.iri for m in result.matched] == [NAMESPACE + "Lot"]
    assert result.reasons == ["concept_index_stale"] and result.status == "degraded"


def test_no_state_is_stale_and_unreadable_state_is_unavailable():
    assert _map("9at3a", _ports(state=FakeStateStore(None))).reasons == ["concept_index_stale"]
    broken = FakeStateStore(index_state(VERSION_A))
    broken.unavailable = True
    assert _map("9at3a", _ports(state=broken)).reasons == ["index_unavailable"]


def test_search_filters_on_version():
    retrieval = FakeRetrieval()
    _map("9at3a", _ports(retrieval=retrieval))
    query, collection, k, filters, level = retrieval.searches[0]
    assert (collection, k, filters, level) == (CONCEPT_COLLECTION, 20, {"version": VERSION_A}, "confidential")


def test_embedding_unavailable_keeps_exact():
    result = _map("9at3a", _ports(retrieval=FakeRetrieval(error=NoModelAvailable())))
    assert result.reasons == ["embedding_unavailable"] and result.status == "degraded"
    assert [m.iri for m in result.matched] == [NAMESPACE + "Lot"]
    index_down = _map("9at3a", _ports(retrieval=FakeRetrieval(error=DocumentRefused("x"))))
    assert index_down.reasons == ["index_unavailable"]


def test_shortlist_dedup_and_cap():
    items = [concept(f"C{i}", fr=f"label{i}") for i in range(10)]
    exact = _exact_map((items[0], ["9at3a"]))
    hits = [hit(items[i % 10].iri) for i in range(20)]
    hits.insert(3, hit(NAMESPACE + "Unknown"))
    decider = FakeDecider([decision(NONE_OPTION, {NONE_OPTION: 0.9})])
    result = _map("9at3a", _ports(_ontology(items, exact), FakeRetrieval({CONCEPT_COLLECTION: hits}), decider))
    options = decider.requests[0].options
    assert options == [f"label{i} [C{i}]" for i in range(1, 9)] + [NONE_OPTION]
    assert [m.iri for m in result.matched] == [items[0].iri] and result.suggestions == []


def test_hits_from_sync_document_ids_map_to_concepts():
    lot = _lot()
    hits = [hit("x", document_id="class/Lot@fr"), hit("x", document_id="PortMina@und")]
    decider = FakeDecider([decision(NONE_OPTION, {NONE_OPTION: 0.9})])
    individuals = "https://afi-platform.invalid/dalila/id/"
    indiv = concept("x", fr="port")
    indiv = indiv.model_copy(update={"iri": individuals + "PortMina", "kind": "individual", "class_iri": _PORT_CLASS})
    _map("rien", _ports(_ontology([lot, indiv], {}), FakeRetrieval({CONCEPT_COLLECTION: hits}), decider))
    assert decider.requests[0].options == ["terrain [Lot]", "port [Infrastructure]", NONE_OPTION]


def test_decided_concepts_and_suggestions():
    decider = FakeDecider([decision("terrain [Lot]", {"terrain [Lot]": 0.8}), decision(NONE_OPTION, {NONE_OPTION: 0.9})])
    hits = [hit(NAMESPACE + "Lot"), hit(NAMESPACE + "PortMina")]
    result = _map("rien", _ports(retrieval=FakeRetrieval({CONCEPT_COLLECTION: hits}), decider=decider))
    assert [(m.iri, m.how, m.probability) for m in result.matched] == [(NAMESPACE + "Lot", "decided", 0.8)]
    assert result.status == "ok" and result.suggestions == []
    low = FakeDecider([decision("terrain [Lot]", {"terrain [Lot]": 0.3})])
    result = _map("rien", _ports(retrieval=FakeRetrieval({CONCEPT_COLLECTION: hits}), decider=low))
    assert result.matched == [] and result.reasons == ["decision_uncertain"]
    assert [s.iri for s in result.suggestions] == [NAMESPACE + "Lot", NAMESPACE + "PortMina"]
    down = FakeDecider([NoModelAvailable()])
    result = _map("rien", _ports(retrieval=FakeRetrieval({CONCEPT_COLLECTION: hits}), decider=down))
    assert result.reasons == ["decision_unavailable"] and len(result.suggestions) == 2


def test_suggestions_capped_at_three():
    items = [concept(f"C{i}", fr=f"label{i}") for i in range(6)]
    hits = [hit(item.iri) for item in items]
    down = FakeDecider([NoModelAvailable()])
    result = _map("rien", _ports(_ontology(items, {}), FakeRetrieval({CONCEPT_COLLECTION: hits}), down))
    assert [s.iri for s in result.suggestions] == [item.iri for item in items[:3]]


def test_query_and_options_reach_models_redacted():
    label = f"zone {FAKE_EMAIL} {FAKE_PHONE}"
    leaky = concept("Leaky", fr=label)
    retrieval = FakeRetrieval({CONCEPT_COLLECTION: [hit(leaky.iri)]})
    decider = FakeDecider([decision(NONE_OPTION, {NONE_OPTION: 0.9})])
    _map(f"terrain {FAKE_EMAIL} {FAKE_PHONE}", _ports(_ontology([leaky], {}), retrieval, decider))
    assert retrieval.searches and decider.requests
    sent = _all_model_text(retrieval, decider)
    for secret in (FAKE_EMAIL, FAKE_PHONE, "99 000 000", "fake.person"):
        assert secret not in sent


def test_joined_pieces_are_redacted_as_sent():
    # labels harmless one by one; the options joined into the prompt form a forbidden pattern
    items = [concept(f"C{i}", fr=str(number)) for i, number in enumerate((25, 555, 777))]
    hits = [hit(item.iri) for item in items]
    decider = FakeDecider([decision(NONE_OPTION, {NONE_OPTION: 0.9})])

    def redact(text):
        return text.replace("]\n5", "]\n[X]")

    result = _map("rien", _ports(_ontology(items, {}), FakeRetrieval({CONCEPT_COLLECTION: hits}), decider, redact=redact))
    assert decider.requests == []
    assert result.reasons == ["decision_unavailable"] and len(result.suggestions) == 3


def test_redaction_failure_makes_no_model_call():
    retrieval = FakeRetrieval({CONCEPT_COLLECTION: [hit(NAMESPACE + "PortMina")]})
    decider = FakeDecider()
    result = _map("9at3a", _ports(retrieval=retrieval, decider=decider, redact=failing_redact))
    assert retrieval.searches == [] and decider.requests == []
    assert result.reasons == ["redaction_failed"] and result.status == "degraded"
    assert [m.iri for m in result.matched] == [NAMESPACE + "Lot"]


def test_redaction_failure_reported_with_stale_index():
    retrieval, decider = FakeRetrieval({CONCEPT_COLLECTION: [hit(NAMESPACE + "PortMina")]}), FakeDecider()
    result = _map("9at3a", _ports(retrieval=retrieval, decider=decider, redact=failing_redact,
                                  state=FakeStateStore(index_state(VERSION_B))))
    assert retrieval.searches == [] and decider.requests == []
    assert "redaction_failed" in result.reasons and result.reasons == ["concept_index_stale", "redaction_failed"]
    assert result.status == "degraded"


def test_redaction_failure_reported_with_unreadable_state():
    retrieval, decider = FakeRetrieval({CONCEPT_COLLECTION: [hit(NAMESPACE + "PortMina")]}), FakeDecider()
    broken = FakeStateStore(index_state(VERSION_A))
    broken.unavailable = True
    result = _map("9at3a", _ports(retrieval=retrieval, decider=decider, redact=failing_redact, state=broken))
    assert retrieval.searches == [] and decider.requests == []
    assert result.reasons == ["index_unavailable", "redaction_failed"] and result.status == "degraded"


def test_decision_prompt_redaction_failure_keeps_suggestions():
    hits = [hit(NAMESPACE + "Lot"), hit(NAMESPACE + "PortMina")]
    retrieval, decider = FakeRetrieval({CONCEPT_COLLECTION: hits}), FakeDecider()

    def fails_on_prompt(text):
        if "Choisis" in text:
            raise RuntimeError("down")
        return text

    result = _map("rien", _ports(retrieval=retrieval, decider=decider, redact=fails_on_prompt))
    assert len(retrieval.searches) == 1 and decider.requests == []
    assert result.reasons == ["decision_unavailable"]
    assert [s.iri for s in result.suggestions] == [NAMESPACE + "Lot", NAMESPACE + "PortMina"]


def test_label_in_variety_then_french():
    item = concept("Lot", pref_labels={"fr": "terrain", "en": "plot"}, alt=[("9at3a", "und")])
    ontology = _ontology([item], _exact_map((item, ["9at3a"])))
    assert _map("9at3a", _ports(ontology), "en").matched[0].label == "plot"
    assert _map("9at3a", _ports(_ontology([item], _exact_map((item, ["9at3a"])))), "ar").matched[0].label == "terrain"
    assert _map("9at3a", _ports(_ontology([item], _exact_map((item, ["9at3a"])))), None).matched[0].labels == {
        "fr": "terrain", "en": "plot"}


def test_deterministic_order():
    one = concept("Bb", fr="x1")
    two = concept("Aa", fr="x2")
    exact = {"alpha": [match(one), match(two)], "beta": [match(two)]}
    ports_args = dict(items=[one, two], exact=exact)
    first = _map("beta alpha", _ports(_ontology(**ports_args)))
    catalogue.reset()
    second = _map("beta alpha", _ports(_ontology(**ports_args)))
    assert first == second
    # first position wins, then IRI: beta gives Aa; alpha then adds Bb (Aa already seen)
    assert [m.iri for m in first.matched] == [two.iri, one.iri]


def test_call_bounds():
    items = [concept(f"C{i}", fr=f"label{i}") for i in range(10)]
    hits = [hit(item.iri) for item in items]
    text = " ".join(f"w{i}" for i in range(40))
    ontology = _ontology(items, {})
    retrieval = FakeRetrieval({CONCEPT_COLLECTION: hits})
    decider = FakeDecider([decision("label0 [C0]", {"label0 [C0]": 0.9}), decision("label1 [C1]", {"label1 [C1]": 0.9})])
    state = FakeStateStore(index_state(VERSION_A))
    _map(text, _ports(ontology, retrieval, decider, state=state))
    assert ontology.count("version") <= 3 and ontology.count("concepts") == 1
    assert ontology.count("match_label") <= 64 and state.reads == 1
    assert len(retrieval.searches) == 1 and len(decider.requests) == 2
    # one retry: still bounded
    states = [(version(VERSION_A), items, {}), (version(VERSION_B), items, {})]
    ontology = FakeOntology(states, switch_after={4: 1})
    retrieval, state = FakeRetrieval({CONCEPT_COLLECTION: hits}), FakeStateStore(index_state(VERSION_B))
    decider = FakeDecider([decision(NONE_OPTION, {NONE_OPTION: 0.9})])
    _map(text, _ports(ontology, retrieval, decider, state=state))
    assert ontology.count("version") <= 6 and ontology.count("concepts") <= 2
    assert ontology.count("match_label") <= 128 and len(retrieval.searches) <= 2 and len(decider.requests) <= 2


def test_logs_hold_no_text(caplog):
    secret = "zzsecretzz"
    leaky = concept("Leaky", fr=f"{secret} label")
    retrieval = FakeRetrieval({CONCEPT_COLLECTION: [hit(leaky.iri)]})
    decider = FakeDecider([NoModelAvailable()])
    with caplog.at_level(logging.DEBUG):
        _map(f"{secret} 9at3a", _ports(_ontology([leaky], {}), retrieval, decider))
    assert caplog.records and secret not in caplog.text
