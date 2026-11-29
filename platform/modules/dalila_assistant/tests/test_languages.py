"""dalila_assistant languages: the reply language, its script and grounding language, resolved by code."""
import pytest

from modules.dalila_assistant import languages
from modules.dalila_assistant.languages import resolve, to_arabizi
from modules.language import contract as language
from modules.language.contract import Rewrite


def test_arabizi_replies_in_arabic_in_latin_script():
    resolved = resolve("n7eb 5000 m2 f Kasserine")
    assert (resolved.reply_language, resolved.script, resolved.grounding_language) == ("ar", "latin", "arabizi")
    assert resolved.arabic_text and "نحب" in resolved.arabic_text


@pytest.mark.parametrize("text", ["شنوة الطقس اليوم؟", "شنية الوثائق اللي لازمني"])
def test_derja_in_arabic_letters_replies_in_arabic(text):
    assert language.detect(text, use_model=False).language in ("aeb", "arq", "ayl")
    resolved = resolve(text)
    assert (resolved.reply_language, resolved.script, resolved.grounding_language) == ("ar", "arabic", "ar")
    assert resolved.arabic_text is None


def test_standard_arabic_replies_in_arabic():
    resolved = resolve("ما هي الوثائق المطلوبة للقطعة؟")
    assert (resolved.reply_language, resolved.script) == ("ar", "arabic")


@pytest.mark.parametrize("text, lang", [("Quelles activités sont possibles dans la zone ?", "fr"),
                                        ("what's the weather", "en"), ("Wie ist das Wetter", "de")])
def test_latin_languages_reply_in_their_own_language(text, lang):
    resolved = resolve(text)
    assert (resolved.reply_language, resolved.script, resolved.grounding_language) == (lang, "latin", lang)


def test_confident_detection_wins_over_the_requested_language():
    resolved = resolve("Quelles activités sont possibles dans la zone ?", "en")
    assert (resolved.reply_language, resolved.script, resolved.grounding_language) == ("fr", "latin", "fr")
    resolved = resolve("chnowa 3andkom fil mantqa", "fr")
    assert (resolved.reply_language, resolved.script, resolved.grounding_language) == ("ar", "latin", "arabizi")
    resolved = resolve("ما هي الوثائق المطلوبة للقطعة؟", "fr")
    assert (resolved.reply_language, resolved.script, resolved.grounding_language) == ("ar", "arabic", "ar")
    resolved = resolve("شنوة الطقس اليوم؟", "en")
    assert resolved.reply_language == "ar" and resolved.script == "arabic"


def test_requested_arabic_for_arabizi_keeps_latin_script():
    resolved = resolve("chnowa 3andkom fil mantqa", "ar")
    assert (resolved.reply_language, resolved.script, resolved.grounding_language) == ("ar", "latin", "arabizi")


@pytest.mark.parametrize("text", ["Kasserine zone", "lot 12", "Zone"])
def test_short_ambiguous_text_uses_the_requested_language(text):
    resolved = resolve(text, "en")
    assert (resolved.reply_language, resolved.script, resolved.grounding_language) == ("en", "latin", "en")


def test_detection_failure_falls_back_to_french(monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("detector down")
    monkeypatch.setattr(languages.language, "detect", broken)
    resolved = resolve("n7eb 5000 m2 f Kasserine")
    assert (resolved.reply_language, resolved.script, resolved.grounding_language) == ("fr", "latin", "fr")


def test_text_without_letters_falls_back_to_french():
    resolved = resolve("2+2")
    assert (resolved.reply_language, resolved.script) == ("fr", "latin")


def _rewriting_to(monkeypatch, output: str):
    def rewrite(reply, lang, script, **_kwargs):
        return Rewrite(text=output, rewritten=True, language=lang, script=script, reason="rewritten")
    monkeypatch.setattr(languages.language, "rewrite_reply", rewrite)


def test_to_arabizi_uses_the_rewrite_when_facts_are_kept(monkeypatch):
    _rewriting_to(monkeypatch, "el 9et3a fiha 5000 m2")
    assert to_arabizi("القطعة فيها 5000 m2", ["5000 m2"]) == "el 9et3a fiha 5000 m2"


def test_to_arabizi_keeps_the_original_when_a_fact_changes(monkeypatch):
    _rewriting_to(monkeypatch, "el 9et3a fiha 4000 m2")
    assert to_arabizi("القطعة فيها 5000 m2", ["5000 m2"]) == "القطعة فيها 5000 m2"


def test_to_arabizi_keeps_the_original_when_a_fact_is_added(monkeypatch):
    _rewriting_to(monkeypatch, "el 9et3a fiha 5000 m2 w 12 TND")
    assert to_arabizi("القطعة فيها 5000 m2", ["5000 m2"]) == "القطعة فيها 5000 m2"


def test_to_arabizi_keeps_the_original_when_a_given_fact_is_missing(monkeypatch):
    _rewriting_to(monkeypatch, "el 9et3a kbira")
    assert to_arabizi("القطعة كبيرة", ["5000 m2"]) == "القطعة كبيرة"


def test_to_arabizi_keeps_the_original_when_the_rewrite_fails(monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("model down")
    monkeypatch.setattr(languages.language, "rewrite_reply", broken)
    assert to_arabizi("القطعة فيها 5000 m2", ["5000 m2"]) == "القطعة فيها 5000 m2"
