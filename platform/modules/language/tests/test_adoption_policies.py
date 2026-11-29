import pytest

from modules.inference import contract as inference
from modules.language import detection
from modules.language.contract import ADOPTION_POLICIES, Detection

TASK = "language.detect"
NO_EVIDENCE = "mkdj qsdf wxcv rtyu"
THREE_LEVELS = "merci besoin hello der"  # fr 4, en 2, de 1: three positive candidates, no strong evidence
SECOND_TIE = "merci besoin hello danke"  # fr 4, en 2, de 2
ONE_CANDIDATE = "je mkdj qsdf"  # fr 1 only
STRONG_FR = "merci besoin"  # fr 4, strong, but two words: capped, so not confident
AYL_TOP = "يبي نبو غغغ"  # ayl 2 (weight 1 cues): the code's top is ayl, not confident
ARAB_NO_EVIDENCE = "غغغ ضضض ظظظ"


def _stand_in(monkeypatch, choice, probability=0.99):
    def decide(request):
        probabilities = {o: (probability if o == choice else (1 - probability) / max(1, len(request.options) - 1))
                         for o in request.options}
        return inference.Decision(task=TASK, choice=choice, probabilities=probabilities,
                                  usage=inference.CallUsage(provider="fake", model="fake-1", latency_ms=1,
                                                            trace_id="t"))

    monkeypatch.setattr(inference, "decide", decide)


def _run(monkeypatch, text, choice, probability, policy) -> Detection:
    _stand_in(monkeypatch, choice, probability)
    analysis = detection._analyse(text)
    decision, status = detection._consult(analysis, text, "public")
    assert status == "used"
    return detection._settle(analysis, decision, status, policy)


def _analysis(text):
    analysis = detection._analyse(text)
    assert not isinstance(analysis, Detection)
    return analysis


def test_default_policy_is_guarded():
    assert detection.DEFAULT_POLICY == "guarded"


def test_policy_order_is_the_tie_break_order():
    assert ADOPTION_POLICIES == ("record_only", "guarded", "top_two", "no_arq_ayl", "keep_low", "unguarded")


def test_keep_low_cap_is_below_confident_at():
    assert detection.KEEP_LOW_CAP < detection.CONFIDENT_AT


@pytest.mark.parametrize("policy", ["keep_low", "guarded"])
def test_keep_low_never_confident(monkeypatch, policy):
    agree = _run(monkeypatch, NO_EVIDENCE, "fr", 0.99, policy)  # agrees with top (a tie-break without evidence)
    assert agree.decided_by == "model" and agree.low_confidence and agree.confidence <= 0.5
    free = _run(monkeypatch, NO_EVIDENCE, "de", 0.99, policy)
    assert free.decided_by == "model" and free.low_confidence and free.confidence <= 0.5
    # under unguarded the same inputs are confident
    for choice in ("fr", "de"):
        loose = _run(monkeypatch, NO_EVIDENCE, choice, 0.99, "unguarded")
        assert not loose.low_confidence and loose.confidence == pytest.approx(0.99)


def test_top_two_refuses_choice_outside_ranking(monkeypatch):
    assert _analysis(THREE_LEVELS).top_two == {"fr", "en"}
    for policy in ("top_two", "guarded"):
        result = _run(monkeypatch, THREE_LEVELS, "de", 0.99, policy)
        assert result.model_status == "not_trusted" and result.model_choice == "de"
        assert result.language == "fr" and result.decided_by == "code"
    assert _run(monkeypatch, THREE_LEVELS, "en", 0.99, "top_two").model_status == "used"
    assert _run(monkeypatch, THREE_LEVELS, "de", 0.99, "unguarded").language == "de"


def test_top_two_includes_second_level_ties(monkeypatch):
    assert _analysis(SECOND_TIE).top_two == {"fr", "en", "de"}
    for choice in ("en", "de"):
        assert _run(monkeypatch, SECOND_TIE, choice, 0.99, "top_two").model_status == "used"


def test_top_two_allows_any_option_without_evidence(monkeypatch):
    analysis = _analysis(NO_EVIDENCE)
    assert analysis.top_score == 0 and analysis.top_two == set(analysis.candidates)
    for choice in analysis.options:
        assert _run(monkeypatch, NO_EVIDENCE, choice, 0.99, "top_two").model_status == "used"


def test_top_two_single_positive_candidate_allows_only_top(monkeypatch):
    assert _analysis(ONE_CANDIDATE).top_two == {"fr"}
    result = _run(monkeypatch, ONE_CANDIDATE, "en", 0.99, "top_two")
    assert result.model_status == "not_trusted" and result.language == "fr"
    assert _run(monkeypatch, ONE_CANDIDATE, "fr", 0.99, "top_two").model_status == "used"


def test_no_arq_ayl_refuses_choice_arq(monkeypatch):
    assert _analysis(ARAB_NO_EVIDENCE).top == "ar"
    for policy in ("no_arq_ayl", "guarded"):
        result = _run(monkeypatch, ARAB_NO_EVIDENCE, "arq", 0.99, policy)
        assert result.model_status == "not_trusted" and result.model_choice == "arq" and result.language == "ar"
    assert _run(monkeypatch, ARAB_NO_EVIDENCE, "arq", 0.99, "top_two").model_status == "used"
    assert _run(monkeypatch, ARAB_NO_EVIDENCE, "aeb", 0.99, "no_arq_ayl").model_status == "used"


def test_no_arq_ayl_refuses_when_code_top_is_ayl(monkeypatch):
    analysis = _analysis(AYL_TOP)
    assert analysis.top == "ayl" and not analysis.strong and analysis.code_conf < detection.CONFIDENT_AT
    for choice in ("ayl", "ar"):
        for policy in ("no_arq_ayl", "guarded"):
            result = _run(monkeypatch, AYL_TOP, choice, 0.99, policy)
            assert result.model_status == "not_trusted" and result.language == "ayl"
            assert result.decided_by == "code" and result.model_choice == choice
    assert _run(monkeypatch, AYL_TOP, "ayl", 0.99, "unguarded").model_status == "used"


def test_record_only_never_adopts_but_records(monkeypatch):
    for text, choice in ((NO_EVIDENCE, "de"), (NO_EVIDENCE, "fr"), (THREE_LEVELS, "en")):
        result = _run(monkeypatch, text, choice, 0.99, "record_only")
        assert result.model_status == "not_trusted" and result.model_choice == choice
        assert result.decided_by == "code" and result.language == "fr" and result.low_confidence


def _effective_value() -> float:
    """The acceptance value in force: the registry's when one is applicable, else the provisional constant."""
    found = inference.applicable_threshold(detection.probe_decide_request())
    return found.value if found is not None else detection.MODEL_ACCEPT_AT


def test_probability_exactly_at_accept_threshold_is_considered(monkeypatch):
    value = _effective_value()
    at = _run(monkeypatch, NO_EVIDENCE, "de", value, "unguarded")
    assert at.model_status == "used" and at.language == "de"
    below = _run(monkeypatch, NO_EVIDENCE, "de", value - 1e-4, "unguarded")
    assert below.model_status == "rejected" and below.model_choice == "de" and below.language == "fr"


def _registry_says(monkeypatch, value, *, applicable=True):
    """Stands in for inference's `applicable_threshold`: its own tests cover when a block applies."""
    block = inference.DecisionThreshold(value=value, model="ollama.chat", model_fingerprint="a" * 64,
                                        request_fingerprint="b" * 64, basis="measured", report="r-1", accepted=12)
    monkeypatch.setattr(inference, "applicable_threshold", lambda request, decision=None: block if applicable else None)


def test_registry_threshold_070_rejects_065(monkeypatch):
    _registry_says(monkeypatch, 0.7)
    result = _run(monkeypatch, NO_EVIDENCE, "de", 0.65, "unguarded")  # 0.65 passes the old 0.5, not the measured 0.7
    assert result.model_status == "rejected" and result.model_choice == "de" and result.language == "fr"


def test_registry_threshold_070_accepts_070(monkeypatch):
    _registry_says(monkeypatch, 0.7)
    result = _run(monkeypatch, NO_EVIDENCE, "de", 0.7, "unguarded")
    assert result.model_status == "used" and result.language == "de"
    assert _run(monkeypatch, NO_EVIDENCE, "de", 0.7 - 1e-4, "unguarded").model_status == "rejected"


def test_low_registry_threshold_is_followed_below_the_constant(monkeypatch):
    _registry_says(monkeypatch, 0.3)
    assert _run(monkeypatch, NO_EVIDENCE, "de", 0.4, "unguarded").model_status == "used"


def test_no_applicable_threshold_uses_constant(monkeypatch):
    _registry_says(monkeypatch, 0.7, applicable=False)  # a simulated or stale block is never handed over
    assert _run(monkeypatch, NO_EVIDENCE, "de", detection.MODEL_ACCEPT_AT, "unguarded").model_status == "used"
    assert _run(monkeypatch, NO_EVIDENCE, "de", 0.65, "unguarded").model_status == "used"
    assert _run(monkeypatch, NO_EVIDENCE, "de", detection.MODEL_ACCEPT_AT - 1e-4, "unguarded").model_status == "rejected"


def test_a_failing_threshold_lookup_falls_back_to_the_constant(monkeypatch):
    def broken(request, decision=None):
        raise RuntimeError("registry unavailable")

    monkeypatch.setattr(inference, "applicable_threshold", broken)
    assert _run(monkeypatch, NO_EVIDENCE, "de", 0.5, "unguarded").model_status == "used"


def test_overruled_takes_precedence_over_not_trusted(monkeypatch):
    analysis = _analysis(STRONG_FR)
    assert analysis.strong and analysis.top_two == {"fr"}
    for policy in ("record_only", "top_two", "no_arq_ayl", "guarded"):
        result = _run(monkeypatch, STRONG_FR, "en", 0.99, policy)
        assert result.model_status == "overruled" and result.language == "fr"


def test_unguarded_matches_previous_rule(monkeypatch):
    result = _run(monkeypatch, NO_EVIDENCE, "en", 0.9, "unguarded")
    assert (result.language, result.decided_by, result.model_status) == ("en", "model", "used")
    assert result.confidence == pytest.approx(0.9) and not result.low_confidence
    agree = _run(monkeypatch, NO_EVIDENCE, "fr", 0.99, "unguarded")
    assert agree.language == "fr" and agree.confidence == pytest.approx(0.99) and not agree.low_confidence
    free = _run(monkeypatch, NO_EVIDENCE, "de", 0.9, "unguarded")
    assert free.confidence == pytest.approx(0.9) and not free.low_confidence


def test_detect_reads_the_default_policy_at_call_time(monkeypatch):
    _stand_in(monkeypatch, "de", 0.99)
    monkeypatch.setattr(detection, "DEFAULT_POLICY", "unguarded")
    assert not detection.detect(NO_EVIDENCE, level="public").low_confidence
    monkeypatch.setattr(detection, "DEFAULT_POLICY", "record_only")
    assert detection.detect(NO_EVIDENCE, level="public").model_status == "not_trusted"
