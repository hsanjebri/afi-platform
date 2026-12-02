"""#91 U2: the speech guard. Code decides, after the guards scan of the exact text; any doubt means shown, not spoken."""
import pytest

from modules.voice import contract as voice
from modules.voice.speakable import figures

KNOWN = ["AO 11, lot 2", "3", "2026-03-04"]


def decide(text, known=KNOWN, **kw):
    return voice.decide_speakable(text, known_values=known, **kw)


def test_clean_text_with_known_figures_is_spoken():
    result = decide("Le lot AO 11, lot 2 expire dans 3 jours, le 2026-03-04.")
    assert (result.speak, result.reason) == (True, None)


def test_text_without_any_figure_is_spoken_when_something_is_known():
    assert decide("Aucun lot n'est critique ce matin.").speak is True


@pytest.mark.parametrize("text", ["Appelez Ali au +216 98 123 456", "Écrire à ali.ben@example.com"])
def test_personal_data_is_shown_not_spoken(text):
    result = decide(text, known=[*KNOWN, "216", "98", "123", "456"])
    assert (result.speak, result.reason) == (False, "personal_data")


def test_unknown_number_is_not_spoken():
    result = decide("Le lot expire dans 4 jours.")
    assert (result.speak, result.reason) == (False, "unknown_figure")


def test_unknown_date_is_not_spoken():
    assert decide("Échéance le 2026-03-05.").reason == "unknown_figure"


def test_arabic_digits_and_decimal_comma_match_known_values():
    assert figures("٣ jours, 0,85 et 12/03/2026") == {"3", "0.85", "12/03/2026"}
    assert decide("بعد ٣ أيام", known=["3"]).speak is True
    assert decide("risque 0,85", known=["risque 0.85"]).speak is True


@pytest.mark.parametrize("text", ["", "   ", "\n\t"])
def test_blank_text_is_not_spoken(text):
    assert (decide(text).speak, decide(text).reason) == (False, "empty")


def test_length_boundary_n_and_n_plus_one():
    limit = 120
    assert decide("a" * limit, max_chars=limit).speak is True
    over = decide("a" * (limit + 1), max_chars=limit)
    assert (over.speak, over.reason) == (False, "too_long")


def test_default_bound_is_the_voice_setting():
    assert voice.VoiceSettings(_env_file=None).max_reply_chars == 600
    assert decide("a" * 600).speak is True
    assert decide("a" * 601).reason == "too_long"


def test_nothing_known_fails_closed():
    result = decide("Aucun lot n'est critique ce matin.", known=[])
    assert (result.speak, result.reason) == (False, "no_known_values")
    assert decide("Dans 3 jours.", known=[]).speak is False


def test_scan_failure_fails_closed(monkeypatch):
    from modules.voice import speakable

    def boom(request):
        raise RuntimeError("scanner down")

    monkeypatch.setattr(speakable.guards, "scan_outbound", boom)
    assert (decide("Bonjour.").speak, decide("Bonjour.").reason) == (False, "scan_error")


def test_a_refused_scan_is_not_spoken(monkeypatch):
    from modules.guards import contract as guards
    from modules.voice import speakable

    monkeypatch.setattr(speakable.guards, "scan_outbound", lambda request: guards.OutboundScan(
        allowed=False, level="internal", reasons=["level_above_clearance"]))
    assert (decide("Bonjour.").speak, decide("Bonjour.").reason) == (False, "not_allowed")


def test_decision_never_carries_the_text():
    text = "marker-secret-text 3"
    assert "marker-secret-text" not in repr(decide(text)) + decide(text).model_dump_json()
