from modules.inference import contract as inference
from modules.language import detection, rewrite

EN = "Your tender is ready and the deadline is Friday, the amount is 100 TND, see lot7."


def _run(monkeypatch, reply, output, language, script, **kwargs):
    usage = inference.CallUsage(provider="fake", model="fake-1", latency_ms=1, trace_id="t")
    result = inference.GenerateResult(task="language.rewrite_reply", text=output, usage=usage)
    monkeypatch.setattr(inference, "generate", lambda request: result)
    return rewrite.rewrite_reply(reply, language, script, **kwargs)


def test_english_returned_for_french_target_rejected(monkeypatch):
    output = "Your file is ready and the limit is Friday, the sum is 100 TND, read lot7."
    assert detection.detect(output, use_model=False).language == "en"
    out = _run(monkeypatch, EN, output, "fr", "Latn", source_language="en", source_script="Latn")
    assert out.text == EN and out.rewritten is False and out.reason == "wrong_language"


def test_unchanged_output_rejected(monkeypatch):
    out = _run(monkeypatch, EN, EN, "fr", "Latn", source_language="en", source_script="Latn")
    assert out.text == EN and out.rewritten is False and out.reason == "unchanged_output"


def test_confident_target_language_accepted(monkeypatch):
    output = "Le dossier est prêt et le délai est vendredi, le montant est de 100 TND, voir lot7."
    found = detection.detect(output, use_model=False)
    assert (found.language, found.script, found.low_confidence) == ("fr", "Latn", False)
    out = _run(monkeypatch, EN, output, "fr", "Latn", source_language="en", source_script="Latn")
    assert out.rewritten is True and out.text == output and out.reason == "rewritten"


def test_low_confidence_short_output_accepted_when_not_identical(monkeypatch):
    reply = "Ready, 100 TND."
    output = "Prêt, 100 TND."
    assert detection.detect(output, use_model=False).low_confidence is True
    out = _run(monkeypatch, reply, output, "fr", "Latn")
    assert out.rewritten is True and out.text == output


def test_arabizi_target_detected_as_aeb_latn_accepted(monkeypatch):
    output = "n7eb nchouf barcha mta3 3andi 5ater 7ata ya5i, 100 TND."
    found = detection.detect(output, use_model=False)
    assert (found.language, found.script, found.low_confidence) == ("aeb", "Latn", False)
    out = _run(monkeypatch, "I want to know the best deadline for the offers, 100 TND.", output, "aeb", "Latn")
    assert out.rewritten is True and out.text == output


def test_arabic_script_wrong_dialect_confident_rejected(monkeypatch):
    reply = "The file is ready and nothing is wrong, 100 TND."
    output = "كاين الملف تاعي و قاع ما كاش مشكل، زعما 100 TND"
    found = detection.detect(output, use_model=False)
    assert (found.language, found.low_confidence) == ("arq", False)
    out = _run(monkeypatch, reply, output, "aeb", "Arab")
    assert out.text == reply and out.rewritten is False and out.reason == "wrong_language"
