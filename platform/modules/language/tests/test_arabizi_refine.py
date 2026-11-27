import time

from modules.inference import contract as inference
from modules.language import arabizi, inference_port

TEXT = "n7eb 12"
BASELINE = "نحب 12"


def _result(text):
    usage = inference.CallUsage(provider="fake", model="fake-1", latency_ms=1, trace_id="t")
    return inference.GenerateResult(task="language.arabizi_refine", text=text, usage=usage)


def _stub(monkeypatch, answer, seen=None):
    def generate(request):
        if seen is not None:
            seen.append(request)
        if isinstance(answer, Exception):
            raise answer
        return _result(answer)

    monkeypatch.setattr(inference, "generate", generate)


def test_refinement_accepted_when_checks_pass(monkeypatch):
    seen = []
    _stub(monkeypatch, "أنا نحب 12", seen)
    out = arabizi.to_arabic(TEXT, refine=True)
    assert out.text == "أنا نحب 12" and out.refined is True and out.model_status == "used"
    assert seen[0].task == "language.arabizi_refine"
    assert "<<<" in seen[0].messages[1].content and ">>>" in seen[0].messages[1].content


def test_refinement_changing_digit_script_rejected(monkeypatch):
    _stub(monkeypatch, "نحب 12")
    out = arabizi.to_arabic("n7eb ١٢", refine=True)
    assert out.text == "نحب ١٢" and out.refined is False and out.model_status == "rejected"


def test_refinement_changing_identifier_rejected(monkeypatch):
    _stub(monkeypatch, "نحب TEST-A-08")
    out = arabizi.to_arabic("n7eb TEST-A-07", refine=True)
    assert out.text == "نحب TEST-A-07" and out.model_status == "rejected" and not out.refined


def test_refinement_dropping_url_rejected(monkeypatch):
    _stub(monkeypatch, "نحب")
    out = arabizi.to_arabic("n7eb https://example.org/x", refine=True)
    assert out.text == "نحب https://example.org/x" and out.model_status == "rejected"


def test_refinement_rejected_when_less_arabic(monkeypatch):
    _stub(monkeypatch, "nhb 12")
    out = arabizi.to_arabic(TEXT, refine=True)
    assert out.text == BASELINE and out.model_status == "rejected" and not out.refined


def test_refinement_rejected_when_length_out_of_bounds(monkeypatch):
    _stub(monkeypatch, "ن 12")
    assert arabizi.to_arabic(TEXT, refine=True).model_status == "rejected"
    _stub(monkeypatch, "نحب " + "ب" * 50 + " 12")
    out = arabizi.to_arabic(TEXT, refine=True)
    assert out.text == BASELINE and out.model_status == "rejected"
    _stub(monkeypatch, "   ")
    assert arabizi.to_arabic(TEXT, refine=True).text == BASELINE


def test_refinement_inference_down_returns_baseline(monkeypatch):
    _stub(monkeypatch, inference.NoModelAvailable("none"))
    out = arabizi.to_arabic(TEXT, refine=True)
    assert out.text == BASELINE and out.refined is False and out.model_status == "unavailable"
    _stub(monkeypatch, inference.PolicyBlocked("language.arabizi_refine", "confidential", "internal"))
    out = arabizi.to_arabic(TEXT, refine=True)
    assert out.text == BASELINE and out.model_status == "blocked"


def test_refinement_slow_returns_baseline_within_budget(monkeypatch):
    def slow(request):
        time.sleep(1.0)
        return _result("أنا نحب 12")

    monkeypatch.setattr(inference, "generate", slow)
    monkeypatch.setattr(inference_port, "REFINE_BUDGET_S", 0.1)
    start = time.monotonic()
    out = arabizi.to_arabic(TEXT, refine=True)
    assert time.monotonic() - start < 0.9
    assert out.text == BASELINE and out.refined is False and out.model_status == "timeout"


def test_level_forwarded(monkeypatch):
    seen = []
    _stub(monkeypatch, "أنا نحب 12", seen)
    arabizi.to_arabic(TEXT, level="public", refine=True)
    assert seen[0].messages[1].level == "public"
    seen.clear()
    arabizi.to_arabic(TEXT, refine=True)
    assert seen[0].messages[1].level is None
