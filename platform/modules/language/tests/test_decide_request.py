"""The request builder is the one production uses: the benchmark measures what production sends (#24)."""
from modules.inference import contract as inference
from modules.language import detection, inference_port
from modules.language.contract import build_decide_request, probe_decide_request
from modules.language.tests.test_adoption_policies import NO_EVIDENCE, _stand_in


def test_build_decide_request_matches_production_call(monkeypatch):
    _stand_in(monkeypatch, "fr")
    stand_in = inference.decide
    seen = []
    monkeypatch.setattr(inference, "decide", lambda request: seen.append(request) or stand_in(request))
    analysis = detection._analyse(NO_EVIDENCE)
    _, status = detection._consult(analysis, NO_EVIDENCE, "public")
    assert status == "used"
    expected = build_decide_request(NO_EVIDENCE, list(analysis.options), level="public",
                                    deadline_s=inference_port.DETECT_BUDGET_S + inference_port.DEADLINE_GRACE_S)
    assert seen == [expected]


def test_builder_cuts_the_text_like_production():
    long_text = "mkdj " * 400
    request = build_decide_request(long_text, ["fr", "en"], level="public")
    assert request.messages[1].content == long_text[:detection.MODEL_TEXT_CHARS]
    assert request.messages[1].level == "public" and request.options_level == "public"


def test_unlabelled_level_stays_unlabelled():
    assert build_decide_request("bonjour", ["fr", "en"]).messages[1].level is None


def test_probe_is_public_and_fixed():
    probe = probe_decide_request()
    assert probe.task == "language.detect" and probe.messages[1].level == "public"
    assert probe == probe_decide_request()
    assert inference.request_fingerprint(probe) == inference.request_fingerprint(probe_decide_request())
