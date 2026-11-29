import threading
import time

import pytest

from modules.inference import contract as inference
from modules.language import detection
from modules.language.detection import detect

FR_LONG = "nous avons besoin du délai pour cette offre merci"
MIXED_FR = "3aslema " + FR_LONG
TASK = "language.detect"


@pytest.fixture(autouse=True)
def _guarded_default(monkeypatch):
    monkeypatch.setattr(detection, "DEFAULT_POLICY", "guarded")


def _usage():
    return inference.CallUsage(provider="fake", model="fake-1", latency_ms=1, trace_id="t")


def _stand_in(monkeypatch, choice, probability=0.99, calls=None):
    def decide(request):
        if calls is not None:
            calls.append(request)
        probabilities = {o: (probability if o == choice else (1 - probability) / max(1, len(request.options) - 1))
                         for o in request.options}
        return inference.Decision(task=TASK, choice=choice, probabilities=probabilities, usage=_usage())

    monkeypatch.setattr(inference, "decide", decide)


def _raising(monkeypatch, error):
    def decide(request):
        raise error

    monkeypatch.setattr(inference, "decide", decide)


def test_confident_code_makes_no_model_call(monkeypatch):
    calls = []
    _stand_in(monkeypatch, "en", calls=calls)
    result = detect("Bonjour madame, nous avons besoin du délai pour cette offre.")
    assert calls == [] and result.language == "fr" and result.model_status == "not_needed"


def test_low_confidence_calls_model_with_script_restricted_options(monkeypatch):
    calls = []
    _stand_in(monkeypatch, "fr", calls=calls)
    detect("mkdj qsdf wxcv rtyu")
    detect("غغغ ضضض ظظظ ططط")
    detect(MIXED_FR)
    assert sorted(calls[0].options) == ["aeb", "de", "en", "fr", "tr"]
    assert sorted(calls[1].options) == ["aeb", "ar", "arq", "ayl"]
    assert calls[2].options == ["aeb", "fr"]  # only the candidates with a cue
    assert all(o in {"fr", "en", "de", "tr", "aeb", "ar", "arq", "ayl"} for c in calls for o in c.options)
    assert all(c.task == TASK for c in calls)
    assert len(calls[2].messages[1].content) <= detection.MODEL_TEXT_CHARS


def test_model_choice_accepted_decided_by_model(monkeypatch):
    _stand_in(monkeypatch, "en", 0.9)
    result = detect("mkdj qsdf wxcv rtyu")
    assert (result.language, result.script, result.decided_by) == ("en", "Latn", "model")
    assert result.model_status == "used" and result.model_choice == "en"
    assert result.confidence == pytest.approx(0.5) and result.low_confidence


def test_model_low_probability_rejected_keeps_code(monkeypatch):
    _stand_in(monkeypatch, "en", 0.4)
    result = detect("mkdj qsdf wxcv rtyu")
    assert result.language == "fr" and result.decided_by == "code"
    assert result.model_status == "rejected" and result.model_choice == "en"
    assert result.low_confidence


def test_short_text_model_answer_still_capped(monkeypatch):
    _stand_in(monkeypatch, "fr", 0.99)
    result = detect("bonjour")
    assert result.confidence <= detection.SHORT_CAP and result.low_confidence


def test_model_cannot_lift_mixed_cap(monkeypatch):
    _stand_in(monkeypatch, "aeb", 0.99)
    result = detect(MIXED_FR, use_model=True)
    assert result.language == "fr" and result.decided_by == "code"
    assert result.model_status == "overruled" and result.model_choice == "aeb"
    assert result.confidence <= 0.5 and result.low_confidence


def test_model_cannot_overturn_strong_code_evidence(monkeypatch):
    _stand_in(monkeypatch, "aeb", 0.99)
    result = detect("Bonjour madame, nous avons besoin du délai pour cette offre, merci, sba7 elkhir ?")
    assert result.language == "fr" and result.model_status == "overruled" and result.low_confidence
    result = detect("n7eb " + FR_LONG + " bonjour madame cordialement")
    assert result.language == "fr" and result.model_status == "overruled" and result.model_choice == "aeb"
    assert result.low_confidence


def test_reverse_mixed_aeb_with_wrong_model(monkeypatch):
    _stand_in(monkeypatch, "fr", 0.99)
    for text in ("3aslema chnowa 3andi barcha mta3 offre nous avons besoin du délai merci",
                 "3aslema ya5i", "3aslema chnowa behi"):
        result = detect(text)
        assert not (result.language == "fr" and not result.low_confidence)
        assert result.language == "aeb"
    short = detect("3aslema ya5i")
    assert short.model_status == "overruled" and short.model_choice == "fr"


def test_model_breaks_tie_within_cap(monkeypatch):
    calls = []
    _stand_in(monkeypatch, "en", 0.99, calls=calls)
    result = detect("merci hello")  # fr and en tie, two words
    assert calls[0].options == ["en", "fr"]
    assert result.language == "en" and result.decided_by == "model" and result.model_status == "used"
    assert result.confidence <= detection.SHORT_CAP and result.low_confidence


def test_inference_down_returns_code_answer_flagged(monkeypatch):
    _raising(monkeypatch, inference.NoModelAvailable("none"))
    result = detect("mkdj qsdf wxcv rtyu")
    assert (result.language, result.decided_by, result.model_status) == ("fr", "code", "unavailable")
    assert result.low_confidence
    _raising(monkeypatch, RuntimeError("boom"))
    assert detect("mkdj qsdf wxcv rtyu").model_status == "unavailable"


def test_policy_blocked_returns_code_answer_flagged(monkeypatch):
    _raising(monkeypatch, inference.PolicyBlocked(TASK, "confidential", "internal"))
    result = detect("mkdj qsdf wxcv rtyu")
    assert (result.language, result.decided_by, result.model_status) == ("fr", "code", "blocked")


def test_slow_model_returns_within_budget(monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(inference, "decide", lambda request: release.wait(5))
    monkeypatch.setattr(detection.inference_port, "DETECT_BUDGET_S", 0.2)
    start = time.monotonic()
    result = detect("mkdj qsdf wxcv rtyu")
    elapsed = time.monotonic() - start
    release.set()
    assert result.model_status == "timeout" and result.decided_by == "code"
    assert elapsed < 1.5


def test_use_model_false_never_calls(monkeypatch):
    calls = []
    _stand_in(monkeypatch, "en", calls=calls)
    result = detect("mkdj qsdf wxcv rtyu", use_model=False)
    assert calls == [] and result.model_status == "not_allowed" and result.decided_by == "code"


def test_level_forwarded(monkeypatch):
    calls = []
    _stand_in(monkeypatch, "fr", calls=calls)
    detect("mkdj qsdf wxcv rtyu", level="public")
    detect("mkdj qsdf wxcv rtyu")
    assert calls[0].messages[1].level == "public"
    assert calls[1].messages[1].level is None


def test_disagreeing_model_never_yields_a_confident_result(monkeypatch):
    _stand_in(monkeypatch, "en", 0.99)
    for text in ("merci hello", "hello thank merci cordialement"):
        result = detect(text)  # the code's top is fr in each, the model says en
        assert result.model_choice == "en"
        assert result.confidence <= detection.MIXED_CAP and result.low_confidence
    # a model that agrees with the code may raise the confidence
    _stand_in(monkeypatch, "fr", 0.99)
    agree = detect("mkdj qsdf wxcv rtyu")
    assert agree.language == "fr" and agree.confidence == pytest.approx(0.5) and agree.low_confidence


def test_model_decides_when_code_has_no_evidence(monkeypatch):
    _stand_in(monkeypatch, "de", 0.9)
    result = detect("mkdj qsdf wxcv rtyu")
    assert (result.language, result.decided_by, result.model_status) == ("de", "model", "used")
    assert result.confidence == pytest.approx(0.5) and result.low_confidence
    # the short-text cap and the minimum probability still apply
    assert detect("mkdj qsdf").confidence <= detection.SHORT_CAP
    _stand_in(monkeypatch, "de", 0.4)
    assert detect("mkdj qsdf wxcv rtyu").model_status == "rejected"


class _Malformed:
    def __init__(self, choice, probabilities):
        self.choice = choice
        self.probabilities = probabilities


@pytest.mark.parametrize("probabilities", [None, "fr", 3, ["fr"], {"fr": "not a number"}])
def test_malformed_decision_returns_the_code_answer_rejected(monkeypatch, probabilities):
    from modules.language import inference_port

    monkeypatch.setattr(inference_port, "call_decide",
                        lambda *a, **k: (_Malformed("fr", probabilities), "used"))
    result = detect("mkdj qsdf wxcv rtyu")
    assert result.model_status == "rejected" and result.decided_by == "code" and result.low_confidence


def test_decision_without_probabilities_attribute_is_rejected(monkeypatch):
    from modules.language import inference_port

    monkeypatch.setattr(inference_port, "call_decide", lambda *a, **k: (object(), "used"))
    result = detect("mkdj qsdf wxcv rtyu")
    assert result.model_status == "rejected" and result.decided_by == "code"
