"""The request builder is the one production uses: the benchmark measures what production sends (#24)."""
from modules.dalila_ontology.contract import NAMESPACE
from modules.dalila_semantic import decision
from modules.dalila_semantic.contract import DECIDE_TASK, NONE_OPTION, build_decide_request, probe_decide_request
from modules.dalila_semantic.tests.fakes import concept
from modules.inference import contract as inference
from modules.dalila_semantic.tests.test_decision import _LOT, _PORT, _dec, _run


def test_build_decide_request_matches_production_call():
    _, decider = _run([_dec(NONE_OPTION, 0.9)], [_LOT, _PORT])
    assert decider.requests == [build_decide_request("texte visiteur", [_LOT, _PORT], lambda text: text)]


def test_request_shape_levels_and_closed_list():
    request = build_decide_request("mots", [_LOT, _PORT])
    assert request.task == DECIDE_TASK
    assert request.options == ["terrain [Lot]", "port [Infrastructure]", NONE_OPTION]
    assert [m.level for m in request.messages] == ["public", "confidential"] and request.options_level == "internal"


def test_probe_is_fixed_and_fingerprint_follows_the_prompt(monkeypatch):
    first = inference.request_fingerprint(probe_decide_request())
    assert first == inference.request_fingerprint(probe_decide_request())
    monkeypatch.setattr(decision, "SYSTEM_PROMPT", decision.SYSTEM_PROMPT + " Autre consigne.")
    assert inference.request_fingerprint(probe_decide_request()) != first


def test_probe_concepts_live_in_the_ontology_namespace():
    assert probe_decide_request().options[0] == "terrain [Lot]" and NAMESPACE
    assert concept("Lot", fr="terrain").iri.startswith(NAMESPACE)
