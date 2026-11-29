
from modules.dalila_ontology.contract import NAMESPACE
from modules.dalila_semantic import decision
from modules.dalila_semantic.contract import DECIDE_TASK, MIN_DECISION_PROBABILITY, NONE_OPTION
from modules.dalila_semantic.tests.fakes import (
    FAKE_EMAIL, FAKE_PHONE, FakeDecider, concept, make_ports,
)
from modules.inference.contract import CallUsage, Decision, DecisionThreshold, NoModelAvailable

_LOT = concept("Lot", fr="terrain")
_PORT = concept("PortX", fr="port", kind="individual", class_iri=NAMESPACE + "Infrastructure")
_ZONE = concept("ZoneY", fr="zone", kind="individual", class_iri=NAMESPACE + "Zone")


def _dec(choice, probability):
    return Decision(task=DECIDE_TASK, choice=choice, probabilities={choice: probability, "(reste)": 1.0 - probability},
                    usage=CallUsage(provider="ollama", model="fake", latency_ms=0, trace_id="fake-trace"))


def _run(script, candidates, redact=None):
    decider = FakeDecider(script)
    kwargs = {"redact": redact} if redact else {}
    ports = make_ports(decider=decider, **kwargs)
    return decision.decide_rounds("texte visiteur", candidates, ports), decider


def _effective_value() -> float:
    """The acceptance value in force: the registry's when one is applicable, else the provisional constant."""
    found = decision.applicable_threshold(decision.probe_request())
    return found.value if found is not None else MIN_DECISION_PROBABILITY


def _registry_says(monkeypatch, value, *, applicable=True):
    """Stands in for inference's `applicable_threshold`: its own tests cover when a block applies."""
    block = DecisionThreshold(value=value, model="ollama.chat", model_fingerprint="a" * 64,
                              request_fingerprint="b" * 64, basis="measured", report="r-1", accepted=12)
    monkeypatch.setattr(decision, "applicable_threshold", lambda request, result=None: block if applicable else None)


def test_threshold_boundary():
    value = _effective_value()
    (accepted, remaining, reason), _ = _run([_dec("terrain [Lot]", value), _dec(NONE_OPTION, 0.9)], [_LOT, _PORT])
    assert [(c.iri, p) for c, p in accepted] == [(_LOT.iri, value)]
    assert reason is None and remaining == [_PORT]
    (accepted, remaining, reason), _ = _run([_dec("terrain [Lot]", value - 1e-4)], [_LOT, _PORT])
    assert accepted == [] and reason == "decision_uncertain"
    assert remaining == [_LOT, _PORT]


def test_registry_threshold_applied_when_measured(monkeypatch):
    _registry_says(monkeypatch, 0.8)
    (accepted, _, reason), _ = _run([_dec("terrain [Lot]", 0.7)], [_LOT, _PORT])  # fine for 0.5, not for 0.8
    assert accepted == [] and reason == "decision_uncertain"
    (accepted, _, reason), _ = _run([_dec("terrain [Lot]", 0.8), _dec(NONE_OPTION, 0.9)], [_LOT, _PORT])
    assert [p for _, p in accepted] == [0.8] and reason is None
    (accepted, _, reason), _ = _run([_dec("terrain [Lot]", 0.8 - 1e-4)], [_LOT, _PORT])
    assert accepted == [] and reason == "decision_uncertain"


def test_simulated_ignored(monkeypatch):
    _registry_says(monkeypatch, 0.8, applicable=False)  # a simulated or stale block is never handed over
    (accepted, _, reason), _ = _run([_dec("terrain [Lot]", MIN_DECISION_PROBABILITY), _dec(NONE_OPTION, 0.9)],
                                    [_LOT, _PORT])
    assert [p for _, p in accepted] == [MIN_DECISION_PROBABILITY] and reason is None
    (accepted, _, reason), _ = _run([_dec("terrain [Lot]", MIN_DECISION_PROBABILITY - 1e-4)], [_LOT, _PORT])
    assert accepted == [] and reason == "decision_uncertain"


def test_failing_threshold_lookup_falls_back_to_the_constant(monkeypatch):
    def broken(request, result=None):
        raise RuntimeError("registry unavailable")

    monkeypatch.setattr(decision, "applicable_threshold", broken)
    (accepted, _, _), _ = _run([_dec("terrain [Lot]", 0.5), _dec(NONE_OPTION, 0.9)], [_LOT, _PORT])
    assert len(accepted) == 1


def test_none_option_accepts_nothing():
    (accepted, remaining, reason), decider = _run([_dec(NONE_OPTION, 0.99)], [_LOT, _PORT])
    assert accepted == [] and reason is None
    assert len(decider.requests) == 1


def test_choice_outside_options_is_ignored():
    (accepted, _, reason), _ = _run([_dec("invented [Lot]", 0.99)], [_LOT, _PORT])
    assert accepted == [] and reason == "decision_uncertain"


def test_two_rounds_max():
    script = [_dec("terrain [Lot]", 0.9), _dec("port [Infrastructure]", 0.9), _dec("zone [Zone]", 0.9)]
    (accepted, remaining, reason), decider = _run(script, [_LOT, _PORT, _ZONE])
    assert [c.iri for c, _ in accepted] == [_LOT.iri, _PORT.iri]
    assert remaining == [_ZONE] and reason is None
    assert len(decider.requests) == 2
    assert decider.requests[1].options == ["port [Infrastructure]", "zone [Zone]", NONE_OPTION]  # the first pick was removed


def test_second_round_failure_keeps_first():
    (accepted, remaining, reason), _ = _run([_dec("terrain [Lot]", 0.9), NoModelAvailable()], [_LOT, _PORT, _ZONE])
    assert [c.iri for c, _ in accepted] == [_LOT.iri]
    assert reason == "decision_unavailable" and remaining == [_PORT, _ZONE]


def test_duplicate_option_texts_after_redaction_are_unique():
    first = concept("ZoneA", fr=f"terrain {FAKE_PHONE}", kind="individual", class_iri=NAMESPACE + "Zone")
    second = concept("ZoneB", fr="terrain +216 98 111 111", kind="individual", class_iri=NAMESPACE + "Zone")
    options = decision.options_for([first, second])
    assert len(options) == len(set(options)) == 3
    assert options[-1] == NONE_OPTION
    assert options[1] == options[0] + " #2"
    assert FAKE_PHONE not in " ".join(options)


def test_option_blank_after_redaction():
    only_email = concept("Lot", fr=FAKE_EMAIL)
    # a redactor that blanks the whole text makes the option fall back to the class name
    options = decision.options_for([only_email], redact=lambda text: "" if "@" in text else text)
    assert options == ["[Lot]", NONE_OPTION]


def test_levels_on_decide_request():
    _, decider = _run([_dec(NONE_OPTION, 0.9)], [_LOT])
    request = decider.requests[0]
    assert request.task == DECIDE_TASK == "dalila.concept_decide"
    assert [(m.role, m.level) for m in request.messages] == [("system", "public"), ("user", "confidential")]
    assert request.messages[1].content == "texte visiteur"
    assert request.options_level == "internal"
    assert len(request.options) == 2  # one candidate gives exactly two options


def test_no_call_without_candidates():
    (accepted, remaining, reason), decider = _run([], [])
    assert (accepted, remaining, reason) == ([], [], None)
    assert decider.requests == []


def test_option_redaction_failure_means_no_call():
    def failing_on_options(text):
        if "[Lot]" in text:
            raise RuntimeError("down")
        return text

    (accepted, remaining, reason), decider = _run([], [_LOT, _PORT], redact=failing_on_options)
    assert reason == "decision_unavailable" and remaining == [_LOT, _PORT]
    assert decider.requests == []


def test_options_text_is_prepared_payload():
    # the final string is cleaned: a control character in a label never reaches the model
    options = decision.options_for([concept("Lot", fr="ter\x00rain")])
    assert options == ["terrain [Lot]", NONE_OPTION]


def test_offered_choice_missing_from_probabilities_is_zero():
    # Decision's own validator would refuse this shape, so build it unvalidated: the module must still hold.
    missing = Decision.model_construct(
        task=DECIDE_TASK, choice="terrain [Lot]", probabilities={"(reste)": 1.0},
        usage=CallUsage(provider="ollama", model="fake", latency_ms=0, trace_id="fake-trace"))
    (accepted, remaining, reason), _ = _run([missing], [_LOT, _PORT])
    assert accepted == [] and reason == "decision_uncertain"
    assert remaining == [_LOT, _PORT]
